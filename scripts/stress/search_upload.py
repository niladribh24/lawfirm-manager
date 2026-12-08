"""Search and upload edge cases against a running API.

Search: empty / 1-char / whitespace / max-length / over-long / websearch syntax oddities / special
characters, in both modes (and mode=hybrid, which is not implemented -> 422). Never a 5xx.
Upload: empty, over 10 MB, wrong extension, extension/content mismatch, a PDF with no text layer,
invalid UTF-8, a docx without word/document.xml, path traversal in the filename, duplicates.
Also plants one document whose text is HTML/script (XSS probe) and reports the raw snippets the API
returns for it in both modes; the browser check (web) must render them escaped.

Writes: a few documents on one case (the case is printed). make reset && make seed-full afterwards.
"""
from __future__ import annotations

import io
import json
import sys
import time
import zipfile

from pypdf import PdfWriter

from common import ROOT, Results, admin_username, client, hdr, q, username_for, wait_api

XSS_MARKER = "zqxjvorpalwidget"           # a nonsense word only this document contains
XSS_TEXT = (f"Notice regarding {XSS_MARKER} lease premises.\n"
            "<script>window.__xss=1;alert('xss-script')</script>\n"
            "<img src=x onerror=\"window.__xss=2;alert('xss-img')\">\n"
            "<mark onmouseover=\"alert('xss-mark')\">hover</mark> </mark><b>bold</b> &lt;escaped&gt; &amp;\n"
            f"The tenant shall vacate the {XSS_MARKER} premises. Rent agreement for commercial premises.\n")


def blank_pdf() -> bytes:
    w = PdfWriter()
    w.add_blank_page(width=595, height=842)
    buf = io.BytesIO()
    w.write(buf)
    return buf.getvalue()


def wait_done(doc_id: int, timeout: float = 120) -> str:
    t0 = time.time()
    while time.time() - t0 < timeout:
        rows = q("SELECT analysis_status::text AS s, embedding IS NOT NULL AS e FROM document WHERE doc_id = %s", (doc_id,))
        s = rows[0] if rows else {"s": "uncommitted", "e": False}   # upload 201 can arrive before its COMMIT (see report)
        if s["s"] in ("Done", "Failed") and (s["e"] or s["s"] == "Failed"):
            return s["s"]
        time.sleep(0.25)
    return "timeout"


