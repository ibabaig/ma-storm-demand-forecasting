# How this project works, from data to findings

This guide follows the data from download to forecast. The reason for each choice is in two places:

- [DECISIONS.md](DECISIONS.md): the data, storm labels and corrected original model, referenced here as D1, D2 and so on.
- [MODEL_DECISIONS.md](MODEL_DECISIONS.md): the improved models.

The charts and the Tableau workbook are explained in [CHARTS.md](CHARTS.md).

## The question

Can we forecast Massachusetts electricity demand a day ahead during winter storms, and say how sure we are?

## What we found

All models were tested on winter 2025-26, December to March, which none of them saw in training. NOAA storm reports cover 400 of those hours, in 16 storm windows.

| Hourly forecast | Error, all hours | Error, storm hours | 90% range covers, storm hours |
|---|---|---|---|
| Original scaling | 11.4% | 11.5% | 65% |
| Original model, scaling corrected | 5.6% | 6.4% | 96% |
| Repeat yesterday's demand | 6.2% | 6.4% | not applicable |
| Improved model, using the weather that happened | 3.4% | 3.8% | 86% |
| **Improved model, using a simulated weather forecast** | **4.0%** | **4.6%** | **77%** |

- **The original forecasts ran low because of a scaling mistake.** Correcting it halved the error, but only tied with repeating yesterday's demand in storms.
- **Adding temperature and more winters of data made the model useful.** It beats repeating yesterday in storm hours overall, even when the weather is not known exactly.
- **Heavy snow is still unsolved.** On the five days with 4 inches or more, the improved model is no better than repeating yesterday (5.9% against 5.8%), and worse with a simulated weather forecast (7.0%). Its forecasts run too high.
- **The improved model is too sure of itself.** Its 90% range should cover 90% of hours, but covers fewer, above all in storms.

The simulated forecast row is the fairest guide to real use. It adds random errors to the actual weather, and the size of those errors is an assumption, not a measurement.

Sources: [`results/scaling_comparison.csv`](../results/scaling_comparison.csv) for the first three rows, [`results/improved_models/hourly_scores.csv`](../results/improved_models/hourly_scores.csv) for the last two. The two sets cover almost the same period: the improved models start and end at midnight Eastern time (2,687 hours), the others at midnight UTC (2,665 hours). The 400 storm hours are the same.

## The steps

