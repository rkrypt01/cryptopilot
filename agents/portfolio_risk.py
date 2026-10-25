import json
import os
import time
from groq import Groq

NATIVE_VERIFIED_SYMBOLS = {"ETH", "SOL", "BNB", "POL", "MATIC", "AVAX", "FTM", "S", "MNT", "BERA", "MON", "XDAI"}


def _safe_float(value, default=None):
    try:
        if value is None or value == "":
            return default
        return float(value)
    except (TypeError, ValueError):
        return default


def _risk_level(score: float) -> str:
    if score < 25:
        return "Lower"
    if score < 50:
        return "Moderate"
    if score < 75:
        return "Elevated"
    return "High"


def _score_token(holding, token_rec, now_ms):
    """Compute per-token deterministic risk score (0-100), category, and human-readable flags."""
    summary = (token_rec or {}).get("summary") or {}
    goplus = (token_rec or {}).get("goplus") or {}
    is_verified = bool(holding.get("is_verified"))
    val = max(0.0, _safe_float(holding.get("value_usd"), 0.0) or 0.0)
    est_val = max(val, _safe_float(summary.get("estimated_value_usd"), 0.0) or 0.0)

    liq = _safe_float(summary.get("liquidity_usd"))
    vol24 = _safe_float(summary.get("volume_24h_usd"))
    fdv = _safe_float(summary.get("fdv_usd"))
    mcap = _safe_float(summary.get("market_cap_usd"))
    created_ms = _safe_float(summary.get("pool_created_at_ms"))
    move_24h = _safe_float(summary.get("price_change_24h_pct"))
    if move_24h is None:
        move_24h = _safe_float(holding.get("price_change_24h_pct"))

    age_days = max(0.0, (now_ms - created_ms) / 86_400_000.0) if created_ms else None
    is_bluechip_market = is_verified and ((liq or 0.0) >= 5_000_000 or (mcap or fdv or 0.0) >= 100_000_000)

    flags = []
    critical_flags = []
    sec_pts = 0.0

    if goplus.get("available"):
        family = goplus.get("chain_family", "evm")
        if goplus.get("is_honeypot") == "1":
            sec_pts += 32
            critical_flags.append("Honeypot / transfer blocked")
        if family == "evm":
            if goplus.get("cannot_sell_all") == "1" or goplus.get("cannot_buy") == "1":
                sec_pts += 25
                critical_flags.append("Buy/sell restriction detected")
            if goplus.get("is_airdrop_scam") == "1":
                sec_pts += 25
                critical_flags.append("Flagged as airdrop scam")
            if goplus.get("honeypot_with_same_creator") == "1":
                sec_pts += 12
                flags.append("Creator linked to prior honeypot")
            if goplus.get("is_open_source") == "0":
                sec_pts += 8
                flags.append("Closed-source contract")
            if goplus.get("owner_change_balance") == "1":
                sec_pts += 10
                flags.append("Owner can alter balances")
            if goplus.get("selfdestruct") == "1":
                sec_pts += 10
                flags.append("Self-destruct capability")
            if goplus.get("hidden_owner") == "1":
                sec_pts += 8
                flags.append("Hidden contract owner")
            if goplus.get("can_take_back_ownership") == "1":
                sec_pts += 8
                flags.append("Ownership reclaimable")
            if goplus.get("slippage_modifiable") == "1" or goplus.get("personal_slippage_modifiable") == "1":
                sec_pts += 5
                flags.append("Modifiable trading tax/slippage")

            # Regulated stablecoins & major verified contracts often retain mint/blacklist/proxy controls.
            if goplus.get("is_mintable") == "1":
                sec_pts += 1.5 if is_bluechip_market else 5
                flags.append("Mintable supply" + (" (issuer-managed)" if is_bluechip_market else ""))
            if goplus.get("is_blacklisted") == "1" or goplus.get("transfer_pausable") == "1":
                sec_pts += 1.0 if is_bluechip_market else 4
                flags.append("Blacklist/pause control" + (" (issuer-managed)" if is_bluechip_market else ""))
            if goplus.get("is_proxy") == "1" and not is_bluechip_market:
                sec_pts += 3
                flags.append("Upgradeable proxy")

            buy_tax = _safe_float(goplus.get("buy_tax"), 0.0) or 0.0
            sell_tax = _safe_float(goplus.get("sell_tax"), 0.0) or 0.0
            max_tax = max(buy_tax, sell_tax)
            if max_tax > 0.10:
                sec_pts += 12
                flags.append(f"High tax ({max_tax * 100:.1f}%)")
            elif max_tax > 0.05:
                sec_pts += 6
                flags.append(f"Elevated tax ({max_tax * 100:.1f}%)")
        else:
            # Solana SPL / Token-2022 security evaluation.
            if goplus.get("non_transferable") == "1" or goplus.get("default_account_state") in ("0", "2"):
                sec_pts += 32
                critical_flags.append("Non-transferable or frozen by default")
            if goplus.get("owner_change_balance") == "1":
                sec_pts += 14
                critical_flags.append("Balance mutable authority active")
            if goplus.get("closable") == "1":
                sec_pts += 12
                flags.append("Closable token program")
            if goplus.get("has_transfer_hook") == "1":
                sec_pts += 8
                flags.append("External transfer hook")
            if goplus.get("is_mintable") == "1":
                sec_pts += 2 if is_bluechip_market else 10
                flags.append("Mint authority active" + (" (issuer-managed)" if is_bluechip_market else ""))
            if goplus.get("is_freezable") == "1":
                sec_pts += 1.5 if is_bluechip_market else 8
                flags.append("Freeze authority active" + (" (issuer-managed)" if is_bluechip_market else ""))
            fee_pct = _safe_float(goplus.get("transfer_fee_pct"), 0.0) or 0.0
            if fee_pct > 5.0:
                sec_pts += 10
                flags.append(f"Token-2022 transfer fee ({fee_pct:.1f}%)")
            elif fee_pct > 0.0:
                sec_pts += 3
                flags.append(f"Token-2022 transfer fee ({fee_pct:.2f}%)")
            if goplus.get("transfer_fee_upgradable") == "1":
                sec_pts += 5
                flags.append("Upgradable transfer fee")
            if goplus.get("metadata_mutable") == "1" and not is_bluechip_market:
                sec_pts += 3
                flags.append("Mutable metadata")

        top10_unlocked = _safe_float(goplus.get("top10_unlocked_pct"))
        if top10_unlocked is None:
            top10_unlocked = _safe_float(goplus.get("top10_holder_pct"))
        if top10_unlocked is not None and not is_bluechip_market:
            if top10_unlocked >= 75:
                sec_pts += 10
                flags.append(f"Top-10 hold {top10_unlocked:.0f}%")
            elif top10_unlocked >= 50:
                sec_pts += 5
                flags.append(f"Top-10 hold {top10_unlocked:.0f}%")

        lp_locked = _safe_float(goplus.get("lp_locked_pct"))
        if lp_locked is not None and (liq or 0.0) < 500_000 and lp_locked < 50 and not is_bluechip_market:
            sec_pts += 5
            flags.append(f"Low LP lock/burn ({lp_locked:.0f}%)")

        holder_count = _safe_float(goplus.get("holder_count"))
        if holder_count is not None and holder_count < 150 and not is_bluechip_market:
            sec_pts += 6
            flags.append(f"Few holders ({int(holder_count)})")
    else:
        sec_pts += 6 if is_verified else 18
        if not is_verified:
            flags.append("Limited security data")

    sec_pts = min(40.0, sec_pts)

    # Liquidity subscore (0-30).
    exit_impact_pct = None
    if liq is None:
        liq_pts = 10.0 if is_verified else 20.0
        if not is_verified:
            flags.append("No DEX liquidity indexed")
    elif liq < 1_000:
        liq_pts = 28.0
        flags.append(f"Critically thin liquidity (${liq:,.0f})")
    elif liq < 10_000:
        liq_pts = 22.0
        flags.append(f"Very low liquidity (${liq:,.0f})")
    elif liq < 50_000:
        liq_pts = 14.0
        flags.append(f"Low liquidity (${liq:,.0f})")
    elif liq < 250_000:
        liq_pts = 6.0
    else:
        liq_pts = 0.0

    if liq and liq > 0 and est_val > 0:
        exit_impact_pct = round(min(999.0, (est_val / liq) * 100.0), 2)
        if exit_impact_pct > 50:
            liq_pts = min(30.0, liq_pts + 8.0)
            flags.append(f"Position is {exit_impact_pct:.0f}% of pool liquidity")
        elif exit_impact_pct > 20:
            liq_pts = min(30.0, liq_pts + 4.0)
            flags.append(f"Position is {exit_impact_pct:.0f}% of pool liquidity")

    # Speculative / age subscore (0-20).
    spec_pts = 0.0
    if age_days is not None:
        if age_days < 7:
            spec_pts += 12.0
            flags.append(f"New pool ({age_days:.1f}d old)")
        elif age_days < 30:
            spec_pts += 8.0
            flags.append(f"Young pool ({int(age_days)}d old)")
        elif age_days < 180:
            spec_pts += 3.0
    elif not is_verified:
        spec_pts += 5.0

    if not is_verified:
        spec_pts += 5.0
        if holding.get("unpriced"):
            spec_pts += 3.0
            flags.append("Unpriced by Zerion (micro-cap/illiquid)")
    if vol24 is not None and vol24 < 500 and (liq or 0.0) < 50_000:
        spec_pts += 3.0
        flags.append("Minimal 24h DEX volume")
    spec_pts = min(20.0, spec_pts)

    # 24h move proxy (0-10).
    move_pts = 0.0
    if move_24h is not None:
        abs_m = abs(move_24h)
        if abs_m >= 50:
            move_pts = 10.0
            flags.append(f"Extreme 24h move ({move_24h:+.1f}%)")
        elif abs_m >= 25:
            move_pts = 6.0
        elif abs_m >= 12:
            move_pts = 3.0

    total_token_score = round(min(100.0, sec_pts + liq_pts + spec_pts + move_pts), 1)
    all_flags = critical_flags + flags

    if is_bluechip_market or (is_verified and (liq or 0) >= 1_000_000):
        category = "Blue-Chip / Verified"
    elif not is_verified or (fdv is not None and fdv < 25_000_000) or (liq is not None and liq < 250_000):
        category = "Memecoin / Micro-Cap"
    else:
        category = "Mid-Cap / Ecosystem"

    chain_tag = "Solana" if str(holding.get("chain")).lower() == "solana" else "EVM"
    if critical_flags:
        security_status = f"Critical: {critical_flags[0]}"
    elif not goplus.get("available"):
        security_status = "Verified (limited security data)" if is_verified else "Limited security data"
    elif total_token_score >= 60 or len(flags) >= 3:
        security_status = f"High Risk ({len(all_flags)} flags)"
    elif all_flags:
        security_status = f"Caution ({len(all_flags)} flag{'s' if len(all_flags) > 1 else ''})"
    else:
        security_status = f"Clean ({chain_tag})"

    return {
        "asset_key": holding["key"],
        "symbol": holding["symbol"],
        "name": holding["name"],
        "chain": holding["chain"],
        "contract": holding.get("contract"),
        "holding_value_usd": val,
        "estimated_value_usd": est_val,
        "is_verified": is_verified,
        "category": category,
        "token_risk_score": total_token_score,
        "risk_level": _risk_level(total_token_score),
        "security_status": security_status,
        "flags": all_flags,
        "liquidity_usd": liq,
        "volume_24h_usd": vol24,
        "fdv_usd": fdv,
        "age_days": round(age_days, 1) if age_days is not None else None,
        "price_change_24h_pct": round(move_24h, 2) if move_24h is not None else None,
        "exit_impact_pct": exit_impact_pct,
        "goplus_available": bool(goplus.get("available")),
        "dex_available": bool((token_rec or {}).get("dex_screener", {}).get("available")),
        "gecko_available": bool((token_rec or {}).get("geckoterminal", {}).get("available")),
        "_sec_pts": sec_pts,
        "_liq_pts": liq_pts,
        "_spec_pts": spec_pts,
        "_move_pts": move_pts,
    }


