# Cohere kit

App-owned adapters ported from the Stage 2 reference kit. The package covers the Cohere calls used by Second Look and the synthetic demo generator. It uses the backend environment for credentials. The application passes its configured model ID into each adapter.

- `client.py` owns SDK clients, retries, timing logs, and text block handling.
- `chat.py` and `extract.py` handle plain chat and schema-validated extraction.
- `parse.py`, `vision.py`, and `transcribe.py` handle document images, photos, and audio.
- `translate.py` exposes plain-text translation and schema-validated batches.
- `embed.py` and `rerank.py` provide retrieval primitives. The app owns the index and citation checks.

Run `.venv/bin/python -B scripts/smoke_test.py` from `backend/` for live checks with synthetic inputs. No demo database or guideline index is required.
