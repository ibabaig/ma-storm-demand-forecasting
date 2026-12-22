"""Checks on the improved models, using made-up data instead of downloads."""
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "models"))

from improved import hourly_bayes as hb  # noqa: E402
from improved.data import add_calendar  # noqa: E402
from improved.evaluate import score  # noqa: E402


@pytest.fixture
def made_up():
    rng = np.random.default_rng(1)
    idx = pd.date_range("2024-01-01 05:00", periods=24 * 60, freq="h", tz="UTC")
    h = pd.DataFrame({"demand_mwh": 6000 + 500 * rng.standard_normal(len(idx))}, index=idx)
    h["local"] = h.index.tz_convert("America/New_York")
    h["date"] = h["local"].dt.tz_localize(None).dt.normalize()
    h["hour"] = h["local"].dt.hour
    days = pd.date_range("2024-01-01", periods=61, freq="D")
    d = pd.DataFrame({"demand_mwh": 1.0, "tmax": 40 + rng.normal(0, 8, 61), "snow_in": 0.0,
                      "rain_in": 0.1, "wind_mph": 10.0, "severe": 0}, index=days)
    d["tmin"] = d["tmax"] - 15
    d["tmean"] = d["tmax"] - 7.5
    return h, d.join(add_calendar(days))


def test_inputs_for_a_day_do_not_use_that_days_demand(made_up):
    h, d = made_up
    day = pd.Timestamp("2024-02-10")
    before = hb.hourly_frame(h, d)
    changed = h.copy()
    changed.loc[changed["date"] >= day, "demand_mwh"] *= 3
    after = hb.hourly_frame(changed, d)
    stats = hb.design_improved(before)[1]
    a = hb.design_improved(before[before["date"] == day], stats)[0]
    b = hb.design_improved(after[after["date"] == day], stats)[0]
    pd.testing.assert_frame_equal(a, b)


def test_scaling_uses_training_statistics(made_up):
    f = hb.hourly_frame(*made_up)
    _, stats = hb.design_improved(f, block_lags=False)
    high = f.assign(lag24=f["lag24"] + 1)
    moved = (hb.design_improved(high, stats, block_lags=False)[0]["lag24"]
             - hb.design_improved(f, stats, block_lags=False)[0]["lag24"])
    # A uniformly higher period must look higher; the original mistake hid this.
    assert np.allclose(moved, 1 / stats[1]["lag24"])


def test_gibbs_recovers_known_values():
    rng = np.random.default_rng(0)
    X = pd.DataFrame({"a": np.ones(4000), "b": rng.standard_normal(4000)})
    g = np.arange(4000) % 2
    sd = np.array([0.05, 0.20])
    y = 0.3 * X["b"] + rng.standard_normal(4000) * sd[g] + 8
    post, _ = hb.gibbs(X, y, g, 2, draws=300, burn=100, chains=2)
    w, s2 = post.flat()
    assert w[:, 1].mean() == pytest.approx(0.3, abs=0.01)
    assert np.sqrt(s2.mean(0)) == pytest.approx(sd, rel=0.08)
    assert hb.rhat(post.w).max() < 1.05


def test_score_measures_error_bias_and_coverage():
    s = score([100, 200], [110, 180], [90, 185], [120, 190])
    assert s["MAPE_pct"] == pytest.approx(10)
    assert s["bias_pct"] == pytest.approx(-10 / 300 * 100)
    assert s["cover90_pct"] == 50
    assert s["winkler90_MWh"] == pytest.approx((30 + 5 + 20 * 10) / 2)
