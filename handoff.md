# Handoff: system (non-model) notes

## Stack and layout
- **Backend** `backend/` — FastAPI + Cohere, Python 3.12 (`backend/.venv`). `app/` holds the API, the SQLite store, importers and the Cohere calls (extraction, transcribe, translate, vision, guidance RAG).
- **Frontend** `frontend/` — Next.js 16 (read `node_modules/next/dist/docs` before using Next APIs), React 19, Tailwind. Live UI follows Julian's printed-chart design (`frontend/DESIGN.md`: warm stone neutrals, no slate; red only flags risk).
- **Contract** `docs/api-contract.md` is the source of truth for endpoints and types. Update it with any API change.

## Run it
```
cd backend && source .venv/bin/activate && cp .env.example .env   # add CO_API_KEY
uvicorn app.main:app --reload --port 8000
cd frontend && npm install && npm run dev                          # http://localhost:3000
cd backend && python -m unittest discover -s tests                 # ~90 tests, no network or key needed
```
If the UI can't reach the backend it falls back to an in-file mock (banner shown). `uvicorn --reload` can wedge after many edits; Ctrl+C and restart.

## Config (backend env, see `.env.example`)
`CO_API_KEY`, Cohere model ids, `DATABASE_PATH` (defaults to the checked-in `backend/data/demo.sqlite3` for the app), `INVESTIGATE_THRESHOLD` (0.10) and `DISAGREEMENT_MARGIN` (0.10), both validated as numbers in (0,1) at startup. The demo outcomes are bundled in `backend/data/demo_labels/`. After changing a threshold run `python scripts/recompute_flags.py`.

## Database (SQLite)
- WAL, foreign keys on, one short-lived connection per call, writes are single transactions (case creation and note-adding store the note, extraction merge and assessment together; Cohere is called before any write).
- Versioned, checksummed migrations in `app/db.py` (append-only; editing a shipped one is refused, so is opening a newer DB). Current version 4.
  1 patients/notes/risk factors/assessments · 2 `model_predictions` · 3 raw HDN tables (comorbidities, admission_reasons, ecg, vitals, labs, imaging) with vocabularies enforced by CHECKs (**upgrading deletes imported patients; re-import**) · 4 `model_flags`.
- Raw data is stored in the models' schema (`app/hdn_schema.py`); computed features are never stored, only predictions and flags. Outcome labels are never stored.
- Deleting a patient cascades through every table.
- Git-ignored: the DB and its `-wal`/`-shm` files.

## Data and scripts (`backend/scripts/`, run from `backend/`)
- `import_synthetic.py --source <dir>` (or `$SYNTHETIC_DATA_DIR`): loads the GEMMI-shaped cohort, idempotent, all-or-nothing. Mapping to the raw schema is in `app/gemmi_mapping.py`; unmapped values are counted, never guessed.
- `score_patients.py --labels-dir <dir>`: runs models, stores predictions and flags, prints accuracy. Needs the artifacts in `backend/model/models/` and downloads BGE-large (~1.3 GB) on first use.
- `recompute_flags.py`, `seed.py` (demo patients), plus demo-cohort tools: `make_gemsim_cohort.py`, `make_scenarios.py`, `eval_synthetic.py`, `make_cohere_patients.py`.

## API surface (beyond the basics)
`/patients` (search, paging), `/cases` and `/cases/{id}` (+ `/entries`, `/predictions`, `/flags`, `/snapshot?hours=`, `/guidance`, `/risk`), `/config/thresholds`, `/benchmarks/unmasked-baseline`, `/intake-parse`, `/entry-parse`, `/vision`, `/transcribe`, `/translate`, `/health`.

## Frontend notes
- Four UI languages (en/fr/hi/pa) in `lib/i18n`; adding a key to `en.ts` forces all four. Clinical content is translated on demand and never stored; verbatim evidence quotes are never translated. Non-English strings were machine-written: get them reviewed.
- The open case is persisted in `localStorage`; "Switch patient" returns to the list.
- Time slider fetches `/snapshot`; the chart shows nothing after the slider's hour.

## Team workflow and gotchas
- Several people and sessions edit the same tree. Pull before pushing; Aarya (intake forms, delete), Julian (design, sidebar, vision/guidance), Parth (`feature/second-look-integration`, a separate scoring layer, unmerged and likely to collide with the store).
- `frontend/package-lock.json` churns when run with a different npm (strips `libc` markers); don't commit that diff.
- A fresh checkout's `tsc` reports a missing `LayoutProps` until Next has generated its types.
- Cohere errors are not yet mapped to 502/503 on the create/add-note routes.

## Not done
- App-created patients have no raw record, so the trained models cannot score them (they use the mock scorer). Extraction needs to write the raw HDN tables.
- No auth, single-process SQLite, CORS allows only `localhost:3000`.
