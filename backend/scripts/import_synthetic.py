"""Import a GEMMI-shaped synthetic cohort into the patient database (idempotent: re-running skips what is there).

From backend/:
  python scripts/import_synthetic.py --source /path/to/gemmi_synth_fresh2
  SYNTHETIC_DATA_DIR=/path/to/gemmi_synth_fresh2 python scripts/import_synthetic.py --limit 500 --db /tmp/try.sqlite3
"""
import argparse
import os
import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BACKEND))

from app import config  # noqa: E402
from app.case_store import CaseStore  # noqa: E402
from app.importer import SPLITS, import_dataset  # noqa: E402

# Folder holding the dataset CSVs, e.g. .../data/gemmi_synth_fresh2. Pass --source or set SYNTHETIC_DATA_DIR.
DEFAULT_SOURCE = os.environ.get("SYNTHETIC_DATA_DIR")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--source", type=Path, default=DEFAULT_SOURCE, required=DEFAULT_SOURCE is None,
                        help="folder holding the dataset CSVs (default: $SYNTHETIC_DATA_DIR)")
    parser.add_argument("--db", type=Path, default=Path(config.BATCH_DATABASE_PATH), help="database file to import into")
    parser.add_argument("--limit", type=int, help="import only the first N encounters")
    parser.add_argument("--splits", nargs="+", choices=sorted(SPLITS), help="dataset splits to include (default: all)")
    args = parser.parse_args()

    store = CaseStore(str(args.db))
    print(f"Database {args.db} at schema v{store.init()}")
    report = import_dataset(store, args.source, limit=args.limit, splits=set(args.splits) if args.splits else None)
    print("\n".join(report.lines()))
    return 0


if __name__ == "__main__":
    sys.exit(main())
