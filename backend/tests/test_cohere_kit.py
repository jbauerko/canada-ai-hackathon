"""Offline tests for the Cohere layer: provenance grounding, extraction repair, rerank spans, index freshness.

No network or key: every Cohere call is replaced at the adapter boundary.
"""
import gc
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from pydantic import BaseModel  # noqa: E402

from app import agent, guidance, rag  # noqa: E402
from app.schemas import ExtractedFactor, Extraction  # noqa: E402
from cohere_kit import extract as extract_mod, rerank  # noqa: E402
from cohere_kit.client import InvalidResponse  # noqa: E402
from cohere_kit.grounding import find_span  # noqa: E402

NOTE = ("64-year-old man with dyspnea and diaphoresis.\nPMH: Type 2 diabetes mellitus (HbA1c 8.9%),\n"
        "CKD stage 3b. Denies smoking — never smoker.")


class FindSpanTests(unittest.TestCase):
    def test_exact_whitespace_case_and_typography(self):
        self.assertEqual(find_span("Type 2 diabetes mellitus", NOTE), "Type 2 diabetes mellitus")
        self.assertEqual(find_span("(HbA1c 8.9%), CKD stage 3b", NOTE), "(HbA1c 8.9%),\nCKD stage 3b")
        self.assertEqual(find_span("denies smoking - never smoker", NOTE), "Denies smoking — never smoker")
        self.assertEqual(find_span('"CKD stage 3b."', NOTE), "CKD stage 3b")

    def test_paraphrase_and_empty_are_rejected(self):
        self.assertIsNone(find_span("type 2 diabetes with CKD", NOTE))
        self.assertIsNone(find_span("diabetes mellitus type 2", NOTE))
        self.assertIsNone(find_span("", NOTE))
        self.assertIsNone(find_span(None, NOTE))


class GroundExtractionTests(unittest.TestCase):
    def test_ungrounded_quotes_lose_their_evidence(self):
        raw = Extraction(age=64, risk_factors=[
            ExtractedFactor(key="diabetes", present=True, value="T2DM", quote="type 2 diabetes mellitus"),
            ExtractedFactor(key="ckd", present=True, value="CKD 3b", quote="chronic kidney disease stage 3b"),
            ExtractedFactor(key="smoking", present=False, quote="Denies smoking"),
            ExtractedFactor(key="hypertension", present=False),
        ])
        grounded = {f.key: f for f in agent.ground(raw, NOTE).risk_factors}
        self.assertEqual(grounded["diabetes"].quote, "Type 2 diabetes mellitus")  # the note's own characters
        self.assertTrue(grounded["diabetes"].present)
        self.assertEqual((grounded["ckd"].present, grounded["ckd"].quote, grounded["ckd"].value), (False, None, None))
        self.assertEqual((grounded["smoking"].present, grounded["smoking"].quote), (False, "Denies smoking"))
        self.assertIsNone(grounded["hypertension"].quote)

    def test_duplicate_keys_keep_the_grounded_record(self):
        raw = Extraction(risk_factors=[
            ExtractedFactor(key="diabetes", present=False),
            ExtractedFactor(key="diabetes", present=True, quote="Type 2 diabetes"),
        ])
        [factor] = agent.ground(raw, NOTE).risk_factors
        self.assertEqual((factor.present, factor.quote), (True, "Type 2 diabetes"))


class _Schema(BaseModel):
    value: int


class ExtractRepairTests(unittest.TestCase):
    def test_one_repair_turn_fixes_a_bad_reply(self):
        replies = iter(['{"value": "many"}', '```json\n{"value": 3}\n```'])
        with mock.patch.object(extract_mod, "complete", side_effect=lambda *a, **k: next(replies)) as complete:
            self.assertEqual(extract_mod.extract("x", _Schema, model="m", system="s").value, 3)
        second = complete.call_args_list[1].args[0]
        self.assertEqual([m["role"] for m in second], ["system", "user", "assistant", "user"])
        self.assertIn("value", second[-1]["content"])

    def test_two_failures_raise_invalid_response(self):
        with mock.patch.object(extract_mod, "complete", return_value="not json"):
            with self.assertRaises(InvalidResponse):
                extract_mod.extract("x", _Schema, model="m", system="s")

    def test_structured_calls_bound_thinking_by_default(self):
        with mock.patch.object(extract_mod, "complete", return_value='{"value": 1}') as complete:
            extract_mod.extract("x", _Schema, model="m", system="s")
        self.assertEqual(complete.call_args.kwargs["thinking"], extract_mod.DEFAULT_THINKING)

    def test_chat_options_pass_through(self):
        with mock.patch.object(extract_mod, "complete", return_value='{"value": 1}') as complete:
            extract_mod.extract("x", _Schema, model="m", system="s", max_tokens=99,
                                thinking={"type": "enabled", "token_budget": 10})
        kwargs = complete.call_args.kwargs
        self.assertEqual((kwargs["max_tokens"], kwargs["thinking"]["token_budget"]), (99, 10))
        self.assertEqual(kwargs["response_format"]["type"], "json_object")


