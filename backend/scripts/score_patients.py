"""Run the Second Look models over every imported patient, store each model's prediction, and report accuracy.

From backend/:
  python scripts/score_patients.py --labels-dir /path/to/gemmi_synth_fresh2   # both models, every cutoff hour
  python scripts/score_patients.py --labels-dir ... --limit 200               # a quick dry run on 200 patients

Steps: reshape each patient's structured record into the models' table schema (app/model_input.py), run each
model (backend/model/models/<name>) at every cutoff hour, store probability + drivers for every model, patient and
cutoff in one transaction, then compare predictions with the ground-truth outcome. The outcome is read from the
dataset's label files only to compute the aggregate report; it is never written to the database.
"""
import argparse
import csv
import json
import os
import shutil
import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BACKEND))
sys.path.insert(0, str(BACKEND / "model"))

import run_models  # noqa: E402  (also puts the kit's modules on sys.path)

from app import benchmarks, config, evaluation, model_input, predictions  # noqa: E402
from app.case_store import CaseStore  # noqa: E402
from app.schemas import BaselineBenchmark, BaselineCutoff, utcnow  # noqa: E402

DEFAULT_SOURCE = "gemmi_synth_fresh2"  # the `source` the importer recorded: the dataset folder's name
DEFAULT_LABELS = os.environ.get("SYNTHETIC_DATA_DIR")  # the dataset folder; it also holds the label files
MODELS = ("embedding", "embedding-narrow")
BASELINE = "base-unmasked"  # the same kind of model trained without masking; compared as a footnote, never stored


def format_table(model: str, results: dict[float, dict]) -> list[str]:
    key_t = f"at_threshold_{evaluation.THRESHOLD:g}"
    key_k = f"at_top_{round(evaluation.CAPACITY * 100)}pct"
    lines = [f"\n{model}", f"{'cutoff':>7} {'AUROC':>6} {'AvgPrec':>7} {'LogLoss':>7} {'Brier':>6} | "
             f"{'right@0.5':>9} {'MI found':>8} {'false+':>6} | {'right@top10%':>12} {'MI found':>8} {'false+':>6}"]
    for hours, r in sorted(results.items()):
        t, k = r[key_t], r[key_k]
        lines.append(
            f"{hours:>6g}h {r['auroc']:>6.3f} {r['average_precision']:>7.3f} {r['log_loss']:>7.3f} "
            f"{r['brier']:>6.3f} | {t['accuracy']:>9.1%} {t['mi_found']:>4}/{r['mi_cases']:<3} {t['false_alarms']:>6} | "
            f"{k['accuracy']:>12.1%} {k['mi_found']:>4}/{r['mi_cases']:<3} {k['false_alarms']:>6}")
    return lines


def baseline_footnote(args, suite, tables, export, by_model, labels, patient_to_encounter, cutoffs):
    """Run the unmasked baseline over the same patients and keep ONLY percentages: the share of MIs each model finds in
    its top 10%. The baseline's per-patient scores are written to a scratch folder, read once, and deleted; they never
    reach the database or the report."""
    if not args.baseline or not (args.models_dir / args.baseline / "manifest.json").exists():
        print(f"\n(no {args.baseline!r} artifact in {args.models_dir}: footnote skipped)")
        return None
    scratch = args.work_dir / "baseline_scratch"
    shutil.rmtree(scratch, ignore_errors=True)
    try:
        suite.predict_all(args.models_dir / args.baseline, tables, (0.0, 1.0), scratch, None, args.threads, shap=False,
                          as_of=cutoffs)
        scores = {}
        for hours in cutoffs:
            with (scratch / f"{predictions.hours_label(hours)}.csv").open(newline="", encoding="utf-8") as f:
                scores[hours] = {r["encounter_num"]: float(r["predicted_probability"]) for r in csv.DictReader(f)}
    finally:
        shutil.rmtree(scratch, ignore_errors=True)
    by_cutoff = []
    for hours in cutoffs:
        found = {}
        series = {args.baseline: scores[hours]}
        for name, model_rows in by_model.items():
            series[name] = {patient_to_encounter[r[0]]: r[3] for r in model_rows if r[2] == hours}
        for name, by_encounter in series.items():
            pairs = [(labels[e], v) for e, v in by_encounter.items() if e in labels]
            y, v = zip(*pairs)
            found[name] = round(evaluation.share_of_mi_in_top(y, v), 1)
        by_cutoff.append(BaselineCutoff(hours=hours, found=found))
    mi = sum(labels[e] for e in export.encounter_to_patient if e in labels)
    benchmark = BaselineBenchmark(baseline=args.baseline, metric=benchmarks.METRIC, patients=export.patients,
                                  mi_cases=mi, by_cutoff=by_cutoff)
    benchmarks.save(benchmark)
    print(f"\nFootnote data saved to {benchmarks.PATH} (percentages only)")
    return benchmark


