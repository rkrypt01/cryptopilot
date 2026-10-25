import json
import os
from groq import Groq


def _fallback_advice(state):
    market = state["market"]
    risk = state["risk"]
    holdings = market["holdings"][:5]
    names = ", ".join(f"{h['symbol']} ({h['value_usd']:.2f} USD)" for h in holdings) or "No valued holdings were returned."
    recommendations = [
        "Review whether the largest positions match your intended risk tolerance and investment horizon.",
        "Verify liquidity and contract-security coverage independently before making any transaction.",
        "Re-run the assessment after material portfolio changes; this report is a point-in-time snapshot.",
    ]
    return {
        "executive_summary": (
            f"The consolidated portfolio contains approximately ${market['total_value_usd']:,.2f} in reported "
            f"value across {market['wallet_count']} wallet(s). The screening model assigns a {risk['level'].lower()} "
            f"risk level ({risk['score']}/100) with {risk['confidence'].lower()} data confidence."
        ),
        "key_findings": [
            f"Highest-value holdings include: {names}.",
            f"Portfolio risk score: {risk['score']}/100 ({risk['level']}); baseline {risk['baseline_score']}/100.",
            "Market and security coverage is incomplete for some chains or tokens; missing information is not evidence of safety.",
        ],
        "recommendations": recommendations,
        "stress_scenarios": [
            "A sharp market-wide drawdown would reduce the USD value of volatile holdings; the report does not forecast a specific loss.",
            "A liquidity shock could make larger positions difficult to exit near displayed market prices.",
            "A contract-control or honeypot issue could impair transfers or selling for affected assets.",
        ],
        "limitations": [
            "This is a public-wallet snapshot based on third-party indexed data.",
            "The 24-hour price-change proxy is not a substitute for historical realized volatility.",
            "The assessment does not execute trades and is not financial, tax, or legal advice.",
        ],
    }


def run_portfolio_advisor(state):
    fallback = _fallback_advice(state)
    api_key = os.getenv("GROQ_API_KEY")
    if not api_key:
        state["advice"] = fallback
        state["advice"]["generation_mode"] = "rule-based fallback (GROQ_API_KEY not configured)"
        return state

    compact = {
        "market": {
            "wallet_count": state["market"]["wallet_count"],
            "total_value_usd": state["market"]["total_value_usd"],
            "pnl": state["market"]["pnl"],
            "top_holdings": [
                {k: h.get(k) for k in ("symbol", "name", "chain", "value_usd")}
                for h in state["market"]["holdings"][:10]
            ],
        },
        "token_intelligence": state["token_intelligence"]["results"][:15],
        "risk": state["risk"],
    }
    try:
        client = Groq(api_key=api_key)
        response = client.chat.completions.create(
            model=os.getenv("GROQ_MODEL", "llama-3.3-70b-versatile"),
            temperature=0.2,
            response_format={"type": "json_object"},
            messages=[
                {"role": "system", "content": (
                    "You are an institutional-style digital asset portfolio analyst. Return valid JSON only "
                    "with keys: executive_summary (string), key_findings (array of strings), recommendations "
                    "(array of strings), stress_scenarios (array of strings), limitations (array of strings). "
                    "Use only supplied facts. Do not invent prices, percentages, token risks, or performance. "
                    "Do not give buy/sell orders, price targets, or guaranteed outcomes. Recommendations must be "
                    "informational risk-management considerations. Explicitly state when evidence is missing."
                )},
                {"role": "user", "content": json.dumps(compact)},
            ],
        )
        advice = json.loads(response.choices[0].message.content)
        for key in ("key_findings", "recommendations", "stress_scenarios", "limitations"):
            if not isinstance(advice.get(key), list):
                advice[key] = fallback[key]
        if not isinstance(advice.get("executive_summary"), str):
            advice["executive_summary"] = fallback["executive_summary"]
        advice["generation_mode"] = "Groq-assisted"
        state["advice"] = advice
    except Exception:
        state["advice"] = fallback
        state["advice"]["generation_mode"] = "rule-based fallback (Groq request unavailable)"
    return state