class RerankSpanTests(unittest.TestCase):
    def setUp(self):
        rerank._spans_unsupported.clear()

    def test_spans_are_verbatim_slices(self):
        doc = "Aspirin is recommended. Statins reduce LDL cholesterol in all patients."
        result = SimpleNamespace(index=0, relevance_score=0.9,
                                 relevant_spans=[SimpleNamespace(start=24, end=72, score=0.8)])
        self.assertEqual(rerank.span_texts(result, doc)[0]["text"], "Statins reduce LDL cholesterol in all patients.")
        self.assertEqual(rerank.span_texts(SimpleNamespace(), doc), [])

    def test_rejected_spans_fall_back_to_plain_rerank_once(self):
        from cohere.errors import BadRequestError
        client = mock.Mock()
        client.rerank.side_effect = [BadRequestError(body={"message": "unknown field"}),
                                     SimpleNamespace(results=["plain"]), SimpleNamespace(results=["plain2"])]
        with mock.patch.object(rerank, "get_client", return_value=client):
            self.assertEqual(rerank.rank("q", ["d"], model="r", top_n=1, spans=True), ["plain"])
            self.assertEqual(rerank.rank("q", ["d"], model="r", top_n=1, spans=True), ["plain2"])
        self.assertIn("relevant_spans", client.rerank.call_args_list[0].kwargs)
        self.assertNotIn("relevant_spans", client.rerank.call_args_list[2].kwargs)  # remembered


class GuidanceCitationTests(unittest.TestCase):
    PASSAGE = {"text": "In patients with diabetes, statin therapy is recommended to lower LDL cholesterol.",
               "source": "s.md", "section": "Lipids", "url": "",
               "spans": [{"text": "statin therapy is recommended to lower LDL cholesterol", "score": 0.7}]}

    def raw(self, quote):
        return guidance._RawGuidance(narrative="Statins are advised [1]. Other [2].", citations=[
            guidance._RawCitation(passage=1, quote=quote, factor_key="diabetes"),
            guidance._RawCitation(passage=3, quote="x", factor_key=None),
        ])

    def test_verbatim_quote_kept_out_of_range_dropped(self):
        cites, narrative = guidance._validate(self.raw("statin therapy is recommended"), [self.PASSAGE])
        self.assertEqual([c.quote for c in cites], ["statin therapy is recommended"])
        self.assertEqual(narrative, "Statins are advised [1]. Other.")

    def test_paraphrase_uses_matching_rerank_span_or_is_dropped(self):
        cites, _ = guidance._validate(self.raw("statin therapy recommended to lower the LDL"), [self.PASSAGE])
        self.assertEqual(cites[0].quote, "statin therapy is recommended to lower LDL cholesterol")
        cites, _ = guidance._validate(self.raw("beta blockers after infarction"), [self.PASSAGE])
        self.assertEqual(cites, [])

    def test_guidance_bounds_thinking(self):
        with mock.patch.object(guidance, "extract") as extract:
            guidance._chat("msg")
        kwargs = extract.call_args.kwargs
        self.assertGreater(kwargs["max_tokens"], kwargs["thinking"]["token_budget"])


class IndexFreshnessTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.chunks = [{"id": "a.md::0", "text": "alpha", "source": "a.md", "section": "s", "url": ""},
                       {"id": "a.md::1", "text": "beta", "source": "a.md", "section": "s", "url": ""}]
        mock.patch.object(rag, "CHROMA_DIR", Path(self.tmp.name) / "chroma").start()
        mock.patch.object(rag, "CHUNKS_FILE", Path(self.tmp.name) / "chunks.jsonl").start()
        mock.patch.object(rag, "build_chunks", side_effect=lambda: [dict(c) for c in self.chunks]).start()
        self.embed = mock.patch.object(rag, "embed_documents",
                                       side_effect=lambda texts, model: [[float(len(t)), 1.0] for t in texts]).start()
        self.addCleanup(mock.patch.stopall)
        rag._fingerprint_cache.clear()
        self.addCleanup(rag._fingerprint_cache.clear)
        # chromadb keeps open file handles in its cached client systems; on Windows
        # they lock the temporary index directory, so release them before cleanup.
        self.addCleanup(self._release_chroma)

    @staticmethod
    def _release_chroma() -> None:
        from chromadb.api.shared_system_client import SharedSystemClient

        for system in SharedSystemClient._identifier_to_system.values():
            system.stop()
        SharedSystemClient._identifier_to_system.clear()
        gc.collect()

    def test_built_once_then_rebuilt_only_when_corpus_or_model_changes(self):
        self.assertEqual(rag.ensure_index(), 2)
        self.assertEqual(rag.ensure_index(), 2)
        self.assertEqual(self.embed.call_count, 1)
        self.chunks.append({"id": "a.md::2", "text": "gamma", "source": "a.md", "section": "s", "url": ""})
        rag._fingerprint_cache.clear()  # a new process sees the new corpus
        self.assertEqual(rag.ensure_index(), 3)
        self.assertEqual(self.embed.call_count, 2)
        with mock.patch.object(rag, "EMBED_MODEL", "another-embed-model"):
            rag.ensure_index()
        self.assertEqual(self.embed.call_count, 3)

    def test_failed_rebuild_keeps_the_old_index(self):
        rag.ensure_index()
        self.chunks.append({"id": "a.md::2", "text": "gamma", "source": "a.md", "section": "s", "url": ""})
        rag._fingerprint_cache.clear()
        self.embed.side_effect = RuntimeError("cohere down")
        with self.assertRaises(RuntimeError):
            rag.ensure_index()
        self.assertEqual(rag._chroma().get_collection(rag.COLLECTION).count(), 2)

    def test_legacy_collection_with_matching_size_is_adopted(self):
        client = rag._chroma()
        coll = client.create_collection(rag.COLLECTION)
        coll.add(ids=["a.md::0", "a.md::1"], embeddings=[[1.0, 1.0], [2.0, 1.0]], documents=["alpha", "beta"])
        self.assertEqual(rag.ensure_index(), 2)
        self.embed.assert_not_called()
        self.assertIn("fingerprint", client.get_collection(rag.COLLECTION).metadata)


class BriefCheckTests(unittest.TestCase):
    def test_family_history_mi_is_not_a_prior_mi(self):
        from app import patient_brief
        reply = "67-year-old man with diabetes and a father who had a myocardial infarction at 58."
        self.assertEqual(patient_brief.undocumented_mentions(reply, {"diabetes", "family_history_cad"}), [])
        self.assertEqual(patient_brief.undocumented_mentions(reply, {"diabetes"}), ["family_history_cad", "prior_mi"])
        self.assertEqual(patient_brief.undocumented_mentions("man with kidney disease", {"diabetes"}, "CKD"), ["ckd"])
        self.assertEqual(patient_brief.undocumented_mentions("man with kidney disease", {"diabetes"},
                                                             '{"detail": "kidney transplant 2019"}'), [])

    def test_brief_bounds_thinking(self):
        from app import patient_brief
        with mock.patch.object(patient_brief, "extract") as extract:
            patient_brief._chat({"age": 1})
        kwargs = extract.call_args.kwargs
        self.assertGreater(kwargs["max_tokens"], 1000)
        self.assertGreater(kwargs["max_tokens"], kwargs["thinking"]["token_budget"])


class SilenceTests(unittest.TestCase):
    @staticmethod
    def wav(samples):
        import io
        import struct
        import wave
        with io.BytesIO() as buffer:
            with wave.open(buffer, "wb") as out:
                out.setnchannels(1), out.setsampwidth(2), out.setframerate(16000)
                out.writeframes(struct.pack(f"<{len(samples)}h", *samples))
            return buffer.getvalue()

    def test_silence_is_refused_speech_and_other_formats_pass(self):
        from app import transcribe
        self.assertTrue(transcribe.is_silent(self.wav([0, 5, -12] * 1000)))
        self.assertFalse(transcribe.is_silent(self.wav([0, 4000, -9000] * 1000)))
        self.assertFalse(transcribe.is_silent(b"ID3 not a wav"))
        self.assertFalse(transcribe.is_silent(self.wav([])))


