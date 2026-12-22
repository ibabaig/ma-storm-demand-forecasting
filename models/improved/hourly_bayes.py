"""Model 2: hourly statewide demand, Bayesian linear regression by Gibbs sampling.

    log(demand) = X w + e,   e ~ Normal(0, sigma2[g]),   g = hour of day x severe weather

The original model used one sigma2 for every hour. Here each hour of the day
has its own, and severe-weather days have another set, so the ranges can be
narrow at 3am and wide on a storm evening.
"""
from dataclasses import dataclass

import numpy as np
import pandas as pd

BLOCKS = 6  # four-hour blocks for the weather effects


TODAY = ["heat", "heat_sq", "cool", "snow", "heat_wind", "wet", "swing"]


def weather_features(d: pd.DataFrame) -> pd.DataFrame:
    """Turn daily weather into regressors (each roughly 0 to 5)."""
    f = pd.DataFrame(index=d.index)
    f["heat"] = (60 - d["tmean"]).clip(lower=0) / 10     # heating need
    f["heat_sq"] = f["heat"] ** 2 / 4                    # extra pull in deep cold
    f["cool"] = (d["tmean"] - 65).clip(lower=0) / 10     # air-conditioning need
    f["snow"] = np.log1p(d["snow_in"])
    f["heat_wind"] = f["heat"] * d["wind_mph"] / 10      # wind strips heat
    f["wet"] = np.log1p(10 * d["rain_in"])               # dull day, less solar
    f["swing"] = (d["tmax"] - d["tmin"]) / 10            # large on clear days
    return f


def hourly_frame(hourly: pd.DataFrame, daily: pd.DataFrame) -> pd.DataFrame:
    """Join lags, calendar and weather. Everything but day D's weather is
    known at midnight, when the forecast for day D is made."""
    h = hourly.copy()
    y = np.log(h["demand_mwh"])
    h["y"], h["lag24"], h["lag168"] = y, y.shift(24), y.shift(168)
    # How far the last three evening hours ran above the evening before.
    late = y[h["hour"] >= 21].groupby(h["date"]).mean()
    h["evening_shift"] = h["date"].map(late.diff().shift(1))
    wx = weather_features(daily)
    cal = daily[["day_off", "xmas_week"]]
    past = pd.concat([pd.concat([wx, cal], axis=1).shift(k).add_suffix(f"_{k}")
                      for k in (1, 7)], axis=1)
    d = pd.concat([daily.drop(columns="demand_mwh"), wx, past], axis=1)
    return h.join(d, on="date").dropna()


def design_original(f: pd.DataFrame, stats=None):
    """The original project's inputs. Storm flags come from station weather
    because the original storm file is not in its repo; it also had a storm
    severity rank, which cannot be rebuilt."""
    num = f[["lag24", "lag168", "gust_mph"]].copy()
    num["gust_mph"] = num["gust_mph"] * f["severe"]
    stats = stats or (num.mean(), num.std())
    x = (num - stats[0]) / stats[1]
    for c in ("snow_storm", "cold_day", "wind_storm"):
        x[c] = f[c]
    x["weekend"] = (f["dow"] >= 5).astype(float)
    for k in range(1, 24):
        x[f"hr{k}"] = (f["hour"] == k).astype(float)
    x.insert(0, "bias", 1.0)
    return x.astype(float), stats


CORE_WEATHER = ("heat", "cool", "snow", "heat_wind")
SKY = ("heat_sq", "wet", "swing")


