"""Draw the static charts from the tables written by prepare_data.py.

Usage: python charts/make_charts.py
"""
import argparse
import json
import textwrap
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.dates as mdates
import matplotlib.pyplot as plt
import pandas as pd

import wording as w

ROOT = Path(__file__).resolve().parents[1]
INK, MUTED, GRID = "#191919", "#666666", "#e6e6e6"
BLUE, ORANGE, GRAY = "#257de0", "#f47230", "#9c9c9c"
SEASON_COLORS = {"Winter": BLUE, "Summer": ORANGE, "Spring and fall": GRAY}

plt.rcParams.update({
    "font.family": "DejaVu Sans", "font.size": 10, "text.color": INK,
    "axes.edgecolor": GRID, "axes.labelcolor": MUTED, "axes.spines.top": False,
    "axes.spines.right": False, "axes.spines.left": False, "axes.grid": True,
    "axes.axisbelow": True, "grid.color": GRID, "grid.linewidth": 0.8,
    "xtick.color": MUTED, "ytick.color": MUTED, "xtick.major.size": 0, "ytick.major.size": 0,
})
THOUSANDS = matplotlib.ticker.StrMethodFormatter("{x:,.0f}")


def figure(title, subtitle, notes, ncols=1, height=5.2):
    fig, axes = plt.subplots(1, ncols, figsize=(10, height), squeeze=False)
    fig.text(0.05, 0.945, title, fontsize=14, fontweight="bold", va="center")
    fig.text(0.05, 0.89, subtitle, fontsize=10, color=MUTED, va="center")
    note = "\n".join(textwrap.fill(n, 135) for n in notes if n)
    fig.text(0.05, 0.03, note, fontsize=8, color=MUTED, va="bottom", linespacing=1.4)
    fig.subplots_adjust(left=0.08, right=0.95, top=0.82, bottom=0.2, wspace=0.35)
    return fig, axes[0]


def save(fig, out, name):
    fig.savefig(out / name, dpi=200)
    plt.close(fig)


def demand_over_time(hourly, f, out):
    fig, (ax,) = figure(w.demand_title(f), w.demand_subtitle(f), [w.STORM_SOURCE])
    daily = hourly.groupby(["date_et", "season", "season_run"], as_index=False)["demand_mwh"].max()
    for (season, _), part in daily.groupby(["season", "season_run"]):
        ax.plot(part["date_et"], part["demand_mwh"], color=SEASON_COLORS[season], lw=1.6)
    handles = [plt.Line2D([], [], color=c, lw=2, label=s) for s, c in SEASON_COLORS.items()]
    ax.legend(handles=handles, frameon=False, ncols=3, loc="upper right")
    ax.set_ylim(0, daily["demand_mwh"].max() * 1.12)
    ax.yaxis.set_major_formatter(THOUSANDS)
    ax.xaxis.set_major_locator(mdates.MonthLocator(interval=2))
    ax.xaxis.set_major_formatter(mdates.DateFormatter("%b %Y"))
    ax.grid(axis="x", visible=False)
    save(fig, out, "01_demand_over_time.png")


def hour_axis(ax):
    ax.set_xticks(range(0, 24, 3), [w.clock(h) for h in range(0, 24, 3)])
    ax.set_xlim(0, 23)
    ax.yaxis.set_major_formatter(THOUSANDS)
    ax.grid(axis="x", visible=False)


def hourly_profile(hourly, f, out):
    fig, (ax,) = figure(w.profile_title(f), "Average demand by hour of day, MWh. All 24 hours shown.",
                        [w.HOUR_NOTE + " " + w.SOURCE])
    prof = hourly.groupby(["season", "hour_et"])["demand_mwh"].mean()
    for season, color in SEASON_COLORS.items():
        ax.plot(prof[season].index, prof[season], color=color, lw=2, label=season)
    ax.set_ylim(0, prof.max() * 1.1)
    ax.legend(frameon=False, ncols=3, loc="lower right")
    hour_axis(ax)
    save(fig, out, "02_hourly_profile_by_season.png")


def bars_by_method(ax, acc, column, heading, limit):
    """One group of bars per set of hours, corrected model highlighted."""
    y, ticks, labels = 0, [], []
    for subset, part in acc.dropna(subset=[column]).groupby("subset"):
        ax.text(0, y - 0.55, f"{subset} ({part['hours'].iloc[0]:,})", fontsize=9, color=MUTED, va="center")
        for row in part.itertuples():
            value = getattr(row, column)
            ax.barh(y, value, color=BLUE if row.method == "Corrected" else GRAY, height=0.6)
            ax.text(value + limit * 0.015, y, f"{value:.1f}%", va="center", fontsize=9)
            ticks.append(y)
            labels.append(row.method)
            y += 0.8
        y += 0.8
    ax.set_yticks(ticks, labels)
    ax.set_ylim(y - 1.2, -1)
    ax.set_xlim(0, limit)
    ax.set_xticks([])
    ax.grid(visible=False)
    ax.tick_params(axis="y", labelcolor=INK)
    ax.set_title(heading, fontsize=10, loc="left", color=INK, pad=10)


