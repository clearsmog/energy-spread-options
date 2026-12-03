"""README figures, light and dark SVG.

    uv run python scripts/figures.py

Reads ``output/`` (run ``scripts/run_review.py`` first) and writes
``docs/img/<name>-light.svg`` and ``-dark.svg``.
"""

from __future__ import annotations

import json
from pathlib import Path

import matplotlib

matplotlib.use("svg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from matplotlib.colors import LinearSegmentedColormap, SymLogNorm

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "output"
IMG = ROOT / "docs" / "img"

THEMES = {
    "light": dict(bg="#ffffff", text="#1f2328", muted="#59636e", grid="#e5e7eb",
                  s=["#2563eb", "#ea580c", "#059669"], ref="#94a3b8",
                  cmap=["#1d4ed8", "#ffffff", "#c2410c"], cell="#1f2328"),
    "dark": dict(bg="#0d1117", text="#e6edf3", muted="#9198a1", grid="#30363d",
                 s=["#60a5fa", "#fb923c", "#34d399"], ref="#6e7681",
                 cmap=["#60a5fa", "#0d1117", "#fb923c"], cell="#e6edf3"),
}
# a fixed salt makes the element ids in the SVG the same on every run
plt.rcParams.update({"svg.fonttype": "path", "svg.hashsalt": "energy-spread-options", "font.family": "sans-serif",
                     "font.sans-serif": ["Inter", "Helvetica Neue", "Arial", "DejaVu Sans"]})

LABELS = {
    "distillate_crack": "Distillate crack",
    "gasoline_crack": "Gasoline crack",
    "lng_netback": "LNG netback",
}


def style(ax, t, grid: str | None = "y"):
    ax.set_facecolor(t["bg"])
    for side in ("top", "right", "left"):
        ax.spines[side].set_visible(False)
    ax.spines["bottom"].set_color(t["grid"])
    ax.tick_params(colors=t["muted"], length=0, labelsize=9)
    if grid:
        ax.grid(axis=grid, color=t["grid"], linewidth=0.8)
    ax.set_axisbelow(True)
    ax.xaxis.label.set_color(t["muted"])
    ax.yaxis.label.set_color(t["muted"])


def title(ax, t, text, sub=None):
    ax.set_title(text, loc="left", fontsize=11, fontweight="bold", color=t["text"], pad=18 if sub else 8)
    if sub:
        ax.text(0, 1.02, sub, transform=ax.transAxes, fontsize=8.5, color=t["muted"], va="bottom")


def save(fig, name, theme):
    # no creation date in the file: unchanged inputs give byte-identical figures
    fig.savefig(IMG / f"{name}-{theme}.svg", facecolor=fig.get_facecolor(), bbox_inches="tight",
                metadata={"Date": None})
    plt.close(fig)


def pct(v: float) -> str:
    a = abs(v)
    if a >= 100:
        return f"{v:+.0f}"
    if a >= 10:
        return f"{v:+.0f}"
    if a >= 0.95:
        return f"{v:+.1f}"
    return f"{v:+.2f}"


def fig_error_map(t):
    """Kirk and Bjerksund-Stensland error over strike and correlation."""
    grid = pd.read_csv(OUT / "error_grid_oil_vols.csv")
    sub = grid[(grid.t == 1.0) & (grid.region == "out_of_the_money") & (grid.k_over_f2 > 0)]
    cmap = LinearSegmentedColormap.from_list("div", t["cmap"])
    norm = SymLogNorm(linthresh=0.5, vmin=-100, vmax=100)
    fig, axes = plt.subplots(1, 2, figsize=(11, 3.9), facecolor=t["bg"])
    panels = [("kirk_rel", "Kirk's approximation"), ("bjerksund_stensland_rel", "Bjerksund-Stensland")]
    for ax, (col, name) in zip(axes, panels):
        table = sub.pivot(index="rho", columns="k_over_f2", values=col) * 100
        table = table.sort_index(ascending=False)
        # a negative model price has no meaningful percentage error: mark the cell instead
        price = sub.pivot(index="rho", columns="k_over_f2", values=col.removesuffix("_rel")).sort_index(ascending=False)
        negative = price.values < 0
        ax.imshow(np.ma.masked_where(negative, table.values), cmap=cmap, norm=norm, aspect="auto")
        for i in range(table.shape[0]):
            for j in range(table.shape[1]):
                if negative[i, j]:
                    ax.add_patch(plt.Rectangle((j - 0.5, i - 0.5), 1, 1, facecolor=t["bg"], edgecolor=t["muted"],
                                               hatch="////", linewidth=0))
                    ax.text(j, i, "price < 0", ha="center", va="center", fontsize=8, color=t["cell"],
                            bbox=dict(facecolor=t["bg"], edgecolor="none", pad=1.5))
                    continue
                ax.text(j, i, pct(table.values[i, j]), ha="center", va="center", fontsize=8, color=t["cell"])
        ax.set_xticks(range(table.shape[1]), [f"{c:g}" for c in table.columns])
        ax.set_yticks(range(table.shape[0]), [f"{r:g}" for r in table.index])
        ax.set_xlabel("strike / short-leg price")
        ax.set_ylabel("correlation")
        style(ax, t, grid=None)
        ax.spines["bottom"].set_visible(False)
        title(ax, t, name, "price error in % of the exact price")
    fig.subplots_adjust(wspace=0.18)
    return fig


def fig_strike_ladder(t):
    """Kirk's error by strike for the three trades, and the correlation it implies."""
    fig, (a, b) = plt.subplots(1, 2, figsize=(11, 3.7), facecolor=t["bg"])
    for i, (key, label) in enumerate(LABELS.items()):
        lad = pd.read_csv(OUT / f"{key}_strike_ladder.csv")
        a.plot(lad.strike_over_forward_spread, lad.kirk_error_pct.abs(), color=t["s"][i], marker="o",
               markersize=4, linewidth=1.8)
        a.annotate(label, (lad.strike_over_forward_spread.iloc[-1], lad.kirk_error_pct.abs().iloc[-1]),
                   xytext=(6, 0), textcoords="offset points", fontsize=8.5, color=t["s"][i], va="center")
    a.set_yscale("log")
    a.axhline(1.0, color=t["ref"], linewidth=1, linestyle=(0, (4, 3)))
    a.text(0.5, 1.15, "1% of the price", fontsize=8, color=t["muted"])
    a.set_xlabel("strike / forward spread (1 = at the money)")
    a.set_ylabel("absolute error, % of exact price")
    a.set_xlim(0.45, 2.45)
    style(a, t)
    title(a, t, "Kirk's error grows out of the money", "three trades, market inputs of 25 Nov 2026")

    for i, key in enumerate(("distillate_crack", "gasoline_crack")):
        lad = pd.read_csv(OUT / f"{key}_strike_ladder.csv")
        summary = json.loads((OUT / "summary.json").read_text())["cases"][key]["inputs"]
        b.plot(lad.strike_over_forward_spread, lad.kirk_implied_rho, color=t["s"][i], marker="o",
               markersize=4, linewidth=1.8)
        b.hlines(summary["rho"], 0.5, 2.0, color=t["s"][i], linewidth=1, linestyle=(0, (4, 3)))
        b.annotate(LABELS[key], (2.0, lad.kirk_implied_rho.iloc[-1]), xytext=(6, 0),
                   textcoords="offset points", fontsize=8.5, color=t["s"][i], va="center")
    b.set_xlabel("strike / forward spread")
    b.set_ylabel("correlation")
    b.set_xlim(0.45, 2.45)
    style(b, t)
    title(b, t, "Kirk reads a flat correlation as a skew",
          "correlation that makes Kirk match exact prices; dashed = the one true input")
    fig.subplots_adjust(wspace=0.22)
    return fig


def fig_parameter_risk(t):
    """Approximation error next to the sampling error of the inputs."""
    summary = json.loads((OUT / "summary.json").read_text())["cases"]
    fig, ax = plt.subplots(figsize=(8.6, 3.5), facecolor=t["bg"])
    bars = [("Kirk's approximation error", lambda c: abs(c["parameter_risk"]["kirk_error"])),
            ("correlation, 95% interval", lambda c: c["parameter_risk"]["rho_half_range"]),
            ("long-leg volatility, 95% interval", lambda c: c["parameter_risk"]["vol1_half_range"])]
    width = 0.25
    x = np.arange(len(LABELS))
    for i, (name, fn) in enumerate(bars):
        values = [100 * fn(summary[k]) / summary[k]["prices"]["exact"] for k in LABELS]
        pos = x + (i - 1) * width
        ax.bar(pos, values, width * 0.92, color=t["s"][i], label=name)
        for px, v in zip(pos, values):
            text = f"{v:.4f}%" if v < 0.001 else f"{v:.3f}%" if v < 0.1 else f"{v:.1f}%"
            ax.text(px, v * 1.15, text, ha="center", va="bottom", fontsize=8, color=t["text"])
    ax.set_yscale("log")
    ax.set_ylim(1e-4, 60)
    ax.set_xticks(x, list(LABELS.values()))
    ax.set_ylabel("% of option price (log scale)")
    style(ax, t)
    ax.legend(frameon=False, fontsize=8.5, labelcolor=t["text"], loc="upper center",
              bbox_to_anchor=(0.5, -0.12), ncol=3)
    title(ax, t, "Input uncertainty is far larger than Kirk's error at the money",
          "half-width of the price range from each source, at-the-money calls")
    return fig


def main() -> None:
    IMG.mkdir(parents=True, exist_ok=True)
    for theme, t in THEMES.items():
        save(fig_error_map(t), "error-map", theme)
        save(fig_strike_ladder(t), "strike-ladder", theme)
        save(fig_parameter_risk(t), "parameter-risk", theme)
    print(f"wrote {len(list(IMG.glob('*.svg')))} figures to {IMG}")


if __name__ == "__main__":
    main()
