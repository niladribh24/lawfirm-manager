"""Scores nlp/extract.py against the gold annotations in data/nlp_gold.jsonl.

    python scripts/eval_nlp.py                    # dev + test tables on stdout
    python scripts/eval_nlp.py --write-doc        # ... and write docs/nlp_evaluation.md   (make nlp-eval)
    python scripts/eval_nlp.py --errors           # per-document mistakes, DEV SPLIT ONLY (for tuning rules)

This is the ONLY program that opens nlp_gold.jsonl and nlp_robustness.jsonl; the extractor never sees them.

Robustness set: data/nlp_robustness.jsonl + data/nlp_robustness/*.txt, six short documents written by
hand in layouts, phrasing and citation styles the generator does not use. Scored separately, never
used for tuning (their mistakes are listed in the doc as an error analysis, not fixed).

Split (deterministic, by doc_id): test = doc_id % 11 in {0, 3, 6, 9}  -> 57 docs, dev = the other 101.
Rules were tuned while looking at dev scores only; test is the headline number.

Metrics: per field, micro precision / recall / F1 over the sets of (normalised) strings per document.
deadline = the extractor's primary deadline vs gold deadline_date (one or none per document).
urgency  = accuracy of "any deadline urgent within the document" vs gold urgency_flag.
case type = accuracy of the predicted label vs gold case_type.
"""
from __future__ import annotations

import argparse
import csv
import json
import re
import sys
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from nlp.extract import EXTRACTOR_VERSION, analyse, model_version  # noqa: E402

GOLD = ROOT / "data" / "nlp_gold.jsonl"
ROBUST = ROOT / "data" / "nlp_robustness.jsonl"
DOCS = ROOT / "data" / "documents"
OUT = ROOT / "docs" / "nlp_evaluation.md"
TODAY = date(2026, 11, 30)          # the dataset's pinned app.today (only affects deadline status, not scoring)
SET_FIELDS = ("parties", "dates", "sections", "citations", "clauses")


def is_test(doc_id: int) -> bool:
    return doc_id % 11 in (0, 3, 6, 9)


def norm(s: str) -> str:
    return " ".join(s.split()).strip(" .,;:").casefold()


def norm_section(s: str) -> str:
    """Provisions compare by name: "S. 138", "Sec. 138", "u/s 138" all read "section 138"."""
    return re.sub(r"^(?:sec\.|s\.|u/ss?\.?)\s*", "section ", norm(s))


def predicted_sets(r: dict) -> dict[str, set[str]]:
    return {
        "parties": {norm(p["name"]) for p in r["parties"]},
        "dates": {d["date"] for d in r["dates"]},
        "sections": {norm_section(s["text"]) for s in r["sections"]},
        "citations": {norm(c["text"]) for c in r["citations"]},
        "clauses": {norm(c["type"]) for c in r["clauses"] if c["type"]},
    }


def gold_sets(g: dict) -> dict[str, set[str]]:
    return {
        "parties": {norm(p) for p in g["parties"]},
        "dates": set(g["dates"]),
        "sections": {norm_section(s) for s in g["sections"]},
        "citations": {norm(c) for c in g["citations"]},
        "clauses": {norm(c) for c in g["clauses"]},
    }


def prf(tp: int, fp: int, fn: int) -> tuple[float, float, float]:
    p = tp / (tp + fp) if tp + fp else 1.0
    r = tp / (tp + fn) if tp + fn else 1.0
    f = 2 * p * r / (p + r) if p + r else 0.0
    return p, r, f


def upload_dates() -> dict[int, str]:
    """document.upload_date from the seeded metadata (an input the extractor also gets in production)."""
    csv.field_size_limit(2**31 - 1)            # document.csv holds full texts
    with open(ROOT / "data" / "csv" / "document.csv", encoding="utf-8", newline="") as f:
        return {int(r["doc_id"]): r["upload_date"] for r in csv.DictReader(f)}


