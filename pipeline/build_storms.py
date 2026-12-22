"""Step 2: turn NOAA Storm Events into storm windows and label each demand hour.

Source: NOAA NCEI Storm Events Database, yearly "details" files.

The original project's script for this step was never saved, so these rules are a
documented rebuild, not a copy:

1. Keep winter-type events reported on land in Massachusetts: snow, ice, cold and
   wind. Summer events are left out. The original also counted heat waves and
   thunderstorms as storms, which taught the model that a severe "storm" means
   air-conditioning demand and made its winter storm forecasts far too high.
2. Sort each event type into Snow, Ice_Mix, Cold or Wind, with a severity from 1 to 3.
3. Join events that overlap or are less than 6 hours apart into one storm window,
   because one storm is reported separately by many counties.
4. An hour is a storm hour if any part of it falls inside a window. Demand is only
   known per hour, and this keeps short storms that never fill a whole hour. It adds
   at most part of one hour at each end of a window.

Writes data/ma_storm_windows.csv and data/ma_demand_with_storms.csv.
"""
import re
from pathlib import Path

import pandas as pd
import requests

from fetch_demand import DATA, END_UTC, START_UTC, download

BASE_URL = "https://www.ncei.noaa.gov/pub/data/swdi/stormevents/csvfiles/"
RAW_DIR = DATA / "raw"
MERGE_GAP = pd.Timedelta(hours=6)
KNOTS_TO_MPH = 1.15078

# event type -> (category, severity). Severity follows the order of National Weather
# Service products: 1 = advisory level, 2 = warning level, 3 = the most extreme type.
EVENT_TYPES = {
    "Winter Weather": ("Snow", 1),
    "Heavy Snow": ("Snow", 2),
    "Winter Storm": ("Snow", 2),
    "Blizzard": ("Snow", 3),
    "Sleet": ("Ice_Mix", 1),
    "Freezing Fog": ("Ice_Mix", 1),
    "Ice Storm": ("Ice_Mix", 3),
    "Frost/Freeze": ("Cold", 1),
    "Cold/Wind Chill": ("Cold", 1),
    "Extreme Cold/Wind Chill": ("Cold", 3),
    "Strong Wind": ("Wind", 1),
    "High Wind": ("Wind", 2),
}
# A window with several kinds of event is named after the first one in this list.
CATEGORY_ORDER = ["Snow", "Ice_Mix", "Cold", "Wind", "Other"]  # Other: checks/ only


def fetch_events(years: range) -> pd.DataFrame:
    """Download the newest details file for each year and stack them."""
    frames, listing = [], None
    for year in years:
        cached = sorted(RAW_DIR.glob(f"StormEvents_details-ftp_v1.0_d{year}_c*.csv.gz"))
        if cached:
            path = cached[-1]
        else:
            if listing is None:
                resp = requests.get(BASE_URL, timeout=60)
                resp.raise_for_status()
                listing = resp.text
            names = sorted(set(re.findall(
                rf"StormEvents_details-ftp_v1\.0_d{year}_c\d+\.csv\.gz", listing)))
            if not names:
                raise FileNotFoundError(f"NOAA lists no Storm Events file for {year}")
            path = RAW_DIR / names[-1]
            print(f"Downloading {path.name}...")
            download(BASE_URL + path.name, path)
        frames.append(pd.read_csv(path, low_memory=False))
    return pd.concat(frames, ignore_index=True)


def to_utc(times: pd.Series, zones: pd.Series) -> pd.Series:
    """Convert NOAA local times to UTC using the offset in CZ_TIMEZONE, e.g. "EST-5"."""
    offset = zones.str.extract(r"(-?\d+)$")[0].astype(float)
    local = pd.to_datetime(times, format="%d-%b-%y %H:%M:%S")
    return (local - pd.to_timedelta(offset, unit="h")).dt.tz_localize("UTC")


