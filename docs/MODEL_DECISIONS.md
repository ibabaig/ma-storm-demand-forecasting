# Improved models: what was chosen and why

Two models forecast statewide Massachusetts demand one day ahead:

- **Daily model** (`models/improved/daily_sarimax.py`): a SARIMA time-series model with weather added.
- **Hourly model** (`models/improved/hourly_bayes.py`): a Bayesian regression that gives a forecast and a 90% range for each hour.

Run both with `python models/run_improved_models.py` (about 3 minutes on four cores). Every number below is in [`results/improved_models/`](../results/improved_models), in `hourly_scores.csv` or `daily_scores.csv`.

## Results on winter 2025-26

This winter (1 December 2025 to 22 March 2026) was not used to make any choice. Error is the mean absolute percentage error.

| Hourly model | All hours | NOAA storm hours (400) | 90% range covers, all hours | 90% range covers, storm hours |
|---|---|---|---|---|
| Repeat yesterday | 6.2% | 6.4% | | |
| Original inputs, scaling fixed (Python rebuild) | 5.7% | 6.7% | 95% | 94% |
| **Improved, actual weather** | **3.4%** | **3.8%** | 88% | 86% |
| **Improved, simulated weather forecast** | **4.0%** | **4.6%** | 83% | 77% |

| Daily model | All days (112) | Severe-weather days (24) |
|---|---|---|
| Repeat yesterday | 4.9% | 4.7% |
| Original SARIMA settings | 4.6% | 4.3% |
| **Improved, actual weather** | **2.1%** | **2.5%** |
| **Improved, simulated weather forecast** | **2.8%** | **3.3%** |

"Actual weather" uses the weather that happened, so it is a best case. "Simulated weather forecast" is the fairer guide to live use (decision 5).

## What the models still do badly

- **Heavy snow.** On the five days with 4 inches or more, the hourly error is 5.9%, no better than repeating yesterday (5.8%). Forecasts run 4.5% too high and the range covers 73% of hours, not 90%. With a simulated weather forecast the error is 7.0%, worse than repeating yesterday. The daily model is also worse on these days: 4.0% with actual weather and 4.8% with a simulated forecast, against 3.5%. The two worst snow days were 26 January and 23 February 2026.
- **Ranges are too narrow in storms**, and more so when the weather itself is a forecast.
- **Extreme cold** is forecast about 4% too high.
- Five snow days and ten extreme-cold days are too few to be precise about either.

## Data and evaluation

**1. Train on more than one winter.** The original had 11 months, with only part of one winter. EIA data goes back to July 2018.
*Tried:* 2, 3 and all years. *Evidence:* average interval score (lower is better) on the two validation winters: 1,031, 1,027 and 1,051.
*Chosen:* 3 years. The differences are small. On the test winter, all years did better in storm hours (3.2% against 3.8%). We did not switch, because choosing on the test winter would make its score unfair, but it is the first thing to try next.

**2. Choose on two earlier winters, then test once.** Every option was compared on winters 2023-24 and 2024-25. Each time, the model was trained only on earlier dates. The test winter was scored after the choices were fixed. Later reruns changed the scoring labels and removed duplicate inputs, not the choices.

**3. Always compare with simple rules.** "Same as yesterday" and "same as last week" need no model. A model that cannot beat them is not useful.

**4. Judge ranges as well as errors.** The main measure is the Winkler interval score. It rewards narrow ranges and penalises values that fall outside, so a model cannot win by giving very wide ranges.

**5. Show the effect of not knowing the weather.** A forecaster at midnight has a weather forecast, not the actual weather. We add random errors to the day's weather: 3°F on temperature and about 50% on snow, rain and wind, repeated 20 times. These sizes are assumptions, not measured forecast errors.
*Evidence:* with no information about the day's weather, the hourly error is 4.8%.

**6. Weather from Boston and Worcester airports.** NOAA daily records, averaged over the two. They are complete for the whole period and cover the coast and the interior. *Limit:* they are daily, so the model does not know at what hour a storm arrived.

**7. Severe-weather days are defined by measurements:** 4 inches of snow or a 50 mph gust at either airport, or a mean temperature of 15°F or lower. The limits were set before scoring. These labels and NOAA's storm labels are used only for scoring. The improved models never use them, because they are not known in advance.

