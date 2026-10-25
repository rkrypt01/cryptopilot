
import os
import requests

TIMEOUT = 18

DEX_BASE = "https://api.dexscreener.com"
GECKO_BASE = "https://api.geckoterminal.com/api/v2"
GOPLUS_BASE = "https://api.gopluslabs.io/api/v1"

# Chain mappings for market-data providers and GoPlus.
CHAIN_MAP = {
    "ethereum": {
        "dex": "ethereum",
        "gecko": "eth",
        "goplus": "1",
    },
    "eth": {
        "dex": "ethereum",
        "gecko": "eth",
        "goplus": "1",
    },
    "base": {
        "dex": "base",
        "gecko": "base",
        "goplus": "8453",
    },
    "polygon": {
        "dex": "polygon",
        "gecko": "polygon_pos",
        "goplus": "137",
    },
    "polygon_pos": {
        "dex": "polygon",
        "gecko": "polygon_pos",
        "goplus": "137",
    },
    "arbitrum": {
        "dex": "arbitrum",
        "gecko": "arbitrum",
        "goplus": "42161",
    },
    "optimism": {
        "dex": "optimism",
        "gecko": "optimism",
        "goplus": "10",
    },
    "bsc": {
        "dex": "bsc",
        "gecko": "bsc",
        "goplus": "56",
    },
    "binance-smart-chain": {
        "dex": "bsc",
        "gecko": "bsc",
        "goplus": "56",
    },
    "avalanche": {
        "dex": "avalanche",
        "gecko": "avax",
        "goplus": "43114",
    },
    "solana": {
        "dex": "solana",
        "gecko": "solana",
        "goplus": "solana",
    },
}


def get_json(url, params=None, headers=None):
    try:
        response = requests.get(
            url,
            params=params,
            headers=headers or {"Accept": "*/*"},
            timeout=TIMEOUT,
        )

        if response.status_code == 429:
            return None

        response.raise_for_status()
        return response.json()

    except requests.RequestException:
        return None


def _float(value):
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def get_goplus_security(chain_id, contract_address, api_key=None):
    """
    Fetch GoPlus security information.

    Solana:
        /solana/token_security?contract_addresses=<address>

    EVM:
        /token_security/<chain_id>?contract_addresses=<address>
    """

    headers = {"Accept": "*/*"}

    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"

    if chain_id == "solana":
        url = f"{GOPLUS_BASE}/solana/token_security"
    else:
        url = f"{GOPLUS_BASE}/token_security/{chain_id}"

    response = get_json(
        url,
        params={"contract_addresses": contract_address},
        headers=headers,
    )

    if not response:
        return None

    result = response.get("result") or {}

    # GoPlus may normalize EVM addresses to lowercase.
    token_data = (
        result.get(contract_address)
        or result.get(contract_address.lower())
        or result.get(contract_address.upper())
    )

    # Solana addresses are case-sensitive.
    return token_data


def run_token_intelligence(state):
    holdings = state["market"]["holdings"]

    # Prioritize the 15 highest-value contract holdings.
    candidates = [
        holding for holding in holdings
        if holding.get("contract")
    ][:15]

    results = []
    goplus_key = os.getenv("GOPLUS_API_KEY")

    for holding in candidates:

        chain_key = str(
            holding.get("chain", "")
        ).lower().replace(" ", "")

        mapping = CHAIN_MAP.get(chain_key)

        record = {
            "asset_key": holding["key"],
            "symbol": holding["symbol"],
            "name": holding["name"],
            "chain": holding["chain"],
            "contract": holding["contract"],
            "holding_value_usd": holding["value_usd"],
            "dex_screener": {"available": False},
            "geckoterminal": {"available": False},
            "goplus": {"available": False},
        }

        if not mapping:
            record["coverage_note"] = (
                "No provider chain mapping configured; token checks skipped."
            )
            results.append(record)
            continue

        # --------------------------------------------------
        # 1. DEX SCREENER
        # --------------------------------------------------

        dex_data = get_json(
            f"{DEX_BASE}/token-pairs/v1/"
            f"{mapping['dex']}/{holding['contract']}"
        )

        if isinstance(dex_data, list) and dex_data:

            pairs = sorted(
                dex_data,
                key=lambda pair: (
                    _float(
                        (pair.get("liquidity") or {}).get("usd")
                    ) or 0
                ),
                reverse=True,
            )

            best = pairs[0]

            txns = (
                best.get("txns") or {}
            ).get("h24") or {}

            record["dex_screener"] = {
                "available": True,
                "liquidity_usd": _float(
                    (best.get("liquidity") or {}).get("usd")
                ),
                "volume_24h_usd": _float(
                    (best.get("volume") or {}).get("h24")
                ),
                "buys_24h": int(txns.get("buys") or 0),
                "sells_24h": int(txns.get("sells") or 0),
                "pair_created_at": best.get("pairCreatedAt"),
                "price_change_24h_pct": _float(
                    (best.get("priceChange") or {}).get("h24")
                ),
                "pair_url": best.get("url"),
                "pair_count": len(dex_data),
            }

        # --------------------------------------------------
        # 2. GECKOTERMINAL
        # --------------------------------------------------

        gecko_data = get_json(
            f"{GECKO_BASE}/networks/"
            f"{mapping['gecko']}/tokens/"
            f"{holding['contract']}/pools",
            params={"page": 1},
            headers={
                "Accept": "application/json;version=20230302"
            },
        )

        gecko_items = (
            (gecko_data or {}).get("data") or []
        )

        if gecko_items:

            attrs = gecko_items[0].get("attributes") or {}
            volume = attrs.get("volume_usd") or {}

            record["geckoterminal"] = {
                "available": True,
                "pool_name": attrs.get("name"),
                "reserve_in_usd": _float(
                    attrs.get("reserve_in_usd")
                ),
                "volume_24h_usd": _float(
                    volume.get("h24")
                ),
                "pool_created_at": attrs.get("pool_created_at"),
            }

        # --------------------------------------------------
        # 3. GOPLUS TOKEN SECURITY (EVM + SOLANA)
        # --------------------------------------------------

        chain_id = mapping.get("goplus")

        if chain_id:

            token_result = get_goplus_security(
                chain_id,
                holding["contract"],
                goplus_key,
            )

            if token_result:

                security_keys = [
                    "is_open_source",
                    "is_proxy",
                    "is_honeypot",
                    "is_mintable",
                    "owner_change_balance",
                    "hidden_owner",
                    "can_take_back_ownership",
                    "selfdestruct",
                    "is_blacklisted",
                    "slippage_modifiable",
                    "buy_tax",
                    "sell_tax",
                    "holder_count",
                ]

                record["goplus"] = {
                    "available": True,
                    **{
                        key: token_result.get(key)
                        for key in security_keys
                    },
                }

        # --------------------------------------------------
        # COVERAGE STATUS
        # --------------------------------------------------

        if (
            record["dex_screener"]["available"]
            or record["geckoterminal"]["available"]
            or record["goplus"]["available"]
        ):
            record["coverage_note"] = None
        else:
            record["coverage_note"] = (
                "No indexed market or security data returned."
            )

        results.append(record)

    state["token_intelligence"] = {
        "tokens_checked": len(results),
        "tokens_skipped": max(
            0,
            len(holdings) - len(candidates),
        ),
        "results": results,
        "provider_notes": [
            "DEX Screener and GeckoTerminal pool coverage varies by chain and token.",
            "GoPlus security coverage is chain-dependent; missing data is not a clean security result.",
            "Token identity uses chain and contract address, never ticker symbol.",
            "GoPlus supports both EVM and Solana security endpoints.",
        ],
    }

    return state
