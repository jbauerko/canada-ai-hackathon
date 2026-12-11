"""Run the Second Look models (base, embedding, embedding-narrow) on a folder of encounter CSVs.

Layout (everything relative to this file):
  models/<name>/          manifest.json, booster.json, text_models.joblib   (trained in HDN, imported by hand)
  assets/bge-large/       model.onnx, tokenizer.json   (downloaded here from Hugging Face when a BGE model needs it)
  second_look/            the kit's scoring code, copied unmodified from second_look_time/
  output/<name>/          <hours>h.csv (predicted_probability) and <hours>h_drivers.csv (what drove each score)

Usage (from backend/model):
  python run_models.py --data /path/to/encounters --as-of 0 1 6
  python run_models.py --download-bge          # fetch BGE-large only

The data folder holds the eight relational CSVs (encounters, comorbidities, admission_reasons,
presenting_complaint, ecg, vitals, labs, imaging). Labels are never read.

Drivers: TreeSHAP on the raw log-odds, scaled by the calibrator and converted to probability points that add up
exactly to (prediction - baseline). They describe how the model reasons, not the medical cause.

text_models.joblib is a pickle: only load artifacts from your own training run.
"""

import argparse
import json
import os
import shutil
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE / "second_look"))  # the kit modules import each other by bare name

MODEL_NAMES = ("base", "embedding", "embedding-narrow")
ARTIFACT_FILES = ("manifest.json", "booster.json", "text_models.joblib")
BGE_DIR = HERE / "assets" / "bge-large"
HF_REPO = "BAAI/bge-large-en-v1.5"
BGE_FILES = ("model.onnx", "tokenizer.json")


def download_bge(bge_dir=BGE_DIR):
    """Fetch BGE-large-en-v1.5 (ONNX weights and tokenizer, about 1.3 GB) into bge_dir. Each run downloads into its
    own staging folder and moves finished files into place, so an interrupted download never leaves a
    half-populated folder and two runs at once cannot delete each other's partial files."""
    import tempfile

    from huggingface_hub import HfApi, hf_hub_download

    bge_dir = Path(bge_dir)
    bge_dir.parent.mkdir(parents=True, exist_ok=True)
    staging = Path(tempfile.mkdtemp(prefix=f".{bge_dir.name}.", suffix=".download", dir=bge_dir.parent))
    try:
        listed = HfApi().list_repo_files(HF_REPO)
        # the ONNX graph may keep its weights in external model.onnx_data* files that must sit beside it
        wanted = ["onnx/model.onnx", "tokenizer.json", *(f for f in listed if f.startswith("onnx/model.onnx_data"))]
        for name in wanted:
            print(f"Downloading {HF_REPO}/{name}", flush=True)
            hf_hub_download(HF_REPO, name, local_dir=str(staging))
        bge_dir.mkdir(parents=True, exist_ok=True)
        for name in wanted:
            os.replace(staging / name, bge_dir / Path(name).name)
    finally:
        shutil.rmtree(staging, ignore_errors=True)
    print(f"BGE-large saved to {bge_dir}")


def read_manifest(artifact):
    return json.loads((Path(artifact) / "manifest.json").read_text())


def uses_bge(manifest):
    return "bge" in manifest["spec"].get("extras", [])


def find_models(models_dir, requested):
    """Artifact folders to run. By default every model whose folder holds a finished artifact."""
    models_dir = Path(models_dir)
    names = requested or [n for n in MODEL_NAMES if (models_dir / n / "manifest.json").exists()]
    if not names:
        raise SystemExit(f"No trained models found in {models_dir}. Copy each model's manifest.json, booster.json "
                         f"and text_models.joblib into {models_dir}/<{'|'.join(MODEL_NAMES)}>/.")
    for name in names:
        missing = [f for f in ARTIFACT_FILES if not (models_dir / name / f).exists()]
        if missing:
            raise SystemExit(f"{models_dir / name} is missing {', '.join(missing)}")
    return {name: read_manifest(models_dir / name) for name in names}


