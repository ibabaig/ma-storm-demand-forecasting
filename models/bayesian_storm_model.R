# Step 3: Bayesian regression that forecasts Massachusetts demand one day ahead.
# Adapted from model2.R in the original project by Iba Baig and Rhea Johnson.
#
# Main correction: the original standardised the test data with the test data's own
# mean and standard deviation. That told the model winter demand was "average", so
# its winter forecasts came out too low. Here the training mean and standard
# deviation are saved and used everywhere (see fit_scaler and make_X).
#
# Reads  data/ma_demand_with_storms.csv
# Writes data/ma_test_predictions.csv, results/*.csv and plots/*.png

suppressPackageStartupMessages({
  library(tidyverse)
  library(mvnfast)   # rmvn
  library(scales)    # comma
})
rinvgamma <- MCMCpack::rinvgamma  # not attached: MCMCpack loads MASS, which hides select()

# Work from the project folder whether run with Rscript or sourced from it.
script <- sub("^--file=", "", grep("^--file=", commandArgs(FALSE), value = TRUE))
if (length(script) == 1) setwd(file.path(dirname(normalizePath(script)), ".."))
for (folder in c("results", "plots")) dir.create(folder, showWarnings = FALSE)

set.seed(42)  # same random draws, and so the same results, on every run

# ---- Data and features --------------------------------------------------------

df <- read_csv("data/ma_demand_with_storms.csv", show_col_types = FALSE) %>%
  arrange(datetime_utc) %>%
  mutate(
    datetime_et   = with_tz(datetime_utc, "America/New_York"),
    hour_of_day   = hour(datetime_et),
    is_weekend    = as.integer(wday(datetime_et) %in% c(1, 7)),  # 1 = Sunday
    log_demand    = log(demand_mwh),
    # Same hour yesterday and last week. Both are known a full day ahead.
    demand_lag24  = lag(demand_mwh, 24),
    demand_lag168 = lag(demand_mwh, 168)
  )
stopifnot("hours are missing, so the lags would be wrong" =
            all(diff(as.numeric(df$datetime_utc)) == 3600))
df <- filter(df, !is.na(demand_lag168))

# Train on January to November 2025 and test on the following winter.
TRAIN_END <- as.POSIXct("2025-11-30 23:59:59", tz = "UTC")
train <- filter(df, datetime_utc <= TRAIN_END)
test  <- filter(df, datetime_utc >  TRAIN_END)
cat("Training hours:", nrow(train), " of which storm:", sum(train$is_storm), "\n")
cat("Test hours:    ", nrow(test),  " of which storm:", sum(test$is_storm), "\n")

# ---- Scaling and design matrix ------------------------------------------------

raw_inputs <- function(data) {
  cbind(
    lag24    = log(data$demand_lag24 + 1),
    lag168   = log(data$demand_lag168 + 1),
    gust     = data$storm_gust_mph,
    severity = data$storm_severity
  )
}

# Mean and standard deviation of each input, to be learned from training data only.
fit_scaler <- function(data) {
  inputs  <- raw_inputs(data)
  spreads <- apply(inputs, 2, sd)
  spreads[spreads == 0] <- 1  # an input that never changes stays at zero, not NaN
  list(mean = colMeans(inputs), sd = spreads)
}

make_X <- function(data, scaler) {
  hours <- model.matrix(~ factor(data$hour_of_day, levels = 0:23))[, -1]
  colnames(hours) <- paste0("hr", 1:23)
  cbind(
    bias = 1,
    scale(raw_inputs(data), center = scaler$mean, scale = scaler$sd),
    is_snow    = data$is_snow_storm,
    is_cold    = data$is_cold_event,
    is_wind    = data$is_wind_event,
    is_weekend = data$is_weekend,
    hours
  )
}

scaler  <- fit_scaler(train)
X_train <- make_X(train, scaler)
X_test  <- make_X(test, scaler)
y_train <- train$log_demand

# Drop any input that repeats the others, which would make the fit unsolvable.
decomp  <- qr(X_train)
kept    <- colnames(X_train)[sort(decomp$pivot[seq_len(decomp$rank)])]
dropped <- setdiff(colnames(X_train), kept)
if (length(dropped) > 0) cat("Dropped repeated inputs:", paste(dropped, collapse = ", "), "\n")
X_train <- X_train[, kept]
X_test  <- X_test[, kept]
n <- nrow(X_train)
p <- ncol(X_train)