class VocabularyMappingTests(unittest.TestCase):
    def triage(self, **kwargs):
        from datetime import datetime, timezone
        from app.schemas import TriageAssessmentInput
        return TriageAssessmentInput(assessed_at=datetime(2026, 12, 11, 8, tzinfo=timezone.utc), **kwargs)

    def test_exact_matches_need_no_model_call(self):
        from app import vocabulary
        with mock.patch.object(vocabulary, "extract") as extract:
            found = vocabulary.map_categories(self.triage(complaint="Chest pain", medical_history=["COPD", "Diabetes"]))
        extract.assert_not_called()
        self.assertEqual((found.admission_reasons, found.comorbidities, found.mapped_by),
                         (["Chest discomfort"], ["Chronic pulmonary disease, including COPD", "Diabetes"], "exact"))

    def test_model_mappings_are_grounded_before_use(self):
        from app import vocabulary
        reply = vocabulary._Mapping(
            admission_reasons=[vocabulary._ReasonMatch(reason="Shortness of breath", evidence="SOB"),
                               vocabulary._ReasonMatch(reason="Sweating", evidence="diaphoretic"),
                               vocabulary._ReasonMatch(reason="Chest discomfort", evidence="crushing chest pain")],
            conditions=[vocabulary._ConditionMatch(item="Type 2 diabetes mellitus (HbA1c 8.1%)", category="Diabetes"),
                        vocabulary._ConditionMatch(item="CKD stage 3a", category="Chronic kidney disease"),
                        vocabulary._ConditionMatch(item="Hypertension", category=None),
                        vocabulary._ConditionMatch(item="Prior stroke", category="Cerebrovascular disease")])
        triage = self.triage(complaint="SOB since 06:00", narrative="Diaphoretic, denies chest pain.",
                             medical_history=["Type 2 diabetes mellitus (HbA1c 8.1%)", "CKD stage 3a", "Hypertension"])
        with mock.patch.object(vocabulary, "extract", return_value=reply):
            found = vocabulary.map_categories(triage)
        self.assertEqual(found.admission_reasons, ["Shortness of breath", "Sweating"])  # invented evidence dropped
        self.assertEqual(found.comorbidities, ["Chronic kidney disease", "Diabetes"])  # unlisted item dropped
        self.assertEqual(found.mapped_by, "cohere")

    def test_cohere_failure_falls_back_to_exact(self):
        from app import vocabulary
        with mock.patch.object(vocabulary, "extract", side_effect=InvalidResponse("x")):
            found = vocabulary.map_categories(self.triage(complaint="Cough", medical_history=["CKD 3a"]))
        self.assertEqual((found.admission_reasons, found.comorbidities, found.mapped_by), (["Cough"], [], "exact"))


class EvidenceDraftTests(unittest.TestCase):
    NOTE = ("hs-TnI 185 ng/L on arrival, 0.342 ng/mL at 3 h. Creatinine 1.9 mg/dL.\n"
            "ECG: T-wave inversion and pathological Q waves, no ST elevation.")

    def test_drafts_are_grounded_converted_and_timed(self):
        from app import evidence_draft as ed
        raw = ed._Draft(labs=[
            ed._Lab(test_name="High-sensitivity troponin I", value=185, unit="ng/L", quote="hs-TnI 185 ng/L",
                    hours_after_presentation=0, clock_time=None),
            ed._Lab(test_name="High-sensitivity troponin I", value=0.342, unit="ng/mL", quote="0.342 ng/mL at 3 h",
                    hours_after_presentation=3, clock_time=None),
            ed._Lab(test_name="creatinine", value=1.9, unit="mg/dL", quote="Creatinine 1.9 mg/dL",
                    hours_after_presentation=None, clock_time=None),
            ed._Lab(test_name="potassium", value=5.1, unit="mmol/L", quote="K 5.1",
                    hours_after_presentation=None, clock_time=None),
            ed._Lab(test_name="glucose", value=9.0, unit="mmol/L", quote="Creatinine 1.9 mg/dL",
                    hours_after_presentation=None, clock_time=None),
        ], ecgs=[ed._Ecg(rhythm=None, st_segment=None, t_wave="Inverted", q_wave="Pathological",
                         affected_region=None, conduction_abnormality=None,
                         quote="T-wave inversion and pathological Q waves", hours_after_presentation=None,
                         clock_time=None)])
        with mock.patch.object(ed, "extract", return_value=raw):
            out = ed.draft(self.NOTE, "2026-12-11T08:00:00Z")
        self.assertEqual([(lab.value, lab.unit) for lab in out.labs],
                         [(185.0, "ng/L"), (342.0, "ng/L"), (168.0, "umol/L")])
        self.assertEqual(out.labs[1].collected_at.isoformat(), "2026-12-11T11:00:00+00:00")
        self.assertIsNone(out.labs[2].collected_at)
        self.assertEqual(out.ecgs[0].findings, {"t_wave": "Inverted", "q_wave": "Pathological"})
        self.assertEqual(sorted(r.reason[:10] for r in out.rejected), ["quote not ", "value 9 is"])


if __name__ == "__main__":
    unittest.main()
