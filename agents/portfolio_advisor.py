import json
import os
from groq import Groq


def _fallback_advice(state):
    market = state["market"]
    risk = state["risk"]
    metrics = risk.get("metrics") or {}
    holdings = market["holdings"][:5]
    total = max(float(market.get("total_value_usd") or 0), 0.0)
    names = ", ".join(
        f"{h['symbol']} (${h['value_usd']:,.2f}, {(h['value_usd'] / total * 100):.1f}%)" if total > 0
        else f"{h['symbol']} (${h['value_usd']:,.2f})"
        for h in holdings
    ) or "No valued holdings were returned."

    chains = market.get("chain_distribution") or {}
    top_chain_str = ", ".join(
        f"{ch} (${val:,.0f})" for ch, val in list(chains.items())[:3]
    ) or "Unavailable"

    token_risks = risk.get("token_risks") or []
    risky = [t for t in token_risks if t.get("token_risk_score", 0) >= 45 or t.get("flags")]
    token_observations = []
    for t in risky[:5]:
        flag_text = "; ".join(t["flags"][:3]) if t.get("flags") else "Elevated risk score"
        token_observations.append(
            f"{t['symbol']} ({t['chain']}, {t['category']}): token risk {t['token_risk_score']}/100 — {flag_text}."
        )
    if not token_observations:
        token_observations.append("No high-severity contract or liquidity flags were detected among scanned tokens.")

    recommendations = [
        "Verify whether single-asset and single-chain concentration aligns with your target risk limits.",
        "For flagged memecoins or unverified tokens, check exit pool depth before attempting large swaps.",
        "Review tokens with active mint, freeze, or modifiable-tax authorities independently before adding capital.",
        "Re-run this assessment periodically; on-chain liquidity and contract ownership can change rapidly.",
    ]

    pnl = market.get("pnl") or {}
    pnl_note = (
        f"Reported realized P&L is ${pnl.get('realized_gain', 0):,.2f} and unrealized P&L is "
        f"${pnl.get('unrealized_gain', 0):,.2f} (coverage: {pnl.get('coverage', 'unavailable')})."
        if pnl.get("coverage") != "unavailable"
        else "Wallet P&L metrics were unavailable from Zerion for the supplied address(es)."
    )

    return {
        "executive_summary": (
            f"The consolidated portfolio holds approximately ${market['total_value_usd']:,.2f} across "
            f"{market['wallet_count']} wallet(s) and {len(chains)} active network(s). The value-weighted "
            f"screening model assigns a {risk['level'].lower()} risk score of {risk['score']}/100 "
            f"with {risk['confidence'].lower()} data confidence."
        ),
        "key_findings": [
            f"Top holdings: {names}.",
            f"Primary network exposure: {top_chain_str}.",
            (
                f"Unverified token exposure is {metrics.get('unverified_exposure_pct', 0):.1f}% and "
                f"memecoin/micro-cap exposure is {metrics.get('memecoin_exposure_pct', 0):.1f}% of reported value."
            ),
            pnl_note,
        ],
        "token_observations": token_observations,
        "recommendations": recommendations,
        "stress_scenarios": [
            "A sharp market-wide drawdown would reduce the USD value of volatile assets, particularly high-beta altcoins and memecoins.",
            "Shallow DEX pools on micro-cap positions can cause severe slippage or failed exits during volatility spikes.",
            "Active contract authorities (mint, freeze, pause, or high transfer taxes) could restrict liquidity or transfers on affected tokens.",
        ],
        "limitations": [
            "Point-in-time snapshot derived from Zerion, DEX Screener, GeckoTerminal, and GoPlus.",
            "The 24-hour price-move proxy is not a substitute for historical realized volatility.",
            "Missing market or security coverage lowers confidence and is never treated as proof of safety.",
            "Informational screening only; not financial, tax, or legal advice.",
        ],
    }


