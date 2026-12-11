"""Replay and queue regression tests with isolated data and mocked Cohere."""
from datetime import datetime, timedelta, timezone
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest import mock
from uuid import uuid4

from app import live_scoring, ml_tool, review_queue, snapshot
from app.case_store import CaseStore
from app.schemas import Alert, Entry, EntryType, Extraction, PatientProfile, utcnow

TRIAGE = datetime(2026, 1, 1, 8, tzinfo=timezone.utc)


class QueueTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.store = CaseStore(str(Path(directory.name) / "queue.sqlite3"))
        self.store.init()

    def patient(self, name, probability, start=TRIAGE, source="demo_cohere"):
        with self.store.bulk_write() as conn:
            patient = uuid4().hex
            conn.execute(
                """INSERT INTO patients (id,source,source_ref,name,presentation_time,created_at,updated_at)
                   VALUES (?,?,?,?,?,?,?)""",
                (patient, source, patient if source != "app" else None, name,
                 start.strftime("%Y-%m-%dT%H:%M:%SZ"), start.isoformat(), start.isoformat()),
            )
            if probability is not None:
                self.store.save_predictions(conn, [
                    (patient, "embedding", 0, probability, 0.05, {"ECG": 1.0}, [], "a" * 64, utcnow()),
                    (patient, "embedding", 6, probability + .01, 0.05, {"ECG": 1.0}, [], "a" * 64, utcnow()),
                ])
        return patient

    def test_alert_visible_in_queue_and_patient_list_after_its_timestamp(self):
        patient = self.patient("Demo", .41)
        alerted_at = TRIAGE + timedelta(minutes=15)
        self.store.insert_alert(patient, Alert(
            alert_id=uuid4().hex, score_before=None, score_after=.8, score_threshold=.7,
            trigger_title="Test", message="Synthetic alert", status="skipped", created_at=alerted_at,
        ))
        for at, expected in ((TRIAGE, None), (alerted_at, alerted_at.isoformat())):
            with self.subTest(at=at):
                queue = review_queue.page(self.store, at, None, 20, 0, False)
                patients, _ = self.store.list_patients(as_of=at)
                self.assertEqual(queue.items[0].alerted_at, expected)
                self.assertEqual(patients[0].alerted_at, expected)

    def test_rerank_orders_before_paging_keeps_escalation_and_sends_no_identity(self):
        first = self.patient("Confidential one", .41)
        second = self.patient("Confidential two", .40)
        urgent = self.patient("Clinician override", .01)
        future = self.patient("Future encounter", .9, TRIAGE + timedelta(hours=1))
        app_case = self.patient("Clinical chart", .02, source="app")
        at = TRIAGE + timedelta(minutes=10)
        review_queue.record(self.store, urgent, review_queue.ReviewRequest(
            action="escalate", operator_label="Test RN", reason="Urgent clinician review", as_of=at
        ))
        with mock.patch.object(review_queue.config, "CO_API_KEY", "fake"), mock.patch.object(
            review_queue, "rank", return_value=[SimpleNamespace(index=1), SimpleNamespace(index=0)]
        ) as rerank:
            page = review_queue.page(self.store, at, None, 2, 0, True)
            self.assertEqual([row.case_id for row in page.items], [urgent, second])
            self.assertEqual([row.queue_rank for row in page.items], [1, 2])
            self.assertEqual(page.ranking, "cohere")
            following = review_queue.page(self.store, at, None, 2, 2, True)
            self.assertEqual([row.case_id for row in following.items], [first, app_case])
            self.assertNotIn(future, [row.case_id for row in following.items])
            rerank.assert_called_once()
            documents = " ".join(rerank.call_args.args[1])
            for private in (first, second, app_case, "Confidential", "Clinical chart"):
                self.assertNotIn(private, documents)

    def test_rerank_cannot_demote_a_strictly_higher_score(self):
        """The reranker's text judgment may not invert the model: a 0.9 estimate stays
        above a 0.12 one no matter what Cohere says — the queue is evidence-driven."""
        quiet = self.patient("Quiet high score", .9)
        loud = self.patient("Dramatic lower score", .12)
        with mock.patch.object(review_queue.config, "CO_API_KEY", "fake"), mock.patch.object(
            review_queue, "rank", return_value=[SimpleNamespace(index=1), SimpleNamespace(index=0)]
        ) as rerank:
            page = review_queue.page(self.store, TRIAGE, None, 10, 0, True)
        self.assertEqual([row.case_id for row in page.items], [quiet, loud])
        self.assertEqual(page.ranking, "local")  # the inversion was refused, so nothing was reranked
        rerank.assert_not_called()  # no tie: the rerank had no authority to ask
        self.assertEqual([row.priority_reason for row in page.items], ["flagged", "flagged"])

    def test_missing_ctas_no_longer_sinks_the_highest_score(self):
        """A recorded CTAS 3 must not outrank a much higher MI estimate just because the
        high-risk patient has no recorded acuity — unknown acuity is not low acuity."""
        sprain = self.patient("Recorded CTAS 3", .05)
        with self.store.bulk_write() as conn:
            entry = uuid4().hex
            conn.execute("INSERT INTO entries(id,patient_id,type,title,content,created_at) VALUES (?,?,?,?,?,?)",
                         (entry, sprain, "intake", "Triage", "Recorded CTAS", TRIAGE.isoformat()))
            conn.execute("""INSERT INTO triage_assessments(entry_id,assessed_at,medical_history,medications,additional_findings)
                            VALUES (?,?,'[]','[]','[{"label":"CTAS","value":"3"}]')""", (entry, TRIAGE.isoformat()))
        heart_attack = self.patient("No CTAS recorded", .9)
        rows = review_queue.page(self.store, TRIAGE, None, 10, 0, False).items
        self.assertEqual([row.case_id for row in rows], [heart_attack, sprain])
        self.assertEqual([row.priority_reason for row in rows], ["flagged", "score"])

    def test_a_pending_estimate_is_not_reassuring(self):
        """A patient whose score is still being computed ranks above the unflagged mass —
        the unknown could be the heart attack — but below the model's flagged call."""
        flagged = self.patient("Flagged", .5)
        unknown = self.patient("Pending estimate", None)
        unflagged = self.patient("Unflagged", .05)
        with self.store.bulk_write() as conn:
            conn.execute("INSERT INTO score_jobs (patient_id, revision, status, updated_at) VALUES (?, 1, 'pending', ?)",
                         (unknown, TRIAGE.isoformat()))
        rows = review_queue.page(self.store, TRIAGE, None, 10, 0, False).items
        self.assertEqual([row.case_id for row in rows], [flagged, unknown, unflagged])
        self.assertEqual([row.priority_reason for row in rows], ["flagged", "estimate_pending", "score"])

    def test_narrow_model_flags_independently_in_the_queue_and_chart(self):
        paired = self.patient("Narrow flags", .09)
        narrow_only = self.patient("Only narrow available", None)
        unflagged = self.patient("Unflagged", .095)
        primary = self.patient("Primary flags", .13)
        with self.store.bulk_write() as conn:
            self.store.save_predictions(conn, [
                (paired, "embedding-narrow", 0, .12, .05, {}, [], "a" * 64, utcnow()),
                (narrow_only, "embedding-narrow", 0, .1, .05, {}, [], "a" * 64, utcnow()),
            ])
        with mock.patch.object(review_queue.config, "INVESTIGATE_THRESHOLD", .1):
            rows = review_queue.page(self.store, TRIAGE, None, 10, 0, False).items
            self.assertEqual([row.case_id for row in rows], [primary, paired, narrow_only, unflagged])
            _, pair, single, below = rows
            self.assertEqual((pair.flagged, pair.embedding_flagged, pair.narrow_flagged), (True, False, True))
            self.assertEqual((single.flagged, single.embedding_flagged, single.narrow_flagged), (True, None, True))
            self.assertFalse(below.flagged)
            self.assertEqual(single.priority_reason, "flagged")
            listed = {row.case_id: row for row in self.store.list_patients(as_of=TRIAGE)[0]}
            self.assertTrue(listed[paired].flagged)
            self.assertTrue(listed[narrow_only].narrow_flagged)
            complaint, raw = snapshot.load_record(self.store, narrow_only)
            frame = snapshot.reconstruct(narrow_only, complaint, raw, self.store.get_predictions(narrow_only), 0)
            self.assertIsNone(frame.decision)
            self.assertTrue(frame.narrow_decision.flagged)

    def test_waiting_window_ends_at_six_hours_without_overwriting_review_state(self):
        patient = self.patient("Waiting", .25)
        cutoff = TRIAGE + timedelta(hours=6)
        before = cutoff - timedelta(seconds=1)
        review_queue.record(self.store, patient, review_queue.ReviewRequest(
            action="escalate", operator_label="Test RN", reason="Clinician priority", as_of=before,
        ))
        waiting = review_queue.page(self.store, before, None, 20, 0, False).items[0]
        self.assertTrue(waiting.waiting)
        self.assertEqual(waiting.queue_rank, 1)
        later_patient = self.patient("Arrived later", .1, TRIAGE + timedelta(hours=1))
        page = review_queue.page(self.store, cutoff, None, 20, 0, False)
        self.assertEqual((page.waiting_total, page.total), (1, 2))
        current, expired = page.items
        self.assertEqual(current.case_id, later_patient)
        self.assertEqual(current.queue_rank, 1)
        self.assertEqual(expired.case_id, patient)
        self.assertFalse(expired.waiting)
        self.assertIsNone(expired.queue_rank)
        self.assertTrue(expired.escalated)
        at = TRIAGE + timedelta(hours=7)
        row = next(row for row in review_queue.page(self.store, at, None, 20, 0, False).items if row.case_id == patient)
        self.assertFalse(row.waiting)
        self.assertEqual(row.estimate_status, "current")
        self.assertAlmostEqual(row.risks[0].score, .26)
        review_queue.record(self.store, patient, review_queue.ReviewRequest(
            action="acknowledge", operator_label="Test RN", as_of=at,
        ))
        row = next(row for row in review_queue.page(self.store, at, None, 20, 0, False).items if row.case_id == patient)
        self.assertFalse(row.waiting)
        self.assertEqual(row.review_state, "reviewed")
        logged = review_queue.history(self.store, patient, at)[0]
        self.assertEqual(logged["model_cutoff_hours"], 6)
        self.assertEqual(logged["model_artifact"], "a" * 64)
        self.assertEqual(review_queue.history(self.store, patient, TRIAGE), [])

    def test_rerank_cannot_move_a_patient_above_a_higher_recorded_triage_tier(self):
        high = self.patient("Higher triage acuity", .1)
        low = self.patient("Lower triage acuity", .7)
        with self.store.bulk_write() as conn:
            entry = uuid4().hex
            conn.execute("INSERT INTO entries(id,patient_id,type,title,content,created_at) VALUES (?,?,?,?,?,?)",
                         (entry, high, "intake", "Triage", "Recorded CTAS", TRIAGE.isoformat()))
            conn.execute("""INSERT INTO triage_assessments(entry_id,assessed_at,medical_history,medications,additional_findings)
                            VALUES (?,?,'[]','[]','[{"label":"CTAS","value":"2"}]')""", (entry, TRIAGE.isoformat()))
        with mock.patch.object(review_queue.config, "CO_API_KEY", "fake"), mock.patch.object(
            review_queue, "rank", return_value=[SimpleNamespace(index=1), SimpleNamespace(index=0)]
        ):
            rows = review_queue.page(self.store, TRIAGE, None, 10, 0, True).items
        self.assertEqual([(row.case_id, row.triage_acuity) for row in rows], [(high, 2), (low, None)])

    def test_processed_outcome_uses_labels_and_attention_requires_a_record(self):
        patient = self.patient("Outcome patient", .25)
        completed = TRIAGE + timedelta(hours=6)
        review_queue.record(self.store, patient, review_queue.ReviewRequest(
            action="acknowledge", operator_label="Test RN", as_of=completed - timedelta(minutes=1),
        ))
        with mock.patch.object(review_queue.outcomes, "had_mi", return_value=True) as label:
            early = review_queue.page(self.store, completed - timedelta(minutes=1), None, 20, 0, False).items[0]
            self.assertFalse(early.waiting)
            self.assertIsNone(early.had_mi)
            label.assert_not_called()
            expired = review_queue.page(self.store, completed, None, 20, 0, False).items[0]
            self.assertIs(expired.had_mi, True)
            self.assertIsNone(expired.received_mi_attention)
        review_queue.record(self.store, patient, review_queue.ReviewRequest(
            action="acknowledge", operator_label="Test RN", as_of=completed,
            clinician_confirmed_mi=True, received_mi_attention=False,
        ))
        row = review_queue.page(self.store, completed, None, 20, 0, False).items[0]
        self.assertIs(row.had_mi, True)
        self.assertIs(row.received_mi_attention, False)
        self.assertIs(review_queue.history(self.store, patient, completed)[0]["received_mi_attention"], False)

    def test_mock_assessment_does_not_enter_model_order(self):
        case = self.store.create_case(
            PatientProfile(age=65), Entry(entry_id=uuid4().hex, type=EntryType.intake,
                                          title="Intake", content="Charted complaint", created_at=utcnow()),
            Extraction(risk_factors=[]), ml_tool.assess,
        )
        row = review_queue.page(self.store, utcnow(), None, 20, 0, False).items[0]
        self.assertEqual(row.case_id, case.case_id)
        self.assertEqual(row.risks, [])
        self.assertEqual(row.estimate_status, "unavailable")

    def test_new_results_after_the_model_window_are_visible_without_moving_the_score(self):
        patient = self.patient("Late lab", .2)
        live_scoring.save(self.store, patient, live_scoring.LabEvidence(
            kind="lab", result_id="late", test_name="High-sensitivity troponin I", value=27,
            collected_at=TRIAGE + timedelta(hours=6, minutes=15), resulted_at=TRIAGE + timedelta(hours=7),
        ))
        complaint, raw = snapshot.load_record(self.store, patient)
        frames = snapshot.simulation_frames(patient, complaint, raw, self.store.get_predictions(patient))
        self.assertEqual([frame.hours for frame in frames], [0, 6, 6.25, 7])
        self.assertEqual(frames[-2].labs[0].status, "pending")
        self.assertEqual(frames[-1].labs[0].value, 27)
        self.assertEqual(frames[-1].predictions[0].cutoff_hours, 6)
        self.assertEqual(frames[-1].driver_values, frames[1].driver_values)
        self.assertEqual(frames[-1].driver_sources, frames[1].driver_sources)

    def test_a_newer_result_for_the_same_id_replaces_the_stored_one_silently(self):
        patient = self.patient("Lab patient", .2)
        first = live_scoring.LabEvidence(
            kind="lab", result_id="same", test_name="High-sensitivity troponin I", value=61,
            collected_at=TRIAGE, resulted_at=TRIAGE + timedelta(minutes=30),
        )
        live_scoring.save(self.store, patient, first)

        # A newer result for the same ID silently replaces the stored one — no "different evidence" error.
        corrected = first.model_copy(update={"value": 185, "resulted_at": TRIAGE + timedelta(hours=1)})
        live_scoring.save(self.store, patient, corrected)
        with self.store._conn() as conn:
            row = conn.execute(
                "SELECT value, result_available_time FROM labs WHERE patient_id=? AND lab_id=?",
                (patient, "same"),
            ).fetchone()
        self.assertEqual(row["value"], 185)
        self.assertEqual(row["result_available_time"], live_scoring._stamp(TRIAGE + timedelta(hours=1)))

        # An older submission for the same ID is silently ignored: the stored, newer one keeps precedence.
        older = first.model_copy(update={"value": 90, "resulted_at": TRIAGE + timedelta(minutes=45)})
        live_scoring.save(self.store, patient, older)
        with self.store._conn() as conn:
            row = conn.execute(
                "SELECT value FROM labs WHERE patient_id=? AND lab_id=?", (patient, "same"),
            ).fetchone()
        self.assertEqual(row["value"], 185)

    def test_reviewed_lab_is_idempotent_and_new_revisions_cannot_be_overwritten(self):
        patient = self.patient("Lab patient", .2)
        evidence = live_scoring.LabEvidence(
            kind="lab", result_id="verified", test_name="High-sensitivity troponin I", value=25,
            collected_at=TRIAGE, resulted_at=TRIAGE + timedelta(minutes=30),
        )
        live_scoring.save(self.store, patient, evidence)
        live_scoring.save(self.store, patient, evidence)
        self.assertEqual(live_scoring.status(self.store, patient), {"status": "pending", "revision": 1})

        def concurrent_update(*_):
            live_scoring.save(self.store, patient, evidence.model_copy(update={"result_id": "newer"}))
            return [(patient, "embedding", 0, .9, .05, {}, [], "b" * 64, utcnow())]

        with mock.patch.object(live_scoring, "_run", side_effect=concurrent_update):
            live_scoring.run_pending(self.store, settle_seconds=0)
        self.assertEqual(live_scoring.status(self.store, patient), {"status": "pending", "revision": 2})
        self.assertAlmostEqual(self.store.get_predictions(patient)[0].probability, .2)
