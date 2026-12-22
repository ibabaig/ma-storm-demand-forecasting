"""Build the tidy tables behind the static charts and the Tableau workbook.

Reads the storm labels, test predictions and accuracy figures written by the
earlier steps, so the charts and the models always use the same storms.
Writes tableau/data/*.csv and findings.json, the numbers quoted in chart titles.
"""
import argparse
import json
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
TIMEZONE = "America/New_York"
# "Similar days" for the storm comparison: two weeks either side keeps the time of
# year the same while leaving enough storm-free days to average.
SIMILAR_WINDOW = pd.Timedelta(days=14)
MIN_SIMILAR_HOURS = 3
SEASONS = {12: "Winter", 1: "Winter", 2: "Winter", 6: "Summer", 7: "Summer", 8: "Summer"}
MID_SEASON = "Spring and fall"
STORM_NAMES = {"Snow": "Snow", "Ice_Mix": "Ice or sleet", "Cold": "Cold", "Wind": "Wind"}
NO_STORM = "No storm"
# Method names in results/scaling_comparison.csv -> names used on charts
METHODS = {
    "Corrected scaling (training data's)": "Corrected",
    "Original scaling (test data's own)": "Original",
    "Same hour yesterday": "Repeat yesterday",
}
SUBSETS = ["All test hours", "Storm hours"]


def load_hours(path):
    df = pd.read_csv(path, parse_dates=["datetime_utc"])
    if df["is_storm"].isna().any() or df["datetime_utc"].duplicated().any():
        raise ValueError(f"{path} has unlabelled or repeated hours")
    df["storm_type"] = df["storm_category"].map(STORM_NAMES).fillna(NO_STORM)
    df["is_storm"] = df["is_storm"].astype(bool)
    if (df["is_storm"] != (df["storm_type"] != NO_STORM)).any():
        raise ValueError("A storm hour has no known storm type")
    df = add_calendar(df.sort_values("datetime_utc").reset_index(drop=True))
    df["similar_mwh"] = similar_day_demand(df)
    df["pct_vs_similar"] = 100 * (df["demand_mwh"] / df["similar_mwh"] - 1)
    return df


def add_calendar(df):
    """Add Eastern-time calendar columns and drop part-days at either end.

    The original hourly profile showed only 4 and 5 AM, because the hour was lost
    when dates were parsed. The 24-hour check stops that recurring.
    """
    et = df["datetime_utc"].dt.tz_convert(TIMEZONE)
    df["datetime_et"] = et.dt.tz_localize(None)
    df["date_et"] = df["datetime_et"].dt.normalize()
    df["hour_et"] = et.dt.hour
    if df["hour_et"].nunique() != 24:
        raise ValueError(f"Expected 24 local hours, found {df['hour_et'].nunique()}")
    # 23 hours, not 24, because one spring day is an hour short.
    df = df[df.groupby("date_et")["hour_et"].transform("size") >= 23].reset_index(drop=True)
    df["is_weekend"] = df["date_et"].dt.dayofweek >= 5
    df["season"] = df["date_et"].dt.month.map(SEASONS).fillna(MID_SEASON)
    # A separate name per run of a season stops lines joining one winter to the next.
    run = (df["season"] != df["season"].shift()).cumsum()
    first = df.groupby(run)["date_et"].transform("min")
    df["season_run"] = df["season"] + " from " + first.dt.strftime("%b %Y")
    return df


def similar_day_demand(df):
    """Mean demand at the same hour on nearby storm-free days of the same kind.

    Comparing storms with the whole year mixes the storm with the season. This
    holds the hour, weekday or weekend, and time of year roughly fixed.
    """
    out = pd.Series(float("nan"), index=df.index)
    for _, group in df.groupby(["hour_et", "is_weekend"]):
        calm = group[~group["is_storm"]]
        for idx, day in group.loc[group["is_storm"], "date_et"].items():
            near = calm.loc[(calm["date_et"] - day).abs() <= SIMILAR_WINDOW, "demand_mwh"]
            if len(near) >= MIN_SIMILAR_HOURS:
                out[idx] = near.mean()
    return out


def storm_profile(df):
    storms = df[df["similar_mwh"].notna()]
    names = {"demand_mwh": "Storm hours", "similar_mwh": "Similar days without a storm"}
    means = storms.groupby("hour_et")[list(names)].mean().rename(columns=names)
    return means.reset_index().melt("hour_et", var_name="series", value_name="mwh")


