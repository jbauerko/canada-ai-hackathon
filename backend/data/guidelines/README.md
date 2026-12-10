# Guideline Corpus (dev seeds)

Source documents for the guideline RAG index. Ingest with Cohere Embed v5 /
Rerank v5 (and Parse v5 for the PDFs) — see `app/rag.py`. The track leads
will share the official corpus at kickoff; this set is for development.

| File | What it is | Source |
|---|---|---|
| `ccs-acs-secondary-prevention-pathway.pdf` | The actual Post-ACS Secondary Prevention Pathway tool (10 pp.) — referral, medication, lifestyle, and follow-up standards after ACS. **Highest-value doc.** | ccs.ca 2026-03 upload |
| `ccs-secondary-prevention-pathway.md` | Landing-page summary + links (tool bibliography). | https://ccs.ca/guidelines/ccs-secondary-prevention-pathway/ |
| `ccs-spp-family-physicians-overview.pdf` | 2-pager for family physicians on using the pathway. | ccs.ca 2026-01 upload |
| `ccs-ami-classification.md` | CCS-AMI four-stage MI severity classification summary + stage definitions. | https://ccs.ca/ccs-classification-of-acute-myocardial-infarction/ |
| `ccs-caic-2019-stemi-focused-update.pdf` | CCS/CAIC 2019 STEMI focused update: regionalization and reperfusion, 26 pp. (user-provided). | local copy of `documents/2019-STEMI-Guidelines.pdf` |
| `cjc-2023-antiplatelet-focused-update.md` | **PubMed abstract only** — full text is Cloudflare-blocked (403). Citation + abstract for the CCS/CAIC 2023 antiplatelet therapy guideline. | onlinecjc.ca S0828-282X(23)01841-X |

## Blocked / to finish

- CJC 2023 antiplatelet **full text** (`S0828-282X(23)01841-X`): download the
  PDF from the journal page in a browser and drop it here.
- CCS-AMI classification **full paper** (`S0828-282X(23)01735-X`): same
  Cloudflare block; the companion CJC paper is linked from the landed page.

## Copyright

All documents are © Canadian Cardiovascular Society / Canadian Journal of
Cardiology. Fetched for local development of the hackathon RAG demo. Do not
redistribute or push this folder to a public repository — add
`backend/data/guidelines/` to `.gitignore` if the repo goes public.