def check_versions(name, manifest):
    """The artifact was fitted with specific library versions; a different one can change results."""
    import sklearn
    import xgboost

    for label, trained, installed in (("xgboost", manifest.get("xgboost_version"), xgboost.__version__),
                                      ("scikit-learn", manifest.get("sklearn_version"), sklearn.__version__)):
        if trained and trained != installed:
            print(f"Warning: {name} was trained with {label} {trained} but {installed} is installed", file=sys.stderr)


def ensure_bge(manifests, bge_dir, allow_download):
    """Make sure the BGE files exist and are the exact checkpoint every BGE model was trained against."""
    import pipeline as p

    wanted = {n: m["encoder_sha256"] for n, m in manifests.items() if uses_bge(m)}
    if not wanted:
        return None
    if any(not (Path(bge_dir) / f).exists() for f in BGE_FILES):
        if not allow_download:
            raise SystemExit(f"BGE-large files missing from {bge_dir}; rerun without --no-download")
        download_bge(bge_dir)
    found = p.fingerprints(bge_dir)
    for name, trained in wanted.items():
        if found != trained:
            raise SystemExit(f"{name} was trained against a different BGE-large checkpoint than the one in {bge_dir}.\n"
                             f"  trained: model.onnx {trained['model.onnx'][:16]}  tokenizer.json {trained['tokenizer.json'][:16]}\n"
                             f"  found:   model.onnx {found['model.onnx'][:16]}  tokenizer.json {found['tokenizer.json'][:16]}\n"
                             "Place the HDN copies of model.onnx and tokenizer.json in that folder instead.")
    return Path(bge_dir)


def show_drivers(table, hours, top):
    import suite

    path = table / f"{suite.label(hours)}_drivers.csv"
    import pandas as pd

    rows = pd.read_csv(path).nlargest(top, "predicted_probability")
    for _, row in rows.iterrows():
        print(f"  {row['encounter_num']}  risk {row['predicted_probability']:.1%} (baseline {row['baseline_probability']:.1%})")
        print(f"      groups  : {row['top_group_drivers']}")
        print(f"      features: {row['top_feature_drivers']}")


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--data", type=Path, help="folder of encounter CSVs to score")
    parser.add_argument("--part", default="0:1", metavar="LO:HI", help="hash segment of the data folder to score")
    parser.add_argument("--models", nargs="+", choices=MODEL_NAMES, help="default: every model that has an artifact")
    parser.add_argument("--models-dir", type=Path, default=HERE / "models")
    parser.add_argument("--out-dir", type=Path, default=HERE / "output")
    parser.add_argument("--as-of", type=float, nargs="+", metavar="HOURS",
                        help="cutoff times in hours after presentation, 0 to 6 (default 0 0.5 1 2 3 4 6)")
    parser.add_argument("--top", type=int, default=3, help="how many highest-risk encounters to explain (0 = none)")
    parser.add_argument("--threads", type=int, default=3)
    parser.add_argument("--gpu", action="store_true", help="embed on the GPU (needs onnxruntime-gpu and CUDA 12)")
    parser.add_argument("--download-bge", action="store_true", help="download BGE-large now, even if no model needs it")
    parser.add_argument("--no-download", action="store_true", help="never download; fail if BGE-large is missing")
    args = parser.parse_args()

    if args.download_bge:
        download_bge()
        if args.data is None:
            return
    if args.data is None:
        parser.error("--data is required")
    os.environ["SECOND_LOOK_GPU"] = "1" if args.gpu else "0"  # read by the kit's encoder

    import pipeline as p
    import suite

    manifests = find_models(args.models_dir, args.models)
    for name, manifest in manifests.items():
        check_versions(name, manifest)
    bge_dir = ensure_bge(manifests, BGE_DIR, not args.no_download)
    part = p.parse_part(args.part)
    as_of = args.as_of or list(suite.AS_OF_HOURS)

    for name in manifests:
        print(f"\n=== {name} ===", flush=True)
        out = args.out_dir / name
        suite.predict_all(args.models_dir / name, args.data, part, out, bge_dir, args.threads, shap=True, as_of=as_of,
                          embed_cache=HERE / "cache")
        if args.top:
            for hours in as_of:
                print(f"\n{name} at {suite.label(hours)}: highest-risk encounters")
                show_drivers(out, hours, args.top)
    print(f"\nPredictions and drivers written under {args.out_dir}")


if __name__ == "__main__":
    main()