def forecast_long(path):
    """One row per hour and line, so Tableau can colour the lines by one field."""
    pred = pd.read_csv(path, parse_dates=["datetime_utc"])
    pred["datetime_et"] = pred["datetime_utc"].dt.tz_convert(TIMEZONE).dt.tz_localize(None)
    names = {
        "demand_mwh": "Actual",
        "pred_median": "Forecast",
        "pred_lo90": "90% range, low",
        "pred_hi90": "90% range, high",
    }
    keep = pred[["datetime_et", *names]].rename(columns=names)
    return keep.melt("datetime_et", var_name="series", value_name="mwh")


def accuracy_table(path):
    m = pd.read_csv(path)
    m = m[m["subset"].isin(SUBSETS)]
    unknown = set(m["method"]) - set(METHODS)
    if unknown:
        raise ValueError(f"Add a chart name to METHODS for {unknown}")
    return pd.DataFrame({
        "subset": m["subset"],
        "method": m["method"].map(METHODS),
        "hours": m["n"],
        "avg_error_pct": m["MAPE_pct"],
        "bias_mwh": m["bias_MWh"],
        "coverage_pct": 100 * m["ICR_90"],  # blank where a method gives no range
    }).sort_values(["subset", "method"]).reset_index(drop=True)


def findings(df, accuracy):
    peak = df.loc[df["demand_mwh"].idxmax()]
    winter = df[df["season"] == "Winter"]
    winter_peak = winter.loc[winter["demand_mwh"].idxmax()]
    storms = df[df["similar_mwh"].notna()]
    # Hours within a storm are not independent, so report storms as well as hours.
    by_storm = storms.groupby("storm_label")["pct_vs_similar"].mean()
    out = {
        "first_date": f"{df['date_et'].min():%b %d, %Y}".replace(" 0", " "),
        "last_date": f"{df['date_et'].max():%b %d, %Y}".replace(" 0", " "),
        "peak_mwh": int(peak["demand_mwh"]),
        "peak_date": f"{peak['date_et']:%b %d, %Y}".replace(" 0", " "),
        "peak_season": peak["season"],
        "winter_peak_mwh": int(winter_peak["demand_mwh"]),
        "winter_peak_date": f"{winter_peak['date_et']:%b %d, %Y}".replace(" 0", " "),
        "winter_peak_storm": winter_peak["storm_type"],
        "storm_pct_vs_similar": round(float(storms["pct_vs_similar"].mean()), 1),
        "storm_count": len(by_storm),
        "storm_count_above": int((by_storm > 0).sum()),
    }
    for season in ("Winter", "Summer"):
        profile = df[df["season"] == season].groupby("hour_et")["demand_mwh"].mean()
        out[f"{season.lower()}_peak_hour"] = int(profile.idxmax())
    for row in accuracy.itertuples():
        key = f"{row.method} {row.subset}".lower().replace(" ", "_")
        out[f"error_{key}"] = round(row.avg_error_pct, 1)
        if pd.notna(row.coverage_pct):
            out[f"coverage_{key}"] = round(row.coverage_pct)
    return out


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--out", type=Path, default=ROOT / "tableau/data")
    out = p.parse_args(argv).out
    out.mkdir(parents=True, exist_ok=True)

    hours = load_hours(ROOT / "data/ma_demand_with_storms.csv")
    accuracy = accuracy_table(ROOT / "results/scaling_comparison.csv")
    columns = ["datetime_et", "date_et", "hour_et", "season", "season_run", "is_weekend", "demand_mwh",
               "is_storm", "storm_type", "storm_label", "similar_mwh", "pct_vs_similar"]
    tables = {
        "hourly": hours[columns],
        "storm_profile": storm_profile(hours),
        "forecast": forecast_long(ROOT / "data/ma_test_predictions.csv"),
        "accuracy": accuracy,
    }
    for name, table in tables.items():
        table.to_csv(out / f"{name}.csv", index=False)
    facts = findings(hours, accuracy)
    (out / "findings.json").write_text(json.dumps(facts, indent=2) + "\n")
    print(json.dumps(facts, indent=2))


if __name__ == "__main__":
    main()
