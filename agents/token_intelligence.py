from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
import os
import time
import requests

TIMEOUT = 18
DEX_BASE = "https://api.dexscreener.com"
GECKO_BASE = "https://api.geckoterminal.com/api/v2"
GOPLUS_BASE = "https://api.gopluslabs.io/api/v1"
GECKO_HEADERS = {"Accept": "application/json;version=20230302"}

# Maps Zerion chain slugs to DEX Screener, GeckoTerminal, and GoPlus identifiers.
CHAIN_MAP = {
    "ethereum": {"dex": "ethereum", "gecko": "eth", "goplus": "1"},
    "eth": {"dex": "ethereum", "gecko": "eth", "goplus": "1"},
    "base": {"dex": "base", "gecko": "base", "goplus": "8453"},
    "polygon": {"dex": "polygon", "gecko": "polygon_pos", "goplus": "137"},
    "polygon_pos": {"dex": "polygon", "gecko": "polygon_pos", "goplus": "137"},
    "arbitrum": {"dex": "arbitrum", "gecko": "arbitrum", "goplus": "42161"},
    "optimism": {"dex": "optimism", "gecko": "optimism", "goplus": "10"},
    "bsc": {"dex": "bsc", "gecko": "bsc", "goplus": "56"},
    "binance-smart-chain": {"dex": "bsc", "gecko": "bsc", "goplus": "56"},
    "avalanche": {"dex": "avalanche", "gecko": "avax", "goplus": "43114"},
    "solana": {"dex": "solana", "gecko": "solana", "goplus": "solana"},
    "zksync-era": {"dex": "zksync", "gecko": "zksync", "goplus": "324"},
    "zksync": {"dex": "zksync", "gecko": "zksync", "goplus": "324"},
    "linea": {"dex": "linea", "gecko": "linea", "goplus": "59144"},
    "scroll": {"dex": "scroll", "gecko": "scroll", "goplus": "534352"},
    "blast": {"dex": "blast", "gecko": "blast", "goplus": "81457"},
    "mantle": {"dex": "mantle", "gecko": "mantle", "goplus": "5000"},
    "xdai": {"dex": "gnosischain", "gecko": "xdai", "goplus": "100"},
    "gnosis": {"dex": "gnosischain", "gecko": "xdai", "goplus": "100"},
    "fantom": {"dex": "fantom", "gecko": "ftm", "goplus": None},
    "celo": {"dex": "celo", "gecko": "celo", "goplus": None},
    "cronos": {"dex": "cronos", "gecko": "cro", "goplus": "25"},
    "opbnb": {"dex": "opbnb", "gecko": "opbnb", "goplus": "204"},
    "sonic": {"dex": "sonic", "gecko": "sonic", "goplus": "146"},
    "berachain": {"dex": "berachain", "gecko": "berachain", "goplus": "80094"},
    "monad": {"dex": "monad", "gecko": "monad", "goplus": "143"},
    "unichain": {"dex": "unichain", "gecko": "unichain", "goplus": "130"},
    "abstract": {"dex": "abstract", "gecko": "abstract", "goplus": "2741"},
    "soneium": {"dex": "soneium", "gecko": "soneium", "goplus": "1868"},
    "world": {"dex": "worldchain", "gecko": "world-chain", "goplus": "480"},
    "world-chain": {"dex": "worldchain", "gecko": "world-chain", "goplus": "480"},
    "ink": {"dex": "ink", "gecko": "ink", "goplus": None},
    "ape": {"dex": "apechain", "gecko": "apechain", "goplus": None},
    "apechain": {"dex": "apechain", "gecko": "apechain", "goplus": None},
    "manta-pacific": {"dex": "manta", "gecko": "manta-pacific", "goplus": "169"},
    "mode": {"dex": "mode", "gecko": "mode", "goplus": None},
    "taiko": {"dex": "taiko", "gecko": "taiko", "goplus": None},
    "sei": {"dex": "seiv2", "gecko": "sei-evm", "goplus": None},
    "hyperevm": {"dex": "hyperevm", "gecko": "hyperevm", "goplus": None},
    "zora": {"dex": "zora", "gecko": "zora-network", "goplus": None},
    "polygon-zkevm": {"dex": "polygonzkevm", "gecko": "polygon-zkevm", "goplus": None},
    "plasma": {"dex": "plasma", "gecko": "plasma", "goplus": "9745"},
    "ronin": {"dex": "ronin", "gecko": "ronin", "goplus": None},
}

