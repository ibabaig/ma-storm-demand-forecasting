"""Checks on the data steps, using a few hand-written rows instead of downloads."""
import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "pipeline"))

from build_storms import label_hours, merge_windows, select_events  # noqa: E402
from fetch_demand import clean_zones, state_total  # noqa: E402


def noaa(rows):
    cols = ["STATE", "EVENT_TYPE", "BEGIN_DATE_TIME", "END_DATE_TIME",
            "CZ_TIMEZONE", "MAGNITUDE"]
    return pd.DataFrame(rows, columns=cols)


def test_storm_windows_are_selected_converted_and_merged():
    events = select_events(noaa([
        ["MASSACHUSETTS", "High Wind", "02-DEC-25 05:00:00", "02-DEC-25 08:00:00", "EST-5", 50],
        ["MASSACHUSETTS", "Heavy Snow", "02-DEC-25 07:00:00", "02-DEC-25 12:00:00", "EST-5", None],
        ["MASSACHUSETTS", "Winter Weather", "10-DEC-25 01:00:00", "10-DEC-25 04:00:00", "EST-5", None],
        ["MASSACHUSETTS", "Excessive Heat", "22-JUN-25 12:00:00", "25-JUN-25 18:00:00", "EST-5", None],
        ["MAINE", "Blizzard", "05-DEC-25 00:00:00", "06-DEC-25 00:00:00", "EST-5", None],
    ]))
    windows = merge_windows(events)
    assert list(windows["storm_label"]) == ["Dec02_2025_Snow", "Dec10_2025_Snow"]
    first = windows.iloc[0]
    assert first["begin_utc"] == pd.Timestamp("2025-12-02 10:00", tz="UTC")
    assert first["end_utc"] == pd.Timestamp("2025-12-02 17:00", tz="UTC")
    assert first["event_cats"] == "Snow|Wind"
    assert first["storm_severity"] == 2
    assert round(first["storm_gust_mph"], 1) == 57.5
    assert pd.isna(windows.iloc[1]["storm_gust_mph"])


def test_long_event_is_not_split_by_a_short_one_inside_it():
    windows = merge_windows(select_events(noaa([
        ["MASSACHUSETTS", "Winter Storm", "01-DEC-25 00:00:00", "03-DEC-25 00:00:00", "EST-5", None],
        ["MASSACHUSETTS", "Strong Wind", "01-DEC-25 02:00:00", "01-DEC-25 03:00:00", "EST-5", 40],
        ["MASSACHUSETTS", "Winter Weather", "02-DEC-25 12:00:00", "02-DEC-25 15:00:00", "EST-5", None],
    ])))
    assert len(windows) == 1


def test_hours_are_labelled_by_the_hour_they_end():
    windows = merge_windows(select_events(noaa([
        ["MASSACHUSETTS", "Winter Storm", "02-DEC-25 05:30:00", "02-DEC-25 07:00:00", "EST-5", None],
    ])))
    hours = pd.date_range("2025-12-02 09:00", periods=6, freq="h", tz="UTC")
    out = label_hours(pd.DataFrame({"datetime_utc": hours, "demand_mwh": 1.0}), windows)
    # 10:30 to 12:00 UTC touches the hours ending 11:00 and 12:00.
    assert out["is_storm"].tolist() == [0, 0, 1, 1, 0, 0]
    assert out["is_snow_storm"].tolist() == [0, 0, 1, 1, 0, 0]


def test_state_total_needs_all_three_zones():
    hours = pd.to_datetime(["2025-06-01 00:00", "2025-06-01 01:00"])
    raw = pd.DataFrame([
        (h, z, 0 if (i == 1 and z == "4008") else 100)
        for i, h in enumerate(hours) for z in ("4006", "4007", "4008")
    ], columns=["datetime_utc", "balancing_authority_subregion_code_eia",
                "demand_reported_mwh"])
    total = state_total(clean_zones(raw))
    assert total["demand_mwh"].tolist() == [300]