def _risk_llm_adjustment(evidence, baseline):
    api_key = os.getenv("GROQ_API_KEY")
    if not api_key:
        return {"adjustment": 0, "reason": "Groq key not configured; deterministic score retained."}
    try:
        client = Groq(api_key=api_key)
        response = client.chat.completions.create(
            model=os.getenv("GROQ_MODEL", "llama-3.3-70b-versatile"),
            temperature=0.1,
            response_format={"type": "json_object"},
            messages=[
                {
                    "role": "system",
                    "content": (
                        "You are a digital-asset portfolio risk reviewer. Return JSON only with keys "
                        "adjustment and reason. adjustment must be an integer from -5 to 5. Only adjust "
                        "when the supplied evidence clearly warrants it. Do not invent facts or metrics. "
                        "Missing data must NEVER lower the risk score (missing data increases uncertainty, "
                        "not safety). The baseline score is computed deterministically."
                    ),
                },
                {
                    "role": "user",
                    "content": json.dumps({
                        "baseline_score": baseline,
                        "evidence": evidence,
                        "instruction": "Provide a bounded adjustment (-5 to +5) and a concise evidence-based reason.",
                    }),
                },
            ],
        )
        data = json.loads(response.choices[0].message.content)
        adjustment = max(-5, min(5, int(data.get("adjustment", 0))))
        return {"adjustment": adjustment, "reason": str(data.get("reason", ""))[:500]}
    except Exception:
        return {"adjustment": 0, "reason": "AI review unavailable; deterministic score retained."}


