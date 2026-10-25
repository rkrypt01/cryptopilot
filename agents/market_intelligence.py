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


def _wallet_type(address: str) -> str:
    return "evm" if address.strip().startswith("0x") else "solana"


def _mask_address(address: str) -> str:
    address = address.strip()
    if len(address) <= 12:
        return address
    return f"{address[:6]}...{address[-4:]}"


def _safe_float(value, default=None):
    try:
        if value is None or value == "":
            return default
        return float(value)
    except (TypeError, ValueError):
        return default


def _build_session(api_key: str) -> requests.Session:
    session = requests.Session()
    session.auth = HTTPBasicAuth(api_key, "")
    session.headers.update({"Accept": "application/json"})
    return session


def zerion_get(session_or_url, path_or_url=None, api_key=None, params=None):
    """Execute a Zerion GET request with backoff for 429/503 responses.

    Supports both `(session, path_or_url, params=...)` and the legacy signature
    `(path_or_url, api_key, params=...)`.
    """
    if isinstance(session_or_url, requests.Session):
        session = session_or_url
        target = path_or_url
    else:
        session = _build_session(api_key or path_or_url)
        target = session_or_url
        if isinstance(path_or_url, dict) and params is None:
            params = path_or_url

    url = target if str(target).startswith("http") else f"{ZERION_BASE}{target}"
    last_response = None
    for attempt in range(3):
        response = session.get(url, params=params, timeout=TIMEOUT)
        last_response = response
        if response.status_code in (429, 503):
            retry_after = _safe_float(response.headers.get("Retry-After"))
            delay = min(5.0, retry_after if retry_after is not None else (1.5 * (attempt + 1)))
            time.sleep(delay)
            continue
        response.raise_for_status()
        return response.json()
    last_response.raise_for_status()
    return last_response.json()


def _attributes(payload):
    data = payload.get("data") or {}
    if isinstance(data, list):
        return data
    return data.get("attributes") or {}


def _extract_chain(item, attrs, implementations):
    rel_chain = (((item.get("relationships") or {}).get("chain") or {}).get("data") or {}).get("id")
    if rel_chain:
        return str(rel_chain).lower()
    chain_obj = attrs.get("chain")
    if isinstance(chain_obj, dict):
        chain_value = chain_obj.get("id") or chain_obj.get("name")
    else:
        chain_value = str(chain_obj) if chain_obj else None
    return str(
        chain_value
        or attrs.get("chain_id")
        or (implementations[0].get("chain_id") if implementations else None)
        or "unknown"
    ).lower()


def _extract_position(item, wallet):
    attrs = item.get("attributes") or {}
    fungible = attrs.get("fungible_info") or {}
    quantity = attrs.get("quantity") or {}
    implementations = fungible.get("implementations") or []
    chain = _extract_chain(item, attrs, implementations)

    # Match the implementation for this exact chain so multi-chain tokens (e.g. USDC)
    # get the contract on the held chain and native gas coins stay contract=None.
    contract = None
    decimals = quantity.get("decimals")
    matched_impl = None
    for impl in implementations:
        if str(impl.get("chain_id") or "").lower() == chain:
            matched_impl = impl
            break

    if matched_impl is not None:
        raw_addr = matched_impl.get("address")
        contract = raw_addr.strip() if isinstance(raw_addr, str) and raw_addr.strip() else None
        if decimals is None:
            decimals = matched_impl.get("decimals")
    else:
        contract = attrs.get("contract_address") or None
        if not contract and implementations:
            raw_addr = implementations[0].get("address")
            contract = raw_addr.strip() if isinstance(raw_addr, str) and raw_addr.strip() else None

    # Never merge two assets by ticker; keep Solana base58 contracts case-exact.
    if contract:
        contract_key = contract if chain == "solana" else contract.lower()
        asset_key = f"{chain}:{contract_key}"
    else:
        native_id = (fungible.get("symbol") or fungible.get("name") or item.get("id") or "native").lower()
        asset_key = f"{chain}:native:{native_id}"

    amount = _safe_float(quantity.get("numeric"), 0.0) or 0.0

    value_obj = attrs.get("value")
    if isinstance(value_obj, dict):
        raw_value = value_obj.get("USD") or value_obj.get("usd") or value_obj.get("value") or attrs.get("value_usd")
    else:
        raw_value = value_obj
    value = _safe_float(raw_value, 0.0) or 0.0

    price_obj = attrs.get("price")
    if isinstance(price_obj, dict):
        raw_price = price_obj.get("value") or price_obj.get("usd") or attrs.get("price_usd")
    else:
        raw_price = price_obj
    price = _safe_float(raw_price, 0.0) or 0.0

    changes = attrs.get("changes") or {}
    price_change_24h = _safe_float(changes.get("percent_1d"))
    flags = attrs.get("flags") or {}
    fungible_flags = fungible.get("flags") or {}

    return {
        "key": asset_key,
        "chain": chain,
        "contract": contract,
        "decimals": decimals,
        "symbol": fungible.get("symbol") or "UNKNOWN",
        "name": fungible.get("name") or fungible.get("symbol") or "Unknown asset",
        "amount": amount,
        "value_usd": value,
        "price_usd": price,
        "unpriced": raw_value is None or price <= 0,
        "price_change_24h_pct": price_change_24h,
        "is_verified": bool(fungible_flags.get("verified")),
        "is_trash": bool(flags.get("is_trash")),
        "position_type": attrs.get("position_type") or "wallet",
        "wallets": [wallet],
        "source_position_id": item.get("id"),
        "logo": (fungible.get("icon") or {}).get("url") if isinstance(fungible.get("icon"), dict) else None,
    }


