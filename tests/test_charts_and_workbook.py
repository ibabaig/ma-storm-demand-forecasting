"""Checks for the mistakes found in the original charts, and workbook integrity."""
import re
import sys
import zipfile
from pathlib import Path
from xml.etree import ElementTree

import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "charts"), str(ROOT / "tableau")]
import build_workbook  # noqa: E402
import make_charts  # noqa: E402
import prepare_data  # noqa: E402


@pytest.fixture(scope="module")
def tables(tmp_path_factory):
    out = tmp_path_factory.mktemp("tables")
    prepare_data.main(["--out", str(out)])
    return out


@pytest.fixture(scope="module")
def hourly(tables):
    return pd.read_csv(tables / "hourly.csv", parse_dates=["datetime_et", "date_et"])


def test_all_24_hours_and_only_whole_days(hourly):
    assert hourly["hour_et"].nunique() == 24
    assert hourly.groupby("date_et").size().min() >= 23


def test_dates_without_hours_are_rejected():
    hours = pd.DataFrame({"datetime_utc": pd.date_range("2025-01-01", periods=60, tz="UTC"), "demand_mwh": 1.0})
    with pytest.raises(ValueError, match="24 local hours"):
        prepare_data.add_calendar(hours)


def test_charts_use_the_same_storm_hours_as_the_model(hourly):
    source = pd.read_csv(ROOT / "data/ma_demand_with_storms.csv", parse_dates=["datetime_utc"])
    source["datetime_et"] = source["datetime_utc"].dt.tz_convert("America/New_York").dt.tz_localize(None)
    kept = source[source["datetime_et"].dt.normalize().isin(hourly["date_et"])]
    assert hourly["is_storm"].sum() == kept["is_storm"].sum()


def test_similar_days_use_only_nearby_storm_free_hours(hourly):
    row = hourly[hourly["is_storm"] & hourly["similar_mwh"].notna()].iloc[50]
    near = hourly[~hourly["is_storm"] & (hourly["hour_et"] == row["hour_et"])
                  & (hourly["is_weekend"] == row["is_weekend"])
                  & ((hourly["date_et"] - row["date_et"]).abs() <= pd.Timedelta(days=14))]
    assert row["similar_mwh"] == pytest.approx(near["demand_mwh"].mean())


def test_workbook_fields_and_files_resolve(tables, tmp_path):
    out = tmp_path / "x.twbx"
    root = ElementTree.fromstring(build_workbook.build(tables, out))
    files = set(zipfile.ZipFile(out).namelist())
    assert {c.get("dbname") for c in root.iter("connection") if c.get("dbname")} <= files
    sheets = {s.get("name") for s in root.find("worksheets")}
    assert {z.get("name") for z in root.iter("zone") if z.get("name")} == sheets
    for sheet in root.find("worksheets"):
        known = {i.get("name") for i in sheet.iter("column-instance")}
        text = ElementTree.tostring(sheet, encoding="unicode")
        assert set(re.findall(r"\[federated\.\w+\]\.(\[[^\]]+\])", text)) <= known


def test_every_chart_draws(tables, tmp_path):
    make_charts.main(["--data", str(tables), "--out", str(tmp_path)])
    assert len(list(tmp_path.glob("0*.png"))) == 6
