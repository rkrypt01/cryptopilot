import os
import re
import time
import requests
from requests.auth import HTTPBasicAuth

ZERION_BASE = "https://api.zerion.io/v1"
TIMEOUT = 25


def validate_wallet(address: str) -> bool:
    address = address.strip()
    if re.fullmatch(r"0x[a-fA-F0-9]{40}", address):
        return True
    # Solana public keys use base58 and are normally 32-44 characters.
    if re.fullmatch(r"[1-9A-HJ-NP-Za-km-z]{32,44}", address):
        return True
    return False


def zerion_get(path_or_url, api_key, params=None):
    url = path_or_url if path_or_url.startswith("http") else f"{ZERION_BASE}{path_or_url}"
    response = requests.get(
        url,
        params=params,
        auth=HTTPBasicAuth(api_key, ""),
        headers={"Accept": "application/json"},
        timeout=TIMEOUT,
    )
    if response.status_code == 503:
        time.sleep(1.5)
        response = requests.get(url, params=params, auth=HTTPBasicAuth(api_key, ""), timeout=TIMEOUT)
    if response.status_code == 429:
        time.sleep(2)
        response = requests.get(url, params=params, auth=HTTPBasicAuth(api_key, ""), timeout=TIMEOUT)
    response.raise_for_status()
    return response.json()


def _attributes(payload):
    data = payload.get("data") or {}
    if isinstance(data, list):
        return data
    return data.get("attributes") or {}


def _extract_position(item, wallet):
    attrs = item.get("attributes") or {}
    fungible = attrs.get("fungible_info") or {}
    quantity = attrs.get("quantity") or {}
    implementations = fungible.get("implementations") or []
    chain_obj = attrs.get("chain") or {}
    if isinstance(chain_obj, dict):
        chain_value = chain_obj.get("name") or chain_obj.get("id")
    else:
        chain_value = str(chain_obj) if chain_obj else None
    chain = (
        chain_value or
        (implementations[0].get("chain_id") if implementations else None) or
        attrs.get("chain_id") or "unknown"
    )
    contract = None
    for impl in implementations:
        if impl.get("chain_id") in (chain, str(chain)) or not contract:
            contract = impl.get("address") or contract
    if not contract:
        contract = attrs.get("contract_address")
    # Never merge two assets by ticker. Native assets use a chain-scoped sentinel.
    asset_key = f"{str(chain).lower()}:{str(contract).lower()}" if contract else f"{str(chain).lower()}:native:{(fungible.get('name') or fungible.get('symbol') or item.get('id') or 'unknown').lower()}"
    try:
        amount = float(quantity.get("numeric") or 0)
    except (TypeError, ValueError):
        amount = 0.0
    value_obj = attrs.get("value") or {}
    if isinstance(value_obj, dict):
        raw_value = value_obj.get("USD") or value_obj.get("usd") or value_obj.get("value") or attrs.get("value_usd") or 0
    else:
        raw_value = value_obj
    try:
        value = float(raw_value or 0)
    except (TypeError, ValueError):
        value = 0.0
    price_obj = attrs.get("price") or {}
    if isinstance(price_obj, dict):
        raw_price = price_obj.get("value") or price_obj.get("usd") or attrs.get("price_usd") or 0
    else:
        raw_price = price_obj
    try:
        price = float(raw_price or 0)
    except (TypeError, ValueError):
        price = 0.0
    return {
        "key": asset_key,
        "chain": str(chain).lower(),
        "contract": contract,
        "symbol": fungible.get("symbol") or "UNKNOWN",
        "name": fungible.get("name") or fungible.get("symbol") or "Unknown asset",
        "amount": amount,
        "value_usd": value,
        "price_usd": price,
        "wallets": [wallet],
        "source_position_id": item.get("id"),
        "logo": (fungible.get("icon") or {}).get("url") if isinstance(fungible.get("icon"), dict) else None,
    }


def run_market_intelligence(state):
    api_key = os.getenv("ZERION_API_KEY")
    if not api_key:
        raise RuntimeError("ZERION_API_KEY is not configured.")
    wallets = state["wallets"]
    for address in wallets:
        if not validate_wallet(address):
            raise ValueError("One or more wallet addresses are invalid. Check EVM or Solana address formatting.")

    holdings = {}
    wallet_results = []
    total_value = 0.0
    pnl_totals = {"realized_gain": 0.0, "unrealized_gain": 0.0, "net_invested": 0.0, "total_fee": 0.0}
    coverage = []

    for address in wallets:
        encoded = address.strip()
        portfolio = zerion_get(f"/wallets/{encoded}/portfolio", api_key, {"currency": "usd", "filter[positions]": "only_simple"})
        portfolio_attrs = _attributes(portfolio)
        portfolio_total = (portfolio_attrs.get("total") or {}).get("positions")
        try:
            portfolio_total = float(portfolio_total or 0)
        except (TypeError, ValueError):
            portfolio_total = 0.0

        positions_payload = zerion_get(
            f"/wallets/{encoded}/positions/",
            api_key,
            {"currency": "usd", "filter[positions]": "only_simple", "sort": "-value"},
        )
        position_items = positions_payload.get("data") or []
        next_url = (positions_payload.get("links") or {}).get("next")
        pages = 0
        while next_url and pages < 10:
            page = zerion_get(next_url, api_key)
            position_items.extend(page.get("data") or [])
            next_url = (page.get("links") or {}).get("next")
            pages += 1

        parsed = [_extract_position(item, encoded) for item in position_items]
        for item in parsed:
            key = item["key"]
            if key not in holdings:
                holdings[key] = item
            else:
                existing = holdings[key]
                existing["amount"] += item["amount"]
                existing["value_usd"] += item["value_usd"]
                existing["wallets"] = sorted(set(existing["wallets"] + item["wallets"]))
                if not existing.get("price_usd"):
                    existing["price_usd"] = item.get("price_usd", 0)
        total_value += portfolio_total

        pnl = {}
        try:
            pnl_payload = zerion_get(f"/wallets/{encoded}/pnl", api_key, {"currency": "usd"})
            pnl = _attributes(pnl_payload)
        except requests.HTTPError:
            coverage.append("P&L data unavailable for at least one wallet.")
        for key in pnl_totals:
            try:
                pnl_totals[key] += float(pnl.get(key) or 0)
            except (TypeError, ValueError):
                pass

        wallet_results.append({
            "wallet_label": f"Wallet {len(wallet_results) + 1}",
            "portfolio_value_usd": portfolio_total,
            "positions_count": len(parsed),
            "daily_change_pct": (portfolio_attrs.get("changes") or {}).get("percent_1d"),
        })

    consolidated = sorted(holdings.values(), key=lambda x: x["value_usd"], reverse=True)
    positions_value = sum(item["value_usd"] for item in consolidated)
    if total_value <= 0:
        total_value = positions_value

    state["market"] = {
        "wallet_count": len(wallets),
        "wallets": wallet_results,
        "holdings": consolidated,
        "total_value_usd": total_value,
        "positions_value_usd": positions_value,
        "pnl": pnl_totals,
        "coverage_notes": coverage,
        "source": "Zerion",
    }
    return state
