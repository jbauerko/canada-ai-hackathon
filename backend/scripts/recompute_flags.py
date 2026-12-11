"""Recompute the cached narrow-vs-embedding disagreement flags from the stored probabilities, under the CURRENT
thresholds. Run after changing INVESTIGATE_THRESHOLD or DISAGREEMENT_MARGIN: no model is re-run, so it takes seconds.

From backend/:
  INVESTIGATE_THRESHOLD=0.08 DISAGREEMENT_MARGIN=0.12 python scripts/recompute_flags.py
"""
import argparse
import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BACKEND))

from app import config, flags  # noqa: E402
from app.case_store import CaseStore  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--db", type=Path, default=Path(config.DATABASE_PATH))
    args = parser.parse_args()
    store = CaseStore(str(args.db))
    store.init()
    th = flags.current()
    with store.bulk_write() as conn:
        kinds = store.recompute_flags(conn, th)
    print(f"Thresholds: worth investigating >= {th.investigate:g}; narrow exceeds embedding by >= {th.margin:g}")
    print("Flags cached per patient and cutoff hour:", dict(sorted(kinds.items())))
    return 0


if __name__ == "__main__":
    sys.exit(main())
