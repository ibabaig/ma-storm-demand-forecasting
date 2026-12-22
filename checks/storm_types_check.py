"""Check: what happens if summer events are counted as storms, as the original did?

Fits the storm model's inputs by least squares (no priors or sampling, so the
figures differ slightly from the R model's) with two sets of storm labels, then
scores both on the same winter storm hours. Drought is left out of both because it
lasts for months. Summer events get severity 1; the original's ranks are unknown.

Writes results/storm_types_check.csv.
"""
import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "pipeline"))
from build_storms import (EVENT_TYPES, fetch_events, label_hours,  # noqa: E402
                          merge_windows, select_events)
from fetch_demand import DATA  # noqa: E402

TRAIN_END = pd.Timestamp("2025-11-30 23:59:59", tz="UTC")  # as in the R model
STORM_INPUTS = ["storm_gust_mph", "storm_severity",
                "is_snow_storm", "is_cold_event", "is_wind_event"]


def forecast(data: pd.DataFrame) -> pd.Series:
    """Train on hours up to TRAIN_END and return a forecast for every hour after it."""
    local = data["datetime_utc"].dt.tz_convert("America/New_York")
    X = data[STORM_INPUTS].astype(float)
    X["lag24"] = np.log(data["demand_mwh"].shift(24) + 1)
    X["lag168"] = np.log(data["demand_mwh"].shift(168) + 1)
    X["weekend"] = (local.dt.dayofweek >= 5).astype(float)
    # One column for each hour of the day, which also acts as the intercept.
    X = X.join(pd.get_dummies(local.dt.hour, prefix="hr", dtype=float)).dropna()
    is_train = data.loc[X.index, "datetime_utc"] <= TRAIN_END
    y = np.log(data.loc[X.index, "demand_mwh"])
    weights, *_ = np.linalg.lstsq(X[is_train].values, y[is_train].values, rcond=None)
    return np.exp(X[~is_train] @ weights)


def main() -> None:
    demand = pd.read_csv(DATA / "ma_total_hourly.csv", parse_dates=["datetime_utc"])
    raw = fetch_events(range(2025, 2027))
    summer = {t: ("Other", 1) for t in raw["EVENT_TYPE"].unique()
              if t not in EVENT_TYPES and t != "Drought"}
    labels = {
        "Winter events only (used)": EVENT_TYPES,
        "Summer events counted too": {**EVENT_TYPES, **summer},
    }
    labelled = {name: label_hours(demand, merge_windows(select_events(raw, types)))
                for name, types in labels.items()}
    winter_storm = labelled["Winter events only (used)"]["is_storm"] == 1

    rows = []
    for name, data in labelled.items():
        pred = forecast(data)
        actual = demand.loc[pred.index, "demand_mwh"]
        groups = {"All test hours": pred.index,
                  "Winter storm hours": pred.index[winter_storm[pred.index]]}
        for group, hours in groups.items():
            miss = pred[hours] - actual[hours]
            rows.append({"storm_labels": name, "subset": group, "n": len(hours),
                         "MAPE_pct": (miss.abs() / actual[hours]).mean() * 100,
                         "bias_MWh": miss.mean()})
    result = pd.DataFrame(rows).round(2)
    result.to_csv(ROOT / "results" / "storm_types_check.csv", index=False)
    print(result.to_string(index=False))


if __name__ == "__main__":
    main()
