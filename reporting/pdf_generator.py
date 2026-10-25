from io import BytesIO
from datetime import datetime, timezone
from reportlab.lib import colors
from reportlab.lib.enums import TA_LEFT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.lib.units import mm
from reportlab.platypus import (
    SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle, Image,
    PageBreak, KeepTogether
)
from reportlab.lib.utils import ImageReader
from reporting.charts import allocation_chart, risk_chart


def _money(value):
    try:
        return f"${float(value):,.2f}"
    except (TypeError, ValueError):
        return "Unavailable"


def _safe(text):
    return str(text or "").replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def generate_pdf(state):
    market = state["market"]
    risk = state["risk"]
    advice = state["advice"]
    holdings = market["holdings"]
    tokens = {t["asset_key"]: t for t in state.get("token_intelligence", {}).get("results", [])}

    output = BytesIO()
    doc = SimpleDocTemplate(
        output, pagesize=A4, rightMargin=17*mm, leftMargin=17*mm,
        topMargin=16*mm, bottomMargin=16*mm, title="CryptoPilot Portfolio Intelligence Report"
    )
    styles = getSampleStyleSheet()
    styles.add(ParagraphStyle(name="CoverTitle", parent=styles["Title"], fontSize=25, leading=30, textColor=colors.HexColor("#12304A"), alignment=TA_LEFT, spaceAfter=7))
    styles.add(ParagraphStyle(name="Section", parent=styles["Heading2"], fontSize=14, leading=18, textColor=colors.HexColor("#174A68"), spaceBefore=12, spaceAfter=7))
    styles.add(ParagraphStyle(name="Small", parent=styles["BodyText"], fontSize=8, leading=11, textColor=colors.HexColor("#4B5563")))
    styles.add(ParagraphStyle(name="BodyCustom", parent=styles["BodyText"], fontSize=9, leading=13, spaceAfter=5))
    story = []

    story.append(Paragraph("CryptoPilot", styles["CoverTitle"]))
    story.append(Paragraph("Multi-wallet portfolio intelligence & risk assessment", styles["Heading3"]))
    story.append(Paragraph(f"Generated {datetime.now(timezone.utc).strftime('%d %b %Y, %H:%M UTC')} · {market['wallet_count']} wallet(s)", styles["Small"]))
    story.append(Spacer(1, 10))

    metrics = [
        ["Reported portfolio value", "Risk score", "Risk level", "Data confidence"],
        [_money(market["total_value_usd"]), f"{risk['score']}/100", risk["level"], risk["confidence"]],
    ]
    metric_table = Table(metrics, colWidths=[43*mm, 36*mm, 36*mm, 43*mm])
    metric_table.setStyle(TableStyle([
        ("BACKGROUND", (0,0), (-1,0), colors.HexColor("#EAF1F5")),
        ("TEXTCOLOR", (0,0), (-1,0), colors.HexColor("#37566A")),
        ("FONTNAME", (0,0), (-1,-1), "Helvetica"),
        ("FONTSIZE", (0,0), (-1,0), 7),
        ("FONTSIZE", (0,1), (-1,1), 12),
        ("FONTNAME", (0,1), (-1,1), "Helvetica-Bold"),
        ("BOX", (0,0), (-1,-1), 0.5, colors.HexColor("#D7E1E8")),
        ("INNERGRID", (0,0), (-1,-1), 0.4, colors.HexColor("#D7E1E8")),
        ("TOPPADDING", (0,0), (-1,-1), 8), ("BOTTOMPADDING", (0,0), (-1,-1), 8),
    ]))
    story.append(metric_table)

    story.append(Paragraph("Executive summary", styles["Section"]))
    story.append(Paragraph(_safe(advice.get("executive_summary")), styles["BodyCustom"]))
    story.append(Paragraph("Portfolio allocation", styles["Section"]))
    story.append(Image(allocation_chart(holdings), width=165*mm, height=78*mm))
    story.append(Paragraph("Risk profile", styles["Section"]))
    story.append(Image(risk_chart(risk["components"]), width=165*mm, height=72*mm))

    story.append(Paragraph("Consolidated holdings", styles["Section"]))
    rows = [["Asset", "Chain", "Quantity", "Value (USD)", "Portfolio %"]]
    total = sum(max(0, float(h.get("value_usd") or 0)) for h in holdings)
    for h in holdings[:25]:
        share = (float(h.get("value_usd") or 0) / total * 100) if total else 0
        rows.append([
            f"{_safe(h['name'][:22])} ({_safe(h['symbol'][:9])})",
            _safe(h["chain"][:13]),
            f"{float(h.get('amount') or 0):,.6g}",
            _money(h.get("value_usd")),
            f"{share:.1f}%",
        ])
    table = Table(rows, repeatRows=1, colWidths=[54*mm, 25*mm, 29*mm, 33*mm, 20*mm])
    table.setStyle(TableStyle([
        ("BACKGROUND", (0,0), (-1,0), colors.HexColor("#174A68")),
        ("TEXTCOLOR", (0,0), (-1,0), colors.white),
        ("FONTNAME", (0,0), (-1,0), "Helvetica-Bold"),
        ("FONTSIZE", (0,0), (-1,-1), 7),
        ("GRID", (0,0), (-1,-1), 0.35, colors.HexColor("#D9E1E7")),
        ("ROWBACKGROUNDS", (0,1), (-1,-1), [colors.white, colors.HexColor("#F6F9FB")]),
        ("VALIGN", (0,0), (-1,-1), "MIDDLE"),
        ("TOPPADDING", (0,0), (-1,-1), 5), ("BOTTOMPADDING", (0,0), (-1,-1), 5),
    ]))
    story.append(table)

    story.append(Paragraph("Token intelligence", styles["Section"]))
    token_rows = [["Asset", "Liquidity (USD)", "24h volume (USD)", "GoPlus status"]]
    for h in holdings[:15]:
        t = tokens.get(h["key"])
        if not t:
            continue
        dex = t.get("dex_screener") or {}
        gecko = t.get("geckoterminal") or {}
        security = t.get("goplus") or {}
        liquidity = dex.get("liquidity_usd") or gecko.get("reserve_in_usd")
        volume = dex.get("volume_24h_usd") or gecko.get("volume_24h_usd")
        if not security.get("available"):
            sec = "No data"
        elif security.get("is_honeypot") == "1":
            sec = "Honeypot flag"
        else:
            sec = "Checked; review flags"
        token_rows.append([_safe(h["symbol"]), _money(liquidity), _money(volume), sec])
    if len(token_rows) == 1:
        token_rows.append(["No token intelligence available", "—", "—", "—"])
    ttable = Table(token_rows, repeatRows=1, colWidths=[38*mm, 42*mm, 42*mm, 39*mm])
    ttable.setStyle(TableStyle([
        ("BACKGROUND", (0,0), (-1,0), colors.HexColor("#EAF1F5")),
        ("FONTNAME", (0,0), (-1,0), "Helvetica-Bold"),
        ("FONTSIZE", (0,0), (-1,-1), 7),
        ("GRID", (0,0), (-1,-1), 0.35, colors.HexColor("#D9E1E7")),
        ("VALIGN", (0,0), (-1,-1), "MIDDLE"),
        ("TOPPADDING", (0,0), (-1,-1), 5), ("BOTTOMPADDING", (0,0), (-1,-1), 5),
    ]))
    story.append(ttable)

    story.append(Paragraph("Risk assessment methodology", styles["Section"]))
    story.append(Paragraph(_safe(risk["methodology"]), styles["BodyCustom"]))
    story.append(Paragraph(
        f"Deterministic baseline: {risk['baseline_score']}/100. Groq adjustment: "
        f"{risk['ai_adjustment']:+d} points. { _safe(risk.get('ai_reason')) }",
        styles["Small"]
    ))

    for title, key in [
        ("Key findings", "key_findings"),
        ("Recommendations", "recommendations"),
        ("Stress scenarios", "stress_scenarios"),
        ("Data limitations", "limitations"),
    ]:
        story.append(Paragraph(title, styles["Section"]))
        for item in advice.get(key, []):
            story.append(Paragraph("• " + _safe(item), styles["BodyCustom"]))

    pnl = market.get("pnl") or {}
    story.append(Paragraph("Wallet performance data", styles["Section"]))
    pnl_rows = [
        ["Realized gain", "Unrealized gain", "Net invested", "Total fees"],
        [_money(pnl.get("realized_gain")), _money(pnl.get("unrealized_gain")), _money(pnl.get("net_invested")), _money(pnl.get("total_fee"))],
    ]
    pnl_table = Table(pnl_rows, colWidths=[43*mm]*4)
    pnl_table.setStyle(TableStyle([
        ("BACKGROUND", (0,0), (-1,0), colors.HexColor("#EAF1F5")),
        ("FONTNAME", (0,0), (-1,0), "Helvetica-Bold"),
        ("FONTSIZE", (0,0), (-1,-1), 8),
        ("GRID", (0,0), (-1,-1), 0.35, colors.HexColor("#D9E1E7")),
        ("TOPPADDING", (0,0), (-1,-1), 7), ("BOTTOMPADDING", (0,0), (-1,-1), 7),
    ]))
    story.append(pnl_table)
    story.append(Spacer(1, 8))
    story.append(Paragraph(
        "Important: CryptoPilot provides an educational, point-in-time analysis of public blockchain data. "
        "It does not provide personalized financial advice, guarantee data completeness, or execute transactions. "
        "Third-party APIs may be delayed, incomplete, or unavailable. Verify critical information independently.",
        styles["Small"]
    ))

    def footer(canvas, doc_obj):
        canvas.saveState()
        canvas.setFont("Helvetica", 7)
        canvas.setFillColor(colors.HexColor("#718096"))
        canvas.drawString(17*mm, 9*mm, "CryptoPilot · Confidential wallet data not retained by the application")
        canvas.drawRightString(A4[0] - 17*mm, 9*mm, f"Page {doc_obj.page}")
        canvas.restoreState()

    doc.build(story, onFirstPage=footer, onLaterPages=footer)
    return output.getvalue()
