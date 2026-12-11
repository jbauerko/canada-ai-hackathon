"""Offline fit and inference for the two HDN model bundles."""

import csv
import hashlib
import os
from pathlib import Path
import random
import time

import numpy as np

import augment
import features
import loader
from numerical import ECG_FIELDS, SERIAL_NAMES, TEXT_DIMS, serial_row


STRUCTURED = features.columns(["demo", "sym_basic", "comorb_ind", "ecg_basic", "vit_raw",
                               "sym_exp", "sym_attr", "ecg_exp"])
TEXT = ["sparse_word", "sparse_char", *(f"bge_{s}_score" for s in TEXT_DIMS)]
PCA = [f"bge_{source}_pc{i + 1}" for source, dim in TEXT_DIMS.items() for i in range(dim)]
EXCLUDED_SYMPTOMS = {"chest_pain", *features.C.RADIATION_LEX}
EXCLUDED_ECG = {"st_elev", "st_depr", "t_inv", "nonspecific"}
ALLOWED_SYMPTOMS = (set(features.BASIC_SYM) | set(features.EXP_SYM)) - EXCLUDED_SYMPTOMS
ALLOWED_ECG = (set(features.ECG_BASIC.values()) | set(features.ECG_EXP.values())) - EXCLUDED_ECG
RESTRICTED_STRUCTURED = [key for key in STRUCTURED if key not in {
    "sym_chest_pain", "hx_chest_pain", *(f"sym_{key}" for key in features.C.RADIATION_LEX),
    *(key for key, component in features.ECG_BASIC.items() if component in EXCLUDED_ECG),
} and not key.startswith(("cp_q_", "att_"))]
RESTRICTED_SERIAL = [key for key in SERIAL_NAMES
                     if key not in {f"ecg_{component}_transition" for component in EXCLUDED_ECG}]
PHYSIOLOGY = features.columns(["vit_phys"])  # diastolic BP, RR, temperature, shock index, pulse pressure, MAP
FEATURES = {"benchmark": STRUCTURED,
            "benchmark-physiology": STRUCTURED + PHYSIOLOGY,
            "bge-compact-physiology": STRUCTURED + PHYSIOLOGY + TEXT, "bge-compact": STRUCTURED + TEXT,
            "bge-full": STRUCTURED + TEXT + PCA + SERIAL_NAMES,
            "benchmark-restricted": RESTRICTED_STRUCTURED,
            "bge-full-restricted": RESTRICTED_STRUCTURED + TEXT + PCA + RESTRICTED_SERIAL}
RESTRICTED = {"benchmark-restricted", "bge-full-restricted"}
SCENARIOS = {"arrival": (0., {"vit", "ecg"}), "initial-vitals": (6., {"ecg", "serial"}),
             "1h": (1., set()), "6h": (6., set())}
MODEL_FILES = ("model.onnx", "tokenizer.json")
BGE_DIM = 1024  # BGE-large-en-v1.5
SEGMENT_SALT = "second-look-v1"


def in_part(key, part, salt=SEGMENT_SALT):
    """Deterministic segment of an encounter ID: hash(salt, ID) in [lo, hi).

    Lets one read-only directory serve as several disjoint splits without moving or
    copying any file. The same ID always lands in the same segment."""
    lo, hi = part
    value = int(hashlib.sha256(f"{salt}:{key}".encode()).hexdigest()[:12], 16) / 16 ** 12
    return lo <= value < hi or (hi >= 1. and value == 1.)


def parse_part(text):
    lo, hi = (float(x) for x in text.split(":"))
    if not 0. <= lo < hi <= 1.:
        raise ValueError(f"Segment must satisfy 0 <= lo < hi <= 1, got {text}")
    return lo, hi


def read_values(path, column, kind):
    with Path(path).open(newline="", encoding="utf-8-sig") as stream:
        rows = csv.DictReader(stream)
        if not {"encounter_num", column}.issubset(rows.fieldnames or ()):
            raise ValueError(f"{path} requires encounter_num and {column}")
        out = {}
        for row in rows:
            key = row["encounter_num"]
            if not key or key in out:
                raise ValueError(f"Empty or duplicate encounter_num in {path}")
            value = float(row[column])
            if not 0. <= value <= 1. or kind is int and value not in (0., 1.):
                raise ValueError(f"Invalid {column} in {path}")
            out[key] = kind(value)
    if not out:
        raise ValueError(f"No encounters in {path}")
    return out


