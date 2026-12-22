"""One set of time splits and scores, shared by every model."""
import numpy as np
import pandas as pd

# Each fold trains on everything before `start` and is scored on that winter.
# The dates copy the original project's test window (1 Dec to 22 Mar).
VALIDATION = {"winter 2023-24": ("2023-12-01", "2024-03-22"),
              "winter 2024-25": ("2024-12-01", "2025-03-22")}
TEST = {"winter 2025-26": ("2025-12-01", "2026-03-22")}


def score(actual, pred, lo=None, hi=None) -> dict:
    a, p = np.asarray(actual, float), np.asarray(pred, float)
    out = {"n": len(a),
           "MAPE_pct": np.mean(np.abs(a - p) / a) * 100,
           "bias_pct": np.mean(p - a) / np.mean(a) * 100,
           "RMSE_MWh": np.sqrt(np.mean((a - p) ** 2))}
    if lo is not None:
        lo, hi = np.asarray(lo, float), np.asarray(hi, float)
        miss = np.where(a < lo, lo - a, np.where(a > hi, a - hi, 0.0))
        out |= {"cover90_pct": np.mean((a >= lo) & (a <= hi)) * 100,
                "width90_MWh": np.mean(hi - lo),
                "winkler90_MWh": np.mean(hi - lo + 2 / 0.10 * miss)}
    return out


SUBSETS = {"all": lambda d: d["severe"] >= 0,
           "ordinary": lambda d: d["severe"] == 0,
           "severe weather": lambda d: d["severe"] == 1,
           "snow storm": lambda d: d["snow_storm"] == 1,
           "wind storm": lambda d: d["wind_storm"] == 1,
           "extreme cold": lambda d: d["cold_day"] == 1}


def score_table(frame: pd.DataFrame, model: str, fold: str) -> list[dict]:
    """frame needs demand_mwh, pred, the weather flags, and optionally lo/hi."""
    rows = []
    subsets = dict(SUBSETS)
    if "noaa_storm" in frame and frame["noaa_storm"].notna().mean() > 0.95:
        subsets["NOAA storm hours"] = lambda d: d["noaa_storm"] == 1
    for name, rule in subsets.items():
        s = frame[rule(frame)]
        if len(s):
            band = (s["lo"], s["hi"]) if "lo" in s else ()
            rows.append({"model": model, "fold": fold, "subset": name,
                         **score(s["demand_mwh"], s["pred"], *band)})
    return rows
