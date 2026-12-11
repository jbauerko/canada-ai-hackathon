"""Format documented model evidence available at a single scoring cutoff."""

from .hdn_schema import VITAL_UNITS
from .schemas import PatientProfile, Snapshot, SnapshotLab


def _fmt_hours(hours: float) -> str:
    minutes = round(hours * 60)
    whole_hours, minutes = divmod(minutes, 60)
    return f"{whole_hours} h {minutes:02d} min" if whole_hours else f"{minutes} min"


def evidence_text(feature: str, profile: PatientProfile | None, snap: Snapshot | None) -> str | None:
    """The patient's actual findings in one evidence group, as compact text.

    Pure: the caller supplies the snapshot, so tests need no database. Returns
    None when nothing is on record for the category."""
    name = feature.strip().lower()
    if profile is not None and ("demographic" in name or name in ("age", "sex")):
        parts = [
            f"{profile.age} years old" if profile.age is not None else None,
            profile.sex,
        ]
        return ", ".join(p for p in parts if p) or None
    if snap is None:
        return None
    if "troponin" in name:
        troponins = [lab for lab in snap.labs if "troponin" in lab.test_name.lower()]
        resulted = sorted((lab for lab in troponins if lab.value is not None and lab.status == "resulted"),
                          key=lambda lab: lab.resulted_hours)
        if not resulted:
            return "Result pending" if troponins else None
        return " · ".join(f"{lab.value:g} {lab.unit} ({_fmt_hours(lab.resulted_hours)})" for lab in resulted)
    if "laborator" in name or name == "labs":
        resulted = sorted((lab for lab in snap.labs if "troponin" not in lab.test_name.lower()
                           and lab.status == "resulted" and lab.value is not None),
                          key=lambda lab: lab.resulted_hours, reverse=True)
        return " · ".join(f"{lab.test_name} {lab.value:g} {lab.unit} ({_fmt_hours(lab.resulted_hours)})"
                          for lab in resulted) or None
    if "ecg" in name:
        if not snap.ecgs:
            return None
        latest = max(reversed(snap.ecgs), key=lambda ecg: ecg.hours)
        fields = sorted(latest.findings.items(), key=lambda item: item[1] in {"Normal", "None"})
        findings = ", ".join(f"{key.replace('_', ' ')}: {value}" for key, value in fields)
        return f"{findings} ({_fmt_hours(latest.hours)})" if findings else None
    if "vital" in name:
        first = {}
        for vital in sorted(snap.vitals, key=lambda record: record.hours):
            for key, value in vital.values.items():
                first.setdefault(key, (value, vital.hours))
        return " · ".join(f"{key} {value:g} {VITAL_UNITS.get(key, '')} ({_fmt_hours(hours)})"
                          for key, (value, hours) in first.items()) or None
    if "complaint" in name or "presenting" in name:
        return snap.complaint
    if "history" in name or "comorbid" in name:
        return ", ".join(snap.comorbidities) or None
    if "reason" in name:
        return ", ".join(snap.admission_reasons) or None
    if "imaging" in name:
        return ", ".join(f"{i.modality} at {_fmt_hours(i.hours)}" for i in snap.imaging) or None
    return None


def group_values(snapshot: Snapshot) -> dict[str, str]:
    groups = {group for prediction in snapshot.predictions for group in prediction.group_drivers}
    return {group: value for group in sorted(groups) if (value := evidence_text(group, None, snapshot))}


def _lab_source(lab: SnapshotLab) -> str:
    return (f"{lab.test_name} — collected {_fmt_hours(lab.collected_hours)}, "
            f"resulted {_fmt_hours(lab.resulted_hours)} after presentation")


def source_text(feature: str, snap: Snapshot | None) -> str | None:
    """One sentence on which recorded resource supplied a group's evidence: hover provenance.

    Pure, like evidence_text, and it mirrors the same record selection so the
    sentence always describes exactly the records the value line shows.
    Returns None when nothing is on record for the category."""
    name = feature.strip().lower()
    if snap is None:
        return None
    if "troponin" in name:
        troponins = [lab for lab in snap.labs if "troponin" in lab.test_name.lower()]
        resulted = sorted((lab for lab in troponins if lab.value is not None and lab.status == "resulted"),
                          key=lambda lab: lab.resulted_hours)
        if resulted:
            return " · ".join(_lab_source(lab) for lab in resulted)
        if troponins:
            first = min(troponins, key=lambda lab: lab.collected_hours)
            return (f"{first.test_name} — collected {_fmt_hours(first.collected_hours)}, "
                    "result not yet available")
        return None
    if "laborator" in name or name == "labs":
        resulted = sorted((lab for lab in snap.labs if "troponin" not in lab.test_name.lower()
                           and lab.status == "resulted" and lab.value is not None),
                          key=lambda lab: lab.resulted_hours, reverse=True)
        return " · ".join(_lab_source(lab) for lab in resulted) or None
    if "ecg" in name:
        if not snap.ecgs:
            return None
        latest = max(reversed(snap.ecgs), key=lambda ecg: ecg.hours)
        return f"ECG tracing performed {_fmt_hours(latest.hours)} after presentation"
    if "vital" in name:
        if not snap.vitals:
            return None
        first = min(snap.vitals, key=lambda record: record.hours)
        return f"Vital signs recorded {_fmt_hours(first.hours)} after presentation"
    if "complaint" in name or "presenting" in name:
        return "Presenting complaint recorded at triage" if snap.complaint else None
    if "history" in name or "comorbid" in name:
        return "Medical history known at presentation" if snap.comorbidities else None
    if "reason" in name:
        return "Admission reasons recorded at presentation" if snap.admission_reasons else None
    if "imaging" in name:
        return " · ".join(f"{i.modality} ordered {_fmt_hours(i.hours)} after presentation"
                          for i in snap.imaging) or None
    return None


def group_sources(snapshot: Snapshot) -> dict[str, str]:
    """Provenance for `group_values`: the recorded resource behind each group's value."""
    groups = {group for prediction in snapshot.predictions for group in prediction.group_drivers}
    return {group: source for group in sorted(groups) if (source := source_text(group, snapshot))}