def restricted_inputs(observation):
    """Build both views from retained observations, using no raw text tokens."""
    symptoms = {key: state for key, state in observation["sym"].items() if key in ALLOWED_SYMPTOMS}
    history = observation["hx"] & ALLOWED_SYMPTOMS
    conditions = {key: value for key, value in observation["cond"].items() if key in features.ALL_COND}
    ecgs = [(t, {key: value for key, value in row.items() if key in ALLOWED_ECG})
            for t, row in observation["ecgs"]]
    ecgs = [(t, row) for t, row in ecgs if row]
    complaint_text = [f"{key.replace('_', ' ')}: {symptoms[key]}" for key in sorted(symptoms)]
    complaint_text.extend(f"{key.replace('_', ' ')}: historical" for key in sorted(history)
                          if symptoms.get(key) != "history")
    history_text = tuple(f"{key.replace('_', ' ')}: {'present' if value else 'denied'}"
                         for key, value in sorted(conditions.items()))
    ecg_text = "; ".join(f"{key.replace('_', ' ')}: {state}"
                         for key, state in sorted(ecgs[0][1].items())) if ecgs else ""
    cleaned = {**observation, "sym": symptoms, "hx": history, "attrs": {}, "cond": conditions,
               "has_complaint": bool(complaint_text), "n_cond_rows": len(conditions), "ecgs": ecgs}
    docs = (("; ".join(complaint_text),) if complaint_text else (), history_text,
            (ecg_text,) if ecg_text else ())
    return cleaned, docs


def load(directory, include_labels=False, kind="benchmark", part=(0., 1.)):
    directory = Path(directory)
    raw, audit = loader.load_split(directory, include={"preseting_complaint", "comorbities", "ecg", "vitals"})
    all_ids = sorted(raw["encounters"])
    if not all_ids or any(not key for key in all_ids):
        raise ValueError(f"No usable encounter IDs in {directory}")
    ids = [key for key in all_ids if in_part(key, part)]
    if not ids:
        raise ValueError(f"Segment {part} of {directory} contains no encounters")
    observations, documents = [], []
    for key in ids:
        observation = features.build_obs(raw, key)
        if kind in RESTRICTED:
            observation, docs = restricted_inputs(observation)
            observations.append(observation)
            documents.append(docs)
            continue
        observations.append(observation)
        fields = []
        for table, column in (("preseting_complaint", "complaint_text"), ("comorbities", "comorbities")):
            fields.append(tuple(dict.fromkeys(" ".join(r[column].split()) for r in raw.get(table, {}).get(key, ())
                                              if r.get(column) and r[column].strip())))
        ecgs = [r for r in raw.get("ecg", {}).get(key, ()) if r.get("t_h") is not None and 0 <= r["t_h"] <= 6]
        first = min(ecgs, key=lambda r: r["t_h"], default={})
        text = "; ".join(f"{column}: {' '.join(first[column].split())}" for column in ECG_FIELDS if first.get(column))
        documents.append((*fields, (text,) if text else ()))
    y = None
    if include_labels:
        labels = read_values(directory / "labels.csv", "label", int)
        if set(all_ids) != set(labels):
            raise ValueError(f"{directory} needs exactly one binary label per encounter")
        y = np.asarray([labels[key] for key in ids])
        if set(y) != {0, 1}:
            raise ValueError(f"Segment {part} of {directory} needs both classes present")
    return ids, observations, documents, y, audit.summary()


def fingerprints(directory):
    hashes = {}
    for name in MODEL_FILES:
        with (Path(directory) / name).open("rb") as stream:
            digest = hashlib.sha256()
            for chunk in iter(lambda: stream.read(1048576), b""):
                digest.update(chunk)
        hashes[name] = digest.hexdigest()
    return hashes


def load_cuda_libraries(ort):
    """Make pip-installed CUDA 12 / cuDNN 9 libraries (nvidia-*-cu12 wheels) visible to ONNX Runtime."""
    if hasattr(ort, "preload_dlls"):
        ort.preload_dlls()
        return
    import ctypes
    import glob
    import site

    roots = [Path(p) / "nvidia" for p in site.getsitepackages() + [site.getusersitepackages()]]
    for pattern in ("cuda_runtime", "cublas", "cufft", "curand", "cudnn"):
        for root in roots:
            for lib in sorted(glob.glob(str(root / pattern / "lib" / "*.so*"))):
                try:
                    ctypes.CDLL(lib, mode=ctypes.RTLD_GLOBAL)
                except OSError:
                    pass