def _summarize_transactions(session, encoded_address):
    summary = {
        "available": False,
        "recent_tx_count": 0,
        "last_active_at": None,
        "operations": {},
        "failed_count": 0,
        "active_chains": [],
        "dapp_count": 0,
    }
    try:
        payload = zerion_get(
            session,
            f"/wallets/{encoded_address}/transactions/",
            params={"currency": "usd", "filter[trash]": "only_non_trash", "page[size]": 25},
        )
    except requests.RequestException:
        return summary

    items = payload.get("data") or []
    summary["available"] = True
    summary["recent_tx_count"] = len(items)
    chains = set()
    dapps = set()
    for tx in items:
        attrs = tx.get("attributes") or {}
        rels = tx.get("relationships") or {}
        if not summary["last_active_at"] and attrs.get("mined_at"):
            summary["last_active_at"] = attrs.get("mined_at")
        op = str(attrs.get("operation_type") or "other").lower()
        summary["operations"][op] = summary["operations"].get(op, 0) + 1
        if str(attrs.get("status") or "").lower() == "failed":
            summary["failed_count"] += 1
        ch = ((rels.get("chain") or {}).get("data") or {}).get("id")
        if ch:
            chains.add(str(ch).lower())
        dapp = ((rels.get("dapp") or {}).get("data") or {}).get("id")
        if dapp:
            dapps.add(str(dapp))
    summary["active_chains"] = sorted(chains)
    summary["dapp_count"] = len(dapps)
    return summary


