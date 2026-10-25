from datetime import datetime, timezone
from io import BytesIO
from reportlab.lib import colors
from reportlab.lib.enums import TA_LEFT, TA_RIGHT, TA_CENTER
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.lib.units import mm
from reportlab.lib.utils import ImageReader
from reportlab.platypus import (
    Image,
    KeepTogether,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)
from reporting.charts import allocation_chart, chain_chart, risk_chart

NAVY = colors.HexColor("#0F2C42")
TEAL = colors.HexColor("#176B87")
SLATE = colors.HexColor("#475569")
MUTED = colors.HexColor("#64748B")
SURFACE_ALT = colors.HexColor("#F4F8FA")
CARD_BG = colors.HexColor("#EAF1F5")
BORDER = colors.HexColor("#D5E0E8")

RISK_COLORS = {
    "Lower": colors.HexColor("#1F6E58"),
    "Moderate": colors.HexColor("#B45309"),
    "Elevated": colors.HexColor("#C2410C"),
    "High": colors.HexColor("#B33D45"),
}


def _money(value, allow_zero=True):
    try:
        num = float(value)
        if not allow_zero and num == 0:
            return "—"
        sign = "-" if num < 0 else ""
        abs_num = abs(num)
        if abs_num >= 1:
            return f"{sign}${abs_num:,.2f}"
        if abs_num > 0:
            return f"{sign}${abs_num:,.6g}"
        return "$0.00"
    except (TypeError, ValueError):
        return "Unavailable"


def _compact_money(value):
    try:
        num = float(value)
    except (TypeError, ValueError):
        return "—"
    if num >= 1_000_000_000:
        return f"${num / 1_000_000_000:.2f}B"
    if num >= 1_000_000:
        return f"${num / 1_000_000:.2f}M"
    if num >= 1_000:
        return f"${num / 1_000:.1f}k"
    if num > 0:
        return f"${num:,.0f}" if num >= 10 else f"${num:,.2f}"
    return "$0"


def _pct(value, signed=False):
    try:
        num = float(value)
        return f"{num:+.1f}%" if signed else f"{num:.1f}%"
    except (TypeError, ValueError):
        return "—"


def _safe(text):
    return str(text or "").replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def _scaled_image(buf: BytesIO, max_width_mm: float = 176.0) -> Image:
    buf.seek(0)
    reader = ImageReader(buf)
    iw, ih = reader.getSize()
    target_w = max_width_mm * mm
    target_h = target_w * (ih / float(iw or 1))
    buf.seek(0)
    return Image(buf, width=target_w, height=target_h)


def _format_age(age_days):
    if age_days is None:
        return "—"
    if age_days < 1:
        return f"{age_days * 24:.0f}h"
    if age_days < 30:
        return f"{age_days:.0f}d"
    if age_days < 365:
        return f"{age_days / 30:.1f}mo"
    return f"{age_days / 365:.1f}y"


