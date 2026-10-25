from collections import Counter
from io import BytesIO
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

PALETTE = [
    "#123C5A",
    "#176B87",
    "#2E9CCA",
    "#28785F",
    "#D97706",
    "#6366F1",
    "#94A3B8",
]


def _short_usd(val: float) -> str:
    if val >= 1_000_000:
        return f"${val / 1_000_000:.2f}M"
    if val >= 1_000:
        return f"${val / 1_000:.1f}k"
    return f"${val:,.0f}" if val >= 10 else f"${val:,.2f}"


def allocation_chart(holdings):
    valued = [h for h in holdings if float(h.get("value_usd") or 0) > 0]
    valued.sort(key=lambda h: float(h.get("value_usd") or 0), reverse=True)
    total = sum(float(h.get("value_usd") or 0) for h in valued)

    if total <= 0:
        fig, ax = plt.subplots(figsize=(7.6, 3.3), dpi=180)
        ax.text(0.5, 0.55, "No valued holdings reported", ha="center", va="center", fontsize=11, color="#475569", fontweight="bold")
        ax.text(0.5, 0.42, "Check token intelligence table for unpriced or micro-cap assets", ha="center", va="center", fontsize=8.5, color="#64748B")
        ax.axis("off")
        buf = BytesIO()
        fig.savefig(buf, format="png", dpi=180, bbox_inches="tight", pad_inches=0.15)
        plt.close(fig)
        buf.seek(0)
        return buf

    top_items = []
    other_items = []
    for idx, h in enumerate(valued):
        val = float(h.get("value_usd") or 0)
        pct = (val / total) * 100.0
        if idx < 6 and (idx < 3 or pct >= 2.5):
            top_items.append(h)
        else:
            other_items.append(h)

    symbol_counts = Counter(str(h.get("symbol") or "TOKEN")[:12] for h in top_items)
    labels = []
    values = []
    for h in top_items:
        sym = str(h.get("symbol") or "TOKEN")[:12]
        if symbol_counts[sym] > 1:
            chain_short = str(h.get("chain") or "")[:8]
            label_name = f"{sym} ({chain_short})"
        else:
            label_name = sym
        val = float(h.get("value_usd") or 0)
        pct = (val / total) * 100.0
        labels.append(f"{label_name}  ·  {pct:.1f}% ({_short_usd(val)})")
        values.append(val)

    if other_items:
        other_val = sum(float(h.get("value_usd") or 0) for h in other_items)
        other_pct = (other_val / total) * 100.0
        labels.append(f"Other ({len(other_items)} assets)  ·  {other_pct:.1f}% ({_short_usd(other_val)})")
        values.append(other_val)

    fig, ax = plt.subplots(figsize=(7.8, 3.4), dpi=180)
    colors = PALETTE[:len(values)]

    def _autopct(pct):
        return f"{pct:.0f}%" if pct >= 7.0 else ""

    wedges, _, autotexts = ax.pie(
        values,
        labels=None,
        colors=colors,
        autopct=_autopct,
        pctdistance=0.77,
        startangle=90,
        counterclock=False,
        wedgeprops={"width": 0.44, "edgecolor": "white", "linewidth": 1.8},
        textprops={"fontsize": 8, "color": "white", "fontweight": "bold"},
    )
    ax.text(0, 0.06, _short_usd(total), ha="center", va="center", fontsize=11.5, fontweight="bold", color="#0F2C42")
    ax.text(0, -0.14, "Reported Total", ha="center", va="center", fontsize=7.5, color="#64748B")

    ax.legend(
        wedges,
        labels,
        title="Asset Breakdown",
        title_fontsize=8.5,
        loc="center left",
        bbox_to_anchor=(0.95, 0.5),
        frameon=False,
        fontsize=8,
        labelspacing=0.65,
    )
    ax.set_title("Portfolio Allocation by Holding", fontsize=10.5, fontweight="bold", color="#0F2C42", pad=8, loc="left")
    ax.axis("equal")

    buf = BytesIO()
    fig.savefig(buf, format="png", dpi=180, bbox_inches="tight", pad_inches=0.18)
    plt.close(fig)
    buf.seek(0)
    return buf


