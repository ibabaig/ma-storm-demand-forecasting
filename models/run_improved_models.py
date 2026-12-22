"""Fit and score both demand models.

    python models/run_improved_models.py               validation winters and the 2025-26 test winter
    python models/run_improved_models.py --skip-test   validation only, for trying new ideas

Writes to results/improved_models/. Choices were made on the validation winters only.
Reasons for each choice are in docs/MODEL_DECISIONS.md.
"""
import argparse
import os
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

for _v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS"):
    os.environ.setdefault(_v, "1")   # one thread per process; processes run in parallel

import numpy as np
import pandas as pd

from improved import daily_sarimax as ds, hourly_bayes as hb
from improved.data import load_daily, load_hourly_demand
from improved.evaluate import TEST, VALIDATION, score_table

ROOT = Path(__file__).resolve().parents[1]
DATA, OUT = ROOT / "data" / "raw" / "improved", ROOT / "results" / "improved_models"
TRAIN_YEARS = 3
TEMP_ERROR_F, OTHER_ERROR = 3.0, 0.5   # assumed day-ahead weather forecast error
FLAGS = ["severe", "snow_storm", "wind_storm", "cold_day", "noaa_storm"]

# name: (inputs, options, training years, sigma groups, original scaling mistake)
HOURLY = {
    "original, scaling mistake": ("original", {}, "one part-year", "one", True),
    "original, scaling fixed": ("original", {}, "one part-year", "one", False),
    "+ 3 years of training": ("original", {}, 3, "one", False),
    "+ day-type shapes, recent level": ("improved", dict(weather=(), season=False, block_lags=False), 3, "one", False),
    "+ temperature, snow, wind": ("improved", dict(weather=hb.CORE_WEATHER, season=False, block_lags=False), 3, "one", False),
    "+ deep cold, dull days, season": ("improved", dict(block_lags=False), 3, "one", False),
    "+ lag effect by time of day": ("improved", {}, 3, "one", False),
    "+ range by hour (chosen)": ("improved", {}, 3, "hour", False),
    "alternative: separate severe range": ("improved", {}, 3, "hour x severe", False),
    "alternative: 2 years": ("improved", {}, 2, "hour", False),
    "alternative: all years": ("improved", {}, None, "hour", False),
    "alternative: no weather forecast": ("improved", dict(weather=()), 3, "hour", False),
    "alternative: gradient boosting": ("boosting", {}, 3, None, False),
}
CHOSEN_H = "+ range by hour (chosen)"
# name: (order, seasonal, weather, log, training years)
DAILY = {
    "original SARIMA": (ds.ORIGINAL_ORDER, ds.ORIGINAL_SEASONAL, None, False, "one part-year"),
    "+ 3 years, log, holidays": (ds.ORDER, ds.SEASONAL, False, True, 3),
    "+ weather (chosen)": (ds.ORDER, ds.SEASONAL, True, True, 3),
    "alternative: original order": (ds.ORIGINAL_ORDER, ds.ORIGINAL_SEASONAL, True, True, 3),
    "alternative: (1,0,1)(0,1,1,7)": ((1, 0, 1), (0, 1, 1, 7), True, True, 3),
    "alternative: (2,1,2)(0,1,1,7)": ((2, 1, 2), (0, 1, 1, 7), True, True, 3),
    "alternative: all years": (ds.ORDER, ds.SEASONAL, True, True, None),
}
CHOSEN_D = "+ weather (chosen)"


def train_start(start, years):
    start = pd.Timestamp(start)
    if years == "one part-year":           # as in the original: January to November
        return pd.Timestamp(start.year, 1, 1)
    return pd.Timestamp("2018-07-09") if years is None else start - pd.DateOffset(years=years)


def fuzzy_weather(daily, rng):
    """Daily weather as a day-ahead forecast might have it (simulated)."""
    w, n = daily.copy(), len(daily)
    shift = rng.normal(0, TEMP_ERROR_F, n)
    for c in ("tmean", "tmax", "tmin"):
        w[c] += shift
    for c in ("snow_in", "rain_in", "wind_mph"):
        w[c] *= rng.lognormal(0, OTHER_ERROR, n)
    return w