def run_market_intelligence(state):
    api_key = os.getenv("ZERION_API_KEY")
    if not api_key:
        raise RuntimeError("ZERION_API_KEY is not configured.")
    wallets = state["wallets"]
    for address in wallets:
        if not validate_wallet(address):
            raise ValueError("One or more wallet addresses are invalid. Check EVM or Solana address formatting.")

    session = _build_session(api_key)
    holdings = {}
    wallet_results = []
    total_value = 0.0
    total_change_1d_usd = 0.0
    chain_distribution = {}
    type_distribution = {}
    pnl_totals = {
        "total_gain": 0.0,
        "realized_gain": 0.0,
        "unrealized_gain": 0.0,
        "net_invested": 0.0,
        "total_invested": 0.0,
        "total_fee": 0.0,
    }
    pnl_available_count = 0
    coverage = []
    activity_totals = {
        "wallets_with_tx_data": 0,
        "recent_tx_count": 0,
        "failed_count": 0,
        "operations": {},
        "active_chains": set(),
        "last_active_at": None,
        "dapp_count": 0,
    }

    for address in wallets:
        encoded = address.strip()
        portfolio = zerion_get(
            session,
            f"/wallets/{encoded}/portfolio",
            params={"currency": "usd", "filter[positions]": "only_simple"},
        )
        portfolio_attrs = _attributes(portfolio)
        portfolio_total = _safe_float((portfolio_attrs.get("total") or {}).get("positions"), 0.0) or 0.0
        changes = portfolio_attrs.get("changes") or {}
        wallet_change_1d_usd = _safe_float(changes.get("absolute_1d"), 0.0) or 0.0
        wallet_change_1d_pct = _safe_float(changes.get("percent_1d"))

        for ch, val in (portfolio_attrs.get("positions_distribution_by_chain") or {}).items():
            amt = _safe_float(val, 0.0) or 0.0
            if amt > 0:
                chain_distribution[str(ch).lower()] = chain_distribution.get(str(ch).lower(), 0.0) + amt

        for ptype, val in (portfolio_attrs.get("positions_distribution_by_type") or {}).items():
            amt = _safe_float(val, 0.0) or 0.0
            if amt > 0:
                type_distribution[str(ptype).lower()] = type_distribution.get(str(ptype).lower(), 0.0) + amt

        # Zerion sort=value sorts descending (highest USD value first; None/unpriced last).
        positions_payload = zerion_get(
            session,
            f"/wallets/{encoded}/positions/",
            params={
                "currency": "usd",
                "filter[positions]": "only_simple",
                "filter[trash]": "only_non_trash",
                "sort": "value",
                "page[size]": 100,
            },
        )
        position_items = positions_payload.get("data") or []
        next_url = (positions_payload.get("links") or {}).get("next")
        pages = 0
        while next_url and pages < 10:
            page = zerion_get(session, next_url)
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
                existing["is_verified"] = existing["is_verified"] or item["is_verified"]
                existing["unpriced"] = existing["unpriced"] and item["unpriced"]
                if not existing.get("price_usd"):
                    existing["price_usd"] = item.get("price_usd", 0.0)
                if existing.get("price_change_24h_pct") is None:
                    existing["price_change_24h_pct"] = item.get("price_change_24h_pct")

        total_value += portfolio_total
        total_change_1d_usd += wallet_change_1d_usd

        pnl = {}
        try:
            pnl_payload = zerion_get(session, f"/wallets/{encoded}/pnl", params={"currency": "usd"})
            pnl = _attributes(pnl_payload)
            if pnl:
                pnl_available_count += 1
        except requests.RequestException:
            coverage.append(f"P&L data unavailable for {_mask_address(encoded)}.")
        for key in pnl_totals:
            val = _safe_float(pnl.get(key))
            if val is not None:
                pnl_totals[key] += val

        tx_summary = _summarize_transactions(session, encoded)
        if tx_summary["available"]:
            activity_totals["wallets_with_tx_data"] += 1
            activity_totals["recent_tx_count"] += tx_summary["recent_tx_count"]
            activity_totals["failed_count"] += tx_summary["failed_count"]
            activity_totals["dapp_count"] += tx_summary["dapp_count"]
            activity_totals["active_chains"].update(tx_summary["active_chains"])
            for op, cnt in tx_summary["operations"].items():
                activity_totals["operations"][op] = activity_totals["operations"].get(op, 0) + cnt
            if tx_summary["last_active_at"] and (
                not activity_totals["last_active_at"]
                or tx_summary["last_active_at"] > activity_totals["last_active_at"]
            ):
                activity_totals["last_active_at"] = tx_summary["last_active_at"]

        wallet_results.append({
            "wallet_label": f"Wallet {len(wallet_results) + 1}",
            "address_masked": _mask_address(encoded),
            "wallet_type": _wallet_type(encoded),
            "portfolio_value_usd": portfolio_total,
            "positions_count": len(parsed),
            "daily_change_usd": wallet_change_1d_usd,
            "daily_change_pct": wallet_change_1d_pct,
            "recent_tx_count": tx_summary["recent_tx_count"],
            "last_active_at": tx_summary["last_active_at"],
            "active_chains": tx_summary["active_chains"],
        })

    consolidated = sorted(holdings.values(), key=lambda x: x["value_usd"], reverse=True)
    positions_value = sum(item["value_usd"] for item in consolidated)
    if total_value <= 0:
        total_value = positions_value

    # Derive chain distribution from positions if portfolio breakdown was empty.
    if not chain_distribution and consolidated:
        for h in consolidated:
            if h["value_usd"] > 0:
                chain_distribution[h["chain"]] = chain_distribution.get(h["chain"], 0.0) + h["value_usd"]
    sorted_chains = dict(sorted(chain_distribution.items(), key=lambda kv: kv[1], reverse=True))

    pnl_coverage = (
        "full" if pnl_available_count == len(wallets)
        else "partial" if pnl_available_count > 0
        else "unavailable"
    )
    rel_gain_pct = None
    if pnl_available_count > 0 and pnl_totals["total_invested"] > 0:
        rel_gain_pct = round((pnl_totals["total_gain"] / pnl_totals["total_invested"]) * 100, 2)

    daily_change_pct = None
    prior_value = total_value - total_change_1d_usd
    if prior_value > 0:
        daily_change_pct = round((total_change_1d_usd / prior_value) * 100, 2)
    elif len(wallet_results) == 1:
        daily_change_pct = wallet_results[0].get("daily_change_pct")

    if any(h.get("unpriced") and h.get("amount", 0) > 0 for h in consolidated):
        coverage.append("Some lesser-known or micro-cap tokens had no Zerion spot price and were checked via DEX pools.")

    state["market"] = {
        "wallet_count": len(wallets),
        "wallets": wallet_results,
        "holdings": consolidated,
        "total_value_usd": total_value,
        "positions_value_usd": positions_value,
        "daily_change_usd": total_change_1d_usd,
        "daily_change_pct": daily_change_pct,
        "chain_distribution": sorted_chains,
        "position_type_distribution": type_distribution,
        "pnl": {
            **pnl_totals,
            "relative_total_gain_pct": rel_gain_pct,
            "coverage": pnl_coverage,
        },
        "activity": {
            "wallets_with_tx_data": activity_totals["wallets_with_tx_data"],
            "recent_tx_count": activity_totals["recent_tx_count"],
            "failed_count": activity_totals["failed_count"],
            "operations": dict(sorted(activity_totals["operations"].items(), key=lambda kv: kv[1], reverse=True)),
            "active_chains": sorted(activity_totals["active_chains"]),
            "last_active_at": activity_totals["last_active_at"],
            "dapp_count": activity_totals["dapp_count"],
        },
        "coverage_notes": list(dict.fromkeys(coverage)),
        "source": "Zerion",
    }
    return state
