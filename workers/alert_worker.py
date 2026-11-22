"""Alerts are produced inside the analysis cycle so they share one snapshot."""

from workers.analysis_worker import run_once

__all__ = ["run_once"]