def run_portfolio_advisor(state):
    fallback = _fallback_advice(state)
    api_key = os.getenv("GROQ_API_KEY")
    if not api_key:
        state["advice"] = fallback
        state["advice"]["generation_mode"] = "rule-based fallback (GROQ_API_KEY not configured)"
        return state

    market = state["market"]
    risk = state["risk"]
    total = max(float(market.get("total_value_usd") or 0), 0.0)

    compact = {
        "market": {
            "wallet_count": market["wallet_count"],
            "wallets": [
                {k: w.get(k) for k in ("wallet_label", "wallet_type", "portfolio_value_usd", "daily_change_pct", "positions_count", "recent_tx_count")}
                for w in market.get("wallets", [])
            ],
            "total_value_usd": market["total_value_usd"],
            "daily_change_pct": market.get("daily_change_pct"),
            "chain_distribution": dict(list((market.get("chain_distribution") or {}).items())[:8]),
            "position_type_distribution": market.get("position_type_distribution"),
            "pnl": market.get("pnl"),
            "activity": market.get("activity"),
            "top_holdings": [
                {
                    "symbol": h.get("symbol"),
                    "name": h.get("name"),
                    "chain": h.get("chain"),
                    "value_usd": h.get("value_usd"),
                    "share_pct": round((h.get("value_usd", 0) / total) * 100, 2) if total > 0 else 0,
                    "is_verified": h.get("is_verified"),
                    "price_change_24h_pct": h.get("price_change_24h_pct"),
                }
                for h in market["holdings"][:12]
            ],
        },
        "token_risks": [
            {
                "symbol": t["symbol"],
                "chain": t["chain"],
                "category": t["category"],
                "value_usd": t["holding_value_usd"],
                "estimated_value_usd": t["estimated_value_usd"],
                "token_risk_score": t["token_risk_score"],
                "risk_level": t["risk_level"],
                "security_status": t["security_status"],
                "liquidity_usd": t["liquidity_usd"],
                "age_days": t["age_days"],
                "flags": t["flags"][:5],
            }
            for t in (risk.get("token_risks") or [])[:18]
        ],
        "risk": {
            "score": risk["score"],
            "baseline_score": risk["baseline_score"],
            "level": risk["level"],
            "confidence": risk["confidence"],
            "components": risk["components"],
            "metrics": risk["metrics"],
            "ai_adjustment": risk["ai_adjustment"],
            "ai_reason": risk["ai_reason"],
        },
    }

    try:
        client = Groq(api_key=api_key)
        response = client.chat.completions.create(
            model=os.getenv("GROQ_MODEL", "llama-3.3-70b-versatile"),
            temperature=0.2,
            response_format={"type": "json_object"},
            messages=[
                {
                    "role": "system",
                    "content": (
                        "You are an institutional digital-asset portfolio analyst. Return valid JSON only with keys: "
                        "executive_summary (string), key_findings (array of strings), token_observations (array of strings), "
                        "recommendations (array of strings), stress_scenarios (array of strings), limitations (array of strings). "
                        "Use only supplied facts. Never invent prices, balances, percentages, or flags. Do not give buy/sell orders "
                        "or price targets. Explicitly highlight memecoins, lesser-known/unpriced tokens, Solana/EVM security flags, "
                        "liquidity gaps, chain concentration, and missing data."
                    ),
                },
                {"role": "user", "content": json.dumps(compact)},
            ],
        )
        advice = json.loads(response.choices[0].message.content)
        for key in ("key_findings", "token_observations", "recommendations", "stress_scenarios", "limitations"):
            if not isinstance(advice.get(key), list) or not advice.get(key):
                advice[key] = fallback[key]
        if not isinstance(advice.get("executive_summary"), str) or not advice["executive_summary"].strip():
            advice["executive_summary"] = fallback["executive_summary"]
        advice["generation_mode"] = "Groq-assisted"
        state["advice"] = advice
    except Exception:
        state["advice"] = fallback
        state["advice"]["generation_mode"] = "rule-based fallback (Groq request unavailable)"
    return state
