"""NLP evaluation for the lab report (Table 6.4), on the hand-labelled set eval/eval_set.jsonl.

    python eval/nlp_eval.py              # items 1-4 (no database needed)
    python eval/nlp_eval.py --timing     # + item 5: end-to-end time per document on a throwaway test
                                         #   database (tests/dbtools.py creates legal_cms_test; the
                                         #   development database is never touched)

Writes eval/results.md and eval/results.json.

Evaluation set (eval/eval_set.jsonl, 63 documents; how it was built: eval/README.md)
  * 57 "held-out" documents = the generator corpus' test split (doc_id % 11 in {0, 3, 6, 9}); the rules
    in nlp/extract.py were tuned on the other 101 documents only (docs/nlp_evaluation.md);
  * 6 "robustness" documents = data/nlp_robustness/r1..r6.txt, hand-written in other layouts, never
    used for tuning.
The extractor is rule-based (keyword/statute weights, regexes, spaCy en_core_web_sm NER): it has no
training data, so "kept separate from training data" means: none of these documents was looked at
while the rules were written or tuned.

Scoring (exactly as asked for the report)
  1. case type   predicted label (nlp_analysis.predicted_type) vs the label; accuracy, macro F1 over
                 Civil / Criminal / Property / Family, confusion matrix (a document with no keyword
                 hit gets label None, which counts as wrong).
  2. entities    PERSON / ORG = the parties the extractor stores (nlp_analysis.entities.parties, field
                 kind), DATE = every date it stores (nlp_analysis.dates, field text). A prediction
                 matches a label when the type is the same and the text is identical after trimming
                 surrounding spaces. Sets per document, micro-averaged.
  3. citations   case-law citations (nlp_analysis.citations, field text) vs the labels, same matching.
  4. urgency     a document is truly urgent when a labelled deadline is 0-7 days after its upload date;
                 it is flagged when the extractor marks any deadline urgent_at_upload (this is exactly
                 nlp_analysis.urgency_flag, see save_nlp_analysis() in db/07_nlp_search.sql).
  5. time        PDF bytes -> text extraction (the API's own detect_format / extract_text) -> upload_document()
                 -> start_document_analysis() -> analyse() -> save_nlp_analysis() committed, per document,
                 through nlp.jobs.run_document() - the code path the API's upload runs. Models are loaded
                 once before timing (the API loads them at startup). The semantic-search step that
                 run_document() runs after the save (chunk + embed every chunk) is timed separately.
"""
from __future__ import annotations

import argparse
import json
import statistics
import sys
import time
from collections import Counter
from datetime import date, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))

from nlp.extract import CASE_TYPES, analyse, model_version  # noqa: E402

SET = ROOT / "eval" / "eval_set.jsonl"
OUT_MD = ROOT / "eval" / "results.md"
OUT_JSON = ROOT / "eval" / "results.json"
TODAY = date(2026, 11, 30)          # the dataset's pinned app_today(); affects only deadline status, not any metric


def load_set() -> list[dict]:
    return [json.loads(l) for l in SET.read_text(encoding="utf-8").splitlines() if l.strip()]


def prf(tp: int, fp: int, fn: int) -> dict:
    p = tp / (tp + fp) if tp + fp else float("nan")
    r = tp / (tp + fn) if tp + fn else float("nan")
    f = 2 * p * r / (p + r) if p + r else 0.0
    return {"precision": p, "recall": r, "f1": f, "tp": tp, "fp": fp, "fn": fn}


