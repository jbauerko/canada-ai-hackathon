"""Time-aware review queue: a deterministic, evidence-driven prioritization order.

The queue's spine is fully deterministic and explainable — every position follows from
recorded evidence, so the same data at the same clock moment always produces the same
queue. Priority bands, in order: a clinician's escalation, recorded immediate triage
acuity (CTAS 1–2), a flag from either model (highest flagged estimate first),
an estimate still being computed (unknown is not
reassuring, longest waiting first), the remaining scored patients by score, and
patients the models cannot score. A missing CTAS never sinks a patient — unknown
acuity breaks ties, it does not outrank the estimate.

The optional Cohere rerank refines genuine ties only: it may reorder rows in the SAME
band whose scores sit within TIE_EPSILON of each other. It can never demote a strictly
higher estimate, never cross bands, and never outranks an escalation; when Cohere is
unavailable the local order is already the final order, so the queue never visibly
disagrees with itself.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
import json
import logging
from collections.abc import Collection
from typing import Literal

import httpx
from cohere.core import ApiError, ParsingError
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, model_validator

from cohere_kit.rerank import rank

from . import config, flags, outcomes
from .case_store import PRIMARY_CUTOFF_HOURS, CaseNotFound, CaseStore
from .optional_context import ContextBusy, cached_context
from .schemas import PatientSummary, ModelScore, utcnow

logger = logging.getLogger(__name__)
RERANK_LIMIT = 50
# Scores closer than this are clinically indistinguishable: the rerank may reorder
# them within a band. Anything wider is the model's call, not the reranker's.
TIE_EPSILON = 0.02
IMMEDIATE_ACUITY = (1, 2)
SYNTHETIC_SOURCES = {"demo_cohere", "gemmi_synth_fresh2"}
QUERY = (
    "Prioritize clinician review for possible acute myocardial infarction in an emergency department waiting queue. "
    "Consider documented ischemia-relevant ECG categories, troponin results and their change, vital signs, "
    "the saved MI estimate and its evidence contributions, and conflicting or missing evidence. "
    "A pending result is unknown and must not be treated as reassuring. "
    "Rank urgency for a second look, rather than simply sorting the estimate."
)
ACTIVE = {"waiting", "reviewing"}
STATES = {
    "review": "reviewing", "acknowledge": "reviewed", "escalate": "waiting",
    "return_to_queue": "waiting", "left": "left",
}
ReviewAction = Literal["review", "acknowledge", "escalate", "return_to_queue", "left"]


class ReviewRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")
    action: ReviewAction
    operator_label: str = Field(min_length=1, max_length=80)
    reason: str | None = Field(default=None, max_length=500)
    as_of: AwareDatetime | None = None
    clinician_confirmed_mi: bool | None = None
    received_mi_attention: bool | None = None

    @model_validator(mode="after")
    def require_reason(self):
        if self.action in {"escalate", "left", "return_to_queue"} and not self.reason:
            raise ValueError("A reason is required for this action")
        if self.action != "acknowledge" and (self.clinician_confirmed_mi is not None or self.received_mi_attention is not None):
            raise ValueError("Record the MI outcome or attention when marking the review complete")
        return self


class ReviewRow(PatientSummary):
    review_state: Literal["waiting", "reviewing", "reviewed", "left"]
    escalated: bool
    triage_acuity: int | None = None
    estimate_status: Literal["current", "pending", "failed", "unavailable"]
    score_as_of: datetime | None = None
    queue_rank: int | None = None
    had_mi: bool | None = None
    received_mi_attention: bool | None = None
    priority_reason: PriorityReason | None = None


class ReviewPage(BaseModel):
    items: list[ReviewRow]
    total: int
    waiting_total: int
    limit: int
    offset: int
    ranking: Literal["local", "cohere"]
    reranked_count: int = 0


class InvalidReview(ValueError):
    pass


PriorityReason = Literal["escalated", "ctas_immediate", "flagged", "estimate_pending", "score", "unscored"]


def _band(row: ReviewRow) -> tuple[int, PriorityReason]:
    """The priority band a row belongs to — the whole ordering story, shown as the row's
    reason. A clinician's escalation outranks everything; recorded CTAS 1–2 is an
    emergency; then the model's own call (flagged, then score); an estimate still being
    computed is unknown and not reassuring; patients the models cannot score close the
    queue. A missing CTAS is NOT low acuity — it never selects a band."""
    if row.escalated:
        return 0, "escalated"
    if row.triage_acuity in IMMEDIATE_ACUITY:
        return 1, "ctas_immediate"
    if row.flagged:
        return 2, "flagged"
    if row.estimate_status in ("pending", "failed"):
        return 3, "estimate_pending"
    if row.estimate_status == "current" and row.risks:
        return 4, "score"
    return 5, "unscored"


def _priority_score(row: ReviewRow) -> float:
    if row.narrow_flagged:
        return max(risk.score for risk in row.risks)
    return row.risks[0].score if row.risks else 0.0


def _order(rows: list[ReviewRow]) -> list[ReviewRow]:
    """Waiting patients first, then by priority band, then by score inside a band. A
    strictly higher estimate always outranks a lower one; recorded CTAS 3–5 breaks
    ties within a band (more acute first); the rest falls to longest wait and case id,
    so the same data always produces the same queue."""
    return sorted(rows, key=lambda row: (
        not row.waiting, _band(row)[0], -_priority_score(row),
        row.triage_acuity or 9, row.created_at, row.case_id,
    ))


_BASE = """
    SELECT p.id, p.name, p.age, p.sex, p.source, p.source_ref, p.hospital_num, p.admission_reason,
           p.created_at, p.updated_at, p.presentation_time,
           (SELECT a.created_at FROM alerts a
            WHERE a.patient_id=p.id AND unixepoch(a.created_at,'subsec')<=:clock
            ORDER BY a.id DESC LIMIT 1) AS alerted_at,
           unixepoch(COALESCE(p.presentation_time, p.created_at), 'subsec') AS entered,
           e.action, (SELECT v.clinician_confirmed_mi FROM review_events v
                      WHERE v.patient_id=p.id AND v.effective_at<=:stamp AND v.clinician_confirmed_mi IS NOT NULL
                      ORDER BY v.effective_at DESC, v.id DESC LIMIT 1) AS clinician_confirmed_mi,
           (SELECT v.received_mi_attention FROM review_events v
            WHERE v.patient_id=p.id AND v.effective_at<=:stamp AND v.received_mi_attention IS NOT NULL
            ORDER BY v.effective_at DESC, v.id DESC LIMIT 1) AS received_mi_attention,
           (SELECT v.action FROM review_events v WHERE v.patient_id=p.id AND v.effective_at<=:stamp
                      AND v.action!='review' ORDER BY v.effective_at DESC, v.id DESC LIMIT 1) AS priority_action,
           (SELECT CAST(trim(value.value->>'value') AS INTEGER) FROM entries note
            JOIN triage_assessments t ON t.entry_id=note.id, json_each(t.additional_findings) AS value
            WHERE note.patient_id=p.id AND unixepoch(t.assessed_at,'subsec')<=:clock
              AND lower(trim(value.value->>'label')) IN ('ctas', 'ctas level')
              AND trim(value.value->>'value') IN ('1','2','3','4','5')
            ORDER BY t.assessed_at DESC, note.seq DESC LIMIT 1) AS triage_acuity,
           j.status AS job_status, m.probability, COALESCE(m.cutoff_hours, n.cutoff_hours) AS cutoff_hours,
           COALESCE(m.group_drivers, n.group_drivers) AS group_drivers, m.artifact_sha256, n.probability AS narrow
    FROM patients p
    LEFT JOIN review_events e ON e.id = (
        SELECT v.id FROM review_events v WHERE v.patient_id=p.id AND v.effective_at<=:stamp
        ORDER BY v.effective_at DESC, v.id DESC LIMIT 1
    )
    LEFT JOIN score_jobs j ON j.patient_id=p.id
    LEFT JOIN model_predictions m ON m.patient_id=p.id AND m.model='embedding' AND m.cutoff_hours=(
        SELECT MAX(mp.cutoff_hours) FROM model_predictions mp WHERE mp.patient_id=p.id AND mp.model='embedding'
        AND unixepoch(p.presentation_time, 'subsec') + mp.cutoff_hours * 3600 <= :clock
    )
    LEFT JOIN model_predictions n ON n.patient_id=p.id AND n.model='embedding-narrow' AND n.cutoff_hours=COALESCE(
        m.cutoff_hours, (SELECT MAX(mp.cutoff_hours) FROM model_predictions mp
            WHERE mp.patient_id=p.id AND mp.model='embedding-narrow'
            AND unixepoch(p.presentation_time, 'subsec') + mp.cutoff_hours * 3600 <= :clock)
    )
    WHERE unixepoch(COALESCE(p.presentation_time, p.created_at), 'subsec') <= :clock
