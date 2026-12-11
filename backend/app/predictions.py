"""Turn the model runner's output files into prediction rows for the database.

The runner (suite.predict_all) writes, per cutoff hour, `<hours>h_drivers.csv` with the calibrated probability, the
model's baseline (its score with no evidence), one `driver_pp__<Group>` column per evidence group and the largest
single features. Groups are stored as signed percentage points that sum to (probability - baseline) x 100.
"""
from __future__ import annotations

import csv
import hashlib
import re
from datetime import datetime
from pathlib import Path

GROUP_PREFIX = "driver_pp__"
FEATURE = re.compile(r"^(.*) ([+-]\d+(?:\.\d+)?)pp$")  # "ecg__st_segment=Elevation +41.20pp"
ARTIFACT_FILES = ("manifest.json", "booster.json", "text_models.joblib")


def hours_label(hours: float) -> str:
    """The runner's file label for a cutoff, e.g. 0.5 -> "0.5h", 6 -> "6h"."""
    return f"{hours:g}h"


def artifact_fingerprint(artifact: str | Path) -> str:
    """One sha256 over the artifact's files, so every stored prediction says which model produced it."""
    digest = hashlib.sha256()
    for name in ARTIFACT_FILES:
        digest.update(name.encode())
        digest.update(hashlib.sha256((Path(artifact) / name).read_bytes()).digest())
    return digest.hexdigest()


def parse_top_features(text: str) -> list[tuple[str, float]]:
    out = []
    for piece in filter(None, (p.strip() for p in (text or "").split(";"))):
        match = FEATURE.match(piece)
        if match is None:
            raise ValueError(f"Unrecognised feature driver {piece!r}")
        out.append((match.group(1), float(match.group(2))))
    return out


def read_outputs(
    model: str,
    out_dir: str | Path,
    cutoffs: list[float],
    encounter_to_patient: dict[str, str],
    artifact_sha256: str,
    computed_at: datetime,
) -> list[tuple]:
    """Prediction rows (the shape CaseStore.save_predictions takes) for one model across cutoffs. Every exported
    encounter must be present at every cutoff, or the run is rejected rather than stored half-complete."""
    rows = []
    for hours in cutoffs:
        path = Path(out_dir) / f"{hours_label(hours)}_drivers.csv"
        with path.open(newline="", encoding="utf-8") as stream:
            table = list(csv.DictReader(stream))
        seen = set()
        for record in table:
            encounter = record["encounter_num"]
            if encounter not in encounter_to_patient:
                raise ValueError(f"{path}: unknown encounter {encounter!r}")
            groups = {k[len(GROUP_PREFIX):]: round(float(v) * 100, 4)
                      for k, v in record.items() if k.startswith(GROUP_PREFIX)}
            features = [(name, value) for name, value in parse_top_features(record["top_feature_drivers"])]
            rows.append((encounter_to_patient[encounter], model, float(hours),
                         float(record["predicted_probability"]), float(record["baseline_probability"]),
                         groups, features, artifact_sha256, computed_at))
            seen.add(encounter)
        missing = set(encounter_to_patient) - seen
        if missing:
            raise ValueError(f"{path}: no prediction for {len(missing)} exported encounters")
    return rows