def embed(documents, directory, threads):
    import onnxruntime as ort
    from tokenizers import Tokenizer

    texts = sorted({text for doc in documents for source in doc for text in source})
    if not texts:
        return {}
    ort.disable_telemetry_events()
    options = ort.SessionOptions()
    options.intra_op_num_threads = threads
    options.inter_op_num_threads = 1
    use_gpu = os.environ.get("SECOND_LOOK_GPU") == "1"
    if use_gpu:
        load_cuda_libraries(ort)
    if use_gpu and "CUDAExecutionProvider" not in ort.get_available_providers():
        raise RuntimeError("SECOND_LOOK_GPU=1 but onnxruntime has no CUDAExecutionProvider; "
                           "install onnxruntime-gpu and check the CUDA libraries")
    providers = ["CUDAExecutionProvider", "CPUExecutionProvider"] if use_gpu else ["CPUExecutionProvider"]
    session = ort.InferenceSession(str(directory / "model.onnx"), options, providers=providers)
    if use_gpu and session.get_providers()[0] != "CUDAExecutionProvider":
        raise RuntimeError("CUDA provider failed to load and ONNX Runtime fell back to CPU; "
                           "install the CUDA 12 / cuDNN 9 libraries or set USE_GPU = False")
    print("Embedding on", session.get_providers()[0], flush=True)
    step = 128 if use_gpu else 64
    tokenizer = Tokenizer.from_file(str(directory / "tokenizer.json"))
    tokenizer.enable_truncation(max_length=256)
    tokenizer.enable_padding(pad_id=tokenizer.token_to_id("[PAD]"))
    vectors = {}
    print(f"Embedding {len(texts)} distinct texts in batches of {step}", flush=True)
    begin = time.time()
    for start in range(0, len(texts), step):
        if start and (start // step) % 20 == 0:
            print(f"  {start}/{len(texts)} texts, {time.time() - begin:.0f}s", flush=True)
        batch = texts[start:start + step]
        tokens = tokenizer.encode_batch(batch)
        inputs = {"input_ids": np.asarray([t.ids for t in tokens], dtype=np.int64),
                  "attention_mask": np.asarray([t.attention_mask for t in tokens], dtype=np.int64),
                  "token_type_ids": np.asarray([t.type_ids for t in tokens], dtype=np.int64)}
        hidden = session.run(["last_hidden_state"], {x.name: inputs[x.name] for x in session.get_inputs()})[0]
        pooled = hidden[:, 0]
        pooled = unit(pooled)
        if pooled.shape != (len(batch), BGE_DIM) or not np.isfinite(pooled).all():
            raise ValueError("Expected finite 1024-dimensional BGE-large embeddings")
        vectors.update(zip(batch, pooled))
    return vectors


def unit(matrix):
    return matrix / np.maximum(np.linalg.norm(matrix, axis=1, keepdims=True), 1e-12)


def dense_sources(documents, vectors):
    for i in range(3):
        yield unit(np.asarray([np.mean([vectors[t] for t in doc[i]], axis=0) if doc[i]
                               else np.full(BGE_DIM, np.nan, dtype=np.float32) for doc in documents]))


def score_text(values, name, estimator):
    seen = np.asarray([bool(t) for t in values]) if name in {"sparse_word", "sparse_char"} else np.isfinite(values[:, 0])
    score = np.full(len(values), np.nan)
    if estimator is not None and seen.any():
        score[seen] = estimator.decision_function(values[seen])
    return score[:, None]


def fit_text(documents, vectors, labels, full):
    from sklearn.feature_extraction.text import TfidfVectorizer
    from sklearn.linear_model import LogisticRegression
    from sklearn.model_selection import StratifiedKFold
    from sklearn.pipeline import make_pipeline

    n = len(labels)
    complaint = np.asarray([" ".join(doc[0]) for doc in documents])
    inputs = [complaint, complaint, *dense_sources(documents, vectors)]
    learned, oof, source_pca = {}, [], []
    for i, (name, values) in enumerate(zip(TEXT, inputs)):
        is_sparse = i < 2
        present = np.asarray([bool(v) for v in values[:n]]) if is_sparse else np.isfinite(values[:n, 0])
        rows = np.flatnonzero(present)
        counts = np.bincount(labels[rows], minlength=2)
        result = np.full((len(values), 1), np.nan)
        estimator = None
        if counts.min() >= 5:
            def train(index):
                predictor = LogisticRegression(max_iter=1000)
                if is_sparse:
                    options = {"analyzer": "word", "ngram_range": (1, 2)} if i == 0 else {
                        "analyzer": "char_wb", "ngram_range": (3, 5)}
                    predictor = make_pipeline(TfidfVectorizer(**options, min_df=2, sublinear_tf=True,
                                                             max_features=25000), predictor)
                return predictor.fit(values[index], labels[index])

            for a, b in StratifiedKFold(5, shuffle=True, random_state=42).split(rows, labels[rows]):
                result[rows[b], 0] = train(rows[a]).decision_function(values[rows[b]])
            estimator = train(rows)
            result[n:] = score_text(values[n:], name, estimator)
        else:
            print(f"{name}: fewer than five documented examples in at least one class, channel stays missing")
        learned[name] = estimator
        oof.append(result)
    if full:
        for i, dim in enumerate(TEXT_DIMS.values()):
            texts = sorted({t for doc in documents[:n] for t in doc[i]})
            if not texts:
                source_pca.append(None)
                continue
            matrix = np.asarray([vectors[t] for t in texts], dtype=float)
            mean = matrix.mean(axis=0)
            _, _, right = np.linalg.svd(matrix - mean, full_matrices=False)
            components = np.zeros((dim, matrix.shape[1]))
            k = min(dim, len(right))
            components[:k] = right[:k]
            for axis in components[:k]:
                if axis[np.argmax(np.abs(axis))] < 0:
                    axis *= -1
            source_pca.append((mean, components))
    return {"scores": learned, "pca": source_pca}, oof + pca_blocks(documents, vectors, source_pca)


def pca_blocks(documents, vectors, fit):
    blocks = []
    for i, (dim, pair) in enumerate(zip(TEXT_DIMS.values(), fit)):
        result = np.full((len(documents), dim), np.nan)
        if pair is not None:
            mean, components = pair
            for row, doc in enumerate(documents):
                if doc[i]:
                    entries = np.asarray([vectors[t] for t in doc[i]], dtype=float)
                    result[row] = ((entries - mean) @ components.T).mean(axis=0)
        blocks.append(result)
    return blocks


def infer_text(documents, vectors, fitted):
    complaint = np.asarray([" ".join(doc[0]) for doc in documents])
    inputs = [complaint, complaint, *dense_sources(documents, vectors)]
    return [score_text(values, name, fitted["scores"][name]) for name, values in zip(TEXT, inputs)] + pca_blocks(
        documents, vectors, fitted["pca"])


def matrix(original, visible, text, kind, cutoff):
    rows = [features.features(o, cutoff) for o in visible]
    structured = RESTRICTED_STRUCTURED if kind in RESTRICTED else FEATURES[kind][:len(STRUCTURED) + (
        len(PHYSIOLOGY) if kind.endswith("-physiology") else 0)]
    parts = [np.asarray([[row[k] for k in structured] for row in rows], dtype=np.float32)]
    if kind.startswith("bge-"):
        show = np.asarray([(o["has_complaint"] and o["sym"] == src["sym"] and o["hx"] == src["hx"]
                            and o["attrs"] == src["attrs"], bool(o["n_cond_rows"]),
                            bool(o["ecgs"] and o["ecgs"][0][0] <= cutoff and o["ecgs"][0] == src["ecgs"][0]))
                           for src, o in zip(original, visible)])
        parts.extend(np.where(show[:, group, None], values, np.nan)
                     for group, values in zip((0, 0, 0, 1, 2, 0, 1, 2), text))
    if kind.startswith("bge-full"):
        serial = np.asarray([serial_row(o, cutoff) for o in visible])
        if kind in RESTRICTED:
            serial = serial[:, [SERIAL_NAMES.index(key) for key in RESTRICTED_SERIAL]]
        parts.append(serial)
    out = np.column_stack(parts).astype(np.float32, copy=False)
    if out.shape[1] != len(FEATURES[kind]):
        raise ValueError("Incompatible feature order or dimension")
    return out


def masked_copies(observations):
    return augment.v2_copies(observations, random.Random(42), augment.AugCfg())