"""


def _stamp(value: datetime) -> str:
    return value.astimezone(timezone.utc).isoformat(timespec="microseconds")


def _as_row(raw, at: datetime) -> ReviewRow:
    probability = raw["probability"]
    narrow = raw["narrow"]
    cutoff = raw["cutoff_hours"]
    status = raw["job_status"]
    closes_at = raw["entered"] + PRIMARY_CUTOFF_HOURS * 3600
    score_time = None if cutoff is None else datetime.fromtimestamp(raw["entered"] + cutoff * 3600, timezone.utc)
    if status in {"pending", "failed"}:
        estimate = status
    elif probability is None and narrow is None:
        estimate = "unavailable"
    else:
        estimate = "current"
    state = STATES.get(raw["action"], "waiting")
    waiting = state in ACTIVE and at.timestamp() < closes_at
    comparison = flags.compare(probability, narrow) if probability is not None and narrow is not None else None
    full_flag = flags.decide(probability).flagged if probability is not None and estimate == "current" else None
    narrow_flag = flags.decide(narrow).flagged if narrow is not None and estimate == "current" else None
    row = ReviewRow(
        case_id=raw["id"], name=raw["name"], age=raw["age"], sex=raw["sex"], source=raw["source"],
        source_ref=raw["source_ref"], hospital_num=raw["hospital_num"], created_at=raw["entered"],
        summary=raw["admission_reason"],
        alerted_at=raw["alerted_at"],
        updated_at=raw["updated_at"], review_state=state, escalated=raw["priority_action"] == "escalate",
        triage_acuity=raw["triage_acuity"],
        estimate_status=estimate, score_as_of=score_time, waiting=waiting,
        had_mi=raw["clinician_confirmed_mi"] if not waiting else None,
        received_mi_attention=raw["received_mi_attention"] if not waiting else None,
        risks=[ModelScore(model=model, score=score) for model, score in
               ((flags.EMBEDDING, probability), (flags.NARROW, narrow)) if score is not None],
        flagged=bool(full_flag or narrow_flag) if estimate == "current" else None,
        embedding_flagged=full_flag, narrow_flagged=narrow_flag,
        flag=comparison.kind if comparison is not None and estimate == "current" else None,
    )
    row.priority_reason = _band(row)[1]
    return row


def _document(conn, row, raw, at: datetime) -> str:
    # Closed vocabulary, numeric data only. No notes, names, IDs, dates, or hospital details leave the app.
    cutoff = _stamp(row.score_as_of)
    entered = _stamp(row.created_at)
    ecg = conn.execute(
        """SELECT rhythm, st_segment, t_wave, q_wave, affected_region, conduction_abnormality FROM ecg
           WHERE patient_id=? AND unixepoch(performed_date_time) BETWEEN unixepoch(?) AND unixepoch(?)
           ORDER BY performed_date_time DESC, id DESC LIMIT 1""",
        (row.case_id, entered, cutoff),
    ).fetchone()
    troponin = conn.execute(
        """SELECT value FROM labs WHERE patient_id=? AND test_name='High-sensitivity troponin I'
           AND unixepoch(collection_time) BETWEEN unixepoch(?) AND unixepoch(?) AND unixepoch(result_available_time)<=unixepoch(?)
           ORDER BY result_available_time DESC, id DESC LIMIT 2""",
        (row.case_id, entered, cutoff, cutoff),
    ).fetchall()
    vitals = conn.execute(
        """SELECT vital_type, value FROM vitals WHERE patient_id=?
           AND unixepoch(measurement_time) BETWEEN unixepoch(?) AND unixepoch(?)
           ORDER BY measurement_time DESC, id DESC""", (row.case_id, entered, cutoff),
    )
    latest_vitals = {}
    for vital in vitals:
        latest_vitals.setdefault(vital["vital_type"], vital["value"])
    groups = json.loads(raw["group_drivers"])
    payload = {
        "estimated_mi_probability": raw["probability"],
        "narrow_estimated_mi_probability": raw["narrow"],
        "minutes_since_triage": int((at - row.created_at).total_seconds() / 60),
        "minutes_since_score": int((at - row.score_as_of).total_seconds() / 60),
        "narrow_model_disagreement": row.flag or "none",
        "ecg": dict(ecg) if ecg is not None else "unavailable",
        "hs_troponin_i_ng_per_L_newest_first": [value["value"] for value in troponin] or "no result available",
        "vitals": latest_vitals,
        "model_contributions_pp": {key: groups[key] for key in ("ECG", "Troponin", "Vitals", "Laboratory results") if key in groups},
    }
    # JSON values are valid YAML, and top-level lines keep field names visible to Rerank.
    return "\n".join(f"{key}: {json.dumps(value, sort_keys=True)}" for key, value in payload.items())


def _eligible(rows: list[ReviewRow], use_cohere: bool, replay_labels: Collection[str] | None,
              already_reviewed: Collection[str]) -> list[ReviewRow]:
    """Rows the optional Cohere rerank may look at: active, un-escalated, scored, synthetic-source
    records only — no app-patient identity ever leaves the app."""
    if not (use_cohere and config.CO_API_KEY):
        return []
    return [row for row in rows
            if row.waiting and not row.escalated and row.estimate_status == "current"
            and row.source in SYNTHETIC_SOURCES
            and (replay_labels is None or row.source_ref in replay_labels)
            and row.case_id not in already_reviewed]


def _tie_groups(candidates: list[ReviewRow]) -> list[list[ReviewRow]]:
    """The only groups whose relative order the rerank may change: same priority band and
    scores within TIE_EPSILON of the group's highest score (candidates arrive in queue
    order, so the first member of each group is its highest score — no chaining across
    the epsilon). Everything else — a strictly higher estimate, another band, a
    clinician escalation — is outside the rerank's authority."""
    groups: list[list[ReviewRow]] = []
    for row in candidates:
        if not row.risks:
            continue
        score = _priority_score(row)
        for group in groups:
            if _band(group[0])[0] == _band(row)[0] and abs(_priority_score(group[0]) - score) <= TIE_EPSILON:
                group.append(row)
                break
        else:
            groups.append([row])
    return [group for group in groups if len(group) > 1]