**8. Count each hour from its start.** EIA labels an hour by when it ends. Without a shift, the hour from 11 PM to midnight is counted in the next day.

## Hourly Bayesian model

Each step adds to the one before. Figures are averages over the two validation winters.

| Step | Error | Interval score |
|---|---|---|
| Original inputs, scaling mistake | 8.5% | 3,642 |
| Scaling fixed | 5.3% | 2,378 |
| 3 years of training | 5.1% | 1,842 |
| Day types and recent level | 4.2% | 1,642 |
| Temperature, snow and wind | 3.2% | 1,266 |
| Deep cold, dull days and season | 3.0% | 1,089 |
| Lag effect by time of day | 2.9% | 1,079 |
| Separate range for each hour | 2.9% | 1,027 |

**9. Keep Bayesian regression.** It gives a range as well as a forecast, and every input has a readable effect.
*Tried:* gradient boosting on similar inputs. *Evidence:* its error was slightly lower (2.8% against 2.9%), but its 90% ranges covered only 75% of hours, and it is harder to explain.

**10. Scale with training averages only.** This is the fix for the original mistake. A test in `tests/test_improved_models.py` guards it.

**11. Describe the change of day type.** "Same hour yesterday" misleads on Mondays, Saturdays and holidays. The model has a separate daily shape for each pair of yesterday and today: work day or day off. Christmas week has its own effect.

**12. Add the recent level.** If last evening ran above the evening before, today usually does too. This is known at midnight.

**13. Use temperature instead of storm labels.** Heating and cooling drive demand. Today's, yesterday's and last week's temperatures are all included, because the demand lags carry the older weather with them.

**14. Let deep cold count for more.** A squared heating term lets each extra degree matter more when it is very cold.

**15. Include rain and the day's temperature swing.** Both are stand-ins for cloud. The likely reason they help is rooftop solar, which lowers grid demand on clear days. The data support this: rain raises demand most from 8 AM to 4 PM and hardly at all in the evening.

**16. Let weather and lag effects vary by four-hour block.** Heating matters differently at 4 AM and 6 PM. Six blocks capture this with far fewer inputs than 24 separate hours.

**17. Give each hour its own uncertainty.** Typical error is about 3% overnight and 6% around midday.
*Tried:* a second set for severe days. *Evidence:* no gain on validation (1,033 against 1,027), so the simpler version stayed.

**18. Weak priors, centred on zero.** The original priors were on the wrong scale. With 26,000 training hours the data dominate. The outputs are saved in `hourly_coefficients_*.csv`.

**19. Four chains and an R-hat check.** The original ran one chain. Four chains from different starting points agree: the worst R-hat is 1.003, where 1.00 is ideal.

## Daily time-series model

| Version | Error (validation) | Interval score |
|---|---|---|
| Repeat yesterday | 4.3% | |
| Original SARIMA settings | 3.8% | 43,158 |
| 3 years, logarithm, holidays | 3.8% | 32,809 |
| **Weather added** | **1.8%** | **15,395** |

**20. Forecast the whole state.** The original used one of the three zones, so its two models could not be compared.

**21. Test it on unseen days.** The original was fitted to all its data and had no accuracy figure. Here the settings are frozen before each winter, and each day is forecast using demand up to the day before.

**22. Settings (1,1,1)(0,1,1,7).** One recent value, one recent error, and a weekly pattern that adapts over time.
*Tried:* three alternatives, including the original (1,1,1)(1,1,1,7). *Evidence:* all score between 15,342 and 15,808, so the choice hardly matters. This one has fewer settings than the original and converges reliably.
*Limit:* the weekly term sits near its boundary (-0.99), which means the weekly pattern is almost fixed.

**23. Add weather and holidays.** This is where nearly all the improvement comes from; the time-series settings alone add almost nothing.

**24. Use the logarithm of demand.** Effects read as percentages and forecasts cannot be negative.

## Next steps, in order of likely value

1. Use hourly weather, so the model knows when a storm arrives.
2. Train on all years, and check the choice on winter 2026-27.
3. Widen the ranges for storms and for weather-forecast error.
4. Replace the simulated weather errors with archived forecasts.
