"""Run the whole project from start to finish: python run_all.py

Add a new step by adding a line to STEPS. Each step reads what earlier ones wrote.
"""
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
STEPS = [
    ("Download hourly demand", [sys.executable, "pipeline/fetch_demand.py"]),
    ("Label storm hours", [sys.executable, "pipeline/build_storms.py"]),
    ("Fit the Bayesian storm model", ["Rscript", "models/bayesian_storm_model.R"]),
    ("Check the choice of storm types", [sys.executable, "checks/storm_types_check.py"]),
    ("Fit and score the improved models", [sys.executable, "models/run_improved_models.py"]),
    ("Prepare chart and dashboard data", [sys.executable, "charts/prepare_data.py"]),
    ("Draw charts", [sys.executable, "charts/make_charts.py"]),
    ("Build Tableau workbook", [sys.executable, "tableau/build_workbook.py"]),
]

for number, (title, command) in enumerate(STEPS, 1):
    print(f"\n=== {number}/{len(STEPS)} {title} ===", flush=True)
    if subprocess.run(command, cwd=ROOT).returncode != 0:
        sys.exit(f"Step {number} failed: {title}")
print("\nDone. Tables are in results/, charts in plots/ and the Tableau workbook in tableau/.")
