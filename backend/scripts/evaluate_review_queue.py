"""Replay a labeled cohort at a fixed number of new reviews per tick."""
import argparse
from collections import Counter
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
from statistics import mean, median
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app import config, evaluation, review_queue  # noqa: E402
from app.case_store import CaseStore  # noqa: E402


def replay(store, source, labels, start, end, step, capacity, method, clock_start):
    selected = {}
    seen = {}
    alerted = set()
    shift_work = Counter()
    counters = Counter()
    as_of = start
    while as_of <= end:
        page = review_queue.page(store, as_of, None, 1_000_000, 0, method == "cohere", source=source,
                                 replay_labels=labels, already_reviewed=selected)
        rows = [row for row in page.items if row.source_ref in labels]
        seen.update((row.case_id, row) for row in rows)
        if method == "cohere":
            counters["reranked_ticks"] += page.ranking == "cohere"
        counters["ticks"] += 1
        eligible = [row for row in rows if row.case_id not in selected and row.waiting and
                    (row.created_at >= clock_start if clock_start else True)]
        if method == "arrival":
            eligible.sort(key=lambda row: (not row.escalated, row.triage_acuity or 6, row.created_at, row.case_id))
        alerted.update(row.case_id for row in eligible if row.flagged)
        for row in eligible[:capacity]:
            selected[row.case_id] = as_of
            shift_work[str(as_of.date()) + f"/{as_of.hour // 8}"] += 1
        as_of += step

    cohort = [row for row in seen.values() if clock_start is None or row.created_at >= clock_start]
    mi = [row for row in cohort if labels[row.source_ref]]
    caught = [row for row in mi if row.case_id in selected]
    times = [(selected[row.case_id] - row.created_at).total_seconds() / 60 for row in caught]

    def subgroup(group):
        positives = [row for row in group if labels[row.source_ref]]
        return {
            "encounters": len(group),
            "mi": len(positives),
            "mi_reviewed": sum(row.case_id in selected for row in positives),
        }

    return {
        **counters, "encounters": len(cohort), "reviews": len(selected), "mi": len(mi),
        "mi_reviewed": len(caught), "mi_missed": len(mi) - len(caught),
        "review_ppv": round(len(caught) / len(selected), 4) if selected else None,
        "median_minutes_to_review_mi": round(median(times), 1) if times else None,
        "unique_patients_flagged_while_waiting": len(alerted),
        "peak_reviews_per_8h_shift": max(shift_work.values(), default=0),
        "by_age": {key: subgroup([row for row in cohort if row.age is not None and predicate(row.age)])
                   for key, predicate in (("under_65", lambda age: age < 65), ("65_plus", lambda age: age >= 65))},
        "by_sex": {sex: subgroup([row for row in cohort if (row.sex or "unknown") == sex])
                   for sex in ("female", "male", "unknown")},
    }


def calibration(store, source, labels):
    with store._conn() as conn:
        rows = conn.execute(
            """SELECT p.source_ref, m.cutoff_hours, m.probability FROM model_predictions m
               JOIN patients p ON p.id=m.patient_id WHERE p.source=? AND m.model='embedding'
               AND m.cutoff_hours IN (0,1,3,6)""", (source,),
        ).fetchall()
    cutoffs = {}
    bins = (0, .01, .025, .05, .10, .20, .40, 1)
    for hour in (0, 1, 3, 6):
        pairs = [(row['probability'], labels[row['source_ref']]) for row in rows
                 if row['cutoff_hours'] == hour and row['source_ref'] in labels]
        bands = []
        for low, high in zip(bins, bins[1:]):
            group = [(score, outcome) for score, outcome in pairs if low <= score < high or score == high == 1]
            if group:
                bands.append({"lower": low, "upper": high, "encounters": len(group),
                              "mean_predicted": round(mean(score for score, _ in group), 4),
                              "observed_mi_rate": round(mean(outcome for _, outcome in group), 4)})
        cutoffs[hour] = {"encounters": len(pairs), "brier": round(mean((score - outcome) ** 2
                                                                     for score, outcome in pairs), 5) if pairs else None,
                         "bands": bands}
    return cutoffs


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", default=config.DATABASE_PATH)
    parser.add_argument("--source", required=True)
    parser.add_argument("--labels-dir", type=Path, required=True)
    parser.add_argument("--holdout-only", action="store_true", help="Use labels_test_HOLDOUT.csv exclusively")
    parser.add_argument("--step-minutes", type=int, default=15)
    parser.add_argument("--reviews-per-tick", type=int, default=2)
    parser.add_argument("--start", type=datetime.fromisoformat)
    parser.add_argument("--end", type=datetime.fromisoformat)
    parser.add_argument("--cohere", action="store_true", help="Compare using sandbox reranking for supported synthetic sources")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    if args.step_minutes <= 0 or args.reviews_per_tick <= 0:
        parser.error("step length and review capacity must be positive")
    if any(dt is not None and dt.tzinfo is None for dt in (args.start, args.end)):
        parser.error("start and end require an explicit UTC offset")

    store = CaseStore(args.db)
    store.init()
    filenames = ("labels_test_HOLDOUT.csv",) if args.holdout_only else evaluation.LABEL_FILES
    labels = evaluation.read_labels(args.labels_dir, filenames)
    with store._conn() as conn:
        row = conn.execute(
            """SELECT MIN(presentation_time), MAX(presentation_time)
               FROM patients WHERE source=? AND presentation_time IS NOT NULL""", (args.source,),
        ).fetchone()
    if row[0] is None:
        parser.error("no time-resolved records for the selected source")
    start = (args.start or datetime.fromisoformat(row[0])).astimezone(timezone.utc)
    end = (args.end or (datetime.fromisoformat(row[1]) + timedelta(hours=6))).astimezone(timezone.utc)
    if start > end:
        parser.error("end must be on or after start")
    methods = ["arrival", "local", "cohere"] if args.cohere else ["arrival", "local"]
    report = {method: replay(store, args.source, labels, start, end, timedelta(minutes=args.step_minutes),
                             args.reviews_per_tick, method, args.start) for method in methods}
    if not report["local"]["encounters"]:
        parser.error("no label IDs match the selected source and replay window")
    report["calibration_by_hour"] = calibration(store, args.source, labels)
    summary = json.dumps(report, indent=2, sort_keys=True)
    if args.output:
        args.output.write_text(summary + "\n", encoding="utf-8")
    print(summary)


if __name__ == "__main__":
    main()
