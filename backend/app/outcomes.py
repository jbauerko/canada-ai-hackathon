"""Reveal a patient's actual outcome on request, read from the dataset's label files, never from the database.

The outcome is evaluation data: it is not part of a patient record and is never stored. This looks it up by the dataset's
own id (the patient's source_ref) each time the reveal button is pressed, and says "not known" for anyone without a label.
"""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from . import config, evaluation

DEMO_LABELS = Path(__file__).resolve().parents[1] / "model" / "output" / "demo_labels"


@lru_cache(maxsize=4)
def _labels(directory: str, versions: tuple[int, ...]) -> dict[str, int]:
    return evaluation.read_labels(Path(directory))


def had_mi(source_ref: str | None, *, source: str | None = None) -> bool | None:
    """True or False when a label exists for this id; None when labels are not configured or the id has none."""
    directory = str(DEMO_LABELS) if source == "demo_cohere" else config.OUTCOME_LABELS_DIR
    if not source_ref or not directory:
        return None
    try:
        root = Path(directory)
        versions = tuple((root / name).stat().st_mtime_ns if (root / name).exists() else 0 for name in evaluation.LABEL_FILES)
        label = _labels(directory, versions).get(source_ref)
    except (FileNotFoundError, ValueError):
        return None
    return None if label is None else bool(label)
