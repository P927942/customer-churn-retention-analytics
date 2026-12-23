"""Run the whole project with one command:  python run_pipeline.py

Options:
  --from-stage NAME   start at a later stage, for example --from-stage clv
  --list              show the stage names
"""
import argparse
import sys
import time

from src import (churn_model, clv, cohort_analysis, data_cleaning, data_ingestion, data_validation, eda,
                 export_powerbi, html_dashboard, powerbi_project, retention_optimizer, sql_layer,
                 survival_analysis)
from src.utils import get_logger, save_metrics

log = get_logger("pipeline")

STAGES = {  # order matters: each stage reads files written by earlier stages
    "ingestion": data_ingestion.run, "cleaning": data_cleaning.run, "validation": data_validation.run,
    "sql": sql_layer.run, "eda": eda.run, "cohorts": cohort_analysis.run,
    "survival": survival_analysis.run, "clv": clv.run, "churn_model": churn_model.run,
    "optimizer": retention_optimizer.run, "powerbi_data": export_powerbi.run,
    "powerbi_project": powerbi_project.run, "html_dashboard": html_dashboard.run,
}


def main():
    """Read the command-line options and run the selected stages in order."""
    parser = argparse.ArgumentParser(description="Customer Churn & Retention Intelligence pipeline")
    parser.add_argument("--from-stage", choices=list(STAGES), default="ingestion")
    parser.add_argument("--list", action="store_true", help="show stage names and stop")
    options = parser.parse_args()
    names = list(STAGES)
    if options.list:
        print("\n".join(names))
        return 0
    seconds = {}
    for name in names[names.index(options.from_stage):]:
        start = time.perf_counter()
        try:
            STAGES[name]()
        except Exception:
            log.exception("Stage '%s' failed. Fix it, then run: python run_pipeline.py --from-stage %s", name, name)
            return 1
        seconds[name] = round(time.perf_counter() - start, 1)
    save_metrics({"status": "success", "seconds_per_stage": seconds}, "pipeline_run")
    log.info("Pipeline finished in %.0f seconds", sum(seconds.values()))
    return 0


if __name__ == "__main__":
    sys.exit(main())