def format_footnote(benchmark) -> list[str]:
    names = list(benchmark.by_cutoff[0].found)
    lines = [f"\n† {benchmark.baseline}: the same kind of model trained WITHOUT masking. Percent of MIs found in each "
             f"model's top 10% of patients:", f"{'cutoff':>7} " + " ".join(f"{n:>17}" for n in names)]
    for cutoff in benchmark.by_cutoff:
        lines.append(f"{cutoff.hours:>6g}h " + " ".join(f"{cutoff.found[n]:>16.1f}%" for n in names))
    return lines


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--db", type=Path, default=Path(config.DATABASE_PATH))
    parser.add_argument("--source", default=DEFAULT_SOURCE, help="which imported dataset to score")
    parser.add_argument("--labels-dir", type=Path, default=DEFAULT_LABELS, required=DEFAULT_LABELS is None,
                        help="folder with the dataset's label files (default: $SYNTHETIC_DATA_DIR)")
    parser.add_argument("--models", nargs="+", choices=run_models.MODEL_NAMES, default=list(MODELS))
    parser.add_argument("--models-dir", type=Path, default=BACKEND / "model" / "models")
    parser.add_argument("--work-dir", type=Path, default=BACKEND / "model" / "work")
    parser.add_argument("--report", type=Path, default=BACKEND / "model" / "output" / "accuracy_report.json")
    parser.add_argument("--baseline", default=BASELINE, help="unmasked baseline model for the footnote; '' to skip")
    parser.add_argument("--as-of", type=float, nargs="+", metavar="HOURS")
    parser.add_argument("--limit", type=int, help="score only the first N patients (dry run)")
    parser.add_argument("--threads", type=int, default=4)
    parser.add_argument("--no-download", action="store_true", help="fail instead of downloading BGE-large")
    args = parser.parse_args()

    import suite  # the kit's modules, on sys.path via run_models

    store = CaseStore(str(args.db))
    print(f"Database {args.db} at schema v{store.init()}")
    cutoffs = [float(h) for h in (args.as_of or suite.AS_OF_HOURS)]

    tables = args.work_dir / "tables"
    with store._conn() as conn:
        export = model_input.export_tables(conn, args.source, tables, args.limit)
    print("\n".join(export.lines()))
    if export.patients == 0:
        raise SystemExit(f"No patients with source {args.source!r}; run scripts/import_synthetic.py first")

    manifests = run_models.find_models(args.models_dir, args.models)
    for name, manifest in manifests.items():
        run_models.check_versions(name, manifest)
    bge_dir = run_models.ensure_bge(manifests, run_models.BGE_DIR, not args.no_download)

    computed_at = utcnow()
    rows, by_model = [], {}
    for name in manifests:
        print(f"\n=== {name} ===", flush=True)
        out = args.work_dir / "predictions" / name
        suite.predict_all(args.models_dir / name, tables, (0.0, 1.0), out, bge_dir, args.threads, shap=True,
                          as_of=cutoffs, embed_cache=run_models.HERE / "cache")
        by_model[name] = predictions.read_outputs(
            name, out, cutoffs, export.encounter_to_patient,
            predictions.artifact_fingerprint(args.models_dir / name), computed_at)
        rows += by_model[name]

    with store.bulk_write() as conn:  # every model's predictions commit together or not at all
        store.save_predictions(conn, rows)
    print(f"\nStored {len(rows)} predictions ({', '.join(f'{m}: {len(r)}' for m, r in by_model.items())})")

    labels = evaluation.read_labels(args.labels_dir)
    patient_to_encounter = {p: e for e, p in export.encounter_to_patient.items()}
    report = {"source": args.source, "patients": export.patients, "models": {}}
    for name, model_rows in by_model.items():
        results = {}
        for hours in cutoffs:
            at = [(patient_to_encounter[r[0]], r[3]) for r in model_rows if r[2] == hours]
            scored = [(labels[e], p) for e, p in at if e in labels]
            y, p = zip(*scored)
            results[hours] = evaluation.evaluate(y, p)
        report["models"][name] = {f"{h:g}h": r for h, r in results.items()}
        print("\n".join(format_table(name, results)))
    first = next(iter(report["models"].values()))
    n = next(iter(first.values()))
    footnote = baseline_footnote(args, suite, tables, export, by_model, labels, patient_to_encounter, cutoffs)
    if footnote:
        report["footnote_unmasked_baseline"] = json.loads(footnote.model_dump_json())
        print("\n".join(format_footnote(footnote)))
    print(f"\n{n['n']} patients, {n['mi_cases']} with an MI ({n['prevalence']:.1%}). Always answering 'no MI' would be "
          f"right {n['accuracy_if_nobody_flagged']:.1%} of the time.")
    args.report.parent.mkdir(parents=True, exist_ok=True)
    args.report.write_text(json.dumps(report, indent=2))
    print(f"Aggregate report (no per-patient outcomes): {args.report}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