def evaluate(docs: list[dict]) -> dict:
    gold_types, pred_types = [], []
    ent = {t: [0, 0, 0] for t in ("PERSON", "ORG", "DATE")}
    cit = [0, 0, 0]
    urg = Counter()
    errors = []
    for d in docs:
        text = (ROOT / d["file"]).read_text(encoding="utf-8")
        r = analyse(text, TODAY, received_on=d["received_on"])

        gold_types.append(d["case_type"])
        pred_types.append(r["case_type"]["label"] or "None")

        pe = {(p["kind"], p["name"].strip()) for p in r["parties"]} | {("DATE", x["text"].strip()) for x in r["dates"]}
        ge = {(e["type"], e["text"].strip()) for e in d["entities"]}
        for t in ent:
            p_t, g_t = {x for x in pe if x[0] == t}, {x for x in ge if x[0] == t}
            ent[t][0] += len(p_t & g_t); ent[t][1] += len(p_t - g_t); ent[t][2] += len(g_t - p_t)
        pc, gc = {c["text"].strip() for c in r["citations"]}, {c.strip() for c in d["citations"]}
        cit[0] += len(pc & gc); cit[1] += len(pc - gc); cit[2] += len(gc - pc)

        flagged = any(x["urgent_at_upload"] for x in r["deadlines"])
        urg[(d["urgent"], flagged)] += 1

        e = []
        if pred_types[-1] != d["case_type"]:
            e.append(f"case type: predicted {pred_types[-1]} {r['case_type']['scores']}, label {d['case_type']}")
        if pe != ge:
            e.append(f"entities: missed {sorted(ge - pe)} | extra {sorted(pe - ge)}")
        if pc != gc:
            e.append(f"citations: missed {sorted(gc - pc)} | extra {sorted(pc - gc)}")
        if flagged != d["urgent"]:
            e.append(f"urgency: flagged {flagged}, label {d['urgent']} (deadlines {d['deadlines']}, "
                     f"received {d['received_on']}, predicted {[x['date'] for x in r['deadlines']]})")
        if e:
            errors.append(f"doc {d['id']} ({d['subset']}, {d['doc_type']})\n  " + "\n  ".join(e))

    labels = list(CASE_TYPES)
    cols = labels + (["None"] if "None" in pred_types else [])
    cm = {g: {p: 0 for p in cols} for g in labels}
    for g, p in zip(gold_types, pred_types):
        cm[g][p] += 1
    per_class = {}
    for c in labels:
        tp = cm[c][c]
        fp = sum(cm[g][c] for g in labels if g != c)
        fn = sum(cm[c][p] for p in cols if p != c)
        per_class[c] = prf(tp, fp, fn)
        if per_class[c]["precision"] != per_class[c]["precision"]:   # never predicted: precision 0 (zero_division=0)
            per_class[c]["precision"], per_class[c]["f1"] = 0.0, 0.0
        per_class[c]["support"] = sum(cm[c].values())
    macro_f1 = sum(per_class[c]["f1"] for c in labels) / len(labels)
    acc = sum(g == p for g, p in zip(gold_types, pred_types)) / len(docs)

    all_ent = [sum(v[i] for v in ent.values()) for i in range(3)]
    return {
        "n": len(docs),
        "case_type": {"accuracy": acc, "correct": sum(g == p for g, p in zip(gold_types, pred_types)),
                      "macro_f1": macro_f1, "per_class": per_class, "confusion": cm, "columns": cols},
        "entities": {"all": prf(*all_ent), **{t: prf(*v) for t, v in ent.items()}},
        "citations": prf(*cit),
        "urgency": {"truly_urgent": urg[(True, True)] + urg[(True, False)], "flagged_true": urg[(True, True)],
                    "missed": urg[(True, False)], "false_alarms": urg[(False, True)],
                    "not_urgent": urg[(False, True)] + urg[(False, False)]},
        "errors": errors,
    }


