# NLP evaluation set (Table 6.4)

`python eval/nlp_eval.py` scores items 1-4; `python eval/nlp_eval.py --timing` adds item 5 (needs the local
PostgreSQL; it builds the throwaway database `legal_cms_test`). Results go to `results.md` / `results.json`.

## What is in `eval_set.jsonl` (63 documents)

| subset | documents | where from |
|---|---:|---|
| held-out | 57 | `data/documents/<id>.txt` for every `doc_id % 11 in {0, 3, 6, 9}`: the generator corpus' test split. The rules in `nlp/extract.py` were tuned only on the other 101 documents (`docs/nlp_evaluation.md`). |
| robustness | 6 | `data/nlp_robustness/r1..r6.txt`: short documents written by hand in other layouts, never used for tuning. |

Case types: Civil 20, Criminal 17, Property 15, Family 11. Labels: 85 PERSON, 48 ORG, 232 DATE,
44 citations, 10 truly urgent documents.

The classifier and extractors are rules plus spaCy's pretrained `en_core_web_sm`; nothing was trained on
this data. "Separate from the training data" here means that no document in this set was used while the
rules were written or tuned. All texts are synthetic (fictional names, courts and citations).

## How it was labelled

Every one of the 63 texts was read in full. For each one, the label was written down from the text alone,
without running the extractor on it:

* **case_type**: the area of law the document belongs to (Civil / Criminal / Property / Family). For the
  held-out documents this also had to match `legal_case.case_type` of the case the document is filed under.
* **PERSON / ORG**: the parties to the matter, as written, without honorifics (Sri, Smt., Mr., M/s). That
  means the litigants in the cause title or agreement, the sender and addressee of a notice, and the
  complainant and accused (plus any named private witness) in criminal papers. A company, LLP or "State
  of Karnataka" is ORG. Judges, advocates, prosecutors, police officers and the names inside cited
  precedents are **not** labelled: by design, the extractor stores parties, not every name.
* **DATE**: every distinct full calendar date (day, month and year), copied exactly as it appears. If the
  same day is written in two formats (`16th May 2024` and `16.05.2024`), both are labelled. Month-only
  dates (`January 2022`) and years inside Act names are not.
* **citations**: case-law citations exactly as written (`(2009) 6 SCC 799`, `AIR 1966 SC 735`,
  `2023 SCC OnLine Kar 1187`). Statutory sections are not citations.
* **deadlines / urgent**: the date of every obligation or next listing in the text (`on or before`,
  `within N days, i.e.`, `List the matter on`, `not later than`, `by 5 p.m. on`, `within one week from
  today` worked out from the order date). A document is **urgent** if one of them falls 0-7 days after
  its upload date: `document.upload_date` from `data/csv/document.csv`, or `received_on` for r1-r6.

Checks after labelling (done by a script, not by hand):
1. Every labelled party, date and citation string occurs verbatim in its text.
2. Every `urgent` flag agrees with the labelled deadlines and the upload date.
3. The labels were compared with the annotations already in the repo (`data/nlp_gold.jsonl`, written by the
   data generator, and `data/nlp_robustness.jsonl`). They agree on every party set, citation, case type and
   urgency flag. They also agree on every date except `11-Sep-2024` in r3: the repo stores it as
   2024-09-11, and the comparison could not convert that format. The hand labels add two things the repo
   annotations lack: the PERSON/ORG type and the exact surface text of each date.

## Read the numbers with this in mind

The 57 held-out documents come from the same templates as the documents the rules were tuned on, so they
are easier than real filings: on them every metric is 0.98-1.00. The 6 robustness documents show what
happens off-template (entity P/R 0.77, 1 of 3 urgent documents flagged). Six documents is a very small sample.