def chain_chart(chain_distribution):
    items = [(str(k), max(0.0, float(v or 0))) for k, v in (chain_distribution or {}).items() if float(v or 0) > 0]
    items.sort(key=lambda kv: kv[1], reverse=True)
    total = sum(v for _, v in items)

    fig, ax = plt.subplots(figsize=(7.6, 2.7), dpi=180)
    if not items or total <= 0:
        ax.text(0.5, 0.5, "No network distribution available", ha="center", va="center", fontsize=9.5, color="#64748B")
        ax.axis("off")
        buf = BytesIO()
        fig.savefig(buf, format="png", dpi=180, bbox_inches="tight", pad_inches=0.14)
        plt.close(fig)
        buf.seek(0)
        return buf

    top = items[:6]
    rest = items[6:]
    if rest:
        top.append((f"Other ({len(rest)} chains)", sum(v for _, v in rest)))

    chain_aliases = {"binance-smart-chain": "BNB Smart Chain", "xdai": "Gnosis Chain", "zksync-era": "zkSync Era"}
    labels = [chain_aliases.get(k, k.replace("-", " ").title())[:22] for k, _ in top]
    values = [v for _, v in top]
    max_val = max(values)

    bars = ax.barh(labels, values, color="#176B87", height=0.58)
    ax.invert_yaxis()
    ax.set_xlim(0, max_val * 1.38)
    ax.grid(axis="x", linestyle="--", alpha=0.25, color="#94A3B8")
    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)
    ax.spines["left"].set_color("#CBD5E1")
    ax.spines["bottom"].set_color("#CBD5E1")
    ax.tick_params(axis="both", labelsize=8, colors="#334155")
    ax.set_xlabel("Value (USD)", fontsize=8, color="#475569")
    ax.set_title("Network Exposure Breakdown", fontsize=10.5, fontweight="bold", color="#0F2C42", pad=8, loc="left")

    for bar, val in zip(bars, values):
        pct = (val / total) * 100.0
        ax.text(
            val + max_val * 0.025,
            bar.get_y() + bar.get_height() / 2,
            f"{_short_usd(val)} ({pct:.1f}%)",
            va="center",
            ha="left",
            fontsize=7.8,
            color="#1E293B",
            fontweight="bold",
        )

    buf = BytesIO()
    fig.savefig(buf, format="png", dpi=180, bbox_inches="tight", pad_inches=0.16)
    plt.close(fig)
    buf.seek(0)
    return buf


def risk_chart(components):
    max_points = {
        "concentration": 25.0,
        "liquidity": 25.0,
        "security": 30.0,
        "speculative_exposure": 10.0,
        "24h_move_proxy": 10.0,
    }
    nice_labels = {
        "concentration": "Concentration",
        "liquidity": "Liquidity & Exit Depth",
        "security": "Contract & Authority Security",
        "speculative_exposure": "Speculative / Memecoin",
        "24h_move_proxy": "24h Price-Move Proxy",
    }

    keys = list(components.keys())
    labels = [nice_labels.get(k, k.replace("_", " ").title()) for k in keys]
    raw_vals = [max(0.0, float(components[k] or 0)) for k in keys]
    max_vals = [max_points.get(k, 25.0) for k in keys]
    pct_vals = [min(100.0, (v / m) * 100.0) if m > 0 else 0.0 for v, m in zip(raw_vals, max_vals)]

    bar_colors = [
        "#28785F" if p < 35 else "#D97706" if p < 65 else "#B33D45"
        for p in pct_vals
    ]

    fig, ax = plt.subplots(figsize=(7.6, 2.9), dpi=180)
    y_pos = range(len(labels))
    ax.barh(y_pos, [100.0] * len(labels), color="#E8EEF3", height=0.55, edgecolor="none")
    ax.barh(y_pos, pct_vals, color=bar_colors, height=0.55, edgecolor="none")

    ax.set_yticks(list(y_pos))
    ax.set_yticklabels(labels, fontsize=8.2, color="#1E293B")
    ax.invert_yaxis()
    ax.set_xlim(0, 130)
    ax.set_xticks([0, 25, 50, 75, 100])
    ax.set_xticklabels(["0%", "25%", "50%", "75%", "100%"], fontsize=7.5, color="#64748B")
    ax.grid(axis="x", linestyle="--", alpha=0.22, color="#94A3B8")
    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)
    ax.spines["left"].set_color("#CBD5E1")
    ax.spines["bottom"].set_color("#CBD5E1")
    ax.set_title("Risk Pillar Utilization (% of Max Pillar Weight)", fontsize=10.5, fontweight="bold", color="#0F2C42", pad=8, loc="left")

    for idx, (raw_v, max_v, pct) in enumerate(zip(raw_vals, max_vals, pct_vals)):
        ax.text(
            103.0,
            idx,
            f"{raw_v:.1f} / {max_v:.0f} pts",
            va="center",
            ha="left",
            fontsize=8,
            fontweight="bold",
            color="#0F2C42",
        )

    buf = BytesIO()
    fig.savefig(buf, format="png", dpi=180, bbox_inches="tight", pad_inches=0.16)
    plt.close(fig)
    buf.seek(0)
    return buf