BURN_ADDRESSES = {
    "0x0000000000000000000000000000000000000000",
    "0x000000000000000000000000000000000000dead",
    "11111111111111111111111111111111",
}


def _float(value):
    try:
        if value is None or value == "":
            return None
        return float(value)
    except (TypeError, ValueError):
        return None


def _int(value, default=0):
    try:
        if value is None or value == "":
            return default
        return int(float(value))
    except (TypeError, ValueError):
        return default


def _parse_iso_ms(iso_str):
    if not iso_str:
        return None
    try:
        dt = datetime.fromisoformat(str(iso_str).replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return int(dt.timestamp() * 1000)
    except (ValueError, TypeError):
        return None


def _norm_addr(addr: str, chain: str) -> str:
    return addr.strip() if chain == "solana" else addr.strip().lower()


def get_json(url, params=None, headers=None, session=None, retries=2):
    client = session or requests
    for attempt in range(retries + 1):
        try:
            response = client.get(url, params=params, headers=headers or {}, timeout=TIMEOUT)
            if response.status_code in (429, 503):
                if attempt < retries:
                    time.sleep(1.3 * (attempt + 1))
                    continue
                return None
            response.raise_for_status()
            payload = response.json()
            # GoPlus signals rate limits inside HTTP 200 JSON with code=4029.
            if isinstance(payload, dict) and payload.get("code") == 4029:
                if attempt < retries:
                    time.sleep(1.6 * (attempt + 1))
                    continue
                return payload
            return payload
        except (requests.RequestException, ValueError):
            if attempt < retries:
                time.sleep(0.6)
                continue
            return None
    return None


def _select_candidates(holdings):
    """Select up to 25 contract holdings, ensuring unpriced/lesser-known memecoins are included."""
    contract_holdings = [h for h in holdings if h.get("contract") and (h.get("amount") or 0) > 0]
    valued = [h for h in contract_holdings if (h.get("value_usd") or 0) > 0]
    unpriced = [
        h for h in contract_holdings
        if (h.get("value_usd") or 0) <= 0 and h.get("decimals") != 0
    ]

    selected = []
    seen = set()
    for h in valued[:20]:
        if h["key"] not in seen:
            selected.append(h)
            seen.add(h["key"])
    for h in unpriced[:5]:
        if h["key"] not in seen:
            selected.append(h)
            seen.add(h["key"])
    if len(selected) < 25:
        for h in contract_holdings:
            if len(selected) >= 25:
                break
            if h["key"] not in seen:
                selected.append(h)
                seen.add(h["key"])
    return selected


def _parse_dex_pairs(pairs, chain_key):
    if not pairs:
        return {"available": False}
    sorted_pairs = sorted(
        pairs,
        key=lambda p: (
            _float((p.get("liquidity") or {}).get("usd")) or 0.0,
            _float((p.get("volume") or {}).get("h24")) or 0.0,
        ),
        reverse=True,
    )
    best = sorted_pairs[0]
    seen_addrs = set()
    total_liq = 0.0
    total_vol_24h = 0.0
    for p in sorted_pairs:
        pa = p.get("pairAddress") or p.get("url")
        if pa and pa in seen_addrs:
            continue
        if pa:
            seen_addrs.add(pa)
        total_liq += _float((p.get("liquidity") or {}).get("usd")) or 0.0
        total_vol_24h += _float((p.get("volume") or {}).get("h24")) or 0.0

    txns = (best.get("txns") or {}).get("h24") or {}
    vol = best.get("volume") or {}
    chg = best.get("priceChange") or {}
    info = best.get("info") or {}
    has_socials = bool(info.get("websites") or info.get("socials"))

    return {
        "available": True,
        "liquidity_usd": _float((best.get("liquidity") or {}).get("usd")),
        "total_liquidity_usd": round(total_liq, 2) if total_liq > 0 else None,
        "volume_24h_usd": round(total_vol_24h, 2) if total_vol_24h > 0 else _float(vol.get("h24")),
        "volume_6h_usd": _float(vol.get("h6")),
        "volume_1h_usd": _float(vol.get("h1")),
        "buys_24h": _int(txns.get("buys")),
        "sells_24h": _int(txns.get("sells")),
        "pair_created_at": best.get("pairCreatedAt"),
        "price_change_24h_pct": _float(chg.get("h24")),
        "price_change_1h_pct": _float(chg.get("h1")),
        "price_usd": _float(best.get("priceUsd")),
        "fdv_usd": _float(best.get("fdv")),
        "market_cap_usd": _float(best.get("marketCap")),
        "dex_id": best.get("dexId"),
        "quote_symbol": (best.get("quoteToken") or {}).get("symbol"),
        "pair_url": best.get("url"),
        "pair_count": len(sorted_pairs),
        "has_socials": has_socials,
    }


def _fetch_dex_screener_batch(session, candidates):
    """Fetch DEX Screener pairs in batches per chain, with chain-agnostic fallback."""
    pairs_by_key = {c["key"]: [] for c in candidates}
    by_dex_chain = {}
    fallback_candidates = []

    for c in candidates:
        chain_key = str(c.get("chain", "")).lower().replace(" ", "")
        mapping = CHAIN_MAP.get(chain_key)
        if mapping and mapping.get("dex"):
            by_dex_chain.setdefault(mapping["dex"], []).append(c)
        else:
            fallback_candidates.append(c)

    for dex_chain, group in by_dex_chain.items():
        for i in range(0, len(group), 25):
            chunk = group[i:i + 25]
            addrs = ",".join(c["contract"] for c in chunk)
            data = get_json(f"{DEX_BASE}/tokens/v1/{dex_chain}/{addrs}", session=session)
            if not isinstance(data, list):
                continue
            by_addr = {}
            for p in data:
                base_addr = (p.get("baseToken") or {}).get("address")
                quote_addr = (p.get("quoteToken") or {}).get("address")
                if base_addr:
                    by_addr.setdefault(_norm_addr(base_addr, dex_chain), []).append(p)
                if quote_addr:
                    # Prefer pairs where token is baseToken; keep quote match only if needed.
                    by_addr.setdefault(f"quote:{_norm_addr(quote_addr, dex_chain)}", []).append(p)
            for c in chunk:
                norm = _norm_addr(c["contract"], c["chain"])
                matched = by_addr.get(norm) or by_addr.get(f"quote:{norm}") or []
                pairs_by_key[c["key"]].extend(matched)

    # Fallback: chain-agnostic /latest/dex/tokens/{addrs} for unmapped chains or missed tokens.
    missed = [c for c in candidates if not pairs_by_key.get(c["key"])]
    for i in range(0, len(missed), 20):
        chunk = missed[i:i + 20]
        addrs = ",".join(c["contract"] for c in chunk)
        data = get_json(f"{DEX_BASE}/latest/dex/tokens/{addrs}", session=session)
        pairs = (data or {}).get("pairs") if isinstance(data, dict) else None
        if not pairs:
            continue
        for c in chunk:
            chain_key = str(c.get("chain", "")).lower().replace(" ", "")
            expected_dex = (CHAIN_MAP.get(chain_key) or {}).get("dex")
            norm = _norm_addr(c["contract"], chain_key)
            matched = []
            for p in pairs:
                if expected_dex and p.get("chainId") != expected_dex:
                    continue
                base_addr = (p.get("baseToken") or {}).get("address") or ""
                if _norm_addr(base_addr, p.get("chainId", chain_key)) == norm:
                    matched.append(p)
            if not matched and not expected_dex:
                for p in pairs:
                    base_addr = (p.get("baseToken") or {}).get("address") or ""
                    if _norm_addr(base_addr, p.get("chainId", "")) == norm:
                        matched.append(p)
            pairs_by_key[c["key"]].extend(matched)

    return {c["key"]: _parse_dex_pairs(pairs_by_key[c["key"]], c["chain"]) for c in candidates}


def _fetch_geckoterminal(session, candidates, dex_results):
    """Fetch GeckoTerminal token-multi batches and targeted pool details for deeper coverage."""
    gecko_by_key = {c["key"]: {"available": False} for c in candidates}
    by_net = {}
    for c in candidates:
        chain_key = str(c.get("chain", "")).lower().replace(" ", "")
        net = (CHAIN_MAP.get(chain_key) or {}).get("gecko")
        if net:
            by_net.setdefault(net, []).append((c, net))

    for net, entries in by_net.items():
        for i in range(0, len(entries), 25):
            chunk = [c for c, _ in entries[i:i + 25]]
            addrs = ",".join(_norm_addr(c["contract"], c["chain"]) for c in chunk)
            data = get_json(
                f"{GECKO_BASE}/networks/{net}/tokens/multi/{addrs}",
                headers=GECKO_HEADERS,
                session=session,
            )
            items = (data or {}).get("data") or []
            by_addr = {}
            for item in items:
                attrs = item.get("attributes") or {}
                addr = attrs.get("address")
                if addr:
                    by_addr[_norm_addr(addr, net)] = item
            for c in chunk:
                item = by_addr.get(_norm_addr(c["contract"], c["chain"]))
                if not item:
                    continue
                attrs = item.get("attributes") or {}
                vol = attrs.get("volume_usd") or {}
                gecko_by_key[c["key"]] = {
                    "available": True,
                    "price_usd": _float(attrs.get("price_usd")),
                    "total_reserve_in_usd": _float(attrs.get("total_reserve_in_usd")),
                    "reserve_in_usd": _float(attrs.get("total_reserve_in_usd")),
                    "volume_24h_usd": _float(vol.get("h24")),
                    "fdv_usd": _float(attrs.get("fdv_usd")),
                    "market_cap_usd": _float(attrs.get("market_cap_usd")),
                    "coingecko_coin_id": attrs.get("coingecko_coin_id"),
                }

    # Fetch top pool details for tokens missing DEX Screener data or top unverified/valued tokens.
    pool_targets = []
    for c in candidates:
        dex_avail = (dex_results.get(c["key"]) or {}).get("available")
        if not dex_avail or not c.get("is_verified") or len(pool_targets) < 6:
            pool_targets.append(c)

    # Parallel pool fetches (max 3 workers — GeckoTerminal is ~30 req/min, 3 workers ≈ 18 req/min safe).
    def _fetch_one_pool(c):
        chain_key = str(c.get("chain", "")).lower().replace(" ", "")
        net = (CHAIN_MAP.get(chain_key) or {}).get("gecko")
        if not net:
            return c["key"], None
        time.sleep(0.25)  # polite pacing even in parallel
        addr = _norm_addr(c["contract"], c["chain"])
        pool_data = get_json(
            f"{GECKO_BASE}/networks/{net}/tokens/{addr}/pools",
            params={"page": 1},
            headers=GECKO_HEADERS,
            session=None,
        )
        return c["key"], pool_data

    with ThreadPoolExecutor(max_workers=3) as ex:
        pool_futs = {ex.submit(_fetch_one_pool, c): c for c in pool_targets[:12]}
        for fut in as_completed(pool_futs):
            c = pool_futs[fut]
            key, pool_data = fut.result()
            pools = (pool_data or {}).get("data") or []
            if not pools:
                continue
            best_pool = max(
                pools,
                key=lambda p: _float((p.get("attributes") or {}).get("reserve_in_usd")) or 0.0,
            )
            attrs = best_pool.get("attributes") or {}
            vol = attrs.get("volume_usd") or {}
            chg = attrs.get("price_change_percentage") or {}
            tx_h24 = ((attrs.get("transactions") or {}).get("h24")) or {}
            created_iso = attrs.get("pool_created_at")

            rec = gecko_by_key[key]
            rec["available"] = True
            rec["pool_name"] = attrs.get("name")
            rec["pool_reserve_in_usd"] = _float(attrs.get("reserve_in_usd"))
            total_res = rec.get("total_reserve_in_usd")
            pool_res = rec["pool_reserve_in_usd"]
            if total_res is None or (pool_res is not None and pool_res > total_res):
                rec["reserve_in_usd"] = pool_res
            if rec.get("volume_24h_usd") is None:
                rec["volume_24h_usd"] = _float(vol.get("h24"))
            if rec.get("price_usd") is None:
                rec["price_usd"] = _float(attrs.get("token_price_usd") or attrs.get("base_token_price_usd"))
            if rec.get("fdv_usd") is None:
                rec["fdv_usd"] = _float(attrs.get("fdv_usd"))
            if rec.get("market_cap_usd") is None:
                rec["market_cap_usd"] = _float(attrs.get("market_cap_usd"))
            rec["pool_created_at"] = created_iso
            rec["pool_created_at_ms"] = _parse_iso_ms(created_iso)
            rec["price_change_24h_pct"] = _float(chg.get("h24"))
            rec["buys_24h"] = _int(tx_h24.get("buys"))
            rec["sells_24h"] = _int(tx_h24.get("sells"))

    return gecko_by_key


def _parse_holder_metrics(holders):
    if not isinstance(holders, list) or not holders:
        return None, None
    total_pct = 0.0
    unlocked_pct = 0.0
    for h in holders[:10]:
        pct = _float(h.get("percent"))
        if pct is None:
            continue
        # GoPlus returns 0..1 ratio (e.g. "0.5340" = 53.4%).
        pct_val = pct * 100.0 if pct <= 1.0 else pct
        total_pct += pct_val
        if _int(h.get("is_locked")) == 0:
            unlocked_pct += pct_val
    return round(min(100.0, total_pct), 2), round(min(100.0, unlocked_pct), 2)


def _parse_evm_goplus(raw):
    keys = [
        "is_open_source", "is_proxy", "is_honeypot", "is_mintable",
        "owner_change_balance", "hidden_owner", "can_take_back_ownership",
        "selfdestruct", "external_call", "is_blacklisted", "is_whitelisted",
        "transfer_pausable", "cannot_buy", "cannot_sell_all", "trading_cooldown",
        "slippage_modifiable", "personal_slippage_modifiable", "is_anti_whale",
        "anti_whale_modifiable", "honeypot_with_same_creator", "is_airdrop_scam",
        "buy_tax", "sell_tax", "transfer_tax", "holder_count",
        "owner_percent", "creator_percent", "lp_holder_count",
        "is_in_dex", "is_in_cex", "trust_list",
    ]
    parsed = {"available": True, "chain_family": "evm"}
    for k in keys:
        if k in raw:
            parsed[k] = raw.get(k)

    top10, top10_unlocked = _parse_holder_metrics(raw.get("holders"))
    parsed["top10_holder_pct"] = top10
    parsed["top10_unlocked_pct"] = top10_unlocked

    lp_holders = raw.get("lp_holders") or []
    if isinstance(lp_holders, list) and lp_holders:
        locked_pct = 0.0
        for lp in lp_holders:
            addr = str(lp.get("address") or "").lower()
            if _int(lp.get("is_locked")) == 1 or addr in BURN_ADDRESSES:
                pct = _float(lp.get("percent")) or 0.0
                locked_pct += pct * 100.0 if pct <= 1.0 else pct
        parsed["lp_locked_pct"] = round(min(100.0, locked_pct), 2)
    return parsed


def _parse_solana_goplus(raw):
    mint_status = str((raw.get("mintable") or {}).get("status") or "0")
    freeze_status = str((raw.get("freezable") or {}).get("status") or "0")
    bal_mut_status = str((raw.get("balance_mutable_authority") or {}).get("status") or "0")
    closable_status = str((raw.get("closable") or {}).get("status") or "0")
    meta_mut_status = str((raw.get("metadata_mutable") or {}).get("status") or "0")
    non_xfer = str(raw.get("non_transferable") or "0")
    default_state = str(raw.get("default_account_state") or "1")
    has_hook = "1" if (
        bool(raw.get("transfer_hook"))
        or str((raw.get("transfer_hook_upgradable") or {}).get("status") or "0") == "1"
    ) else "0"
    fee_upgradable = str((raw.get("transfer_fee_upgradable") or {}).get("status") or "0")

    transfer_fee = raw.get("transfer_fee") or {}
    transfer_fee_pct = None
    if isinstance(transfer_fee, dict) and transfer_fee:
        for fk in ("scheduled_fee_rate", "fee_rate", "current_fee_rate"):
            if fk in transfer_fee:
                val = _float(transfer_fee.get(fk))
                if val is not None:
                    transfer_fee_pct = val * 100.0 if val <= 1.0 else val
                    break

    top10, top10_unlocked = _parse_holder_metrics(raw.get("holders"))

    dex_list = raw.get("dex") or []
    sol_tvl = 0.0
    sol_vol_24h = 0.0
    burn_max = None
    earliest_open_ms = None
    for d in dex_list:
        sol_tvl += _float(d.get("tvl")) or 0.0
        sol_vol_24h += _float((d.get("day") or {}).get("volume")) or 0.0
        bp = _float(d.get("burn_percent"))
        if bp is not None:
            burn_max = bp if burn_max is None else max(burn_max, bp)
        ot = _float(d.get("open_time"))
        if ot and ot > 0:
            ot_ms = int(ot * 1000)
            earliest_open_ms = ot_ms if earliest_open_ms is None else min(earliest_open_ms, ot_ms)

    lp_holders = raw.get("lp_holders") or []
    if burn_max is None and isinstance(lp_holders, list) and lp_holders:
        locked_pct = 0.0
        for lp in lp_holders:
            if _int(lp.get("is_locked")) == 1:
                pct = _float(lp.get("percent")) or 0.0
                locked_pct += pct * 100.0 if pct <= 1.0 else pct
        burn_max = round(min(100.0, locked_pct), 2)

    is_honeypot = "1" if (non_xfer == "1" or default_state in ("0", "2")) else "0"

    return {
        "available": True,
        "chain_family": "solana",
        "is_honeypot": is_honeypot,
        "is_mintable": mint_status,
        "is_freezable": freeze_status,
        "owner_change_balance": bal_mut_status,
        "closable": closable_status,
        "metadata_mutable": meta_mut_status,
        "non_transferable": non_xfer,
        "default_account_state": default_state,
        "has_transfer_hook": has_hook,
        "transfer_fee_pct": transfer_fee_pct,
        "transfer_fee_upgradable": fee_upgradable,
        "trusted_token": raw.get("trusted_token"),
        "holder_count": raw.get("holder_count"),
        "top10_holder_pct": top10,
        "top10_unlocked_pct": top10_unlocked,
        "lp_locked_pct": burn_max,
        "sol_dex_tvl_usd": round(sol_tvl, 2) if sol_tvl > 0 else None,
        "sol_dex_vol_24h_usd": round(sol_vol_24h, 2) if sol_vol_24h > 0 else None,
        "sol_pool_created_at_ms": earliest_open_ms,
        "is_in_dex": "1" if dex_list else "0",
    }


def _fetch_goplus(session, candidates):
    goplus_by_key = {c["key"]: {"available": False} for c in candidates}
    goplus_key = os.getenv("GOPLUS_API_KEY")
    headers = {"Authorization": f"Bearer {goplus_key}"} if goplus_key else None

    evm_groups = {}
    sol_candidates = []
    for c in candidates:
        chain_key = str(c.get("chain", "")).lower().replace(" ", "")
        gp_chain = (CHAIN_MAP.get(chain_key) or {}).get("goplus")
        if gp_chain == "solana":
            sol_candidates.append(c)
        elif gp_chain:
            evm_groups.setdefault(gp_chain, []).append(c)

    # 1. EVM GoPlus batching per chain; free tier returns only the 1st address per batch,
    # so any remaining missed contracts are queried individually with polite pacing.
    for gp_chain, group in evm_groups.items():
        for i in range(0, len(group), 15):
            chunk = group[i:i + 15]
            addrs = ",".join(c["contract"].lower() for c in chunk)
            payload = get_json(
                f"{GOPLUS_BASE}/token_security/{gp_chain}",
                params={"contract_addresses": addrs},
                headers=headers,
                session=session,
            )
            result = (payload or {}).get("result") or {}
            missed = []
            for c in chunk:
                raw = result.get(c["contract"].lower())
                if raw:
                    goplus_by_key[c["key"]] = _parse_evm_goplus(raw)
                else:
                    missed.append(c)

            # Individual fallback calls run in parallel (max 4 workers; polite 0.3s stagger).
            def _goplus_evm_single(c, chain, hdrs):
                time.sleep(0.3)
                single = get_json(
                    f"{GOPLUS_BASE}/token_security/{chain}",
                    params={"contract_addresses": c["contract"].lower()},
                    headers=hdrs,
                    session=None,  # each thread uses its own connection
                )
                return c, ((single or {}).get("result") or {}).get(c["contract"].lower())

            if missed:
                with ThreadPoolExecutor(max_workers=min(4, len(missed))) as ex:
                    futs = {ex.submit(_goplus_evm_single, c, gp_chain, headers): c for c in missed}
                    for fut in as_completed(futs):
                        c, raw = fut.result()
                        if raw:
                            goplus_by_key[c["key"]] = _parse_evm_goplus(raw)

    # 2. Solana GoPlus (/api/v1/solana/token_security) — preserves exact Base58 case.
    # Skip 0-decimal SPL collectibles (e.g. NFTs) which trigger GoPlus code 7012.
    sol_fungible = [c for c in sol_candidates if c.get("decimals") != 0]
    if sol_fungible:
        for i in range(0, len(sol_fungible), 10):
            chunk = sol_fungible[i:i + 10]
            addrs = ",".join(c["contract"].strip() for c in chunk)
            payload = get_json(
                f"{GOPLUS_BASE}/solana/token_security",
                params={"contract_addresses": addrs},
                headers=headers,
                session=session,
            )
            result = (payload or {}).get("result") or {}
            code = (payload or {}).get("code")
            missed = []
            for c in chunk:
                raw = result.get(c["contract"].strip())
                if raw:
                    goplus_by_key[c["key"]] = _parse_solana_goplus(raw)
                else:
                    missed.append(c)

            # Individual fallback calls for missed Solana tokens (parallel, max 4 workers).
            rate_limited = (code == 4029)

            def _goplus_sol_single(c, hdrs, delay):
                time.sleep(delay)
                single = get_json(
                    f"{GOPLUS_BASE}/solana/token_security",
                    params={"contract_addresses": c["contract"].strip()},
                    headers=hdrs,
                    session=None,
                )
                return c, ((single or {}).get("result") or {}).get(c["contract"].strip())

            if missed:
                delay = 0.7 if rate_limited else 0.4
                with ThreadPoolExecutor(max_workers=min(4, len(missed))) as ex:
                    futs = {ex.submit(_goplus_sol_single, c, headers, delay): c for c in missed}
                    for fut in as_completed(futs):
                        c, raw = fut.result()
                        if raw:
                            goplus_by_key[c["key"]] = _parse_solana_goplus(raw)

    return goplus_by_key


def _build_summary(holding, dex, gecko, goplus):
    liq_candidates = [
        v for v in (
            dex.get("liquidity_usd"),
            gecko.get("reserve_in_usd"),
            goplus.get("sol_dex_tvl_usd"),
        ) if v is not None and v > 0
    ]
    liquidity_usd = max(liq_candidates) if liq_candidates else (
        0.0 if (dex.get("available") or gecko.get("available")) else None
    )

    vol_candidates = [
        v for v in (
            dex.get("volume_24h_usd"),
            gecko.get("volume_24h_usd"),
            goplus.get("sol_dex_vol_24h_usd"),
        ) if v is not None
    ]
    volume_24h_usd = max(vol_candidates) if vol_candidates else None

    price_usd = (
        (holding.get("price_usd") if (holding.get("price_usd") or 0) > 0 else None)
        or dex.get("price_usd")
        or gecko.get("price_usd")
    )
    est_value_usd = holding.get("value_usd") or 0.0
    priced_by_dex = False
    if est_value_usd <= 0 and price_usd and (holding.get("amount") or 0) > 0 and (liquidity_usd or 0) >= 100:
        est_value_usd = round(float(holding["amount"]) * float(price_usd), 2)
        priced_by_dex = True

    created_candidates = [
        v for v in (
            dex.get("pair_created_at"),
            gecko.get("pool_created_at_ms"),
            goplus.get("sol_pool_created_at_ms"),
        ) if v is not None and v > 0
    ]
    pool_created_at_ms = min(created_candidates) if created_candidates else None

    price_change_24h_pct = (
        dex.get("price_change_24h_pct")
        if dex.get("price_change_24h_pct") is not None
        else gecko.get("price_change_24h_pct")
        if gecko.get("price_change_24h_pct") is not None
        else holding.get("price_change_24h_pct")
    )

    fdv_usd = dex.get("fdv_usd") or gecko.get("fdv_usd")
    market_cap_usd = dex.get("market_cap_usd") or gecko.get("market_cap_usd")
    buys_24h = dex.get("buys_24h") if dex.get("available") else gecko.get("buys_24h")
    sells_24h = dex.get("sells_24h") if dex.get("available") else gecko.get("sells_24h")

    return {
        "price_usd": price_usd,
        "estimated_value_usd": est_value_usd,
        "priced_by_dex": priced_by_dex,
        "liquidity_usd": liquidity_usd,
        "volume_24h_usd": volume_24h_usd,
        "fdv_usd": fdv_usd,
        "market_cap_usd": market_cap_usd,
        "pool_created_at_ms": pool_created_at_ms,
        "price_change_24h_pct": price_change_24h_pct,
        "buys_24h": buys_24h,
        "sells_24h": sells_24h,
        "coingecko_coin_id": gecko.get("coingecko_coin_id"),
    }


def run_token_intelligence(state):
    holdings = state["market"]["holdings"]
    candidates = _select_candidates(holdings)
    session = requests.Session()

    # Phase 1: DEX Screener batch (fast ~1-2s, results feed GeckoTerminal pool targeting).
    dex_results = _fetch_dex_screener_batch(session, candidates)

    # Phase 2: GeckoTerminal + GoPlus run concurrently (both are the slow legs).
    with ThreadPoolExecutor(max_workers=2) as ex:
        f_gecko = ex.submit(_fetch_geckoterminal, session, candidates, dex_results)
        f_goplus = ex.submit(_fetch_goplus, session, candidates)
        gecko_results = f_gecko.result()
        goplus_results = f_goplus.result()

    results = []
    for holding in candidates:
        key = holding["key"]
        chain_key = str(holding.get("chain", "")).lower().replace(" ", "")
        mapping = CHAIN_MAP.get(chain_key)
        dex = dex_results.get(key) or {"available": False}
        gecko = gecko_results.get(key) or {"available": False}
        goplus = goplus_results.get(key) or {"available": False}
        summary = _build_summary(holding, dex, gecko, goplus)

        coverage_note = None
        if not mapping and not dex.get("available"):
            coverage_note = "No provider chain mapping configured and no cross-chain DEX pairs found."
        elif not (dex.get("available") or gecko.get("available") or goplus.get("available")):
            coverage_note = "No indexed DEX pool or contract-security data returned."

        results.append({
            "asset_key": key,
            "symbol": holding["symbol"],
            "name": holding["name"],
            "chain": holding["chain"],
            "contract": holding["contract"],
            "is_verified": bool(holding.get("is_verified")),
            "unpriced": bool(holding.get("unpriced")),
            "holding_value_usd": holding["value_usd"],
            "dex_screener": dex,
            "geckoterminal": gecko,
            "goplus": goplus,
            "summary": summary,
            "coverage_note": coverage_note,
        })

    # Update holdings with any DEX-derived fallback pricing metadata without inflating Zerion total.
    summary_by_key = {r["asset_key"]: r["summary"] for r in results}
    for h in holdings:
        s = summary_by_key.get(h["key"])
        if s and h.get("unpriced") and s.get("priced_by_dex"):
            h["dex_estimated_value_usd"] = s["estimated_value_usd"]
            h["dex_price_usd"] = s["price_usd"]

    state["token_intelligence"] = {
        "tokens_checked": len(results),
        "tokens_skipped": max(0, len([h for h in holdings if h.get("contract")]) - len(candidates)),
        "results": results,
        "provider_notes": [
            "DEX Screener (batched + cross-chain fallback) and GeckoTerminal (multi-token + pool endpoints) cover both major tokens and lesser-known memecoins.",
            "GoPlus Security checks both EVM contracts (/token_security/{chain_id}) and Solana SPL/Token-2022 mints (/solana/token_security).",
            "Token identity always uses chain + contract address, never ticker symbol; missing data is never treated as proof of safety.",
        ],
    }
    return state
