import json
import os
from groq import Groq


def _safe_float(value, default=0.0):
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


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
                {"role": "system", "content": (
                    "You are a portfolio risk reviewer. Return JSON only with keys adjustment and reason. "
                    "adjustment must be an integer from -5 to 5. Only adjust when the supplied evidence "
                    "clearly warrants it. Do not invent facts or metrics. Missing data must reduce confidence, "
                    "not be treated as safe. The baseline score is computed deterministically."
                )},
                {"role": "user", "content": json.dumps({
                    "baseline_score": baseline,
                    "evidence": evidence,
                    "instruction": "Provide a bounded adjustment and a concise evidence-based reason."
                })},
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
    total = sum(max(0, _safe_float(h.get("value_usd"))) for h in holdings)

    # Concentration: HHI mapped to a 0-25 subscore.
    shares = [max(0, _safe_float(h.get("value_usd"))) / total for h in holdings] if total else []
    hhi = sum(s * s for s in shares)
    largest_share = max(shares, default=0)
    concentration_score = min(25, round(hhi * 25 + largest_share * 10, 2))

    liquidity_ratios = []
    security_points = []
    speculative_points = []
    covered = 0
    for holding in holdings:
        token = token_by_key.get(holding["key"])
        if not token:
            continue
        dex = token.get("dex_screener") or {}
        gecko = token.get("geckoterminal") or {}
        security = token.get("goplus") or {}
        liquidity = dex.get("liquidity_usd") or gecko.get("reserve_in_usd")
        if liquidity is not None:
            covered += 1
            value = max(_safe_float(holding.get("value_usd")), 1)
            liquidity_ratios.append(min(1.0, _safe_float(liquidity) / value))
        else:
            liquidity_ratios.append(None)

        risk = 0
        if security.get("available"):
            if security.get("is_honeypot") == "1": risk += 15
            if security.get("is_open_source") == "0": risk += 4
            if security.get("is_mintable") == "1": risk += 2
            if security.get("hidden_owner") == "1": risk += 3
            if security.get("can_take_back_ownership") == "1": risk += 3
            if security.get("selfdestruct") == "1": risk += 3
            if security.get("is_blacklisted") == "1": risk += 3
            if security.get("slippage_modifiable") == "1": risk += 2
            buy_tax = _safe_float(security.get("buy_tax"))
            sell_tax = _safe_float(security.get("sell_tax"))
            if buy_tax > 0.05 or sell_tax > 0.05: risk += 3
        security_points.append(min(30, risk) if security.get("available") else None)

        created = dex.get("pair_created_at")
        if created:
            import time
            age_days = max(0, (time.time() * 1000 - _safe_float(created)) / 86400000)
            if age_days < 7: speculative_points.append(10)
            elif age_days < 30: speculative_points.append(6)
            elif age_days < 180: speculative_points.append(3)
            else: speculative_points.append(0)
        else:
            speculative_points.append(None)

    known_liquidity = [x for x in liquidity_ratios if x is not None]
    if known_liquidity:
        avg_coverage = sum(known_liquidity) / len(known_liquidity)
        liquidity_score = round((1 - avg_coverage) * 25, 2)
    else:
        liquidity_score = 12.5  # neutral midpoint when evidence is absent; confidence is lowered below

    known_security = [x for x in security_points if x is not None]
    security_score = round(sum(known_security) / len(known_security), 2) if known_security else 10
    known_spec = [x for x in speculative_points if x is not None]
    speculative_score = round(sum(known_spec) / len(known_spec), 2) if known_spec else 4

    # Price volatility is not inferred from a single 24h move; use the market providers' observed move
    # only as a low-weight signal, and label it as a proxy rather than realized volatility.
    moves = []
    for token in tokens:
        move = (token.get("dex_screener") or {}).get("price_change_24h_pct")
        if move is not None:
            moves.append(abs(_safe_float(move)))
    if moves:
        volatility_score = min(10, round(sum(min(m, 50) for m in moves) / len(moves) / 5, 2))
    else:
        volatility_score = 5

    baseline = round(min(100, concentration_score + liquidity_score + security_score + speculative_score + volatility_score), 2)
    coverage_ratio = (len(known_liquidity) + len(known_security) + len(known_spec)) / max(1, 3 * len(tokens))
    confidence = "High" if coverage_ratio >= 0.75 else "Moderate" if coverage_ratio >= 0.4 else "Low"

    evidence = {
        "concentration_hhi": round(hhi, 4),
        "largest_asset_share_pct": round(largest_share * 100, 2),
        "liquidity_coverage_count": len(known_liquidity),
        "security_coverage_count": len(known_security),
        "new_pool_coverage_count": len(known_spec),
        "data_confidence": confidence,
        "risk_components": {
            "concentration": concentration_score,
            "liquidity": liquidity_score,
            "security": security_score,
            "speculative_exposure": speculative_score,
            "24h_move_proxy": volatility_score,
        },
    }
    ai_review = _risk_llm_adjustment(evidence, baseline)
    final_score = round(max(0, min(100, baseline + ai_review["adjustment"])), 2)

    if final_score < 25:
        level = "Lower"
    elif final_score < 50:
        level = "Moderate"
    elif final_score < 75:
        level = "Elevated"
    else:
        level = "High"

    state["risk"] = {
        "score": final_score,
        "baseline_score": baseline,
        "level": level,
        "confidence": confidence,
        "components": evidence["risk_components"],
        "metrics": evidence,
        "ai_adjustment": ai_review["adjustment"],
        "ai_reason": ai_review["reason"],
        "methodology": (
            "Deterministic weighted indicators: concentration (0-25), liquidity (0-25), "
            "contract security (0-30), speculative exposure (0-10), and a 24-hour price-move proxy (0-10). "
            "Groq may adjust the baseline by at most +/-5 points. This is an educational screening score, "
            "not a probability of loss or investment recommendation."
        ),
    }
    return state