`python run_all.py` runs these in order. Setup is in the [README](../README.md#run-it).

### 1. Get demand: `pipeline/fetch_demand.py`

Downloads hourly demand for the three Massachusetts zones, drops zero readings, and adds the zones together for each hour where all three reported (D1 to D3).

The result is 10,681 hours with no gaps, from 1 January 2025 to 22 March 2026. The highest is 12,272 MWh, on 24 June 2025. The yearly peak is a summer peak, not a storm.

### 2. Label storms: `pipeline/build_storms.py`

Reads NOAA's storm reports and marks each hour as storm or not (D4 to D7).

It joins 185 county reports into 39 storm windows covering 810 hours. Each window has a type, a severity from 1 to 3 and, for wind, the strongest gust.

One storm can be several types. The window of 6 to 9 February 2026 counts as snow, cold and wind for all 62 of its hours, so the type groups overlap and their counts do not add up to 400.

### 3. Corrected original model: `models/bayesian_storm_model.R`

Predicts each hour from demand at the same hour yesterday and last week, hour of day, weekend, and the storm labels (D8 to D10).

It is a Bayesian model. It starts with a rough belief about each effect, called a **prior**, then updates it using the training data. The result is a range of plausible values for each effect, which becomes a range around each forecast (D11 to D14).

It learns from January to November 2025 and is tested on the following winter (D15, D16).

### 4. Check the storm types: `checks/storm_types_check.py`

Shows what happens if summer events are counted as storms, as the original did (D4).

### 5. Improved models: `models/run_improved_models.py`

Two models, both for the whole state and one day ahead:

- **Hourly:** a Bayesian regression that adds temperature, snow, wind, holidays and the recent level of demand, trained on three years.
- **Daily:** a SARIMA time-series model, which predicts from recent days and a weekly pattern, with weather added. Its error is 2.1% with actual weather and 2.8% with a simulated forecast, against 4.9% for repeating yesterday. On the five heavy-snow days it does worse than repeating yesterday (4.0% against 3.5%).

Choices were made on two earlier winters and tested once on winter 2025-26. These models use measured weather, not NOAA's storm labels, because the labels are written after a storm. The labels are used only for scoring.

### 6 to 8. Charts and Tableau

- **6.** `charts/prepare_data.py` gathers the results into the tables the charts and dashboard use.
- **7.** `charts/make_charts.py` draws the charts.
- **8.** `tableau/build_workbook.py` builds the Tableau workbook, `tableau/ma_storm_demand.twbx`.

[CHARTS.md](CHARTS.md) gives the question each chart answers and the reason for its design.

### Where results go

Tables go to `results/`, with the "repeat yesterday" rule beside the models (D17). Charts go to `plots/`.

## Reading the corrected original model's effects

From [`results/coefficients.csv`](../results/coefficients.csv). The model predicts the logarithm of demand, so an effect of 0.05 is roughly 5%.

| Input | Effect | 95% range | Reading |
|---|---|---|---|
| Yesterday's demand | 0.135 | 0.132 to 0.138 | The strongest signal |
| Last week's demand | 0.036 | 0.033 to 0.039 | A smaller, separate signal |
| Weekend | -0.040 | -0.045 to -0.035 | About 4% lower |
| Cold event | 0.048 | 0.023 to 0.073 | About 5% higher, before severity |
| Severity | 0.012 | 0.007 to 0.017 | Higher in more severe storms |
| Snow | -0.006 | -0.028 to 0.015 | No clear effect |
| Wind | -0.003 | -0.093 to 0.086 | No clear effect |
| Gust | -0.011 | -0.029 to 0.008 | No clear effect |

The effects of yesterday's demand, last week's demand, severity and gust are per one standard deviation.

Type, severity and gust describe the same storm, so read them together. "No clear effect" for snow does not mean snow has no effect on demand. Yesterday's demand may also already reflect a storm that is under way.

## What changed from the original project

The original is [ML2Project](https://github.com/rjoh10/ML2Project) by Iba Baig and Rhea Johnson.

| Original | Problem | Now |
|---|---|---|
| Test data scaled by its own average | Hid the higher winter demand, so forecasts ran low | Training average used everywhere (D16) |
| Storms included heat waves and thunderstorms | Mixed summer demand into winter storm effects | Winter event types only (D4) |
| No storms labelled after about 1 January 2026 | Two major snowstorms were scored as normal hours | Labelled to March 2026 |
| Storm labelling script missing | Could not be rerun or checked | Rebuilt, with written rules (D4 to D7) |
| Three zone names wrong | Any zone chart would be mislabelled; the total was unaffected | Corrected |
| Accuracy reported without a baseline | No way to tell whether 11.4% was good | Compared with "repeat yesterday" (D17) |
| Paths to the authors' own computers, no package loading | Would not run elsewhere | One command runs everything |

**The two sets of storm results cannot be compared directly.** The original's 9.2% storm error covered 123 hours, all in December. The 11.5% above is the original scaling applied to the new labels, 400 hours over the whole winter.

The improved daily model replaces the original's `SARIMA.py`, which had no held-out test, covered one zone and marked one storm. `ARModel.py` was a proof of concept with a syntax error on line 29 and is not carried over.

## What the findings cannot claim

- **Cause.** The models show what goes with higher or lower demand, not what causes it. Storm outages, for example, can lower demand and are not in the data.
- **Live accuracy.** No model here was tested with real weather forecasts. The corrected original model also uses storm reports written afterwards.
- **Other winters.** The test covers one winter and 16 storm windows. Hours in the same storm are alike, so 400 hours hold much less evidence than the number suggests.

## Words used here

- **MWh:** megawatt-hours, the amount of electricity used.
- **Error:** mean absolute percentage error (MAPE), the average size of a miss as a percentage of actual demand.
- **Average miss:** forecast minus actual. It shows whether forecasts lean high or low.
- **90% range:** where the model expects actual demand to fall nine times out of ten.
- **Coverage:** how often it did. For a 90% range, the closer to 90%, the better.
- **Baseline:** a simple rule that a model must beat to be useful.
- **Standard deviation:** the typical distance from the average.
