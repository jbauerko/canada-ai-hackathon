# ED MI review queue

Second Look supports reassessment of ED patients with possible acute MI. The prototype orders a clinician review queue using the ML estimate available at that moment, recorded evidence, clinician-entered CTAS when available, and review state. Use the existing ED triage and escalation pathway for clinical decisions and disposition.

## Run the workflow

1. Open the cohort clock. The review queue shows patients who have arrived by that time. Its local ordering appears immediately. Once the clock settles, Cohere reranks eligible synthetic cases using bounded numeric and coded evidence. The app shows which order it is using and how many candidates were reranked.
2. Review a chart. The displayed MI estimate is time-stamped. The leading model drivers have recorded values at that cutoff. The queue identifies missing, pending, and failed estimates. At six hours after arrival, the chart moves to the processed list and keeps its review state and history.
3. Use **Clinician review** to start review, mark reviewed, escalate, return a patient to waiting, or record that they left. An escalation stays ahead of model ordering. Marking a review complete lets you record whether an MI occurred and whether the patient received MI-related attention. Processed rows show these separately. For the synthetic cohort, an available outcome label appears after six hours. Where there is no attention record the field remains unknown, or shows that it does not apply when there was no MI. Review history stores the effective clock time, recording time, review details, and the model estimate and artifact available then.
4. Use **Add reviewed lab or ECG** to enter a verified observation. Structured intake and reviewed evidence schedule local rescoring in SQLite. If the scorer fails, the previous score stays visible with its original timestamp and an update failure message. The original notes and Cohere extraction outputs remain reviewable. Free text and AI-generated summaries do not automatically become model inputs.

## Candidate and data policy

Either model can flag a patient when its own estimate crosses the configured review threshold. A narrow-model flag can move a patient into the flagged queue even when the full model's estimate is below the threshold. The queue uses the higher flagged estimate for ordering within the flagged band.

Local ordering protects clinician escalation and recorded CTAS. Within those constraints Cohere can reorder up to 50 active synthetic candidates before pagination, using the same as-of time as the model. Patients outside that shortlist stay in the queue. Cohere receives structured evidence and model contributions for demo and synthetic sources only. The requests exclude names, chart identifiers, dates, hospital IDs, and free text. Its output is a relevance order, separate from the local MI probability. If the service is unavailable or returns an incomplete order, the local order remains usable. The shortlist size and 10% review flag are prototype settings that need evaluation.

The service runs as a single local instance with one local scoring worker. The ONNX encoder and trained artifacts must already be installed. The sample cohort is synthetic. Patient, case, and queue responses use `Cache-Control: no-store`, and charts are kept out of browser storage. Other optional features, including document upload and translation, have their own Cohere data flows. Connecting real hospital data requires privacy and clinical governance review, verified identity and access controls, secure deployment, and an approved vendor and data-flow assessment.

## Verification before a clinical pilot

Freeze the model artifacts, ordering policy, thresholds, and candidate fields. Run an independent cohort through the same clock and input rules, using outcome labels kept outside the chart:

```sh
cd backend
.venv/bin/python scripts/evaluate_review_queue.py --db data/demo.sqlite3 \
  --source demo_cohere --labels-dir data/demo_labels --reviews-per-tick 1
```

The replay compares arrival order and local model ordering at a fixed review capacity. The optional `--cohere` run adds the rerank and reports the number of ticks that actually used it. Use `--holdout-only` with an independent cohort. Set the review capacity and clock interval in advance. The report includes MI capture and misses, time to first review, PPV, peak per-shift workload, performance by age and sex, and calibration bands and Brier scores by cutoff. For a larger study, estimate uncertainty intervals and check performance by site and by ECG and troponin availability. Audit performance after removing workflow features such as test ordering, hospital, and income. Test whether clinicians can locate supporting measurements and override the order, and measure missed or delayed escalations and alert burden in a silent prospective evaluation before using the queue in care.

## Synthetic demo cohort

The demo contains 100 fictional encounters and 21 assigned MI outcomes. `make_cohere_patients.py --count 100 --batch-intake` uses Cohere to author intake text and observations, with the same structured model inputs as the gemSim export. The cases include different arrival times, atypical MI presentations, early reassuring tests, chronically elevated troponin without MI, and missing tests. The six-hour trajectories have 25 predictions per model per patient. The resulting scores and disagreements illustrate the review workflow in the synthetic demo.

References: [ACC chest-pain pathway](https://www.jacc.org/doi/full/10.1016/j.jacc.2022.08.750), [DECIDE-AI](https://www.nature.com/articles/s41591-022-01772-9), [TRIPOD+AI](https://www.bmj.com/content/385/bmj-2023-078378), and [Health Canada ML device guidance](https://www.canada.ca/en/health-canada/services/drugs-health-products/medical-devices/application-information/guidance-documents/pre-market-guidance-machine-learning-enabled-medical-devices.html).
