from io import BytesIO
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt


def allocation_chart(holdings):
    labels = [h["symbol"][:14] for h in holdings[:7]]
    values = [max(0, float(h.get("value_usd") or 0)) for h in holdings[:7]]
    other = sum(max(0, float(h.get("value_usd") or 0)) for h in holdings[7:])
    if other > 0:
        labels.append("Other")
        values.append(other)
    if not values or sum(values) <= 0:
        labels, values = ["No valued holdings"], [1]
    fig, ax = plt.subplots(figsize=(7.2, 3.4))
    ax.pie(values, labels=labels, autopct="%1.1f%%", startangle=90, textprops={"fontsize": 8})
    ax.set_title("Portfolio allocation by holding")
    buf = BytesIO()
    fig.savefig(buf, format="png", dpi=150, bbox_inches="tight")
    plt.close(fig)
    buf.seek(0)
    return buf


def risk_chart(components):
    labels = list(components.keys())
    values = [float(components[k]) for k in labels]
    fig, ax = plt.subplots(figsize=(7.2, 3.2))
    ax.barh([x.replace("_", " ").title() for x in labels], values)
    ax.set_xlabel("Risk points")
    ax.set_title("Deterministic risk components")
    ax.invert_yaxis()
    ax.grid(axis="x", alpha=0.2)
    buf = BytesIO()
    fig.savefig(buf, format="png", dpi=150, bbox_inches="tight")
    plt.close(fig)
    buf.seek(0)
    return buf
