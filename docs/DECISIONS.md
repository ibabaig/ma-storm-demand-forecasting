# Model decisions and the reasons for them

Each entry gives the choice, the reason, the evidence and the limits. The original project explained few of its choices, so every entry says where its reason comes from:

- **Stated:** written in the original code or README, or in this repository's code.
- **Inferred:** a common reason for this choice. The original authors did not record it, and it may not be theirs.
- **Not recorded:** no reason was found.

This file covers the data, the storm labels and the corrected original model. The 24 decisions behind the improved hourly and daily models are in [MODEL_DECISIONS.md](MODEL_DECISIONS.md).

Where the improved models chose differently, the entry says so under **Since improved**.

| # | Decision | From | Reason |
|---|---|---|---|
| D1 | Massachusetts, January 2025 to March 2026 | Original | Not recorded |
| D2 | Hourly demand for the whole state | Original | Inferred |
| D3 | Drop zeros, require all three zones, stop on gaps | Both | Stated |
| D4 | Winter storm types only | New | Stated |
| D5 | Join reports less than 6 hours apart | New | Stated |
| D6 | Severity from 1 to 3 | New | Stated |
| D7 | Count an hour if any part is in a storm | New | Stated |
| D8 | Demand 24 and 168 hours ago | Original | Stated in part |
| D9 | Hour of day and weekend | Original | Inferred |
| D10 | Storm type, severity and gust | Original | Inferred |
| D11 | Bayesian regression | Original | Stated |
| D12 | Predict the logarithm of demand | Original | Inferred |
| D13 | Priors | Original | Not recorded |
| D14 | 5,000 draws, first 1,000 dropped | Original | Stated in part |
| D15 | Train to November 2025, test after | Original | Inferred |
| D16 | Scale with the training average | New | Stated |
| D17 | Compare with "repeat yesterday" and report average miss | New | Stated |

## Data

### D1. Massachusetts, January 2025 to March 2026
- **Reason:** not recorded. The original's first time-series script covered 2021 to 2025 and was later moved to 2025 onward, with the message "Update date range". This repository keeps the same period so results can be compared.
- **Limits:** training includes only one part-winter, January to March 2025. Demand is available from 2018, so a longer period is possible.
- **Since improved:** the new models train on three years.

### D2. Hourly demand for the whole state
- **Reason:** inferred. Storm effects and daily peaks happen within a day, and daily totals would hide them.
- **Limits:** a statewide total can hide a local effect, such as an outage in one zone.

### D3. Drop zeros, require all three zones, stop on gaps
- **Reason:** stated. A whole zone never uses zero electricity, so a zero is a reporting fault. A total missing a zone would look like a sudden drop. The model looks back by counting rows, so a missing hour would shift every later comparison.
- **Evidence:** all 10,681 hours pass, with no gaps.

## Storm labels

The original labelling script was not saved. These rules are a rebuild, not a copy.

### D4. Winter storm types only
- **Choice:** snow, ice, cold and wind events on land in Massachusetts.
- **Alternative:** the original also counted summer events such as heat waves and thunderstorms.
- **Reason:** stated. The question is about winter storms. A heat wave in June 2025 set the year's highest demand, which taught the model that "storms" go with much higher demand.
- **Evidence:** in a simplified check of the same model (least squares), counting summer events makes winter storm forecasts 641 MWh too high, with an 11.6% error. With winter types only, they are 105 MWh too high, with a 6.4% error. See `results/storm_types_check.csv`.
- **Limits:** wind events count all year, so training includes a few from May and June.

### D5. Join reports less than 6 hours apart
- **Reason:** stated. Each county reports the same storm separately.
- **Evidence:** 185 reports become 39 windows.
- **Limits:** 6 hours is a judgement. Other gaps have not been compared.

### D6. Severity from 1 to 3
- **Choice:** 1 for advisory level, 2 for warning level, 3 for the most extreme types: blizzard, ice storm and extreme cold.
- **Reason:** stated. It follows the order of National Weather Service products. The original's ranking is unknown.
- **Limits:** it treats the step from 1 to 2 as equal to the step from 2 to 3. A window takes its most severe report, even if that covered one county.

### D7. Count an hour if any part is in a storm
- **Reason:** stated. Demand is only known by the hour, and this keeps short storms that never fill a whole hour. It adds at most part of an hour at each end of a storm.
- **Detail:** NOAA times are in Eastern Standard Time all year and are converted to UTC. EIA stamps each hour at its end, and the code allows for that.
- **Limits:** every hour in a window gets all of that window's types, even if they happened at different times.