def groups(f, kind):
    if kind == "one":
        return np.zeros(len(f), int), 1
    if kind == "hour":
        return f["hour"].to_numpy(), 24
    return (f["hour"] + 24 * f["severe"]).to_numpy(), 48


def boosting(tr, te):
    from sklearn.ensemble import HistGradientBoostingRegressor
    cols = (["lag24", "lag168", "evening_shift", "hour", "dow", "day_off", "day_off_1",
             "day_off_7", "xmas_week", "xmas_week_1", "tmean", "heat_7", "cool_7"]
            + hb.TODAY + [c + "_1" for c in hb.TODAY])
    fits = [HistGradientBoostingRegressor(loss="quantile", quantile=q, max_iter=400,
                                          learning_rate=0.05, min_samples_leaf=100,
                                          random_state=0).fit(tr[cols], tr["y"] - tr["lag24"])
            for q in (0.5, 0.05, 0.95)]
    return np.column_stack([np.exp(te["lag24"] + m.predict(te[cols])) for m in fits])


def run_hourly(job):
    name, fold, (start, end), F, daily = job
    kind, opts, years, sig, mistake = HOURLY[name]
    tr = F[(F["date"] >= train_start(start, years)) & (F["date"] < start)]
    te = F[(F["date"] >= start) & (F["date"] <= end)].copy()
    chosen = name == CHOSEN_H
    if kind == "boosting":
        te[["pred", "lo", "hi"]] = boosting(tr, te)
        return score_table(te, name, fold), None
    design = hb.design_original if kind == "original" else hb.design_improved
    X, stats = design(tr, **opts)
    (g, k), (gt, _) = groups(tr, sig), groups(te, sig)
    size = dict(draws=1000, burn=500, chains=4) if chosen else dict(draws=400, burn=200, chains=2)
    post, centre = hb.gibbs(X, tr["y"], g, k, **size)
    Xt, _ = design(te, None if mistake else stats, **opts)
    te[["pred", "lo", "hi"]] = hb.predict(post, centre, Xt, gt)
    rows = score_table(te, name, fold)
    if not chosen:
        return rows, None
    # Same fitted model, but day D's weather is now an imperfect forecast.
    sims = []
    for s in range(20):
        wx = hb.weather_features(fuzzy_weather(daily, np.random.default_rng(s)))
        fz = te.copy()
        for c in hb.TODAY:
            fz[c] = fz["date"].map(wx[c]).to_numpy()
        fz[["pred", "lo", "hi"]] = hb.predict(post, centre, design(fz, stats, **opts)[0], gt, seed=s)
        sims += score_table(fz, "chosen, simulated weather forecast", fold)
    sims = pd.DataFrame(sims).groupby(["model", "fold", "subset"], sort=False).mean().reset_index()
    w, s2 = post.flat()
    coef = pd.DataFrame({"term": post.names, "mean": w.mean(0), "lo95": np.quantile(w, .025, 0),
                         "hi95": np.quantile(w, .975, 0), "rhat": hb.rhat(post.w)})
    sd = np.sqrt(s2)
    coef = pd.concat([coef, pd.DataFrame({"term": [f"sigma_hour{i}" for i in range(24)],
                      "mean": sd.mean(0), "lo95": np.quantile(sd, .025, 0),
                      "hi95": np.quantile(sd, .975, 0), "rhat": hb.rhat(post.sigma2)})])
    return rows + sims.to_dict("records"), (te, coef)