# ------------------------------------------------------------------------------------------------
# Item 5: timing on the test database
# ------------------------------------------------------------------------------------------------
def timing(docs: list[dict]) -> dict:
    import csv

    import dbtools
    dbtools.api_on_path()
    from app.uploads import detect_format, extract_text           # the API's upload code
    import nlp.jobs as jobs
    from nlp import embeddings
    from nlp.extract import load_model

    dbtools.create_test_db()
    csv.field_size_limit(2**31 - 1)
    meta = {r["doc_id"]: r for r in csv.DictReader(open(ROOT / "data" / "csv" / "document.csv", encoding="utf-8"))}

    t0 = time.perf_counter(); load_model(); spacy_load = time.perf_counter() - t0
    t0 = time.perf_counter(); embeddings.embed("warm-up"); emb_load = time.perf_counter() - t0

    conn = dbtools.app_conn()
    store_vectors = dbtools.has_embeddings(conn)
    admin = dbtools.user(conn, "admin")
    ctx = lambda c: dbtools.set_ctx(c, admin)  # noqa: E731

    embed_time = {}
    real_index = jobs.index_document

    def timed_index(c, set_context, doc_id, text):                 # time the embedding step on its own
        t = time.perf_counter()
        if store_vectors:
            ok = real_index(c, set_context, doc_id, text)
        else:
            embeddings.embed_many(embeddings.chunk_text(text)); ok = False   # pgvector missing: compute, cannot store
        embed_time[doc_id] = time.perf_counter() - t
        return ok
    jobs.index_document = timed_index

    rows = []
    held_out = [d for d in docs if d["subset"] == "held-out"]      # these have a case in the seed to attach to
    for d in held_out:
        m = meta[d["id"]]
        pdf = dbtools.make_pdf((ROOT / d["file"]).read_text(encoding="utf-8"))
        t_start = time.perf_counter()
        fmt = detect_format(f"{d['id']}.pdf", pdf)
        text = extract_text(fmt, pdf)
        t_extract = time.perf_counter()
        with conn.transaction():
            ctx(conn)
            new_id = conn.execute("SELECT upload_document(%s, %s, %s::doc_type, 'pdf', %s, %s, %s) AS id",
                                  (int(m["case_id"]), f"eval timing {d['id']}", m["doc_type"], text, f"{d['id']}.pdf",
                                   int(m["hearing_no"]) if m["hearing_no"] else None)).fetchone()["id"]
        t_upload = time.perf_counter()
        status = jobs.run_document(conn, ctx, new_id)
        t_end = time.perf_counter()
        emb = embed_time.get(new_id, 0.0)
        rows.append({"doc": d["id"], "status": status, "pages": pdf.count(b"/Type /Page "),
                     "extract_s": t_extract - t_start, "upload_s": t_upload - t_extract,
                     "analyse_save_s": (t_end - t_upload) - emb, "embed_s": emb,
                     "to_saved_s": (t_end - t_start) - emb, "total_with_embed_s": t_end - t_start})
    jobs.index_document = real_index
    with conn.transaction():
        ctx(conn)
        saved = conn.execute("SELECT count(*) AS n FROM document d JOIN nlp_analysis a USING (doc_id) "
                             "WHERE d.title LIKE 'eval timing %%' AND d.analysis_status = 'Done'").fetchone()["n"]
    conn.close()

    def stats(key):
        v = [r[key] for r in rows]
        return {"mean": statistics.mean(v), "median": statistics.median(v), "min": min(v), "max": max(v),
                "stdev": statistics.stdev(v) if len(v) > 1 else 0.0}
    return {"n": len(rows), "saved_done": saved, "statuses": dict(Counter(r["status"] for r in rows)),
            "cpu": dbtools.cpu_name(), "python": sys.version.split()[0], "model": model_version(),
            "spacy_load_s": spacy_load, "embedding_model_load_s": emb_load, "vectors_stored": store_vectors,
            **{k: stats(k) for k in ("extract_s", "upload_s", "analyse_save_s", "embed_s", "to_saved_s",
                                     "total_with_embed_s")},
            "rows": rows}


# ------------------------------------------------------------------------------------------------
def fmt(x: float, nd: int = 3) -> str:
    return "n/a" if x != x else f"{x:.{nd}f}"


