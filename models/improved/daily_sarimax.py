"""Model 1: daily statewide demand, SARIMAX with weather."""
import warnings

import numpy as np
import pandas as pd
from statsmodels.tsa.statespace.sarimax import SARIMAX


from .hourly_bayes import weather_features

ORDER, SEASONAL = (1, 1, 1), (0, 1, 1, 7)
ORIGINAL_ORDER, ORIGINAL_SEASONAL = (1, 1, 1), (1, 1, 1, 7)


def daily_exog(d: pd.DataFrame, weather=True) -> pd.DataFrame:
    """Regressors for day D: calendar, and day D's weather if asked for."""
    x = pd.DataFrame(index=d.index)
    x["holiday"] = ((d["holiday"] == 1) & (d["dow"] < 5)).astype(float)
    x["xmas_week"] = d["xmas_week"].astype(float)
    if weather:
        w = weather_features(d)
        x = x.join(w)
        x["cool_sq"] = w["cool"] ** 2
        # Buildings hold yesterday's temperature.
        x["heat_prev"] = w["heat"].shift(1).bfill()
        x["cool_prev"] = w["cool"].shift(1).bfill()
    return x


def fit_predict(d, start, end, order=ORDER, seasonal=SEASONAL, exog=None, log=True, train_from=None):
    """Fit before `start`, then forecast one day ahead through `end`.

    Coefficients stay frozen. Each forecast sees demand up to the day before.
    """
    train_from = train_from or d.index[0]
    span = d.loc[train_from:end]
    y = np.log(span["demand_mwh"]) if log else span["demand_mwh"]
    x = None if exog is None else exog.loc[span.index]
    before = span.index < pd.Timestamp(start)
    opts = dict(order=order, seasonal_order=seasonal)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        fit = SARIMAX(y[before], exog=None if x is None else x[before],
                      **opts).fit(disp=False, maxiter=500, method="lbfgs")
        run = SARIMAX(y, exog=x, **opts).filter(fit.params)
        fc = run.get_prediction(start=pd.Timestamp(start), end=pd.Timestamp(end))
        band = fc.conf_int(alpha=0.10)
    out = d.loc[start:end].copy()
    back = np.exp if log else (lambda v: v)
    out["pred"] = back(fc.predicted_mean)
    out["lo"], out["hi"] = back(band.iloc[:, 0]), back(band.iloc[:, 1])
    return out, fit