def run_daily(job):
    name, fold, (start, end), D = job
    order, seasonal, weather, log, years = DAILY[name]
    x = None if weather is None else ds.daily_exog(D, weather)
    out, fit = ds.fit_predict(D, start, end, order, seasonal, x, log, train_start(start, years))
    rows = score_table(out, name, fold)
    if name != CHOSEN_D:
        return rows, None
    sims = []
    for s in range(20):
        fx = ds.daily_exog(fuzzy_weather(D, np.random.default_rng(s)))
        today = [c for c in x if not c.endswith("_prev")]
        # In log space day D's weather enters the one-day-ahead forecast linearly.
        move = np.exp(((fx - x)[today] @ fit.params[today]).loc[out.index])
        sims += score_table(out.assign(**{c: out[c] * move for c in ("pred", "lo", "hi")}),
                            "chosen, simulated weather forecast", fold)
    sims = pd.DataFrame(sims).groupby(["model", "fold", "subset"], sort=False).mean().reset_index()
    ci = fit.conf_int()
    coef = pd.DataFrame({"term": fit.params.index, "estimate": fit.params.values,
                         "lo95": ci[0].values, "hi95": ci[1].values})
    print(f"  daily {fold}: converged={fit.mle_retvals['converged']}")
    return rows + sims.to_dict("records"), (out, coef)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--skip-test", action="store_true")
    args = ap.parse_args()
    OUT.mkdir(parents=True, exist_ok=True)
    folds = VALIDATION if args.skip_test else VALIDATION | TEST
    D, H = load_daily(DATA), load_hourly_demand(DATA)
    F = hb.hourly_frame(H, D)
    # NOAA storm hours from pipeline/build_storms.py, used for scoring only.
    # They cover January 2025 onward; the models never see them.
    noaa = pd.read_csv(ROOT / "data" / "ma_demand_with_storms.csv", usecols=["datetime_utc", "is_storm"])
    storm = noaa.set_index(pd.to_datetime(noaa["datetime_utc"], utc=True) - pd.Timedelta(hours=1))["is_storm"]
    F["noaa_storm"] = storm.reindex(F.index)
    rows, saved = {"hourly": [], "daily": []}, {}
    for fold, (a, b) in folds.items():
        o = F[(F["date"] >= a) & (F["date"] <= b)]
        d = D.assign(p1=D["demand_mwh"].shift(1), p7=D["demand_mwh"].shift(7)).loc[a:b]
        for label, h, p in (("baseline: yesterday", "lag24", "p1"), ("baseline: last week", "lag168", "p7")):
            rows["hourly"] += score_table(o.assign(pred=np.exp(o[h])), label, fold)
            rows["daily"] += score_table(d.assign(pred=d[p]), label, fold)
    with ProcessPoolExecutor(max_workers=min(4, os.cpu_count() or 1)) as ex:
        work = [("daily", n, f, ex.submit(run_daily, (n, f, w, D))) for f, w in folds.items() for n in DAILY]
        work += [("hourly", n, f, ex.submit(run_hourly, (n, f, w, F, D))) for f, w in folds.items() for n in HOURLY]
        for level, name, fold, fut in work:
            r, extra = fut.result()
            rows[level] += r
            if extra:
                saved[level, fold] = extra
    pd.set_option("display.width", 200, "display.max_columns", 20)
    for level, r in rows.items():
        t = pd.DataFrame(r).round(3)
        t.to_csv(OUT / f"{level}_scores.csv", index=False)
        print(f"\n{level.upper()}  MAPE %")
        print(t[t["subset"].isin(["all", "severe weather"])]
              .pivot_table(index="model", columns=["subset", "fold"], values="MAPE_pct", sort=False).round(2))
    for (level, fold), (pred, coef) in saved.items():
        tag = fold.replace(" ", "_")
        keep = [c for c in ("local", "demand_mwh", "pred", "lo", "hi", *FLAGS, "tmean", "snow_in") if c in pred]
        pred[keep].round({"demand_mwh": 1, "pred": 1, "lo": 1, "hi": 1, "tmean": 1, "snow_in": 2}).to_csv(OUT / f"{level}_predictions_{tag}.csv")
        coef.round(5).to_csv(OUT / f"{level}_coefficients_{tag}.csv", index=False)
        if level == "hourly":
            print(f"hourly {fold}: worst R-hat {coef['rhat'].max():.3f}")


if __name__ == "__main__":
    main()