def main() -> int:
    wait_api()
    r = Results("Search & upload")
    http = client()
    A = hdr(admin_username())

    # ---------------- search
    probes = {
        "empty": ("", (422,)), "one char": ("a", (422,)), "whitespace": ("   ", (200, 422)),
        "200 chars": ("lease " * 33 + "ab", (200,)), "201 chars": ("x" * 201, (422,)), "10k chars": ("x" * 10_000, (422,)),
        "unterminated quote": ('"legal notice', (200,)), "only operators": ("- - or or", (200,)),
        "tsquery syntax": ("lease & | ! :* ( )", (200,)), "like wildcards": ("%_%\\", (200,)),
        "html": ("<script>alert(1)</script>", (200,)), "sql-ish": ("'; DROP TABLE document; --", (200,)),
        "emoji": ("😀 lease 🚀", (200,)), "rtl/zero-width": ("lea​se ‮agreement", (200,)),
        "devanagari": ("किराया अनुबंध", (200,)),
    }
    for mode in ("keyword", "semantic"):
        for name, (query, expected) in probes.items():
            resp = http.get("/search", params={"q": query, "mode": mode}, headers=A)
            r.check(f"search[{mode}] {name} -> {resp.status_code}", resp.status_code in expected and resp.status_code < 500,
                    f"expected {expected}: {resp.text[:150]}")
    resp = http.get("/search", params={"q": "lease agreement", "mode": "hybrid"}, headers=A)
    r.check("mode=hybrid -> 422 (not implemented)", resp.status_code == 422, resp.text[:120])
    for lim in (0, 51, -1, "x"):
        resp = http.get("/search", params={"q": "lease", "limit": lim}, headers=A)
        r.check(f"search limit={lim} -> 422", resp.status_code == 422, str(resp.status_code))

    # ---------------- upload
    case = q("""SELECT c.case_id, c.case_type FROM legal_case c
                WHERE c.status <> 'Closed' AND c.case_type = 'Civil'
                  AND EXISTS (SELECT 1 FROM case_assignment a WHERE a.case_id = c.case_id AND a.role = 'Lead')
                ORDER BY c.case_id LIMIT 1""")[0]
    cid = case["case_id"]
    L = hdr(username_for(lawyer_id=q("SELECT lawyer_id FROM case_assignment WHERE case_id = %s AND role = 'Lead'", (cid,))[0]["lawyer_id"]))
    print(f"  uploads go to case {cid} ({case['case_type']})")
    before = q("SELECT count(*) AS n FROM document")[0]["n"]

    def up(name: str, data: bytes, doc_type: str = "Legal Notice", headers=L, case_id=cid):
        return http.post(f"/cases/{case_id}/documents", headers=headers,
                         files={"file": (name, data, "application/octet-stream")}, data={"doc_type": doc_type})

    docx_no_body = io.BytesIO()
    with zipfile.ZipFile(docx_no_body, "w") as z:
        z.writestr("hello.txt", "not a docx")
    bad = {
        "empty file": (up("empty.txt", b""), (422,)),
        "11 MB file": (up("big.txt", b"a" * (11 * 1024 * 1024)), (413,)),
        "wrong extension .exe": (up("virus.exe", b"MZ\x90\x00"), (415,)),
        "no extension": (up("README", b"plain text"), (415,)),
        ".pdf that is text": (up("fake.pdf", b"just text"), (415,)),
        ".docx zip without word/document.xml": (up("fake.docx", docx_no_body.getvalue()), (415,)),
        "invalid UTF-8 .txt": (up("latin1.txt", "café".encode("latin-1")), (415, 422)),
        "PDF without a text layer (scanned)": (up("scan.pdf", blank_pdf()), (422,)),
        "whitespace-only .txt": (up("blank.txt", b"   \n\t  \n"), (422,)),
        "invalid doc_type": (up("x.txt", b"hello", doc_type="Napkin"), (422,)),
        "doc type not allowed for case type (FIR on Civil)": (up("fir.txt", b"FIR text", doc_type="FIR"), (422,)),
    }
    for name, (resp, expected) in bad.items():
        try:
            err = resp.json().get("error", {})
        except ValueError:
            err = {}
        r.check(f"upload {name} -> {resp.status_code} ({err.get('code')})", resp.status_code in expected and bool(err.get("message")),
                f"expected {expected}: {resp.text[:200]}")
    r.check("rejected uploads stored nothing", q("SELECT count(*) AS n FROM document")[0]["n"] == before)

    # cross-case: a client and an unassigned lawyer cannot upload
    other_client = username_for(client_id=q("SELECT client_id FROM legal_case WHERE case_id = %s", (cid,))[0]["client_id"])
    resp = up("x.txt", b"hello there", headers=hdr(other_client))
    r.check("client upload -> 403", resp.status_code == 403, resp.text[:120])
    out = q("""SELECT lawyer_id FROM lawyer WHERE lawyer_id NOT IN (SELECT lawyer_id FROM case_assignment WHERE case_id = %s)
               ORDER BY lawyer_id LIMIT 1""", (cid,))[0]["lawyer_id"]
    resp = up("x.txt", b"hello there", headers=hdr(username_for(lawyer_id=out)))
    r.check("unassigned lawyer upload -> 404", resp.status_code == 404, resp.text[:120])

    # path traversal + duplicate uploads (no de-duplication by design: two documents)
    resp = up("../../etc/passwd notes.txt", b"Path traversal probe text for the notes.")
    r.check("path traversal filename sanitised", resp.status_code == 201 and resp.json()["file_name"] == "passwd_notes.txt",
            resp.text[:150])
    dup = [up("duplicate_notice.txt", b"Duplicate upload probe: notice to vacate premises.") for _ in range(2)]
    r.check("duplicate upload twice -> two 201s, two separate documents",
            all(d.status_code == 201 for d in dup) and dup[0].json()["doc_id"] != dup[1].json()["doc_id"],
            str([d.status_code for d in dup]))

    # ---------------- XSS probe document + snippets
    resp = up("xss_probe.txt", XSS_TEXT.encode())
    r.check("XSS probe text uploads (201)", resp.status_code == 201, resp.text[:150])
    doc_id = resp.json()["doc_id"]
    status = wait_done(doc_id)
    r.check("XSS probe reaches Done with an embedding", status == "Done", status)
    snippets = {}
    for mode, query in (("keyword", XSS_MARKER), ("semantic", f"{XSS_MARKER} notice premises script")):
        resp = http.get("/search", params={"q": query, "mode": mode, "limit": 50}, headers=A)
        hit = next((d for d in resp.json()["documents"] if d["doc_id"] == doc_id), None)
        r.check(f"search[{mode}] finds the XSS probe", hit is not None, resp.text[:150])
        if hit:
            snippets[mode] = hit["snippet"]
    (ROOT / "docs" / "test_artifacts").mkdir(parents=True, exist_ok=True)
    out_file = ROOT / "docs" / "test_artifacts" / "xss_probe_snippets.json"
    out_file.write_text(json.dumps({"doc_id": doc_id, "case_id": cid, "marker": XSS_MARKER, "snippets": snippets},
                                   indent=2, ensure_ascii=False), encoding="utf-8", newline="\n")
    for mode, snip in snippets.items():
        print(f"  raw API snippet [{mode}] contains <script>: {'<script>' in snip}, <img: {'<img' in snip}")
    print(f"  XSS probe: doc {doc_id} on case {cid}; snippets saved to {out_file.relative_to(ROOT)} for the browser check")
    return r.done()


if __name__ == "__main__":
    sys.exit(main())