def design_improved(f: pd.DataFrame, stats=None, weather=CORE_WEATHER + SKY,
                    season=True, block_lags=True):
    """The improved inputs. The options exist so run_models.py can add them one
    at a time and show what each is worth; the defaults are the chosen model."""
    num = f[["lag24", "lag168", "evening_shift"]]
    stats = stats or (num.mean(), num.std())   # training statistics only
    cols = {c: (num[c] - stats[0][c]) / stats[1][c] for c in num}
    # One hourly shape for each (yesterday, today) pair of work day / day off.
    # Lag24 on a Monday points at a Sunday, so the pair matters, not just today.
    pair = f["day_off_1"].astype(int) * 2 + f["day_off"].astype(int)
    for p in range(4):
        for k in range(24):
            cols[f"day{p}_hr{k}"] = ((pair == p) & (f["hour"] == k)).astype(float)
    doy = 2 * np.pi * f["date"].dt.dayofyear / 365.25
    block = f["hour"] // (24 // BLOCKS)
    for b in range(BLOCKS):
        on = (block == b).astype(float)
        cols[f"off_lastweek_b{b}"] = on * f["day_off_7"]
        cols[f"xmas_b{b}"] = on * f["xmas_week"]
        cols[f"xmas_prev_b{b}"] = on * f["xmas_week_1"]
        for c in weather:
            cols[f"{c}_b{b}"] = on * f[c]
            cols[f"{c}_prev_b{b}"] = on * f[f"{c}_1"]
            if c in ("heat", "cool"):
                cols[f"{c}_lastweek_b{b}"] = on * f[f"{c}_7"]
        if season:
            cols[f"sin_b{b}"], cols[f"cos_b{b}"] = on * np.sin(doy), on * np.cos(doy)
        if block_lags:
            for lag in ("lag24", "lag168"):
                cols[f"{lag}_b{b}"] = on * cols[lag]
    if block_lags:   # the six block effects add up to the overall one, so keep only them
        del cols["lag24"], cols["lag168"]
    return pd.DataFrame(cols, index=f.index).astype(float), stats


@dataclass
class Posterior:
    names: list
    w: np.ndarray        # chains x draws x coefficients
    sigma2: np.ndarray   # chains x draws x groups

    def flat(self):
        return (self.w.reshape(-1, self.w.shape[-1]),
                self.sigma2.reshape(-1, self.sigma2.shape[-1]))


def gibbs(X, y, group, n_groups, draws=1000, burn=500, chains=4, prior_sd=1.0, seed=42):
    """Conjugate Gibbs sampler: w ~ N(m0, prior_sd^2), sigma2 ~ InvGamma(3, 0.01)."""
    A = X.to_numpy()
    y = np.asarray(y, float)
    k = A.shape[1]
    centre = y.mean()   # keeps the prior on hour levels centred at zero
    yc = y - centre
    gram, cross, yy, n = [], [], [], []
    for g in range(n_groups):
        m = group == g
        gram.append(A[m].T @ A[m]); cross.append(A[m].T @ yc[m])
        yy.append(yc[m] @ yc[m]); n.append(m.sum())
    gram, cross = np.array(gram), np.array(cross)
    yy, n = np.array(yy), np.array(n)
    P0 = np.eye(k) / prior_sd ** 2
    a0, b0 = 3.0, 0.01
    W = np.empty((chains, draws, k)); S = np.empty((chains, draws, n_groups))
    for c in range(chains):
        rng = np.random.default_rng(seed + c)
        s2 = np.full(n_groups, yc.var()) * rng.uniform(0.05, 2.0, n_groups)
        for i in range(burn + draws):
            L = np.linalg.cholesky(np.tensordot(1 / s2, gram, axes=1) + P0)
            mean = np.linalg.solve(L.T, np.linalg.solve(L, (cross / s2[:, None]).sum(0)))
            w = mean + np.linalg.solve(L.T, rng.standard_normal(k))
            sse = yy - 2 * cross @ w + np.einsum("i,gij,j->g", w, gram, w)
            s2 = (b0 + sse / 2) / rng.gamma(a0 + n / 2)
            if i >= burn:
                W[c, i - burn], S[c, i - burn] = w, s2
    return Posterior(list(X.columns), W, S), centre


def predict(post, centre, X, group, seed=0):
    """Median and 90% range from posterior predictive draws, in MWh."""
    w, s2 = post.flat()
    rng = np.random.default_rng(seed)
    A = X.to_numpy()
    out = np.empty((len(A), 3))
    for i in range(0, len(A), 500):
        mu = w @ A[i:i + 500].T + centre
        draws = mu + rng.standard_normal(mu.shape) * np.sqrt(s2[:, group[i:i + 500]])
        out[i:i + 500] = np.exp(np.quantile(draws, [0.5, 0.05, 0.95], axis=0)).T
    return out


def rhat(chains: np.ndarray) -> np.ndarray:
    """Split R-hat per parameter; values near 1.00 mean the chains agree."""
    c, n, k = chains.shape
    s = chains.reshape(c * 2, n // 2, k)
    within = s.var(axis=1, ddof=1).mean(axis=0)
    between = s.mean(axis=1).var(axis=0, ddof=1)
    return np.sqrt((n // 2 - 1) / (n // 2) + between / within)
