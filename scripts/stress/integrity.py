"""Database integrity after the stress runs (owner connection, read-only).

* every FOREIGN KEY: no orphan rows (anti-join generated from pg_constraint)
* every CHECK constraint: re-evaluated against every row (NOT (expr) must match nothing)
* every constraint is VALID (convalidated)
* trigger-maintained fields: invoice status = what refresh_invoice_status() would compute,
  sum(payments) <= total, analysis status vs claim / error / saved analyses, embedding dimension
"""
from __future__ import annotations

import sys

from common import Results, owner_conn


def main() -> int:
    r = Results("DB integrity")
    with owner_conn() as c:
        x = lambda sql, p=None: c.execute(sql, p).fetchall()       # noqa: E731
        bad = x("SELECT conrelid::regclass::text AS t, conname FROM pg_constraint "
                "WHERE connamespace = 'public'::regnamespace AND NOT convalidated")
        r.check("all constraints VALID", not bad, str(bad))

        fks = x("""SELECT conname, conrelid::regclass::text AS child, confrelid::regclass::text AS parent,
                          (SELECT array_agg(a.attname ORDER BY k.ord) FROM unnest(conkey) WITH ORDINALITY k(n, ord)
                             JOIN pg_attribute a ON a.attrelid = conrelid AND a.attnum = k.n) AS ccols,
                          (SELECT array_agg(a.attname ORDER BY k.ord) FROM unnest(confkey) WITH ORDINALITY k(n, ord)
                             JOIN pg_attribute a ON a.attrelid = confrelid AND a.attnum = k.n) AS pcols
                   FROM pg_constraint WHERE contype = 'f' AND connamespace = 'public'::regnamespace ORDER BY 1""")
        orphans = []
        for fk in fks:
            notnull = " AND ".join(f'c."{col}" IS NOT NULL' for col in fk["ccols"])
            join = " AND ".join(f'p."{pc}" = c."{cc}"' for cc, pc in zip(fk["ccols"], fk["pcols"]))
            n = x(f'SELECT count(*) AS n FROM {fk["child"]} c WHERE {notnull} '
                  f'AND NOT EXISTS (SELECT 1 FROM {fk["parent"]} p WHERE {join})')[0]["n"]
            if n:
                orphans.append((fk["conname"], n))
        r.check(f"no orphan rows across {len(fks)} foreign keys", not orphans, str(orphans))

        checks = x("""SELECT conrelid::regclass::text AS t, conname, pg_get_constraintdef(oid) AS def
                      FROM pg_constraint WHERE contype = 'c' AND connamespace = 'public'::regnamespace
                        AND conrelid <> 0 ORDER BY 1, 2""")
        violations = []
        for ch in checks:
            expr = ch["def"].removeprefix("CHECK ").removesuffix(" NOT VALID")
            n = x(f'SELECT count(*) AS n FROM {ch["t"]} WHERE NOT {expr}')[0]["n"]
            if n:
                violations.append((ch["t"], ch["conname"], n))
        r.check(f"all {len(checks)} CHECK constraints hold on every row", not violations, str(violations))

        inv = x("""SELECT i.invoice_id, i.status::text AS status, i.total_amount, coalesce(sum(p.amount), 0) AS paid,
                          CASE WHEN coalesce(sum(p.amount), 0) >= i.total_amount THEN 'Paid'
                               WHEN coalesce(sum(p.amount), 0) > 0 THEN 'Partially Paid'
                               WHEN i.due_date < app_today() THEN 'Overdue' ELSE 'Unpaid' END AS expected
                   FROM invoice i LEFT JOIN payment p USING (invoice_id) GROUP BY i.invoice_id""")
        r.check(f"invoice status matches payments ({len(inv)} invoices)",
                all(i["status"] == i["expected"] for i in inv), str([i for i in inv if i["status"] != i["expected"]][:3]))
        r.check("sum(payments) <= total on every invoice", all(i["paid"] <= i["total_amount"] for i in inv))
        totals = x("SELECT sum(total_amount) AS billed, (SELECT sum(amount) FROM payment) AS collected FROM invoice")[0]
        print(f"  billed {totals['billed']}  collected {totals['collected']}")
        gaps = x("""SELECT invoice_id FROM payment GROUP BY invoice_id HAVING max(payment_no) <> count(*)""")
        r.check("payment_no is 1..n per invoice", not gaps, str(gaps[:5]))

        st = x("SELECT analysis_status::text AS s, count(*) AS n FROM document GROUP BY 1 ORDER BY 1")
        print("  documents by status:", {s["s"]: s["n"] for s in st})
        done_no_analysis = x("""SELECT doc_id FROM document d WHERE analysis_status = 'Done'
                                AND NOT EXISTS (SELECT 1 FROM nlp_analysis n WHERE n.doc_id = d.doc_id)""")
        r.check("every Done document has an analysis", not done_no_analysis, str(done_no_analysis[:5]))
        stale = x("SELECT doc_id FROM document WHERE analysis_status = 'Processing' AND analysis_started_at < now() - interval '5 minutes'")
        r.check("no run stuck in Processing", not stale, str(stale))
        dims = x("SELECT DISTINCT vector_dims(embedding) AS d FROM document WHERE embedding IS NOT NULL")
        r.check("every embedding has 384 dimensions", [d["d"] for d in dims] == [384], str(dims))
        no_emb = x("SELECT doc_id FROM document WHERE analysis_status = 'Done' AND embedding IS NULL")
        r.check("every Done document has an embedding", not no_emb, str(no_emb[:10]))
        nums = x("SELECT doc_id FROM nlp_analysis GROUP BY doc_id HAVING max(analysis_no) <> count(*)")
        r.check("analysis_no is 1..n per document", not nums, str(nums[:5]))
        sv = x("SELECT count(*) AS n FROM document WHERE search_vector IS NULL")[0]["n"]
        r.check("search_vector present on every document", sv == 0, str(sv))
    return r.done()


if __name__ == "__main__":
    sys.exit(main())
