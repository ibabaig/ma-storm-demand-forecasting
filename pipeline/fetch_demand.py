"""Step 1: download hourly electricity demand for Massachusetts.

Source: EIA-930 hourly subregion demand, republished by Catalyst Cooperative's
PUDL project. PUDL needs no API key, so anyone can rerun this step.

Writes data/ma_subregion_clean.csv (one row per zone and hour) and
data/ma_total_hourly.csv (one row per hour, the three zones added together).
"""
from pathlib import Path

import pandas as pd
import requests

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data"
RAW = DATA / "raw" / "core_eia930__hourly_subregion_demand.parquet"
URL = (
    "https://s3.us-west-2.amazonaws.com/pudl.catalyst.coop/stable/"
    "core_eia930__hourly_subregion_demand.parquet"
)

# Same study period as the original project.
START_UTC = "2025-01-01 00:00"
END_UTC = "2026-03-22 00:00"

# ISO New England zones that make up Massachusetts, named as in EIA's code table.
MA_ZONES = {
    "4006": "Southeast Massachusetts",
    "4007": "Western/Central Massachusetts",
    "4008": "Northeast Massachusetts",
}


def download(url: str, path: Path) -> None:
    """Download to a temporary name first, so a broken download is never reused."""
    path.parent.mkdir(parents=True, exist_ok=True)
    partial = path.with_suffix(".part")
    with requests.get(url, stream=True, timeout=60) as resp:
        resp.raise_for_status()
        with open(partial, "wb") as f:
            for chunk in resp.iter_content(1 << 20):
                f.write(chunk)
    partial.replace(path)


def clean_zones(raw: pd.DataFrame) -> pd.DataFrame:
    """Keep the Massachusetts zones in the study period and drop zero readings.

    A whole zone never uses zero electricity, so a zero is a reporting fault.
    """
    df = pd.DataFrame({
        "datetime_utc": pd.to_datetime(raw["datetime_utc"], utc=True),
        "subba_code": raw["balancing_authority_subregion_code_eia"].astype(str),
        "demand_mwh": pd.to_numeric(raw["demand_reported_mwh"], errors="coerce"),
    })
    in_period = df["datetime_utc"].between(
        pd.Timestamp(START_UTC, tz="UTC"), pd.Timestamp(END_UTC, tz="UTC"))
    df = df[in_period & df["subba_code"].isin(MA_ZONES) & (df["demand_mwh"] > 0)].copy()
    df["zone_name"] = df["subba_code"].map(MA_ZONES)
    return df.sort_values(["subba_code", "datetime_utc"]).reset_index(drop=True)


def state_total(zones: pd.DataFrame) -> pd.DataFrame:
    """Add the zones together, keeping only hours where all three reported."""
    total = zones.groupby("datetime_utc", as_index=False).agg(
        demand_mwh=("demand_mwh", "sum"), n_zones=("demand_mwh", "count"))
    return total[total["n_zones"] == len(MA_ZONES)].reset_index(drop=True)


def main() -> None:
    if not RAW.exists():
        print("Downloading EIA-930 demand from PUDL...")
        download(URL, RAW)
    raw = pd.read_parquet(
        RAW, filters=[("balancing_authority_code_eia", "==", "ISNE")])
    zones = clean_zones(raw)
    total = state_total(zones)

    # The model looks back 24 and 168 rows, which is only right if no hour is missing.
    gaps = total["datetime_utc"].diff().dropna() != pd.Timedelta(hours=1)
    if gaps.any():
        raise ValueError(f"{gaps.sum()} gaps in hourly demand; the lags would be wrong")

    fmt = "%Y-%m-%dT%H:%M:%SZ"
    zones.to_csv(DATA / "ma_subregion_clean.csv", index=False, date_format=fmt)
    total.to_csv(DATA / "ma_total_hourly.csv", index=False, date_format=fmt)
    print(f"Demand: {len(total):,} hours, {total['datetime_utc'].min()} to "
          f"{total['datetime_utc'].max()}, peak {total['demand_mwh'].max():,.0f} MWh")


if __name__ == "__main__":
    main()