def run_portfolio_risk(state):
    market = state["market"]
    holdings = market["holdings"]
    tokens = state.get("token_intelligence", {}).get("results", [])
    token_by_key = {item["asset_key"]: item for item in tokens}
    now_ms = time.time() * 1000.0

    total = sum(max(0.0, _safe_float(h.get("value_usd"), 0.0) or 0.0) for h in holdings)

    # 1. Concentration (0-25): HHI + top-1 share.
    shares = [max(0.0, _safe_float(h.get("value_usd"), 0.0) or 0.0) / total for h in holdings] if total else []
    hhi = sum(s * s for s in shares)
    largest_share = max(shares, default=0.0)
    top3_share = sum(sorted(shares, reverse=True)[:3])
    concentration_score = min(25.0, round(hhi * 20.0 + largest_share * 10.0, 2))

    # 2. Per-token risk assessment for every checked token (including memecoins & lesser-known tokens).
    token_risks = []
    token_risk_by_key = {}
    for item in tokens:
        holding_match = next((h for h in holdings if h["key"] == item["asset_key"]), None)
        if not holding_match:
            holding_match = {
                "key": item["asset_key"],
                "symbol": item["symbol"],
                "name": item["name"],
                "chain": item["chain"],
                "contract": item.get("contract"),
                "value_usd": item.get("holding_value_usd", 0.0),
                "is_verified": item.get("is_verified", False),
                "unpriced": item.get("unpriced", False),
            }
        tr = _score_token(holding_match, item, now_ms)
        token_risks.append(tr)
        token_risk_by_key[item["asset_key"]] = tr

    # 3. Value-weighted portfolio subscores across ALL holdings.
    liq_weighted = 0.0
    sec_weighted = 0.0
    spec_weighted = 0.0
    vol_weighted = 0.0
    weight_sum = 0.0

    unverified_val = 0.0
    memecoin_val = 0.0
    checked_val = 0.0
    liq_covered_count = 0
    sec_covered_count = 0
    age_covered_count = 0

    for h in holdings:
        val = max(0.0, _safe_float(h.get("value_usd"), 0.0) or 0.0)
        est_val = val if val > 0 else (_safe_float(h.get("dex_estimated_value_usd"), 0.0) or 0.0)
        is_native = not h.get("contract")
        is_verified = bool(h.get("is_verified"))
        sym = str(h.get("symbol") or "").upper()
        tr = token_risk_by_key.get(h["key"])

        if tr:
            if tr["liquidity_usd"] is not None:
                liq_covered_count += 1
            if tr["goplus_available"]:
                sec_covered_count += 1
            if tr["age_days"] is not None:
                age_covered_count += 1

        if val > 0:
            if not is_verified:
                unverified_val += val
            if tr and tr["category"] == "Memecoin / Micro-Cap":
                memecoin_val += val
            if tr:
                checked_val += val

        # Give unpriced memecoins with DEX estimates or non-trivial balance a minimal floor weight
        # only when the portfolio has tiny/zero valued holdings so pure-memecoin wallets still score.
        weight = val if val > 0 else (est_val if est_val > 0 else (1.0 if total <= 0 else 0.0))
        if weight <= 0:
            continue
        weight_sum += weight

        if tr:
            liq_weighted += weight * ((tr["_liq_pts"] / 30.0) * 25.0)
            sec_weighted += weight * ((tr["_sec_pts"] / 40.0) * 30.0)
            spec_weighted += weight * ((tr["_spec_pts"] / 20.0) * 10.0)
            vol_weighted += weight * tr["_move_pts"]
        elif is_native and (is_verified or sym in NATIVE_VERIFIED_SYMBOLS):
            liq_weighted += weight * 2.0
            sec_weighted += weight * 1.5
            spec_weighted += weight * 1.0
            move = abs(_safe_float(h.get("price_change_24h_pct"), 5.0) or 5.0)
            vol_weighted += weight * min(10.0, move / 5.0)
        else:
            liq_weighted += weight * (8.0 if is_verified else 16.0)
            sec_weighted += weight * (6.0 if is_verified else 16.0)
            spec_weighted += weight * (2.0 if is_verified else 7.0)
            move = abs(_safe_float(h.get("price_change_24h_pct"), 10.0) or 10.0)
            vol_weighted += weight * min(10.0, move / 5.0)

    if weight_sum > 0:
        liquidity_score = round(min(25.0, liq_weighted / weight_sum), 2)
        security_score = round(min(30.0, sec_weighted / weight_sum), 2)
        speculative_score = round(min(10.0, spec_weighted / weight_sum), 2)
        volatility_score = round(min(10.0, vol_weighted / weight_sum), 2)
    else:
        liquidity_score = 12.5
        security_score = 12.0
        speculative_score = 4.0
        volatility_score = 5.0

    # Strip internal scratch keys from per-token outputs.
    clean_token_risks = []
    for tr in token_risks:
        clean_token_risks.append({k: v for k, v in tr.items() if not k.startswith("_")})
    clean_token_risks.sort(key=lambda x: (x["token_risk_score"], x["estimated_value_usd"]), reverse=True)

    baseline = round(
        min(100.0, concentration_score + liquidity_score + security_score + speculative_score + volatility_score),
        2,
    )

    denom = max(1, 3 * len(tokens))
    coverage_ratio = (liq_covered_count + sec_covered_count + age_covered_count) / denom
    confidence = "High" if coverage_ratio >= 0.72 else "Moderate" if coverage_ratio >= 0.38 else "Low"

    unverified_pct = round((unverified_val / total) * 100.0, 2) if total > 0 else 0.0
    memecoin_pct = round((memecoin_val / total) * 100.0, 2) if total > 0 else 0.0
    checked_value_pct = round((checked_val / total) * 100.0, 2) if total > 0 else 0.0

    flagged_tokens = [
        {
            "symbol": t["symbol"],
            "chain": t["chain"],
            "token_risk_score": t["token_risk_score"],
            "category": t["category"],
            "flags": t["flags"][:4],
        }
        for t in clean_token_risks
        if t["flags"]
    ][:10]

    evidence = {
        "concentration_hhi": round(hhi, 4),
        "largest_asset_share_pct": round(largest_share * 100.0, 2),
        "top3_share_pct": round(top3_share * 100.0, 2),
        "tokens_checked": len(tokens),
        "liquidity_coverage_count": liq_covered_count,
        "security_coverage_count": sec_covered_count,
        "age_coverage_count": age_covered_count,
        "checked_value_coverage_pct": checked_value_pct,
        "unverified_exposure_pct": unverified_pct,
        "memecoin_exposure_pct": memecoin_pct,
        "data_confidence": confidence,
        "risk_components": {
            "concentration": concentration_score,
            "liquidity": liquidity_score,
            "security": security_score,
            "speculative_exposure": speculative_score,
            "24h_move_proxy": volatility_score,
        },
        "flagged_tokens_sample": flagged_tokens[:6],
    }

    ai_review = _risk_llm_adjustment(evidence, baseline)
    final_score = round(max(0.0, min(100.0, baseline + ai_review["adjustment"])), 2)
    level = _risk_level(final_score)

    state["risk"] = {
        "score": final_score,
        "baseline_score": baseline,
        "level": level,
        "confidence": confidence,
        "components": evidence["risk_components"],
        "metrics": evidence,
        "token_risks": clean_token_risks,
        "ai_adjustment": ai_review["adjustment"],
        "ai_reason": ai_review["reason"],
        "methodology": (
            "Value-weighted deterministic indicators: concentration (0-25), DEX liquidity & exit depth (0-25), "
            "EVM & Solana contract/authority security (0-30), speculative/memecoin exposure (0-10), and a 24-hour "
            "price-move proxy (0-10). Per-token risk (0-100) is also computed for every scanned token including "
            "memecoins and lesser-known assets. Groq may adjust the baseline by at most +/-5 points."
        ),
    }
    return state
