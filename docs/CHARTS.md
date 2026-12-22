# Charts and Tableau workbook

## What was wrong in the original charts

| Original chart | Problem | What replaces it |
|---|---|---|
| `MA_storm_demand_by_category` | The subtitle says cold events drive the highest peaks. The peak is 12,272 MWh on Jun 24, 2025. The highest winter hour is 9,195 MWh, on Jan 25, 2026. | `01_demand_over_time`, coloured by season |
| `MA_03_hourly_profile` | Shows only 4 and 5 AM. Those are midnight UTC in Eastern time, so the hour was lost when dates were parsed. | `02_hourly_profile_by_season`. The code stops if any of the 24 hours is missing. |
| `MA_02`, `MA_storm_demand_by_category` | Compare storms with the whole year, which mixes the storm with the season. Overlapping shapes and similar blues are hard to read, and "Other" includes a summer heat wave. | `04_storm_vs_similar_days`, `05_storm_hourly_profile` |
| `MA_01`, `MA_storm_calendar` | No storms are shaded after about Jan 1, 2026, although the data runs to March. Those hours were scored as "non-storm". | Storm labels now cover the whole period, and the charts use the same labels as the model |
| `MA_06_posterior_histograms` | "Snow Storm Premium" was about -0.12 and "Cold Event Premium" about -0.03, so neither was a premium. Severity and gust are separate terms, so one coefficient is not the whole effect of a storm. | For the effect of storms, use `04_storm_vs_similar_days`. The histograms remain as a model check. |
| `MA_07_storm_hour_postpred` | One hour chosen from 2,665, with the legend covering the actual value. | `03_forecast_accuracy`, which covers every test hour |

## Why each chart looks the way it does

| Chart | Question | Choice and reason |
|---|---|---|
| 01 Demand over time | When is demand highest? | Highest hour of each day, because a year of hourly lines is a solid block. Colour is season. The axis starts at zero. |
| 02 Hourly profile | How does demand move through a day? | Lines for winter, summer, and spring and fall combined. The last is gray because it is context. |
| 03 Accuracy | Did the fix work, and is the model worth using? | Before and after the fix, beside a simple benchmark: repeating yesterday. Without it, a 6% error has no meaning. Range coverage sits alongside, because a small error with ranges that are too narrow is still a poor forecast. |
| 04 Storms and similar days | Does demand differ in storms? | Percent difference from the same hour on storm-free days within 14 days, weekdays with weekdays. This holds season and hour roughly fixed. Storm counts are shown because hours within one storm move together. |
| 05 Storm hourly profile | At which hours does it differ? | The same comparison, by hour. |
| 06 Forecast in the peak storm | What do misses look like when it matters? | The test-period storm with the highest demand, chosen by rule rather than by hand, with three days either side. |

Titles come from `charts/wording.py` and are worked out from the data, so a rerun changes the claim as well as the numbers.

## Limits

- A difference from similar days is an association. Storms often arrive with cold, and outages can lower demand.
- A storm window is named after one type (snow, then ice, cold, wind), so a cold spell inside a snowstorm counts as snow.
- Winter covers January and February 2025 and December 2025 to February 2026. Summer covers one year.

## Tableau

`tableau/ma_storm_demand.twbx` has four dashboards: Demand, Storms, Accuracy and Forecast. It holds its own data,
so it opens without the rest of the project. `tableau/build_workbook.py` generates it, so edit that script rather than
the workbook if the change should survive a rerun.

It uses the 2018.1 workbook format so that older versions can open it. The XML validates against Tableau's published
2026.1 schema. That checks the structure only, and the workbook has not been opened in Tableau yet.