def select_events(raw: pd.DataFrame, event_types: dict = EVENT_TYPES) -> pd.DataFrame:
    """Keep winter-type Massachusetts events in the study period, with category, severity and gust."""
    ma = raw[(raw["STATE"] == "MASSACHUSETTS") & raw["EVENT_TYPE"].isin(event_types)]
    kinds = ma["EVENT_TYPE"].map(event_types)
    events = pd.DataFrame({
        "begin_utc": to_utc(ma["BEGIN_DATE_TIME"], ma["CZ_TIMEZONE"]),
        "end_utc": to_utc(ma["END_DATE_TIME"], ma["CZ_TIMEZONE"]),
        "event_type": ma["EVENT_TYPE"],
        "category": kinds.str[0],
        "severity": kinds.str[1],
        "gust_mph": pd.to_numeric(ma["MAGNITUDE"], errors="coerce")
        .where(kinds.str[0] == "Wind") * KNOTS_TO_MPH,
    })
    start, end = pd.Timestamp(START_UTC, tz="UTC"), pd.Timestamp(END_UTC, tz="UTC")
    events = events[(events["end_utc"] >= start) & (events["begin_utc"] <= end)]
    return events.sort_values("begin_utc").reset_index(drop=True)


def merge_windows(events: pd.DataFrame) -> pd.DataFrame:
    """Join events that overlap or nearly touch into storm windows."""
    latest_end = events["end_utc"].cummax().shift()
    window_id = (events["begin_utc"] > latest_end + MERGE_GAP).cumsum()
    windows = events.groupby(window_id).agg(
        begin_utc=("begin_utc", "min"),
        end_utc=("end_utc", "max"),
        event_cats=("category", lambda c: "|".join(
            k for k in CATEGORY_ORDER if k in set(c))),
        event_types=("event_type", lambda t: "|".join(sorted(set(t)))),
        storm_severity=("severity", "max"),
        storm_gust_mph=("gust_mph", "max"),
        n_reports=("event_type", "size"),
    ).reset_index(drop=True)
    windows["storm_category"] = windows["event_cats"].str.split("|").str[0]
    local = windows["begin_utc"].dt.tz_convert("America/New_York")
    windows["storm_label"] = local.dt.strftime("%b%d_%Y_") + windows["storm_category"]
    return windows


def label_hours(demand: pd.DataFrame, windows: pd.DataFrame) -> pd.DataFrame:
    """Add storm columns to hourly demand. EIA stamps each hour at its end."""
    out = demand.copy()
    out["is_storm"] = 0
    out["storm_label"] = pd.Series(pd.NA, index=out.index, dtype="string")
    out["storm_category"] = pd.Series(pd.NA, index=out.index, dtype="string")
    out["storm_severity"] = 0
    out["storm_gust_mph"] = 0.0
    for flag in ("is_snow_storm", "is_cold_event", "is_wind_event"):
        out[flag] = 0
    hour_end = out["datetime_utc"]
    hour_start = hour_end - pd.Timedelta(hours=1)
    for w in windows.itertuples():
        hit = (hour_end > w.begin_utc) & (hour_start < w.end_utc)
        cats = w.event_cats.split("|")
        out.loc[hit, "is_storm"] = 1
        out.loc[hit, "storm_label"] = w.storm_label
        out.loc[hit, "storm_category"] = w.storm_category
        out.loc[hit, "storm_severity"] = w.storm_severity
        out.loc[hit, "storm_gust_mph"] = 0.0 if pd.isna(w.storm_gust_mph) else w.storm_gust_mph
        out.loc[hit, "is_snow_storm"] = int("Snow" in cats)
        out.loc[hit, "is_cold_event"] = int("Cold" in cats)
        out.loc[hit, "is_wind_event"] = int("Wind" in cats)
    return out


def main() -> None:
    demand = pd.read_csv(DATA / "ma_total_hourly.csv", parse_dates=["datetime_utc"])
    years = range(pd.Timestamp(START_UTC).year, pd.Timestamp(END_UTC).year + 1)
    raw = fetch_events(years)
    events = select_events(raw)
    windows = merge_windows(events)
    labelled = label_hours(demand, windows)

    fmt = "%Y-%m-%dT%H:%M:%SZ"
    windows.to_csv(DATA / "ma_storm_windows.csv", index=False, date_format=fmt)
    labelled.to_csv(DATA / "ma_demand_with_storms.csv", index=False, date_format=fmt)
    print(f"Storms: {len(events)} reports joined into {len(windows)} windows, "
          f"{labelled['is_storm'].sum():,} storm hours")
    # NOAA publishes about three months late, so show how far the labels really reach.
    print(f"Last storm window ends {windows['end_utc'].max()}")
    print(windows["storm_category"].value_counts().to_string())


if __name__ == "__main__":
    main()