# ---- Priors (unchanged from the original project) -----------------------------

prior_mean <- setNames(rep(0, p), kept)
prior_var  <- setNames(rep(1, p), kept)
set_prior  <- function(values, target) {
  values <- values[names(values) %in% kept]
  target[names(values)] <- values
  target
}
prior_mean <- set_prior(c(bias = mean(y_train), lag24 = 0.5, lag168 = 0.3,
                          is_cold = 0.05, is_snow = 0.05), prior_mean)
prior_var  <- set_prior(c(bias = 2, lag24 = 0.5, lag168 = 0.5), prior_var)
prior_var[grepl("^hr", kept)] <- 0.25
prior_precision <- diag(1 / prior_var)
prior_alpha <- 3  # inverse gamma prior on the noise variance
prior_beta  <- 1

# ---- Gibbs sampling -----------------------------------------------------------
# Alternate between drawing the weights given the noise variance and the noise
# variance given the weights. Early draws are dropped as warm-up.

no_samples <- 5000
burn_in    <- 1000
XtX    <- crossprod(X_train)
Xty    <- crossprod(X_train, y_train)
w_ols  <- solve(XtX, Xty)
sigma2 <- var(as.numeric(y_train - X_train %*% w_ols))

w_draws      <- matrix(0, no_samples, p, dimnames = list(NULL, kept))
sigma2_draws <- numeric(no_samples)
for (i in seq_len(no_samples)) {
  V <- solve(XtX / sigma2 + prior_precision)
  M <- V %*% (Xty / sigma2 + prior_precision %*% prior_mean)
  w <- as.numeric(rmvn(1, mu = as.numeric(M), sigma = V))
  resid  <- y_train - X_train %*% w
  sigma2 <- rinvgamma(1, shape = prior_alpha + n / 2,
                      scale = prior_beta + sum(resid^2) / 2)
  w_draws[i, ]    <- w
  sigma2_draws[i] <- sigma2
}
keep_draws  <- (burn_in + 1):no_samples
w_post      <- w_draws[keep_draws, ]
sigma2_post <- sigma2_draws[keep_draws]
draws       <- cbind(w_post, sigma2 = sigma2_post)

# A settled chain has a similar spread in its first and second halves.
half <- nrow(draws) %/% 2
key  <- c(setdiff(kept, paste0("hr", 1:23)), "sigma2")
coefficients <- tibble(
  term      = key,
  mean      = colMeans(draws[, key]),
  sd        = apply(draws[, key], 2, sd),
  lo95      = apply(draws[, key], 2, quantile, 0.025),
  hi95      = apply(draws[, key], 2, quantile, 0.975),
  var_ratio = apply(draws[, key], 2, function(d) var(d[-(1:half)]) / var(d[1:half])),
  settled   = abs(var_ratio - 1) < 0.15
)
print(coefficients)
write_csv(coefficients, "results/coefficients.csv")

# ---- Forecasts ----------------------------------------------------------------

# One simulated demand per posterior draw (rows) and test hour (columns).
simulate <- function(X) {
  noise <- matrix(rnorm(nrow(w_post) * nrow(X), sd = sqrt(sigma2_post)), nrow(w_post))
  exp(tcrossprod(w_post, X) + noise)
}

add_forecast <- function(data, sims) {
  q <- apply(sims, 2, quantile, c(0.05, 0.25, 0.5, 0.75, 0.95))
  mutate(data, pred_median = q[3, ], pred_lo90 = q[1, ], pred_hi90 = q[5, ],
         pred_lo50 = q[2, ], pred_hi50 = q[4, ])
}

sims <- simulate(X_test)
test <- add_forecast(test, sims)
write_csv(test, "data/ma_test_predictions.csv")

# ---- Accuracy -----------------------------------------------------------------

