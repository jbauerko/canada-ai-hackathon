"""Binary calls and the narrow-vs-embedding disagreement flag, from probabilities and two configurable thresholds.

Pure functions, used by the API, the snapshot and the stored flags alike, so a patient can never be "flagged" on screen
and not in the database (or the reverse) for a given configuration.

- Worth investigating: either model can cross `investigate` independently.
- Confidence: the chance the call is right: the probability when flagged, one minus it when not.
- Disagreement: the narrow model (blind to the ECG and troponin) against the embedding model. "narrow_exceeds" is the
  flag that matters: narrow is higher than embedding by at least `margin`, so something outside the ECG and troponin
  may be driving risk. Also recorded: "narrow_only", "embedding_only".
"""
from __future__ import annotations

from . import config
from .schemas import Decision, Disagreement, Thresholds

EMBEDDING = "embedding"
NARROW = "embedding-narrow"
RAISING = ("narrow_exceeds", "narrow_only")
EPS = 1e-9


def current() -> Thresholds:
    """The thresholds from the current configuration (read each call, so a test or a restart can change them)."""
    return Thresholds(investigate=config.INVESTIGATE_THRESHOLD, margin=config.DISAGREEMENT_MARGIN)


def decide(probability: float, thresholds: Thresholds | None = None) -> Decision:
    th = thresholds or current()
    flagged = probability >= th.investigate - EPS
    return Decision(flagged=flagged, confidence=probability if flagged else 1.0 - probability,
                    probability=probability, threshold=th.investigate)


def compare(embedding: float, narrow: float, thresholds: Thresholds | None = None) -> Disagreement:
    th = thresholds or current()
    embedding_flagged = embedding >= th.investigate - EPS
    narrow_flagged = narrow >= th.investigate - EPS
    delta = narrow - embedding
    exceeds = delta >= th.margin - EPS
    if exceeds:
        kind = "narrow_exceeds"
    elif narrow_flagged and not embedding_flagged:
        kind = "narrow_only"
    elif embedding_flagged and not narrow_flagged:
        kind = "embedding_only"
    else:
        kind = "none"
    return Disagreement(kind=kind, embedding_flagged=embedding_flagged, narrow_flagged=narrow_flagged, delta=delta,
                        narrow_exceeds=exceeds, raises_flag=kind in RAISING, threshold=th.investigate, margin=th.margin)