def generate_pdf(state):
    market = state["market"]
    risk = state["risk"]
    advice = state["advice"]
    holdings = market["holdings"]
    token_intel = state.get("token_intelligence") or {}
    token_risks = risk.get("token_risks") or []
    metrics = risk.get("metrics") or {}
    pnl = market.get("pnl") or {}
    activity = market.get("activity") or {}

    output = BytesIO()
    doc = SimpleDocTemplate(
        output,
        pagesize=A4,
        rightMargin=17 * mm,
        leftMargin=17 * mm,
        topMargin=16 * mm,
        bottomMargin=16 * mm,
        title="CryptoPilot Portfolio Intelligence Report",
    )

    styles = getSampleStyleSheet()
    styles.add(ParagraphStyle(
        name="CoverTitle", parent=styles["Title"],
        fontName="Helvetica-Bold", fontSize=22, leading=26,
        textColor=colors.white, alignment=TA_LEFT, spaceAfter=2,
    ))
    styles.add(ParagraphStyle(
        name="CoverSub", parent=styles["BodyText"],
        fontName="Helvetica", fontSize=9.5, leading=13,
        textColor=colors.HexColor("#D7E8F2"), alignment=TA_LEFT,
    ))
    styles.add(ParagraphStyle(
        name="Section", parent=styles["Heading2"],
        fontName="Helvetica-Bold", fontSize=12.5, leading=16,
        textColor=NAVY, spaceBefore=12, spaceAfter=6,
    ))
    styles.add(ParagraphStyle(
        name="SubSection", parent=styles["Heading3"],
        fontName="Helvetica-Bold", fontSize=10, leading=13,
        textColor=TEAL, spaceBefore=8, spaceAfter=4,
    ))
    styles.add(ParagraphStyle(
        name="BodyCustom", parent=styles["BodyText"],
        fontName="Helvetica", fontSize=8.8, leading=12.5,
        textColor=colors.HexColor("#1E293B"), spaceAfter=4,
    ))
    styles.add(ParagraphStyle(
        name="Small", parent=styles["BodyText"],
        fontName="Helvetica", fontSize=7.6, leading=10.5,
        textColor=SLATE, spaceAfter=3,
    ))
    styles.add(ParagraphStyle(
        name="Cell", parent=styles["BodyText"],
        fontName="Helvetica", fontSize=7.3, leading=9.5,
        textColor=colors.HexColor("#1E293B"),
    ))
    styles.add(ParagraphStyle(
        name="CellBold", parent=styles["BodyText"],
        fontName="Helvetica-Bold", fontSize=7.3, leading=9.5,
        textColor=NAVY,
    ))
    styles.add(ParagraphStyle(
        name="CellRight", parent=styles["BodyText"],
        fontName="Helvetica", fontSize=7.3, leading=9.5,
        textColor=colors.HexColor("#1E293B"), alignment=TA_RIGHT,
    ))
    styles.add(ParagraphStyle(
        name="KpiLabel", parent=styles["BodyText"],
        fontName="Helvetica-Bold", fontSize=6.8, leading=9,
        textColor=SLATE,
    ))
    styles.add(ParagraphStyle(
        name="KpiValue", parent=styles["BodyText"],
        fontName="Helvetica-Bold", fontSize=11.5, leading=14,
        textColor=NAVY,
    ))

    story = []
    printable_w = 176 * mm

    # Header Banner
    ts_str = datetime.now(timezone.utc).strftime("%d %b %Y, %H:%M UTC")
    banner = Table(
        [[
            Paragraph("CryptoPilot", styles["CoverTitle"]),
            Paragraph(
                f"Multi-Wallet Portfolio Intelligence &amp; Risk Brief<br/>"
                f"Generated {ts_str} &nbsp;·&nbsp; {market['wallet_count']} wallet(s) &nbsp;·&nbsp; "
                f"{len(holdings)} position(s)",
                styles["CoverSub"],
            ),
        ]],
        colWidths=[54 * mm, 122 * mm],
    )
    banner.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), NAVY),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("LEFTPADDING", (0, 0), (-1, -1), 12),
        ("RIGHTPADDING", (0, 0), (-1, -1), 12),
        ("TOPPADDING", (0, 0), (-1, -1), 11),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 11),
    ]))
    story.append(banner)
    story.append(Spacer(1, 8))

    # KPI Summary Cards
    daily_pct = market.get("daily_change_pct")
    daily_sub = f"24h: {_pct(daily_pct, signed=True)}" if daily_pct is not None else "24h change: —"
    risk_level = risk.get("level", "Moderate")
    risk_color = RISK_COLORS.get(risk_level, NAVY)
    risk_hex = risk_color.hexval().replace("0x", "#")

    pnl_cov = pnl.get("coverage", "unavailable")
    net_pnl = (pnl.get("realized_gain", 0) or 0) + (pnl.get("unrealized_gain", 0) or 0)
    pnl_display = _compact_money(net_pnl) if pnl_cov != "unavailable" else "Unavailable"
    if pnl_cov != "unavailable" and net_pnl < 0:
        pnl_display = "-" + _compact_money(abs(net_pnl))

    kpi_data = [
        [
            Paragraph("REPORTED PORTFOLIO VALUE", styles["KpiLabel"]),
            Paragraph("PORTFOLIO RISK SCORE", styles["KpiLabel"]),
            Paragraph("UNVERIFIED / MEMECOIN", styles["KpiLabel"]),
            Paragraph("TOKEN COVERAGE", styles["KpiLabel"]),
            Paragraph("NET P&amp;L (REAL + UNREAL)", styles["KpiLabel"]),
        ],
        [
            Paragraph(f"{_money(market['total_value_usd'])}<br/><font size=7 color='#64748B'>{daily_sub}</font>", styles["KpiValue"]),
            Paragraph(
                f"<font color='{risk_hex}'>{risk['score']}/100 ({_safe(risk_level)})</font>"
                f"<br/><font size=7 color='#64748B'>Confidence: {_safe(risk['confidence'])}</font>",
                styles["KpiValue"],
            ),
            Paragraph(
                f"{metrics.get('unverified_exposure_pct', 0):.1f}%<br/>"
                f"<font size=7 color='#64748B'>Memecoin: {metrics.get('memecoin_exposure_pct', 0):.1f}%</font>",
                styles["KpiValue"],
            ),
            Paragraph(
                f"{token_intel.get('tokens_checked', 0)} tokens<br/>"
                f"<font size=7 color='#64748B'>{metrics.get('checked_value_coverage_pct', 0):.0f}% of value</font>",
                styles["KpiValue"],
            ),
            Paragraph(
                f"{pnl_display}<br/><font size=7 color='#64748B'>Coverage: {_safe(pnl_cov)}</font>",
                styles["KpiValue"],
            ),
        ],
    ]
    kpi_table = Table(kpi_data, colWidths=[39 * mm, 39 * mm, 33 * mm, 31 * mm, 34 * mm])
    kpi_table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), CARD_BG),
        ("BACKGROUND", (0, 1), (-1, 1), colors.white),
        ("BOX", (0, 0), (-1, -1), 0.6, BORDER),
        ("INNERGRID", (0, 0), (-1, -1), 0.4, BORDER),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("LEFTPADDING", (0, 0), (-1, -1), 6),
        ("RIGHTPADDING", (0, 0), (-1, -1), 6),
        ("TOPPADDING", (0, 0), (-1, -1), 6),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
    ]))
    story.append(kpi_table)

    # Executive Summary
    story.append(Paragraph("Executive Summary", styles["Section"]))
    story.append(Paragraph(_safe(advice.get("executive_summary")), styles["BodyCustom"]))

    # Charts: Allocation + Network Distribution
    story.append(KeepTogether([
        Paragraph("Portfolio Allocation &amp; Network Exposure", styles["Section"]),
        _scaled_image(allocation_chart(holdings), max_width_mm=174),
        Spacer(1, 4),
        _scaled_image(chain_chart(market.get("chain_distribution")), max_width_mm=174),
    ]))

    # Position Type Breakdown (Wallet / Staked / Deposited / Locked / Borrowed)
    type_dist = market.get("position_type_distribution") or {}
    active_types = [(k, v) for k, v in type_dist.items() if float(v or 0) > 0]
    if active_types:
        type_summary = " &nbsp;·&nbsp; ".join(
            f"<b>{_safe(k.title())}:</b> {_money(v)}" for k, v in active_types
        )
        story.append(Paragraph(f"Position Type Breakdown (Zerion): {type_summary}", styles["Small"]))

    # Wallet Provenance Table
    wallets_list = market.get("wallets") or []
    if wallets_list:
        w_rows = [[
            Paragraph("Wallet", styles["CellBold"]),
            Paragraph("Address", styles["CellBold"]),
            Paragraph("Type", styles["CellBold"]),
            Paragraph("Value (USD)", styles["CellBold"]),
            Paragraph("24h %", styles["CellBold"]),
            Paragraph("Positions", styles["CellBold"]),
            Paragraph("Recent Txs", styles["CellBold"]),
        ]]
        for w in wallets_list:
            w_rows.append([
                Paragraph(_safe(w.get("wallet_label")), styles["CellBold"]),
                Paragraph(_safe(w.get("address_masked")), styles["Cell"]),
                Paragraph(_safe(str(w.get("wallet_type", "")).upper()), styles["Cell"]),
                Paragraph(_money(w.get("portfolio_value_usd")), styles["CellRight"]),
                Paragraph(_pct(w.get("daily_change_pct"), signed=True), styles["CellRight"]),
                Paragraph(str(w.get("positions_count", 0)), styles["CellRight"]),
                Paragraph(str(w.get("recent_tx_count", 0)), styles["CellRight"]),
            ])
        w_table = Table(w_rows, colWidths=[22 * mm, 32 * mm, 16 * mm, 34 * mm, 22 * mm, 24 * mm, 26 * mm], repeatRows=1)
        w_table.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), CARD_BG),
            ("GRID", (0, 0), (-1, -1), 0.35, BORDER),
            ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, SURFACE_ALT]),
            ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            ("TOPPADDING", (0, 0), (-1, -1), 4),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
        ]))
        story.append(KeepTogether([
            Paragraph("Wallet Provenance &amp; Activity", styles["Section"]),
            w_table,
        ]))

    # Risk Profile
    story.append(KeepTogether([
        Paragraph("Risk Profile &amp; Pillar Breakdown", styles["Section"]),
        _scaled_image(risk_chart(risk["components"]), max_width_mm=174),
        Spacer(1, 3),
        Paragraph(_safe(risk.get("methodology")), styles["Small"]),
        Paragraph(
            f"<b>Deterministic baseline:</b> {risk['baseline_score']}/100 &nbsp;·&nbsp; "
            f"<b>Groq adjustment:</b> {risk['ai_adjustment']:+d} pts &nbsp;·&nbsp; "
            f"<b>Final score:</b> {risk['score']}/100 ({_safe(risk_level)}). "
            f"{_safe(risk.get('ai_reason'))}",
            styles["Small"],
        ),
    ]))

    # Consolidated Holdings Table
    story.append(Paragraph("Consolidated Holdings", styles["Section"]))
    total_val = sum(max(0.0, float(h.get("value_usd") or 0)) for h in holdings)
    h_rows = [[
        Paragraph("Asset", styles["CellBold"]),
        Paragraph("Chain", styles["CellBold"]),
        Paragraph("Status", styles["CellBold"]),
        Paragraph("Price / 24h", styles["CellBold"]),
        Paragraph("Quantity", styles["CellBold"]),
        Paragraph("Value (USD)", styles["CellBold"]),
        Paragraph("Share", styles["CellBold"]),
    ]]
    display_holdings = holdings[:25]
    for h in display_holdings:
        val = float(h.get("value_usd") or 0)
        share = (val / total_val * 100.0) if total_val > 0 else 0.0
        status_txt = "Native" if not h.get("contract") else ("Verified" if h.get("is_verified") else "Unverified")
        price_val = h.get("dex_price_usd") or h.get("price_usd")
        chg_txt = _pct(h.get("price_change_24h_pct"), signed=True)
        price_cell = f"{_money(price_val, allow_zero=False)}<br/><font size=6.5 color='#64748B'>{chg_txt}</font>"
        est_note = ""
        if h.get("unpriced") and h.get("dex_estimated_value_usd"):
            est_note = f"<br/><font size=6.5 color='#B45309'>DEX est: {_money(h['dex_estimated_value_usd'])}</font>"
        h_rows.append([
            Paragraph(f"<b>{_safe(h['symbol'][:14])}</b><br/><font size=6.5 color='#64748B'>{_safe(h['name'][:28])}</font>", styles["Cell"]),
            Paragraph(_safe(h["chain"]), styles["Cell"]),
            Paragraph(status_txt, styles["Cell"]),
            Paragraph(price_cell, styles["CellRight"]),
            Paragraph(f"{float(h.get('amount') or 0):,.4g}", styles["CellRight"]),
            Paragraph(_money(val) + est_note, styles["CellRight"]),
            Paragraph(f"{share:.1f}%", styles["CellRight"]),
        ])

    if len(holdings) > 25:
        rem = holdings[25:]
        rem_val = sum(max(0.0, float(h.get("value_usd") or 0)) for h in rem)
        rem_share = (rem_val / total_val * 100.0) if total_val > 0 else 0.0
        h_rows.append([
            Paragraph(f"<i>Remaining {len(rem)} smaller/dust holdings</i>", styles["Cell"]),
            Paragraph("Multi", styles["Cell"]),
            Paragraph("—", styles["Cell"]),
            Paragraph("—", styles["CellRight"]),
            Paragraph("—", styles["CellRight"]),
            Paragraph(_money(rem_val), styles["CellRight"]),
            Paragraph(f"{rem_share:.1f}%", styles["CellRight"]),
        ])

    h_table = Table(
        h_rows,
        repeatRows=1,
        colWidths=[42 * mm, 22 * mm, 19 * mm, 26 * mm, 23 * mm, 27 * mm, 17 * mm],
    )
    h_table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), NAVY),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("GRID", (0, 0), (-1, -1), 0.35, BORDER),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, SURFACE_ALT]),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("TOPPADDING", (0, 0), (-1, -1), 4),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
    ]))
    # Override header cell text color to white on dark header.
    for col_idx in range(7):
        h_rows[0][col_idx] = Paragraph(
            f"<font color='white'><b>{h_rows[0][col_idx].text}</b></font>",
            styles["CellBold"],
        )
    story.append(h_table)

    # Token Intelligence & Risk Screening Table (EVM, Solana, Memecoins, Lesser-Known Tokens)
    story.append(Paragraph("Token Intelligence &amp; Contract Security (EVM + Solana)", styles["Section"]))
    story.append(Paragraph(
        "Covers top valued tokens as well as unpriced/lesser-known memecoins via DEX Screener, GeckoTerminal, and GoPlus (EVM &amp; Solana SPL).",
        styles["Small"],
    ))
    t_rows = [[
        Paragraph("<font color='white'><b>Token &amp; Chain</b></font>", styles["CellBold"]),
        Paragraph("<font color='white'><b>Category</b></font>", styles["CellBold"]),
        Paragraph("<font color='white'><b>Liquidity / 24h Vol</b></font>", styles["CellBold"]),
        Paragraph("<font color='white'><b>Pool Age / FDV</b></font>", styles["CellBold"]),
        Paragraph("<font color='white'><b>Security Verdict &amp; Key Flags</b></font>", styles["CellBold"]),
        Paragraph("<font color='white'><b>Risk</b></font>", styles["CellBold"]),
    ]]
    for t in token_risks[:25]:
        flags_text = "; ".join(t["flags"][:3]) if t.get("flags") else "No critical flags detected"
        t_lvl = t.get("risk_level", "Moderate")
        t_hex = RISK_COLORS.get(t_lvl, NAVY).hexval().replace("0x", "#")
        t_rows.append([
            Paragraph(f"<b>{_safe(t['symbol'][:14])}</b><br/><font size=6.5 color='#64748B'>{_safe(t['chain'])}</font>", styles["Cell"]),
            Paragraph(_safe(t.get("category")), styles["Cell"]),
            Paragraph(
                f"Liq: {_compact_money(t.get('liquidity_usd'))}<br/><font size=6.5 color='#64748B'>Vol: {_compact_money(t.get('volume_24h_usd'))}</font>",
                styles["CellRight"],
            ),
            Paragraph(
                f"Age: {_format_age(t.get('age_days'))}<br/><font size=6.5 color='#64748B'>FDV: {_compact_money(t.get('fdv_usd'))}</font>",
                styles["CellRight"],
            ),
            Paragraph(
                f"<b>{_safe(t.get('security_status'))}</b><br/><font size=6.5 color='#475569'>{_safe(flags_text)}</font>",
                styles["Cell"],
            ),
            Paragraph(
                f"<font color='{t_hex}'><b>{t.get('token_risk_score', 0):.0f}/100</b></font><br/><font size=6.5 color='#64748B'>{_safe(t_lvl)}</font>",
                styles["CellRight"],
            ),
        ])
    if len(t_rows) == 1:
        t_rows.append([
            Paragraph("No contract tokens scanned", styles["Cell"]),
            Paragraph("—", styles["Cell"]),
            Paragraph("—", styles["CellRight"]),
            Paragraph("—", styles["CellRight"]),
            Paragraph("Only native gas holdings present or no contract tokens found.", styles["Cell"]),
            Paragraph("—", styles["CellRight"]),
        ])

    t_table = Table(
        t_rows,
        repeatRows=1,
        colWidths=[27 * mm, 26 * mm, 26 * mm, 24 * mm, 55 * mm, 18 * mm],
    )
    t_table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), TEAL),
        ("GRID", (0, 0), (-1, -1), 0.35, BORDER),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, SURFACE_ALT]),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("TOPPADDING", (0, 0), (-1, -1), 4),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
    ]))
    story.append(t_table)

    # Narrative Analysis Sections
    for title, key in [
        ("Key Findings", "key_findings"),
        ("Token &amp; Memecoin Observations", "token_observations"),
        ("Risk-Management Recommendations", "recommendations"),
        ("Stress Scenarios", "stress_scenarios"),
        ("Data Limitations", "limitations"),
    ]:
        items = advice.get(key) or []
        if not items:
            continue
        block = [Paragraph(title, styles["Section"])]
        for item in items:
            block.append(Paragraph("• " + _safe(item), styles["BodyCustom"]))
        story.append(KeepTogether(block[:3]))
        for item in block[3:]:
            story.append(item)

    # Wallet Performance (P&L) & Transaction Activity
    pnl_rows = [
        [
            Paragraph("Realized Gain", styles["CellBold"]),
            Paragraph("Unrealized Gain", styles["CellBold"]),
            Paragraph("Net Invested", styles["CellBold"]),
            Paragraph("Total Fees", styles["CellBold"]),
            Paragraph("Return % / Coverage", styles["CellBold"]),
        ],
        [
            Paragraph(_money(pnl.get("realized_gain")) if pnl_cov != "unavailable" else "Unavailable", styles["Cell"]),
            Paragraph(_money(pnl.get("unrealized_gain")) if pnl_cov != "unavailable" else "Unavailable", styles["Cell"]),
            Paragraph(_money(pnl.get("net_invested")) if pnl_cov != "unavailable" else "Unavailable", styles["Cell"]),
            Paragraph(_money(pnl.get("total_fee")) if pnl_cov != "unavailable" else "Unavailable", styles["Cell"]),
            Paragraph(f"{_pct(pnl.get('relative_total_gain_pct'), signed=True)} ({_safe(pnl_cov)})", styles["Cell"]),
        ],
    ]
    pnl_table = Table(pnl_rows, colWidths=[35 * mm, 35 * mm, 35 * mm, 33 * mm, 38 * mm])
    pnl_table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), CARD_BG),
        ("GRID", (0, 0), (-1, -1), 0.35, BORDER),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("TOPPADDING", (0, 0), (-1, -1), 5),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
    ]))

    ops = activity.get("operations") or {}
    ops_str = ", ".join(f"{k}: {v}" for k, v in list(ops.items())[:6]) or "No recent transaction summary available"
    activity_line = (
        f"Recent activity snapshot: {activity.get('recent_tx_count', 0)} recent txs sampled "
        f"({ops_str}); distinct dApps: {activity.get('dapp_count', 0)}; "
        f"failed txs: {activity.get('failed_count', 0)}."
    )

    story.append(KeepTogether([
        Paragraph("Wallet Performance &amp; On-Chain Activity", styles["Section"]),
        pnl_table,
        Spacer(1, 5),
        Paragraph(_safe(activity_line), styles["Small"]),
    ]))

    notes = (market.get("coverage_notes") or []) + (token_intel.get("provider_notes") or [])
    if notes:
        story.append(Paragraph("Coverage Notes", styles["SubSection"]))
        for n in notes[:5]:
            story.append(Paragraph("• " + _safe(n), styles["Small"]))

    story.append(Spacer(1, 6))
    story.append(Paragraph(
        "Important: CryptoPilot provides an educational, point-in-time screening report of public blockchain data "
        "using Zerion, DEX Screener, GeckoTerminal, GoPlus, and Groq. It does not provide financial, tax, or legal advice, "
        "guarantee data completeness, or execute transactions. Generation mode: "
        + _safe(advice.get("generation_mode", "standard")) + ".",
        styles["Small"],
    ))

    def footer(canvas, doc_obj):
        canvas.saveState()
        canvas.setStrokeColor(BORDER)
        canvas.setLineWidth(0.5)
        canvas.line(17 * mm, 13 * mm, A4[0] - 17 * mm, 13 * mm)
        canvas.setFont("Helvetica", 7)
        canvas.setFillColor(MUTED)
        canvas.drawString(17 * mm, 8.5 * mm, "CryptoPilot · Multi-Wallet Portfolio Intelligence · Point-in-time public blockchain analysis")
        canvas.drawRightString(A4[0] - 17 * mm, 8.5 * mm, f"Page {doc_obj.page}")
        canvas.restoreState()

    doc.build(story, onFirstPage=footer, onLaterPages=footer)
    return output.getvalue()