def evaluate(golds: list[dict], show_errors: bool = False, robustness: bool = False) -> dict:
    counts = {f: [0, 0, 0] for f in (*SET_FIELDS, "deadline")}
    type_ok = urg_ok = 0
    uploaded = None if robustness else upload_dates()
    listing = []
    for g in golds:
        if robustness:
            text = (ROOT / "data" / g["file"]).read_text(encoding="utf-8")
            r = analyse(text, TODAY, received_on=g["received_on"])
        else:
            text = (DOCS / f"{g['doc_id']}.txt").read_text(encoding="utf-8")
            r = analyse(text, TODAY, received_on=uploaded[g["doc_id"]])
        ps, gs = predicted_sets(r), gold_sets(g)
        errs = []
        for f in SET_FIELDS:
            tp, fp, fn = len(ps[f] & gs[f]), len(ps[f] - gs[f]), len(gs[f] - ps[f])
            counts[f][0] += tp; counts[f][1] += fp; counts[f][2] += fn
            if fp or fn:
                errs.append(f"  {f}: missed {sorted(gs[f] - ps[f])} | extra {sorted(ps[f] - gs[f])}")
        primary = next((d["date"] for d in r["deadlines"] if d["primary"]), None)
        gd = g["deadline_date"]
        if primary and primary == gd:
            counts["deadline"][0] += 1
        else:
            if primary:
                counts["deadline"][1] += 1
            if gd:
                counts["deadline"][2] += 1
            if primary or gd:
                errs.append(f"  deadline: predicted {primary} gold {gd}")
        urgent = any(d["urgent_at_upload"] for d in r["deadlines"])
        urg_ok += urgent == g["urgency_flag"]
        if urgent != g["urgency_flag"]:
            errs.append(f"  urgency: predicted {urgent} gold {g['urgency_flag']}")
        label = r["case_type"]["label"]
        type_ok += label == g["case_type"]
        if label != g["case_type"]:
            errs.append(f"  case_type: predicted {label} {r['case_type']['scores']} gold {g['case_type']}")
        if errs:
            listing.append(f"doc {g.get('doc_id', g.get('id'))} ({g['doc_type']}, {g['case_type']})\n" + "\n".join(errs))
            if show_errors:
                print(listing[-1])
    n = len(golds)
    return {"n": n, "fields": {f: prf(*c) + tuple(c) for f, c in counts.items()}, "errors": listing,
            "case_type_acc": type_ok / n, "urgency_acc": urg_ok / n, "type_ok": type_ok, "urg_ok": urg_ok}


def table(res: dict) -> str:
    lines = ["| Field | Precision | Recall | F1 | TP | FP | FN |", "| --- | ---: | ---: | ---: | ---: | ---: | ---: |"]
    for f, (p, r, f1, tp, fp, fn) in res["fields"].items():
        lines.append(f"| {f} | {p:.3f} | {r:.3f} | {f1:.3f} | {tp} | {fp} | {fn} |")
    lines.append(f"| case type (accuracy) | | | {res['case_type_acc']:.3f} | {res['type_ok']}/{res['n']} | | |")
    lines.append(f"| urgency flag (accuracy) | | | {res['urgency_acc']:.3f} | {res['urg_ok']}/{res['n']} | | |")
    return "\n".join(lines)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--write-doc", action="store_true", help="write docs/nlp_evaluation.md")
    ap.add_argument("--errors", action="store_true", help="print per-document mistakes on the dev split")
    ap.add_argument("--dev-only", action="store_true", help="score the dev split only (use while tuning)")
    args = ap.parse_args()

    golds = [json.loads(line) for line in GOLD.read_text(encoding="utf-8").splitlines() if line.strip()]
    dev = [g for g in golds if not is_test(g["doc_id"])]
    test = [g for g in golds if is_test(g["doc_id"])]

    if args.errors or args.dev_only:                  # never for test: tuning must not see test results
        rd = evaluate(dev, show_errors=args.errors)
        print(f"\nDEV split ({rd['n']} documents)\n{table(rd)}")
        return 0
    rd, rt = evaluate(dev), evaluate(test)
    print(f"extractor {model_version()}\n")
    print(f"TEST split ({rt['n']} documents) - headline\n{table(rt)}\n")
    print(f"DEV split ({rd['n']} documents) - used for tuning\n{table(rd)}\n")
    robust = [json.loads(line) for line in ROBUST.read_text(encoding="utf-8").splitlines() if line.strip()]
    rr = evaluate(robust, robustness=True)
    print(f"ROBUSTNESS set ({rr['n']} hand-written documents) - never tuned on\n{table(rr)}\n")
    print("\n".join(rr["errors"]))
    if args.write_doc:
        OUT.write_text(DOC_TEMPLATE.format(version=model_version(), ext=EXTRACTOR_VERSION, nt=rt["n"], nd=rd["n"],
                                           test=table(rt), dev=table(rd), nr=rr["n"], robust=table(rr),
                                           robust_errors="\n\n".join(rr["errors"]) or "(none)"),
                       encoding="utf-8", newline="\n")       # LF on Windows too: the repo stores LF
        print(f"\nwrote {OUT.relative_to(ROOT)}")
    return 0


