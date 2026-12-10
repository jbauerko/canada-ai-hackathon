"""FastAPI app shell.

TODO(implementation): routes planned —
- POST /cases                       create a patient case
- POST /cases/{id}/stage/{a|b|c}/input   intake note -> extract -> merge -> score
- POST /cases/{id}/counterfactual   'what-if' rescoring for the UI
- GET  /cases/{id}/events           SSE stream of agent loop events

Run: .venv/Scripts/uvicorn app.main:app --reload --port 8000
"""
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

app = FastAPI(title="MI Risk Assessment API")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:3000"],  # Next.js dev server
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/health")
def health() -> dict:
    return {"ok": True}