def forecast_accuracy(acc, f, out):
    fig, (left, right) = figure(w.error_title(f), w.error_subtitle(f),
                                [w.METHOD_NOTE, "Storm hours are part of all test hours."], ncols=2)
    bars_by_method(left, acc, "avg_error_pct", "Average error, % of actual demand", acc["avg_error_pct"].max() * 1.2)
    bars_by_method(right, acc, "coverage_pct", "Hours inside the 90% range (target 90%)", 118)
    right.axvline(90, color=INK, lw=1, ls=(0, (4, 3)))
    fig.subplots_adjust(left=0.17, top=0.76, wspace=0.3)
    save(fig, out, "03_forecast_accuracy.png")


def storm_effect(hourly, f, out):
    storms = hourly[hourly["similar_mwh"].notna()]
    g = storms.groupby("storm_type").agg(
        mean=("pct_vs_similar", "mean"), hours=("pct_vs_similar", "size"), storms=("storm_label", "nunique")
    ).sort_values("mean")
    fig, (ax,) = figure(w.storm_title(f), w.storm_subtitle(f), [w.STORM_NOTE, w.STORM_SOURCE])
    ax.barh([f"{r.Index}\n{r.storms} storms, {r.hours} hours" for r in g.itertuples()], g["mean"],
            color=BLUE, height=0.5)
    for y, v in enumerate(g["mean"]):
        ax.annotate(f"{v:+.1f}%", (v, y), xytext=(5 if v >= 0 else -5, 0), textcoords="offset points",
                    va="center", ha="left" if v >= 0 else "right", fontsize=9)
    ax.axvline(0, color=MUTED, lw=1)
    ax.margins(x=0.15)
    ax.set_xticks([])
    ax.grid(visible=False)
    ax.tick_params(axis="y", labelcolor=INK)
    fig.subplots_adjust(left=0.2)
    save(fig, out, "04_storm_vs_similar_days.png")


def storm_profile(profile, out):
    fig, (ax,) = figure(w.STORM_PROFILE_TITLE, "Average demand by hour of day, MWh",
                        [w.HOUR_NOTE, w.STORM_NOTE])
    for name, color in (("Storm hours", BLUE), ("Similar days without a storm", GRAY)):
        part = profile[profile["series"] == name]
        ax.plot(part["hour_et"], part["mwh"], color=color, lw=2, label=name)
    ax.set_ylim(0, profile["mwh"].max() * 1.12)
    ax.legend(frameon=False, ncols=2, loc="lower right")
    hour_axis(ax)
    save(fig, out, "05_storm_hourly_profile.png")


def forecast_vs_actual(fc, hourly, out):
    """The test-period storm with the highest demand, and three days either side."""
    wide = fc.pivot_table(index="datetime_et", columns="series", values="mwh")
    storms = hourly[hourly["is_storm"] & (hourly["datetime_et"] >= wide.index.min())]
    label = storms.loc[storms["demand_mwh"].idxmax(), "storm_label"]
    hours = storms.loc[storms["storm_label"] == label, "datetime_et"]
    margin = pd.Timedelta(days=3)
    wide = wide[hours.min() - margin:hours.max() + margin]
    fig, (ax,) = figure("The forecast through the highest-demand storm of the test period",
                        "Hourly demand, MWh. Shading marks the storm.", [w.STORM_SOURCE])
    ax.axvspan(hours.min() - pd.Timedelta(hours=1), hours.max(), color=GRID, alpha=0.6, lw=0)
    ax.fill_between(wide.index, wide["90% range, low"], wide["90% range, high"], color=BLUE, alpha=0.18, lw=0,
                    label="90% forecast range")
    ax.plot(wide.index, wide["Forecast"], color=BLUE, lw=2, label="Forecast")
    ax.plot(wide.index, wide["Actual"], color=INK, lw=1.4, label="Actual")
    ax.yaxis.set_major_formatter(THOUSANDS)
    ax.xaxis.set_major_locator(mdates.DayLocator())
    ax.xaxis.set_major_formatter(mdates.DateFormatter("%b %d"))
    ax.margins(x=0)
    ax.set_ylim(top=wide.max().max() * 1.1)
    ax.legend(frameon=False, ncols=3, loc="upper right")
    ax.grid(axis="x", visible=False)
    save(fig, out, "06_forecast_in_peak_storm.png")


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--data", type=Path, default=ROOT / "tableau/data")
    p.add_argument("--out", type=Path, default=ROOT / "plots")
    a = p.parse_args(argv)
    a.out.mkdir(parents=True, exist_ok=True)
    f = json.loads((a.data / "findings.json").read_text())
    hourly = pd.read_csv(a.data / "hourly.csv", parse_dates=["datetime_et", "date_et"])
    demand_over_time(hourly, f, a.out)
    hourly_profile(hourly, f, a.out)
    forecast_accuracy(pd.read_csv(a.data / "accuracy.csv"), f, a.out)
    storm_effect(hourly, f, a.out)
    storm_profile(pd.read_csv(a.data / "storm_profile.csv"), a.out)
    forecast_vs_actual(pd.read_csv(a.data / "forecast.csv", parse_dates=["datetime_et"]), hourly, a.out)
    print(f"Wrote 6 charts to {a.out}")


if __name__ == "__main__":
    main()
