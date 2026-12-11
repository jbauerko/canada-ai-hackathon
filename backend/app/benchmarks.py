"""The unmasked-baseline footnote: aggregate percentages saved by scripts/score_patients.py, served read-only.

The file holds one percentage per model per cutoff hour (the share of MIs found in each model's top 10% of patients)
and nothing about any individual patient. It is regenerated whenever the models are re-scored.
"""
from __future__ import annotations

import json
from pathlib import Path

from .schemas import BaselineBenchmark

PATH = Path(__file__).resolve().parent.parent / "model" / "benchmarks" / "unmasked_baseline.json"
METRIC = "mi_found_in_top_10pct"


def load(path: Path = PATH) -> BaselineBenchmark | None:
    """The saved benchmark, or None when it has not been computed yet."""
    if not path.exists():
        return None
    return BaselineBenchmark.model_validate_json(path.read_text(encoding="utf-8"))


def save(benchmark: BaselineBenchmark, path: Path = PATH) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(benchmark.model_dump_json(indent=2) + "\n", encoding="utf-8")