score <- function(d, label) {
  actual <- d$demand_mwh
  lo <- d$pred_lo90
  hi <- d$pred_hi90
  tibble(
    subset     = label,
    n          = nrow(d),
    RMSE_MWh   = sqrt(mean((actual - d$pred_median)^2)),
    MAE_MWh    = mean(abs(actual - d$pred_median)),
    MAPE_pct   = mean(abs(actual - d$pred_median) / actual) * 100,
    bias_MWh   = mean(d$pred_median - actual),  # negative = forecasts too low
    ICR_90     = mean(actual >= lo & actual <= hi),
    MIW_90_MWh = mean(hi - lo),
    Winkler_90 = mean((hi - lo) + 20 * pmax(lo - actual, 0) + 20 * pmax(actual - hi, 0))
  )
}

score_groups <- function(d) {
  groups <- list(
    "All test hours"    = d,
    "Non-storm hours"   = filter(d, is_storm == 0),
    "Storm hours"       = filter(d, is_storm == 1),
    "Snow storm hours"  = filter(d, is_snow_storm == 1),
    "Cold event hours"  = filter(d, is_cold_event == 1),
    "Wind event hours"  = filter(d, is_wind_event == 1)
  )
  imap(keep(groups, ~ nrow(.x) > 0), score) %>% list_rbind()
}

metrics <- score_groups(test)
write_csv(metrics, "results/ma_eval_metrics.csv")

# Same fitted model with the original's scaling, to show what the correction does.
original_X    <- make_X(test, fit_scaler(test))[, kept]
original_test <- add_forecast(test, simulate(original_X))
# Repeating yesterday's demand: the model is only useful if it beats this.
yesterday <- mutate(test, pred_median = demand_lag24, pred_lo90 = NA_real_, pred_hi90 = NA_real_)
comparison <- bind_rows(
  mutate(score_groups(original_test), method = "Original scaling (test data's own)"),
  mutate(metrics, method = "Corrected scaling (training data's)"),
  mutate(score_groups(yesterday), method = "Same hour yesterday")
) %>% relocate(method)
write_csv(comparison, "results/scaling_comparison.csv")
print(select(comparison, method, subset, n, MAPE_pct, bias_MWh, ICR_90), n = Inf, width = 120)

# ---- Diagnostic charts --------------------------------------------------------

save_png <- function(name, code, width = 1400, height = 1000) {
  png(file.path("plots", name), width = width, height = height, res = 120)
  on.exit(dev.off())
  force(code)
}

save_png("MA_04_trace_plots.png", {
  par(mfrow = c(4, 3), mar = c(3, 3, 2, 1))
  for (term in key) plot(draws[, term], type = "l", col = "#1f77b4", main = term)
})
save_png("MA_05_acf_plots.png", {
  par(mfrow = c(4, 3), mar = c(3, 3, 3, 1))
  for (term in key) acf(draws[, term], main = term, lag.max = 50)
})
save_png("MA_06_posterior_histograms.png", {
  par(mfrow = c(4, 3), mar = c(3, 3, 2, 1))
  for (term in key) {
    hist(draws[, term], breaks = 40, col = "#aec7e8", border = "white", main = term)
    abline(v = c(0, mean(draws[, term])), col = c("black", "red"), lty = c(2, 1))
  }
})

# The first snowstorm in the test period, with three days either side.
storms <- filter(test, is_snow_storm == 1)
if (nrow(storms) > 0) {
  first <- filter(storms, storm_label == storms$storm_label[1])
  shown <- filter(test, datetime_et >= min(first$datetime_et) - days(3),
                  datetime_et <= max(first$datetime_et) + days(3))
  chart <- ggplot(shown, aes(datetime_et)) +
    geom_ribbon(aes(ymin = pred_lo90, ymax = pred_hi90), fill = "steelblue", alpha = 0.2) +
    geom_ribbon(aes(ymin = pred_lo50, ymax = pred_hi50), fill = "steelblue", alpha = 0.4) +
    geom_line(aes(y = pred_median), color = "steelblue", linewidth = 1) +
    geom_line(aes(y = demand_mwh), color = "black", linewidth = 0.6) +
    scale_y_continuous(labels = comma) +
    labs(title = paste("Day-ahead forecast around", first$storm_label[1]),
         subtitle = "Black = actual, blue = forecast, bands = 50% and 90% ranges",
         x = "Date (Eastern)", y = "Massachusetts demand (MWh)",
         caption = "Source: EIA-930 via PUDL, NOAA Storm Events") +
    theme_minimal(base_size = 11)
  ggsave("plots/MA_08_forecast_vs_actual.png", chart, width = 12, height = 5, dpi = 150)
}
