"""Load Massachusetts demand and weather from public files that need no key.

Demand:  EIA-930 hourly subregion demand, republished by PUDL (Catalyst Cooperative).
Weather: NOAA GHCN-Daily station files for Boston Logan and Worcester airports.
"""
from pathlib import Path
from urllib.request import urlretrieve

import numpy as np
import pandas as pd
from pandas.tseries.holiday import USFederalHolidayCalendar

PUDL_URL = ("https://s3.us-west-2.amazonaws.com/pudl.catalyst.coop/stable/"
            "core_eia930__hourly_subregion_demand.parquet")
GHCN_URL = "https://noaa-ghcn-pds.s3.amazonaws.com/csv/by_station/{}.csv"
STATIONS = {"boston": "USW00014739", "worcester": "USW00094746"}
# Names from EIA's own code table.
MA_ZONES = {"4006": "Southeast", "4007": "Western/Central", "4008": "Northeast"}

# Severe-weather thresholds, fixed before any model was scored.
SNOW_STORM_IN = 4.0
WIND_STORM_MPH = 50.0
COLD_DAY_MEAN_F = 15.0


def _fetch(url: str, path: Path) -> Path:
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(path.suffix + ".part")
        urlretrieve(url, tmp)
        tmp.rename(path)
    return path


def load_hourly_demand(data_dir: Path) -> pd.DataFrame:
    """Statewide MWh per hour, indexed by the UTC START of the hour."""
    raw = pd.read_parquet(
        _fetch(PUDL_URL, data_dir / "eia930_subregion_demand.parquet"),
        filters=[("balancing_authority_code_eia", "=", "ISNE")])
    raw = raw[raw["balancing_authority_subregion_code_eia"].isin(MA_ZONES)]
    zones = raw.pivot(index="datetime_utc",
                      columns="balancing_authority_subregion_code_eia",
                      values="demand_reported_mwh")
    total = zones.where(zones > 0).sum(axis=1, min_count=len(MA_ZONES)).dropna()
    total = total.asfreq("h")
    if total.isna().any():
        raise ValueError("Demand has gaps; lags would point at the wrong hour.")
    # EIA stamps each value with the END of its hour. Shift to the start so
    # that midnight-1am belongs to the day it is in.
    total.index = (total.index - pd.Timedelta(hours=1)).tz_localize("UTC")
    out = total.rename("demand_mwh").to_frame()
    out["local"] = out.index.tz_convert("America/New_York")
    out["date"] = out["local"].dt.tz_localize(None).dt.normalize()
    out["hour"] = out["local"].dt.hour
    return out


def load_daily_weather(data_dir: Path) -> pd.DataFrame:
    """Daily weather in F, inches and mph, averaged over the two stations."""
    stations = []
    for station in STATIONS.values():
        raw = pd.read_csv(_fetch(GHCN_URL.format(station), data_dir / f"{station}.csv"),
                          usecols=["DATE", "ELEMENT", "DATA_VALUE", "Q_FLAG"],
                          dtype={"DATE": str, "Q_FLAG": str})
        raw = raw[raw["Q_FLAG"].isna() & (raw["DATE"] >= "20180601")]
        wide = raw.pivot(index="DATE", columns="ELEMENT", values="DATA_VALUE")
        wide.index = pd.to_datetime(wide.index)
        stations.append(pd.DataFrame({
            "tmax": wide["TMAX"] / 10 * 9 / 5 + 32,
            "tmin": wide["TMIN"] / 10 * 9 / 5 + 32,
            "snow_in": wide["SNOW"] / 25.4,
            "rain_in": wide["PRCP"] / 254,
            "wind_mph": wide["AWND"] / 10 * 2.23694,
            "gust_mph": wide["WSF5"] / 10 * 2.23694,
        }))
    both = pd.concat(stations, keys=STATIONS)
    w = both.groupby(level=1).mean()
    w = w.asfreq("D")
    # Gust is the only field with more than isolated holes; use the day's mean
    # wind times the usual gust ratio rather than carrying a value forward.
    ratio = (w["gust_mph"] / w["wind_mph"]).median()
    w["gust_mph"] = w["gust_mph"].fillna(w["wind_mph"] * ratio)
    w = w.interpolate(limit=2)
    w["tmean"] = (w["tmax"] + w["tmin"]) / 2
    # The storm flags use the worse station: a storm at either one counts.
    worst = both.groupby(level=1)[["snow_in", "gust_mph"]].max().reindex(w.index)
    w["snow_storm"] = (worst["snow_in"] >= SNOW_STORM_IN).astype(int)
    w["wind_storm"] = (worst["gust_mph"] >= WIND_STORM_MPH).astype(int)
    w["cold_day"] = (w["tmean"] <= COLD_DAY_MEAN_F).astype(int)
    w["severe"] = w[["snow_storm", "wind_storm", "cold_day"]].max(axis=1)
    return w


def add_calendar(days: pd.DatetimeIndex) -> pd.DataFrame:
    holidays = USFederalHolidayCalendar().holidays(days.min(), days.max())
    c = pd.DataFrame(index=days)
    c["dow"] = days.dayofweek
    c["holiday"] = days.isin(holidays).astype(int)
    c["day_off"] = ((c["dow"] >= 5) | (c["holiday"] == 1)).astype(int)
    c["xmas_week"] = (((days.month == 12) & (days.day >= 24)) |
                      ((days.month == 1) & (days.day == 1))).astype(int)
    return c


def load_daily(data_dir: Path) -> pd.DataFrame:
    """Local-day totals. Days with 23 or 25 hours are scaled to 24."""
    h = load_hourly_demand(data_dir)
    g = h.groupby("date")["demand_mwh"].agg(["sum", "count"])
    g = g[g["count"] >= 23]
    daily = (g["sum"] * 24 / g["count"]).rename("demand_mwh").to_frame().asfreq("D")
    w = load_daily_weather(data_dir)
    daily = daily.join(w).join(add_calendar(daily.index))
    needed = ["demand_mwh", "tmean", "snow_in", "gust_mph"]
    if daily[needed].isna().any().any():
        raise ValueError(f"Missing daily inputs:\n{daily[needed].isna().sum()}")
    return daily