def page(store: CaseStore, at: datetime, query: str | None, limit: int, offset: int, use_cohere: bool,
         *, source: str | None = None, replay_labels: Collection[str] | None = None,
         already_reviewed: Collection[str] = ()) -> ReviewPage:
    with store._conn() as conn:
        where = " AND p.source=:source" if source else ""
        records = conn.execute(_BASE + where, {"stamp": _stamp(at), "clock": at.timestamp(), "source": source}).fetchall()
        raw = {row["id"]: row for row in records}
        rows = _order([_as_row(row, at) for row in records])
        # Whole tie-groups only, bounded: the rerank sees at most RERANK_LIMIT documents.
        tie_groups, total = [], 0
        for group in _tie_groups(_eligible(rows, use_cohere, replay_labels, already_reviewed)):
            if total + len(group) > RERANK_LIMIT:
                break
            tie_groups.append(group)
            total += len(group)
        members = [row for group in tie_groups for row in group]
        documents = [_document(conn, row, raw[row.case_id], at) for row in members]

    reranked_count = 0
    if documents:
        try:
            indices = cached_context("review-rerank", [config.RERANK_MODEL, QUERY, documents],
                                     lambda: [result.index for result in rank(QUERY, documents, model=config.RERANK_MODEL,
                                                                               top_n=len(documents))])
            if sorted(indices) != list(range(len(documents))):
                raise ValueError("Incomplete rerank order")
            member_at = {row.case_id: position for position, row in enumerate(members)}
            relevance = {index: position for position, index in enumerate(indices)}
            # Within each tie-group, take the reranker's order; the group's slots in the
            # queue (and everything outside the group) are untouched.
            group_iterators = {}
            for group in tie_groups:
                order = sorted(group, key=lambda row: relevance[member_at[row.case_id]])
                iterator = iter(order)
                for row in order:
                    group_iterators[row.case_id] = iterator
            rows = [next(group_iterators[row.case_id]) if row.case_id in group_iterators else row for row in rows]
            reranked_count = len(members)
        except (ContextBusy, ApiError, ParsingError, httpx.RequestError, ValueError) as exc:
            logger.info("Review queue using local order (%s)", type(exc).__name__)

    for index, row in enumerate((item for item in rows if item.waiting), start=1):
        row.queue_rank = index
    needle = (query or "").strip().casefold()
    if needle:
        rows = [row for row in rows if any(needle in (value or "").casefold()
                                           for value in (row.name, row.case_id, row.source_ref, row.summary))]
    if offset and offset >= len(rows):
        offset = max(0, len(rows) - 1) // limit * limit
    items = rows[offset:offset + limit]
    for row in items:
        if row.had_mi is None and row.source in SYNTHETIC_SOURCES and at >= row.created_at + timedelta(hours=PRIMARY_CUTOFF_HOURS):
            row.had_mi = outcomes.had_mi(row.source_ref, source=row.source)
    return ReviewPage(items=items, total=len(rows), waiting_total=sum(row.waiting is True for row in rows), limit=limit, offset=offset,
                      ranking="cohere" if reranked_count else "local", reranked_count=reranked_count)


