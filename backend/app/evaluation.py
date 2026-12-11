"""How often a model's predictions are right, against ground-truth outcomes.

The outcome is evaluation data, not part of a patient record: it is read from the dataset's label files, used to
compute aggregate numbers, and never written to the patient database.

"Right" depends on the decision rule, so two are reported alongside the always-negative baseline (at ~6% prevalence
a model that never flags anyone is right ~94% of the time, which is why accuracy alone is not enough):
  - threshold: flag a patient when the predicted probability is at least 0.5;
  - review capacity: flag the highest-risk 10% of patients (the kit's review-capacity convention).
"""
from __future__ import annotations

import csv
from pathlib import Path

LABEL_FILES = ("labels_train.csv", "labels_val.csv", "labels_test_HOLDOUT.csv")
LABEL_COLUMN = "mi_6h"
CAPACITY = 0.10
THRESHOLD = 0.5


def read_labels(directory: str | Path, filenames: tuple[str, ...] = LABEL_FILES) -> dict[str, int]:
    """encounter id -> 0/1 outcome, from every label file present. Duplicates or non-binary values are errors."""
    labels: dict[str, int] = {}
    for name in filenames:
        path = Path(directory) / name
        if not path.exists():
            continue
        with path.open(newline="", encoding="utf-8-sig") as stream:
            for row in csv.DictReader(stream):
                key, value = row["genc_id"].strip(), row[LABEL_COLUMN].strip()
                if key in labels or value not in ("0", "1"):
                    raise ValueError(f"{path}: duplicate or non-binary label for {key!r}")
                labels[key] = int(value)
    if not labels:
        raise FileNotFoundError(f"no label files ({', '.join(filenames)}) in {directory}")
    return labels


def _confusion(y, flagged) -> dict[str, float]:
    tp = int(((y == 1) & flagged).sum())
    fp = int(((y == 0) & flagged).sum())
    fn = int(((y == 1) & ~flagged).sum())
    tn = int(((y == 0) & ~flagged).sum())
    n = len(y)
    return {
        "flagged": tp + fp, "mi_found": tp, "mi_missed": fn, "false_alarms": fp,
        "accuracy": (tp + tn) / n,
        "sensitivity": tp / (tp + fn) if tp + fn else float("nan"),
        "specificity": tn / (tn + fp) if tn + fp else float("nan"),
        "precision": tp / (tp + fp) if tp + fp else float("nan"),
    }


def evaluate(y, probability) -> dict:
    """Aggregate performance of one model at one cutoff. y and probability are aligned arrays."""
    import numpy as np
    from sklearn.metrics import average_precision_score, brier_score_loss, log_loss, roc_auc_score

    y, p = np.asarray(y, dtype=int), np.clip(np.asarray(probability, dtype=float), 1e-7, 1 - 1e-7)
    if len(y) != len(p) or set(y) != {0, 1}:
        raise ValueError("need aligned probabilities and outcomes with both classes present")
    k = max(1, round(len(y) * CAPACITY))
    top = np.zeros(len(y), dtype=bool)
    top[np.argsort(-p, kind="stable")[:k]] = True
    return {
        "n": len(y), "mi_cases": int(y.sum()), "prevalence": float(y.mean()),
        "accuracy_if_nobody_flagged": float(1 - y.mean()),
        "auroc": float(roc_auc_score(y, p)), "average_precision": float(average_precision_score(y, p)),
        "log_loss": float(log_loss(y, p)), "brier": float(brier_score_loss(y, p)),
        "mean_predicted": float(p.mean()),
        f"at_threshold_{THRESHOLD:g}": _confusion(y, p >= THRESHOLD),
        f"at_top_{round(CAPACITY * 100)}pct": _confusion(y, top),
    }


def share_of_mi_in_top(y, probability, fraction: float = CAPACITY) -> float:
    """Percent of all MIs that fall in the highest-risk `fraction` of patients (default the top 10%).

    Patients with identical scores at the cut-off are split in proportion, so a model whose scores saturate into many
    ties (an uncapped calibrator can do that) is neither helped nor hurt by the order its rows happen to be in."""
    import numpy as np

    y, p = np.asarray(y, dtype=int), np.asarray(probability, dtype=float)
    if len(y) != len(p) or y.sum() == 0:
        raise ValueError("need aligned probabilities and at least one MI")
    k = max(1, round(len(y) * fraction))
    ordered = np.sort(p)[::-1]
    edge = ordered[k - 1]
    above, tied = p > edge, p == edge
    found = y[above].sum() + y[tied].sum() * (k - above.sum()) / tied.sum()
    return float(100 * found / y.sum())
