"""Scores nlp/extract.py against the gold annotations in data/nlp_gold.jsonl.

    python scripts/eval_nlp.py                    # dev + test tables on stdout
    python scripts/eval_nlp.py --write-doc        # ... and write docs/nlp_evaluation.md   (make nlp-eval)
    python scripts/eval_nlp.py --errors           # per-document mistakes, DEV SPLIT ONLY (for tuning rules)

This is the ONLY program that opens nlp_gold.jsonl; the extractor never sees it.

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
import sys
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from nlp.extract import EXTRACTOR_VERSION, analyse, model_version  # noqa: E402

GOLD = ROOT / "data" / "nlp_gold.jsonl"
DOCS = ROOT / "data" / "documents"
OUT = ROOT / "docs" / "nlp_evaluation.md"
TODAY = date(2026, 11, 30)          # the dataset's pinned app.today (only affects deadline status, not scoring)
SET_FIELDS = ("parties", "dates", "sections", "citations", "clauses")


def is_test(doc_id: int) -> bool:
    return doc_id % 11 in (0, 3, 6, 9)


def norm(s: str) -> str:
    return " ".join(s.split()).strip(" .,;:").casefold()


def predicted_sets(r: dict) -> dict[str, set[str]]:
    return {
        "parties": {norm(p["name"]) for p in r["parties"]},
        "dates": {d["date"] for d in r["dates"]},
        "sections": {norm(s["text"]) for s in r["sections"]},
        "citations": {norm(c["text"]) for c in r["citations"]},
        "clauses": {norm(c["type"]) for c in r["clauses"] if c["type"]},
    }


def gold_sets(g: dict) -> dict[str, set[str]]:
    return {
        "parties": {norm(p) for p in g["parties"]},
        "dates": set(g["dates"]),
        "sections": {norm(s) for s in g["sections"]},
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


def evaluate(golds: list[dict], show_errors: bool = False) -> dict:
    counts = {f: [0, 0, 0] for f in (*SET_FIELDS, "deadline")}
    type_ok = urg_ok = 0
    uploaded = upload_dates()
    for g in golds:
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
        if show_errors and errs:
            print(f"doc {g['doc_id']} ({g['doc_type']}, {g['case_type']})")
            print("\n".join(errs))
    n = len(golds)
    return {"n": n, "fields": {f: prf(*c) + tuple(c) for f, c in counts.items()},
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
    print(f"DEV split ({rd['n']} documents) - used for tuning\n{table(rd)}")
    if args.write_doc:
        OUT.write_text(DOC_TEMPLATE.format(version=model_version(), ext=EXTRACTOR_VERSION, nt=rt["n"], nd=rd["n"],
                                           test=table(rt), dev=table(rd)), encoding="utf-8")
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
"""

if __name__ == "__main__":
    raise SystemExit(main())