def record(store: CaseStore, case_id: str, request: ReviewRequest) -> None:
    at = request.as_of or utcnow()
    with store.bulk_write() as conn:
        params = {"stamp": _stamp(at), "clock": at.timestamp(), "patient": case_id}
        row = conn.execute(_BASE + " AND p.id=:patient", params).fetchone()
        if row is None:
            if conn.execute("SELECT 1 FROM patients WHERE id=?", (case_id,)).fetchone() is None:
                raise CaseNotFound(case_id)
            raise InvalidReview("The patient had not entered the queue at that time.")
        conn.execute(
            """INSERT INTO review_events (patient_id, action, operator_label, reason, effective_at, recorded_at,
                       model_probability, model_cutoff_hours, model_artifact, clinician_confirmed_mi,
                       received_mi_attention) VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
            (case_id, request.action, request.operator_label, request.reason, _stamp(at), _stamp(utcnow()),
             row["probability"], row["cutoff_hours"] if row["probability"] is not None else None, row["artifact_sha256"], request.clinician_confirmed_mi,
             request.received_mi_attention),
        )


def clinician_concern(store: CaseStore, case_id: str) -> str | None:
    """The reason on the patient's standing escalation, or None when they are not currently flagged."""
    with store._conn() as conn:
        row = conn.execute(
            """SELECT action, reason FROM review_events WHERE patient_id=? AND action!='review'
               ORDER BY effective_at DESC, id DESC LIMIT 1""", (case_id,),
        ).fetchone()
    return row["reason"] if row is not None and row["action"] == "escalate" else None


def history(store: CaseStore, case_id: str, at: datetime) -> list[dict]:
    with store._conn() as conn:
        if conn.execute("SELECT 1 FROM patients WHERE id=?", (case_id,)).fetchone() is None:
            raise CaseNotFound(case_id)
        rows = conn.execute(
            """SELECT action, operator_label, reason, effective_at, recorded_at, model_probability,
                      model_cutoff_hours, model_artifact, clinician_confirmed_mi, received_mi_attention
               FROM review_events WHERE patient_id=? AND effective_at<=?
               ORDER BY effective_at DESC, id DESC LIMIT 50""",
            (case_id, _stamp(at)),
        ).fetchall()
    events = [dict(row) for row in rows]
    for event in events:
        for key in ("clinician_confirmed_mi", "received_mi_attention"):
            if event[key] is not None:
                event[key] = bool(event[key])
    return events
