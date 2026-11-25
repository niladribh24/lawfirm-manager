"""End-to-end happy paths through the SQL functions (create_case, assign_lawyer_to_case,
schedule_hearing, upload_document, add_case_note, log_time_entry, generate_invoice, record_payment)."""
import io
import zipfile
from decimal import Decimal

from .conftest import assert_error, bearer, user_for, username_of_lawyer


def tiny_pdf(text: str) -> bytes:
    content = f"BT /F1 12 Tf 72 720 Td ({text}) Tj ET".encode()
    objs = [b"<< /Type /Catalog /Pages 2 0 R >>",
            b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
            b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R "
            b"/Resources << /Font << /F1 5 0 R >> >> >>",
            b"<< /Length %d >>\nstream\n" % len(content) + content + b"\nendstream",
            b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"]
    out, offsets = b"%PDF-1.4\n", []
    for i, o in enumerate(objs, 1):
        offsets.append(len(out))
        out += b"%d 0 obj\n" % i + o + b"\nendobj\n"
    xref = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objs) + 1)
    out += b"".join(b"%010d 00000 n \n" % off for off in offsets)
    out += b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objs) + 1, xref)
    return out


def tiny_docx(text: str) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("[Content_Types].xml", '<?xml version="1.0"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"/>')
        z.writestr("word/document.xml",
                   '<?xml version="1.0"?><w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
                   f'<w:body><w:p><w:r><w:t>{text}</w:t></w:r></w:p></w:body></w:document>')
    return buf.getvalue()


def test_case_lifecycle_create_assign_schedule_upload_note_time(client, admin, admin_sql, conn):
    client_id = admin_sql("SELECT client_id FROM client WHERE client_type = 'Individual' ORDER BY client_id LIMIT 1")[0]["client_id"]
    court_id = admin_sql("SELECT court_id FROM court WHERE court_type = 'City Civil Court'")[0]["court_id"]

    # 1.0 create case (admin) -> create_case()
    r = client.post("/cases", headers=admin, json={
        "client_id": client_id, "court_id": court_id, "court_case_no": "O.S. 7777/2026",
        "title": "Test Petitioner vs Test Respondent", "case_type": "Civil", "priority": "High"})
    assert r.status_code == 201, r.text
    case = r.json()
    assert case["status"] == "Open" and case["filing_date"] == "2026-11-30" and case["duration_days"] == 0
    case_id = case["case_id"]

    # 2.0 assign a Civil specialist as Lead (admin) -> assign_lawyer_to_case()
    lawyer_id = client.get("/lawyers?specialization=Civil", headers=admin).json()["items"][0]["lawyer_id"]
    r = client.post(f"/cases/{case_id}/assignments", headers=admin, json={"lawyer_id": lawyer_id, "role": "Lead"})
    assert r.status_code == 201 and r.json()["warning"] is False, r.text
    lead = bearer(user_for(conn, username_of_lawyer(lawyer_id)))

    # 3.0 the Lead schedules two hearings -> schedule_hearing() numbers them and links next_date
    judge_id = admin_sql("SELECT judge_id FROM judge WHERE court_id = %s ORDER BY judge_id LIMIT 1", (court_id,))[0]["judge_id"]
    h1 = client.post(f"/cases/{case_id}/hearings", headers=lead,
                     json={"hearing_date": "2026-12-10", "purpose": "First Hearing", "judge_id": judge_id})
    h2 = client.post(f"/cases/{case_id}/hearings", headers=lead,
                     json={"hearing_date": "2026-12-20", "purpose": "Evidence", "judge_id": judge_id})
    assert (h1.status_code, h2.status_code) == (201, 201), h2.text
    assert h1.json()["hearing_no"] == 1 and h2.json()["hearing_no"] == 2
    hearings = client.get(f"/cases/{case_id}/hearings", headers=lead).json()
    assert hearings[0]["next_date"] == "2026-12-20"

    # 4.0 uploads: txt, pdf and docx -> text extracted, upload_document()
    uploads = {
        "notice.txt": (b"LEGAL NOTICE. You are called upon to pay within 15 days; disputes go to arbitration.", "Legal Notice"),
        "affidavit.pdf": (tiny_pdf("AFFIDAVIT of the petitioner sworn at Bengaluru"), "Affidavit"),
        "contract.docx": (tiny_docx("SUPPLY AGREEMENT with an ARBITRATION clause"), "Contract"),
    }
    doc_ids = []
    for name, (data, dtype) in uploads.items():
        r = client.post(f"/cases/{case_id}/documents", headers=lead, data={"doc_type": dtype},
                        files={"file": (name, data, "application/octet-stream")})
        assert r.status_code == 201, r.text
        assert r.json()["analysis_status"] == "Pending" and r.json()["file_name"] == name
        doc_ids.append(r.json()["doc_id"])
    pdf_doc = client.get(f"/documents/{doc_ids[1]}", headers=lead).json()
    assert "AFFIDAVIT" in pdf_doc["content_text"]
    dl = client.get(f"/documents/{doc_ids[0]}/download", headers=lead)
    assert dl.status_code == 200 and "attachment" in dl.headers["content-disposition"] and "LEGAL NOTICE" in dl.text

    # notes and billable hours as the Lead
    assert client.post(f"/cases/{case_id}/notes", headers=lead,
                       json={"note_type": "Strategy", "content": "Seek an early evidence date."}).status_code == 201
    te = client.post(f"/cases/{case_id}/time-entries", headers=lead,
                     json={"hours": "2.5", "description": "Drafting plaint"})
    assert te.status_code == 201 and te.json()["work_date"] == "2026-11-30", te.text

    detail = client.get(f"/cases/{case_id}", headers=admin).json()
    assert [l["role"] for l in detail["lawyers"]] == ["Lead"]
    assert len(detail["hearings"]) == 2 and len(detail["documents"]) == 3 and len(detail["notes"]) == 1
    assert "content_text" not in detail["documents"][0]


