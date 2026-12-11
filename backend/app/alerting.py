"""SMS alerting (Twilio, outbound only): the threshold rule and the sender.

After every assessment the backend commits — case creation and each entry —
the rule is evaluated in a background task against the assessment just
written. Fire when the score is at or above ALERT_THRESHOLD and at least one
of: no alert exists yet for the case; the previous assessment was below the
threshold (an upward crossing); or the score has climbed another
ALERT_RE_DELTA above the last alert's score. An assessment below the
threshold re-arms the crossing, so a second dip-and-rise alerts again.

Alerting never blocks or fails the triggering request: with no Twilio
credentials or recipients configured the rule still runs and the would-be
message is recorded as "skipped"; a Twilio error is recorded on the alert
row, never surfaced as a 5xx.
"""
from __future__ import annotations

import logging
import uuid

from . import config
from .case_store import CaseStore
from .schemas import Alert, RiskAssessment, utcnow

logger = logging.getLogger(__name__)


def evaluate(
    store: CaseStore, case_id: str, name: str | None, trigger_title: str, risk: RiskAssessment
) -> None:
    """Run the alert rule for the assessment just committed and record the outcome.

    Runs as a FastAPI background task, after the response is gone: it never
    raises into the caller — a failure is logged, and rule decisions are
    recorded as alert rows.
    """
    try:
        _evaluate(store, case_id, name, trigger_title, risk)
    except Exception:  # noqa: BLE001 -- a background task must never take the request down with it
        logger.exception("Alert evaluation failed for case %s", case_id)


def _evaluate(
    store: CaseStore, case_id: str, name: str | None, trigger_title: str, risk: RiskAssessment
) -> None:
    threshold = config.ALERT_THRESHOLD
    score_before = _previous_score(store, case_id, risk)
    last_alert = store.latest_alert(case_id)
    fires = risk.score >= threshold and (
        last_alert is None  # the first alert for this case
        or score_before is None
        or score_before < threshold  # an upward crossing
        or risk.score >= last_alert.score_after + config.ALERT_RE_DELTA
    )
    if not fires:
        logger.info(
            "alert evaluation: case %s score %.4g before %s threshold %.4g | no alert",
            case_id, risk.score, score_before, threshold,
        )
        return
    message = build_message(case_id, name, trigger_title, risk.score, score_before, threshold)
    status, error = _send(message)
    store.insert_alert(case_id, Alert(
        alert_id=uuid.uuid4().hex,
        score_before=score_before,
        score_after=risk.score,
        score_threshold=threshold,
        trigger_title=trigger_title,
        message=message,
        status=status,
        created_at=utcnow(),
    ), error)
    logger.info(
        "alert evaluation: case %s score %.4g before %s threshold %.4g after %r | fired, %s",
        case_id, risk.score, score_before, threshold, trigger_title, status,
    )


def _previous_score(store: CaseStore, case_id: str, risk: RiskAssessment) -> float | None:
    """The score of the assessment before the one just committed; None when there was none."""
    assessments = store.latest_assessments(case_id, limit=2)
    if assessments and assessments[0].assessed_at == risk.assessed_at:
        # The usual flow: the newest stored row IS the assessment just written.
        previous = assessments[1] if len(assessments) > 1 else None
    else:
        # A trained model's standing prediction was evaluated without a new row,
        # so the newest stored row is already the previous assessment.
        previous = assessments[0] if assessments else None
    return previous.score if previous is not None else None


def build_message(
    case_id: str, name: str | None, trigger_title: str, score_after: float,
    score_before: float | None, threshold: float,
) -> str:
    """The exact SMS text per the contract (one segment). Null name reads "patient";
    a null score_before (the first assessment) drops the "up from" clause."""
    movement = f", up from {score_before}" if score_before is not None else ""
    return (
        f'MI RISK ALERT \u2014 {name or "patient"} (case {case_id[:4]}): risk {score_after}{movement} '
        f'after "{trigger_title}". Threshold {threshold}. Open the case in MI Risk.'
    )


def _recipients() -> list[str]:
    return [number.strip() for number in config.ALERT_PHONE_NUMBERS.split(",") if number.strip()]


def _send(message: str) -> tuple[str, str | None]:
    """Send the SMS to every configured recipient. Returns (status, error detail);
    raises nothing — a Twilio failure is a "failed" alert, not an exception."""
    recipients = _recipients()
    if not (config.TWILIO_ACCOUNT_SID and config.TWILIO_AUTH_TOKEN and config.TWILIO_PHONE_NUMBER
            and recipients):
        return "skipped", None  # the rule still evaluated; the message is recorded on the alert row
    from twilio.rest import Client  # imported lazily: this module loads without credentials or the package

    try:
        client = Client(config.TWILIO_ACCOUNT_SID, config.TWILIO_AUTH_TOKEN)
        for to in recipients:
            client.messages.create(to=to, from_=config.TWILIO_PHONE_NUMBER, body=message)
    except Exception as e:  # noqa: BLE001 -- Twilio rejected the send; the request that fired it stays 2xx
        logger.warning("Twilio send failed for %d recipient(s): %s", len(recipients), e)
        return "failed", str(e) or type(e).__name__
    return "sent", None
