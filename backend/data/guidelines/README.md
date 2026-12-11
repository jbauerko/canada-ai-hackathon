# Guideline Corpus (dev seeds)

Source documents for the development guideline index. The backend extracts
PDF text with pypdf, indexes it with Cohere Embed, and reranks retrieved
passages with Cohere Rerank.

`sources.json` lists the current documents and candidate additions with
publisher links, jurisdiction, year where verified, and retrieval purpose.
A catalog entry does not add text to the index. Verify the document's terms
for AI retrieval and excerpt display before adding its text. The ESC
requires explicit permission for AI reuse of its guidelines and scientific
documents. See the [ESC licensing terms](https://www.escardio.org/guidelines/clinical-practice-guidelines/esc-guidelines-licensing-for-ai-llms-and-cds-tools/).

The retrieval helper accepts `purpose="risk_factor_evidence"`,
`"acute_assessment"`, or `"treatment_followup"`. The filter is applied before
vector search and reranking. The active guidance card still uses the existing
unfiltered call. The source catalog does not verify competition eligibility.

| File | What it is | Source |
|---|---|---|
| `ccs-acs-secondary-prevention-pathway.pdf` | The actual Post-ACS Secondary Prevention Pathway tool (10 pp.) — referral, medication, lifestyle, and follow-up standards after ACS. **Highest-value doc.** | ccs.ca 2026-03 upload |
| `ccs-secondary-prevention-pathway.md` | Landing-page summary + links (tool bibliography). | https://ccs.ca/guidelines/ccs-secondary-prevention-pathway/ |
| `ccs-spp-family-physicians-overview.pdf` | 2-pager for family physicians on using the pathway. | ccs.ca 2026-01 upload |
| `ccs-ami-classification.md` | CCS-AMI four-stage MI severity classification summary + stage definitions. | https://ccs.ca/ccs-classification-of-acute-myocardial-infarction/ |
| `ccs-caic-2019-stemi-focused-update.pdf` | CCS/CAIC 2019 STEMI focused update: regionalization and reperfusion, 26 pp. (user-provided). | local copy of `documents/2019-STEMI-Guidelines.pdf` |
| `cjc-2023-antiplatelet-focused-update.md` | **PubMed abstract only** — full text is Cloudflare-blocked (403). Citation + abstract for the CCS/CAIC 2023 antiplatelet therapy guideline. | onlinecjc.ca S0828-282X(23)01841-X |
| `acc-aha-2019-primary-prevention.md` | 2019 ACC/AHA primary prevention of CVD guideline — full text (risk assessment/PCE, risk-enhancing factors, diet, exercise, obesity, T2DM, cholesterol, BP, tobacco, aspirin). PMC author manuscript; PDF link is interstitial-gated, so ingested from the PMC HTML. | https://pmc.ncbi.nlm.nih.gov/articles/PMC7685565/ |
| `ccs-2021-dyslipidemia-ch1-introduction.md` | CCS 2021 dyslipidemia guideline ch. 1 — abstract + introduction (PICO process, new focus areas). | https://ccs.ca/guideline/2021-lipids/chapter-1-introduction/ |
| `ccs-2021-dyslipidemia-ch2-definitions.md` | CCS 2021 ch. 2 — definitions: ASCVD, statin-indicated condition, primary vs. secondary prevention. | https://ccs.ca/guideline/2021-lipids/chapter-2-definitions/ |
| `ccs-2021-dyslipidemia-ch3-primary-prevention.md` | CCS 2021 ch. 3 — screening (lipids ≥40 y, FRS/CLEM q5y), health behaviour, statin thresholds by FRS risk tier, statin-indicated conditions. | https://ccs.ca/guideline/2021-lipids/chapter-3-overview-of-the-management-of-dyslipidemia-in-primary-prevention/ |
| `ccs-2021-dyslipidemia-ch4-secondary-prevention.md` | CCS 2021 ch. 4 — secondary prevention overview + treatment-approach figures. | https://ccs.ca/guideline/2021-lipids/chapter-4-overview-of-the-management-of-dyslipidemia-in-secondary-prevention/ |
| `ccs-2021-dyslipidemia-ch5-pico-recommendations.md` | CCS 2021 ch. 5 — PICO evidence review + new recommendations (pregnancy complications, non-HDL-C/ApoB, Lp(a), CAC scoring, nonstatins, omega-3). | https://ccs.ca/guideline/2021-lipids/chapter-5-pico-questions-evidence-review-and-new-recommendations/ |
| `ccs-2021-dyslipidemia-ch6-conclusions.md` | CCS 2021 ch. 6 — conclusions. | https://ccs.ca/guideline/2021-lipids/chapter-6-conclusions/ |
| `ccs-2021-dyslipidemia-ch7-acknowledgements.md` | CCS 2021 ch. 7 — acknowledgements. | https://ccs.ca/guideline/2021-lipids/chapter-7-acknowledgements/ |
| `ccs-2021-dyslipidemia-at-a-glance.pdf` | At-a-Glance summary, 1 p. **Image-based PDF — no extractable text, contributes no RAG chunks; kept for human reference.** | ccs.ca 2021-10 upload |
| `ccs-2021-dyslipidemia-pocket-guide.pdf` | 2021 dyslipidemia Pocket Guide (28 pp.) — full guideline summaries and treatment algorithms. | ccs.ca 2022-07 upload |
| `ccs-primary-prevention-clinical-tool.pdf` | Primary Prevention Clinical Tool (2 pp., Oct 2026) — step-wise screening and FRS-based risk assessment decision tool. | ccs.ca 2026-10 upload |
| `qrisk3-bmj-2017.md` | QRISK3 derivation & validation (BMJ 2017, CC-BY open access) — full text: algorithm variables, hazard ratios for new risk factors, validation stats. | https://www.bmj.com/content/357/bmj.j2099 |
| `who-2007-cvd-prevention-total-risk.pdf` | WHO 2007 prevention of CVD: guidelines for assessment and management of total cardiovascular risk (92 pp.). | iris.who.int bitstream |
| `interheart-lancet-2004.md` | **Abstract only** — full text is paywalled. INTERHEART case-control study (52 countries): 9 modifiable risk factors and population-attributable risks for MI. | https://pubmed.ncbi.nlm.nih.gov/15364185/ |

## Stage A risk-factor evidence — vetted candidates

Reputable risk-factor/demographics literature for the MI risk assessment app
(Stage A). Links and access status verified 2026-12-10:

1. **2019 ACC/AHA Primary Prevention of CVD guideline** — free full text on
   PMC (JACC author manuscript, PMCID PMC7685565). The PMC PDF link is behind
   a JS interstitial that blocks scripted download, so the HTML full text is
   ingested as `acc-aha-2019-primary-prevention.md`.
2. **CCS 2021 Dyslipidemia guideline** — chapters 1–7 free on
   ccs.ca (ingested as `.md` per chapter), plus the At-a-Glance, Pocket
   Guide, and Primary Prevention Clinical Tool PDFs.
3. **QRISK3 (BMJ 2017)** — CC-BY open access; full text ingested as
   `qrisk3-bmj-2017.md`.
4. **WHO 2007 Prevention of CVD (total cardiovascular risk)** — free PDF,
   ingested as `who-2007-cvd-prevention-total-risk.pdf`.
5. **INTERHEART (Lancet 2004)** — paywalled full text; citation + abstract
   `.md` (`interheart-lancet-2004.md`, pattern of
   `cjc-2023-antiplatelet-focused-update.md`), abstract via Europe PMC.

## Blocked / to finish

- CJC 2023 antiplatelet **full text** (`S0828-282X(23)01841-X`): download the
  PDF from the journal page in a browser and drop it here.
- CCS-AMI classification **full paper** (`S0828-282X(23)01735-X`): same
  Cloudflare block; the companion CJC paper is linked from the landed page.
- ACC/AHA 2019 **PDF** (`nihms-1643235.pdf`): PMC serves a JS "Preparing to
  download…" interstitial to scripted fetches. Full text ingested from the PMC
  HTML page instead; drop a browser-saved PDF here if one becomes available.
- INTERHEART **full text** (Lancet 2004): paywalled (Elsevier); abstract-only
  `.md` in the corpus. Institutional access needed for the full paper.

## Stage A risk-factor evidence — vetted candidates (checked 2026-12-10)

For citing the classic, mostly binary MI risk factors in Stage A. "Bot-blocked"
= fetchable by a human in a browser but returns 403 to our tooling. Note the
copyright section above applies to the CCS/CJC docs; PMC/BMJ/WHO docs carry
their own (permissive) licenses.

| Document | Evidences for Stage A | Access |
|---|---|---|
| [2019 ACC/AHA Primary Prevention of CVD guideline](https://pmc.ncbi.nlm.nih.gov/articles/PMC7685565/) (Arnett et al., JACC/Circulation 2019) | Full risk-factor set (tobacco, diabetes, BP, lipids, obesity, diet, activity) + risk-enhancing factors: family history, CKD, metabolic syndrome, chronic inflammatory disease, South Asian ancestry | Free full text + [PDF on PMC](https://pmc.ncbi.nlm.nih.gov/articles/PMC7685565/pdf/nihms-1643235.pdf) |
| [CCS 2021 Dyslipidemia guideline](https://ccs.ca/guideline/2021-lipids/) (Pearson et al., CJC 2021) | Canadian standard: Framingham-based risk tiers, statin-indicated conditions (diabetes, CKD, FH), risk-modifier list | Full text on ccs.ca (chapters 1–7); [At-a-Glance PDF](https://ccs.ca/wp-content/uploads/2021/10/CCS-Dyslipidemia-At-A-Glance-.pdf), [Pocket Guide PDF](https://ccs.ca/wp-content/uploads/2022/07/2022-Lipids-Gui-PG-EN.pdf), [Primary Prevention Clinical Tool PDF (Oct 2026)](https://ccs.ca/wp-content/uploads/2026/10/CCS-Primary-Prevention-Clinical-Tool_Oct-2026.pdf) |
| [QRISK3 derivation](https://www.bmj.com/content/357/bmj.j2099) (Hippisley-Cox et al., BMJ 2017) | Quantified HRs per binary factor: smoking (dose-graded), T1/T2 diabetes, treated hypertension, family history <60 y, CKD 3–5, AF, RA, SLE, corticosteroids, ethnicity incl. Indian | CC-BY open access |
| [WHO 2007: Prevention of CVD — total cardiovascular risk](https://www.who.int/publications/i/item/9789241547178) | Global risk-factor framework; WHO SEAR-B risk charts cover India | Free [PDF on WHO IRIS](https://iris.who.int/server/api/core/bitstreams/f106282d-01ad-4978-9a61-27fb1a8c305d/content) |
| [INTERHEART](https://pubmed.ncbi.nlm.nih.gov/15364185/) (Yusuf et al., Lancet 2004) | Landmark case-control: 9 modifiable factors ≈ 90% of MI population-attributable risk, 52 countries incl. India; McMaster-led | PubMed abstract free; full text paywalled (thelancet.com bot-blocked) |
| [INTERHEART South Asia](https://pubmed.ncbi.nlm.nih.gov/17227980/) (Joshi et al., JAMA 2007) | Risk-factor ORs specifically in South Asians | Abstract free; full text paywalled |
| [Framingham risk-factor categories](https://www.ahajournals.org/doi/10.1161/01.CIR.97.18.1837) (Wilson et al., Circulation 1998) | The classic risk categories behind the CCS Framingham Risk Score | Free in browser; ahajournals.org bot-blocked |
| ESC 2021 CVD prevention guideline (Visseren et al., EHJ 2022, doi:10.1093/eurheartj/ehab409) | European counterpart to ACC/AHA 2019; optional, overlaps with it | Usually free in browser; academic.oup.com bot-blocked |

## Copyright

Documents are © their respective publishers, fetched for local development of
the hackathon RAG demo. Do not redistribute or push this folder to a public
repository — add `backend/data/guidelines/` to `.gitignore` if the repo goes
public.

- CCS guideline text, chapters, tools, and PDFs: © Canadian Cardiovascular
  Society / Canadian Journal of Cardiology.
- ACC/AHA 2019 guideline: © American College of Cardiology / American Heart
  Association; PMC author manuscript — copies/modification/distribution not
  permitted without publisher permission.
- QRISK3 (BMJ 2017): CC-BY 4.0 — reuse with attribution (Hippisley-Cox J,
  Coupland C, Brindle P. BMJ 2017;357:j2099).
- WHO 2007 guideline: © World Health Organization.
- INTERHEART abstract: © The Lancet / Elsevier; abstract reproduced for
  citation purposes only.