def test_generate_invoice_and_record_payments(client, admin, admin_sql):
    case_id = admin_sql("""SELECT case_id FROM time_entry WHERE work_date BETWEEN '2026-11-01' AND '2026-11-29'
                           GROUP BY case_id ORDER BY case_id LIMIT 1""")[0]["case_id"]
    expected = admin_sql("""SELECT sum(t.hours * l.hourly_rate) AS s FROM time_entry t JOIN lawyer l USING (lawyer_id)
                            WHERE t.case_id = %s AND t.work_date BETWEEN '2026-11-01' AND '2026-11-29'""", (case_id,))[0]["s"]
    r = client.post(f"/cases/{case_id}/invoices", headers=admin, json={"period_start": "2026-11-01", "period_end": "2026-11-29"})
    assert r.status_code == 201, r.text
    inv = r.json()
    assert Decimal(str(inv["subtotal"])) == expected
    assert Decimal(str(inv["gst_amount"])) == (expected * Decimal("0.18")).quantize(Decimal("0.01"))
    assert inv["status"] == "Unpaid" and inv["issue_date"] == "2026-11-30" and inv["due_date"] == "2026-12-30"

    # the same period cannot be billed twice (database)
    assert_error(client.post(f"/cases/{case_id}/invoices", headers=admin,
                             json={"period_start": "2026-11-15", "period_end": "2026-11-20"}), 422, "database", contains="overlaps")

    p1 = client.post(f"/invoices/{inv['invoice_id']}/payments", headers=admin, json={"amount": "1000.00", "mode": "UPI"})
    assert p1.status_code == 201 and p1.json()["status"] == "Partially Paid", p1.text
    rest = f"{Decimal(str(p1.json()['outstanding'])):.2f}"
    p2 = client.post(f"/invoices/{inv['invoice_id']}/payments", headers=admin, json={"amount": rest, "mode": "NEFT"})
    assert p2.status_code == 201 and p2.json()["status"] == "Paid" and Decimal(str(p2.json()["outstanding"])) == 0
    full = client.get(f"/invoices/{inv['invoice_id']}", headers=admin).json()
    assert [p["payment_no"] for p in full["payments"]] == [1, 2] and full["status"] == "Paid"


def test_upload_rejections_are_api_layer(client, admin, admin_sql):
    case_id = admin_sql("SELECT case_id FROM legal_case WHERE case_type = 'Civil' AND status <> 'Closed' ORDER BY case_id LIMIT 1")[0]["case_id"]
    url = f"/cases/{case_id}/documents"
    send = lambda name, data, dt="Affidavit": client.post(url, headers=admin, data={"doc_type": dt},  # noqa: E731
                                                          files={"file": (name, data, "application/octet-stream")})
    assert_error(send("virus.exe", b"MZ\x90\x00"), 415, "api", "unsupported_media_type")
    assert_error(send("fake.pdf", b"just some text"), 415, "api", "content_mismatch")
    assert_error(send("fake.docx", b"PK\x03\x04garbage"), 415, "api", "content_mismatch")
    assert_error(send("big.txt", b"a" * (10 * 1024 * 1024 + 1)), 413, "api", "payload_too_large")
    assert_error(send("empty.txt", b""), 422, "api")
    # passes every API check, rejected by the database: FIR on a Civil case
    assert_error(send("fir.txt", b"FIRST INFORMATION REPORT ...", "FIR"), 422, "database", contains="cannot be attached")
    # path traversal in the filename is neutralised
    ok = send("../../etc/passwd notes.txt", b"harmless text")
    assert ok.status_code == 201 and ok.json()["file_name"] == "passwd_notes.txt"
