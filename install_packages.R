# Installs the R packages the storm model needs, skipping any already present.
needed  <- c("tidyverse", "mvnfast", "MCMCpack", "scales")
missing <- needed[!vapply(needed, requireNamespace, logical(1), quietly = TRUE)]
if (length(missing) > 0) {
  install.packages(missing, repos = "https://cloud.r-project.org")
}