DOC_TEMPLATE = """# NLP extractor evaluation

Generated by `make nlp-eval` (`scripts/eval_nlp.py`). Extractor: `{version}`.

**Read these numbers as optimistic.** The 158 documents are synthetic: `scripts/generate_data.py` builds
them from a small set of templates, and the gold annotations come from the same generator. The rules
were written for exactly these layouts (one paragraph per line, "Name, aged about ..." party
descriptors, upper-case numbered clause headings, SCC-style citations). Real filings would score lower.

## Method

* **Split.** Deterministic by `doc_id`: test = `doc_id % 11 in (0, 3, 6, 9)` ({nt} documents), dev = the
  rest ({nd}). Rules were tuned only while looking at dev scores and dev error listings
  (`scripts/eval_nlp.py --errors` refuses to list test mistakes). Test is the headline number.
* **Scoring.** Micro precision, recall and F1 over sets of normalised strings per document (whitespace
  collapsed, case-folded, trailing punctuation stripped). Dates are compared as ISO strings.
* `sections` are statutory provisions (Section 302 IPC, Order XXXIX Rule 3 ...); `citations` are case law
  (`(2009) 6 SCC 799`). `clauses` compares clause *types* (Payment Terms, Termination, Indemnity,
  Arbitration, Governing Law, Confidentiality).
* `deadline` compares the extractor's *primary* deadline (earliest "on or before / within / last date"
  date, else the earliest hearing date) with `deadline_date`. A wrong date counts as one FP and one FN.
* `urgency flag` = "a deadline was 0-7 days away when the document was uploaded" (`document.upload_date`
  is passed to the extractor as metadata), stored as `nlp_analysis.urgency_flag`. The dashboard's urgent / upcoming status is different: it is
  computed live against `app_today()` (pinned to 2026-11-30).
* The extractor never reads `data/nlp_gold.jsonl`; only this script does.

## Test split (headline)

{test}

## Dev split (used for tuning)

{dev}

## Robustness set (out-of-template, never tuned on)

Six short documents written by hand (`data/nlp_robustness/r1..r6.txt`: 2 civil, 2 criminal,
1 property, 1 family) in layouts, phrasing and citation styles the generator does not use, annotated
by hand in `data/nlp_robustness.jsonl` before the extractor was run on them. The rules were **not**
changed after seeing these results. Same scoring as above, except that `received_on` in the
annotation stands in for `document.upload_date`. Provisions are compared by name, so `S. 138`,
`Sec. 138` and `u/s 138` all read `Section 138` (this changes no dev/test score). With 6 documents
each number moves a lot per mistake; read the error list, not the decimals.

{robust}

### Error analysis

What broke is layout-specific rules. Citations survive best because Indian reporter formats are
standard; everything that depended on the generator's layout dropped.

* **Clauses (0/5).** The generator writes contract clauses as numbered UPPER-CASE headings
  (`7. TERMINATION`); r1 uses `Clause 4 - Ending the Agreement.` in sentence case. The heading rule
  never fires, and even if it did, "Ending the Agreement" and "Law and Courts" carry none of the
  keywords (`TERMINAT`, `GOVERNING LAW` ...). Clause *types* need keyword rules over the clause body,
  not just the heading.
* **Parties (P 0.38 / R 0.42).** The party rules look for the generator's descriptors
  (`Name, aged about ...`, `... PETITIONER` lines). Failures: names inside a party block that starts
  with `1. Shri` or `M/s` (r2, r3); a letter addressed to `Mr. Arvind Shenoy` without `To,` and a
  client named as `our client Smt. ...` (r5); cause-title names absorbing the honorific and the role
  word across a run of spaces (`Smt. Shalini D'Souza Petitioner`, r6). Precision suffers because
  every `A v. B` not followed by a citation on the same line is taken as the cause title, so
  precedents cited in a different order (`Premraj Mundra v. Md. Manech Gazi, AIR ...` split badly;
  `Sanjay Chandra v. CBI [(2012) ...]` with a square bracket) become parties, and the NER fallback
  picked up a place (`Hubballi`).
* **Sections (R 0.42).** `u/s`, `u/ss` and lower-case `s.` are not recognised heads; upper-case
  `UNDER SECTION 200 OF THE CODE ...` fails the case-sensitive act pattern; `BNS`/`BNSS` with a
  sub-clause list (`u/ss 318(4) and 61(2) of the BNS`) is missed entirely.
* **Dates (R 0.96).** Only `11-Sep-2024` (hyphens around a month name) was missed.
* **Deadlines and urgency.** Obligations phrased without a trigger phrase (`falls due on`,
  `by 5 p.m. on 30 June 2024`) are not found; `within one week from today` has no explicit date,
  and the extractor does not compute one from the order's date. Both urgency misses follow from
  the missed deadlines.
* **Case type (5/6).** r6 is a maintenance order under Section 144 BNSS / Section 125 Cr.P.C. in
  a Family Court. The statute weights (criminal procedure +3) outvote the family keywords
  (`maintenance`, `wife`, `minor`). Maintenance is family law heard under criminal procedure, so a
  court-name rule (`FAMILY COURT` -> Family) would need to outrank statutes.

### Known limitations

These failure patterns are known and deliberately left unfixed: the rules were not tuned on the
robustness set, so these scores show how the extractor does on text it was not written for. Each
pattern fails for a structural reason in the rules, not because of a single typo:

| Pattern | Example (robustness doc) | Why it fails |
|---|---|---|
| `u/s`, `u/ss` and lower-case `s.` provision references | `u/s 138 of the N.I. Act`, `s. 420 IPC`, `u/ss 318(4) and 61(2) of the BNS` (r3, r4) | The section rule's head word must be `Section`, `Sec.` or `S.`, case-sensitive (`Order` and `Article` have rules of their own). `u/s`, `u/ss` and lower-case `s.` are not head words. The number must also be followed straight away by `of the <Act>` (a capitalised act name) or a known abbreviation. An upper-case `OF THE CODE ...` fails that, and a two-number list after `u/ss` would need the plural `Sections` rule. |
| `M/s` firms and honorifics in party names | `M/s Kaveri Traders`, `1. Shri ...`, `Mr. Arvind Shenoy`, `Smt. Shalini D'Souza Petitioner` (r2, r3, r5, r6) | Parties are found through the generator's layouts: `Name, aged about ...`, a `... PETITIONER` line, `To,` or the `A v. B` cause title. A party block that opens with a list number or `M/s`, or a letter with no `To,`, matches none of them. In the cause-title rule a name is any run of capitalised words separated by spaces or tabs. The honorific in front (`Smt.`) is therefore kept, and so is a role word after a run of spaces (`Petitioner` is capitalised too). |
| Sentence-case clause headings | `Clause 4 - Ending the Agreement.` (r1) | The clause rule wants a numbered UPPER-CASE heading line (`7. TERMINATION`). A heading in sentence case with a `Clause n -` prefix is not detected. Even if it were, the clause type comes from keywords in the heading (`TERMINAT`, `GOVERNING LAW`, ...), and "Ending the Agreement" contains none of them. |
| Maintenance orders under Cr.P.C. / BNSS classified as Criminal | Family Court order under Section 125 Cr.P.C. / Section 144 BNSS (r6) | Case type is a weighted keyword and statute vote. A criminal-procedure statute weighs +3 per hit; in r6 that makes Criminal 7 (BNSS x2 +6, `Crl.` +1) against Family 5 (`FAMILY COURT` +2, `maintenance` +2, `wife` +1). Maintenance is family law decided under criminal procedure, but the court name is only a +2 term. A fix would need the court name to decide the type, ahead of the statutes; the rules have no way to say that. |

Per-document mistakes (generated):

```
{robust_errors}
```
"""

if __name__ == "__main__":
    raise SystemExit(main())
