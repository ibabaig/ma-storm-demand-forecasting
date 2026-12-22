# Forecasting Massachusetts electricity demand in winter storms

This project forecasts hourly electricity demand for Massachusetts one day ahead, with a range that shows how sure the forecast is, and checks how well it holds up during winter storms.

It builds on [ML2Project](https://github.com/rjoh10/ML2Project), a DS 4420 course project by Iba Baig and Rhea Johnson.

## Main result

Tested on 2,665 hours from December 2025 to March 2026, which the model never saw in training:

| Method | Error, all hours | Error, storm hours | Average miss, storm hours | 90% range covers, storm hours |
|---|---|---|---|---|
| Original scaling | 11.4% | 11.5% | -762 MWh | 65% |
| **Corrected scaling** | 5.6% | 6.4% | +104 MWh | 96% |
| Repeat yesterday's demand | 6.2% | 6.4% | -125 MWh | not applicable |

The corrected model halves the original's error and no longer runs low in storms. In storm hours it is only level with simply repeating yesterday's demand, which the improved models below address by adding temperature.

Error is the mean absolute percentage error. "Average miss" is forecast minus actual, so a negative number means the forecasts were too low. Full tables are in [`results/`](results).

### Improved models

Two further models add temperature, holidays and three years of training data. On the same winter:

| Hourly model | Error, all hours | Error, storm hours |
|---|---|---|
| Improved, using the weather that happened | 3.4% | 3.8% |
| Improved, using a simulated weather forecast | 4.0% | 4.6% |
| Repeat yesterday's demand | 6.2% | 6.4% |

The biggest remaining weakness is heavy snow, where both improved models do no better than repeating yesterday, and do worse when the weather is itself a forecast. [`docs/MODEL_DECISIONS.md`](docs/MODEL_DECISIONS.md) gives the reason for each choice, the daily model's results and the limits.

## What was wrong

**The scaling mistake.** The model describes yesterday's and last week's demand as "above or below average". The original worked out that average separately for the test winter, so a cold, high-demand winter looked ordinary and forecasts came out too low. The average now comes from the training data only.

**Storm labels that included summer.** The original counted heat waves and thunderstorms as storms. A June heat wave with record demand taught the model that severe "storms" use far more power. With the scaling fixed, that alone pushed winter storm forecasts about 640 MWh too high (see [`checks/storm_types_check.py`](checks/storm_types_check.py)). Storms are now snow, ice, cold and wind events only.

**Storms missing after 1 January 2026.** The original labels stop there, most likely because NOAA had not yet published later events. The labels now cover the whole test period, including the January and February 2026 snowstorms.

## Run it

You need Python 3.10 or newer and R 4.1 or newer. No API key is needed.

```bash
pip install -r requirements.txt
Rscript install_packages.R
python run_all.py
```

The first run downloads about 40 MB. To run the tests: `python -m pytest`.

## How it fits together

| Step | File | Writes |
|---|---|---|
| 1. Download hourly demand | `pipeline/fetch_demand.py` | `data/ma_total_hourly.csv`, `data/ma_subregion_clean.csv` |
| 2. Label storm hours | `pipeline/build_storms.py` | `data/ma_storm_windows.csv`, `data/ma_demand_with_storms.csv` |
| 3. Fit and test the storm model | `models/bayesian_storm_model.R` | `data/ma_test_predictions.csv`, `results/`, `plots/` |
| 4. Check the choice of storm types | `checks/storm_types_check.py` | `results/storm_types_check.csv` |
| 5. Fit and score the improved models | `models/run_improved_models.py` | `results/improved_models/` |
| 6. Prepare chart data | `charts/prepare_data.py` | `tableau/data/` |
| 7. Draw charts | `charts/make_charts.py` | `plots/01` to `plots/06` |
| 8. Build the Tableau workbook | `tableau/build_workbook.py` | `tableau/ma_storm_demand.twbx` |

[`docs/CHARTS.md`](docs/CHARTS.md) explains what each chart shows, why it was designed that way, and what it corrects.

## Limits

- The final test covers one winter. The improved models were also scored on two earlier winters, but those were used to choose them.
- Storm details come from NOAA's reports, written after each storm. A live forecast would need weather forecasts instead, so storm-hour accuracy here is a best case.
- The original script that labelled storms was not saved. The labelling here is a documented rebuild, so storm-hour counts differ from the original's.

## Data sources

- Demand: U.S. Energy Information Administration, EIA-930, republished by [Catalyst Cooperative's PUDL project](https://catalyst.coop/pudl/).
- Storms: [NOAA Storm Events Database](https://www.ncei.noaa.gov/stormevents/).