## Storm model

### D8. Demand 24 and 168 hours ago
- **Reason:** stated in part. Both are known a full day ahead. **Inferred:** demand resembles the same hour yesterday and the same hour last week.
- **Evidence:** both effects are clearly above zero, at 0.135 and 0.036.
- **Limits:** when demand changes quickly, as at the start of a storm, yesterday is a poor guide.

### D9. Hour of day and weekend
- **Reason:** inferred. Demand follows daily routines. Giving each hour its own effect lets the daily shape take any form.
- **Evidence:** weekends are about 4% lower.
- **Limits:** holidays count as ordinary days, and the test period includes Christmas and New Year.
- **Since improved:** the new models include holidays and Christmas week.

### D10. Storm type, severity and gust
- **Reason:** inferred. The project asks about storms, so the model needs to know when they happen.
- **Evidence:** cold and severity have clear effects. Snow, wind and gust do not.
- **Limits:** the inputs overlap, come from reports written after the storm, and do not include temperature. The model does not beat "repeat yesterday" in storm hours, so these inputs have not yet proved their worth.
- **Since improved:** the new models use measured temperature, snow and wind instead of storm labels.

### D11. Bayesian regression
- **Reason:** stated in the original README: "to quantify uncertainty in forecasts and provide probabilistic predictions".
- **Evidence:** the 90% range covers 96% of test hours. With the original scaling it covered 66%.
- **Limits:** every hour gets the same percentage uncertainty, storm or not.
- **Since improved:** the hourly model has a separate range for each hour of the day, but covers too few hours in storms.

### D12. Predict the logarithm of demand
- **Reason:** inferred. Misses tend to grow with demand, and logarithms put them in percentage terms. Forecasts cannot go negative.

### D13. Priors
- **Choice:** kept from the original. Yesterday 0.5, last week 0.3, cold and snow 0.05, the other effects 0, all with wide uncertainty.
- **Reason:** not recorded, beyond a comment calling them "informative means" for "key predictors". This repository leaves them alone so that the scaling fix is the only change to the model itself.
- **Limits:** 0.5 is out of scale. It says that a one-step rise in yesterday's demand (one standard deviation) raises today's by about 65%, while the data say about 14%.
- **Why it probably matters little:** the priors are wide and there are 7,848 training hours. This has not been tested.
- **Since improved:** the new model uses weak priors centred on zero.

### D14. 5,000 draws, first 1,000 dropped
- **What it means:** the method, Gibbs sampling, draws thousands of plausible answers one after another. Early ones are dropped as warm-up.
- **Reason:** stated for dropping early draws. The numbers are not explained.
- **Evidence:** the first and second halves have a similar spread for every main effect (`settled` in `results/coefficients.csv`).
- **Limits:** this is one chain. Several chains from different starting points would be a stronger check.
- **Since improved:** the new model runs four chains, and they agree.

### D15. Train to November 2025, test after
- **Reason:** inferred. Testing on later dates copies real forecasting. A random split would let the model see the hours either side of each test hour.
- **Limits:** one test winter. Choosing between models by their score on it would also make the winner look better than it is, so new models should be chosen on earlier winters.
- **Since improved:** the new models were chosen on winters 2023-24 and 2024-25.

### D16. Scale with the training average
- **Choice:** the average and spread of each input are learned from training data and reused for the test.
- **Alternative:** the original scaled the test data by its own average.
- **Reason:** stated. Winter demand is higher than the training average. Scaling winter by itself makes it look ordinary, so forecasts come out too low. It also uses the average of the whole test winter, which nobody would know in advance.
- **Evidence:** same model and labels, only the scaling differs. Error falls from 11.4% to 5.6%, and the average miss from 724 to 58 MWh too low.

### D17. Compare with "repeat yesterday" and report average miss
- **Reason:** stated. The model is only useful if it beats a rule that needs no model. The average miss shows whether forecasts lean high or low, which would have exposed the original problem.
- **Evidence:** the model wins across all hours (5.6% against 6.2%) and ties in storm hours (6.4% each).

## Open questions for the original authors

1. How was storm severity ranked?
2. Were other SARIMA settings tried?
3. Where did the prior values come from?
4. Why did the study period move from 2021 to 2025?
