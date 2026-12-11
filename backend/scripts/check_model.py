"""Plug-in check for an exported Stage 1 model. No Cohere calls.

    .venv/Scripts/python scripts/check_model.py                 # default lookup order
    .venv/Scripts/python scripts/check_model.py path/to/manifest.json

Validates the manifest, loads the artifact, reports which inputs a note can
fill, and scores the Mr. Shah fixture plus a sparse case end to end.
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from app.scoring import service  # noqa: E402
from app.scoring import features as F  # noqa: E402
from fixtures import low_risk_minimal, mr_shah  # noqa: E402


def main() -> int:
    path = Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else None
    try:
        m = service.load(path)
    except Exception as e:
        print(f"FAILED to load model: {e}")
        return 1
    service._loaded = m
    man = m.manifest
    print(f"model    : {man.name} ({man.format}){'  [MOCK]' if m.is_mock else ''}")
    print(f"manifest : {m.path}")
    print(f"features : {len(man.features)}   calibration: "
          f"{man.calibration.method if man.calibration else 'none'}   threshold: {man.threshold}")
    if man.metrics:
        print("metrics  : " + ", ".join(f"{k}={v}" for k, v in man.metrics.items()))

    groups: dict[str, list[str]] = {}
    for s in man.features:
        groups.setdefault(F.source_group(s.source), []).append(s.name)
    print("\ninputs by kind (all extractable from notes):")
    for g, names in sorted(groups.items()):
        print(f"  {g:<12} {len(names):>3}  {', '.join(names[:8])}{' ...' if len(names) > 8 else ''}")
    no_range = [s.name for s in man.features if F.input_dist(s) is None and not s.is_indicator]
    if no_range:
        print(f"\nnote: no impute_range for {no_range}: they won't widen the interval "
              "or appear in missing-input analysis")

    for label, case in (("Mr. Shah (fixture)", mr_shah()), ("sparse 35F, no labs", low_risk_minimal())):
        r = service.assess(case)
        print(f"\n== {label}\n  score {r.score:.3f}   95% interval {r.ci_lower:.3f}-{r.ci_upper:.3f}"
              f"   imputed {len(r.imputed_fields)}/{len(man.features)}")
        for d in r.drivers[:8]:
            print(f"    {d.contribution:+.3f}  {r.feature_labels.get(d.feature, d.feature)} = {d.value}")
        mi = service.missing_inputs(case)[:5]
        if mi:
            print("  most informative missing inputs:")
            for x in mi:
                print(f"    {x.label:<34} {x.score_low:.3f}-{x.score_high:.3f} (swing {x.swing:.3f})")
    print("\nOK: model loads and scores. Restart the API or POST /model/reload to serve it.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