def report(res: dict, subsets: dict, tm: dict | None) -> str:
    ct, en, ci, ug = res["case_type"], res["entities"], res["citations"], res["urgency"]
    L = [f"# NLP evaluation (Table 6.4)", "",
         f"Generated by `python eval/nlp_eval.py{' --timing' if tm else ''}` on {datetime.now():%Y-%m-%d %H:%M}. "
         f"Extractor `{model_version()}`. Evaluation set: `eval/eval_set.jsonl`, {res['n']} documents "
         f"({subsets['held-out']['n']} held-out + {subsets['robustness']['n']} robustness); see `eval/README.md`.", "",
         "## Table 6.4", "", "| Component | Metric | Value |", "|---|---|---|",
         f"| Case-type classifier | Accuracy; macro F1 (4 classes) | {fmt(ct['accuracy'])} ({ct['correct']}/{res['n']}); {fmt(ct['macro_f1'])} |",
         f"| Entity extraction (PERSON, ORG, DATE) | Precision; recall (exact text, same type) | {fmt(en['all']['precision'])}; "
         f"{fmt(en['all']['recall'])} (TP {en['all']['tp']}, FP {en['all']['fp']}, FN {en['all']['fn']}) |",
         f"| Citation extraction (regex) | Precision; recall | {fmt(ci['precision'])}; {fmt(ci['recall'])} "
         f"(TP {ci['tp']}, FP {ci['fp']}, FN {ci['fn']}) |",
         f"| Urgency detection (deadline <= 7 days) | Truly urgent flagged; false alarms | {ug['flagged_true']}/{ug['truly_urgent']}; "
         f"{ug['false_alarms']} (of {ug['not_urgent']} non-urgent) |"]
    if tm:
        L.append(f"| End-to-end analysis time | Mean s/document, PDF -> text -> DB saved (n={tm['n']}) | "
                 f"{tm['to_saved_s']['mean']:.3f} s (median {tm['to_saved_s']['median']:.3f}); "
                 f"{tm['total_with_embed_s']['mean']:.3f} s incl. search chunk embeddings; CPU: {tm['cpu']} |")
    else:
        L.append("| End-to-end analysis time | Mean s/document | not measured (run with --timing) |")

    L += ["", "## Case type", "", "Confusion matrix (rows = label, columns = predicted):", "",
          "| label \\ predicted | " + " | ".join(ct["columns"]) + " |", "|---|" + "---:|" * len(ct["columns"])]
    for g, row in ct["confusion"].items():
        L.append(f"| {g} | " + " | ".join(str(row[p]) for p in ct["columns"]) + " |")
    L += ["", "| class | precision | recall | F1 | support |", "|---|---:|---:|---:|---:|"]
    for c, m in ct["per_class"].items():
        L.append(f"| {c} | {fmt(m['precision'])} | {fmt(m['recall'])} | {fmt(m['f1'])} | {m['support']} |")

    L += ["", "## Entities by type", "", "| type | precision | recall | TP | FP | FN |", "|---|---:|---:|---:|---:|---:|"]
    for t in ("PERSON", "ORG", "DATE", "all"):
        m = en[t]
        L.append(f"| {t} | {fmt(m['precision'])} | {fmt(m['recall'])} | {m['tp']} | {m['fp']} | {m['fn']} |")

    L += ["", "## By subset", "", "| subset | n | type acc. | macro F1 | entity P | entity R | citation P | citation R | urgent flagged | false alarms |",
          "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|"]
    for name, s in subsets.items():
        L.append(f"| {name} | {s['n']} | {fmt(s['case_type']['accuracy'])} | {fmt(s['case_type']['macro_f1'])} | "
                 f"{fmt(s['entities']['all']['precision'])} | {fmt(s['entities']['all']['recall'])} | "
                 f"{fmt(s['citations']['precision'])} | {fmt(s['citations']['recall'])} | "
                 f"{s['urgency']['flagged_true']}/{s['urgency']['truly_urgent']} | {s['urgency']['false_alarms']} |")

    if tm:
        L += ["", "## Timing", "",
              f"{tm['n']} held-out documents, each rendered to a PDF (tests/dbtools.make_pdf) and run through the API's "
              f"`detect_format` / `extract_text`, `upload_document()` and `nlp.jobs.run_document()` (start -> analyse -> "
              f"`save_nlp_analysis()` commit) as an admin on `legal_cms_test`. {tm['saved_done']} of {tm['n']} ended "
              f"`Done` with a stored analysis. CPU {tm['cpu']}, Python {tm['python']}. The spaCy and embedding models were "
              f"loaded before timing started (the API loads them once at startup), so model loading is not included." + ("" if tm["vectors_stored"] else
              " pgvector is not installed on this PostgreSQL, so the chunk embeddings are computed but not stored."), "",
              "| step | mean s | median s | min s | max s |", "|---|---:|---:|---:|---:|"]
        for k, label in (("extract_s", "PDF text extraction"), ("upload_s", "upload_document() + commit"),
                         ("analyse_save_s", "start + analyse + save_nlp_analysis() + commit"),
                         ("to_saved_s", "**end to end: PDF -> analysis saved**"),
                         ("embed_s", "semantic-search chunking + chunk embeddings (after the save)"),
                         ("total_with_embed_s", "end to end incl. embedding")):
            s = tm[k]
            L.append(f"| {label} | {s['mean']:.3f} | {s['median']:.3f} | {s['min']:.3f} | {s['max']:.3f} |")

    L += ["", "## Per-document mistakes", "", "```", *(res["errors"] or ["(none)"]), "```", ""]
    return "\n".join(L)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--timing", action="store_true", help="also measure item 5 on the test database")
    args = ap.parse_args()
    docs = load_set()
    res = evaluate(docs)
    subsets = {s: evaluate([d for d in docs if d["subset"] == s]) for s in ("held-out", "robustness")}
    tm = timing(docs) if args.timing else None
    md = report(res, subsets, tm)
    OUT_MD.write_text(md, encoding="utf-8", newline="\n")
    OUT_JSON.write_text(json.dumps({"all": res, "subsets": subsets, "timing": tm}, indent=1, default=str),
                        encoding="utf-8", newline="\n")
    print(md)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
