from fastapi import APIRouter, BackgroundTasks, Depends, File, Form, HTTPException, UploadFile, status
from fastapi.responses import PlainTextResponse

from ..analysis import analyse_in_background
from ..config import get_settings
from ..db import fetch_one, paged, scalar
from ..deps import ANY_ROLE, Pagination, get_db, require_roles
from ..errors import ApiError
from ..schemas.common import ERROR_RESPONSES
from ..schemas.enums import DocType
from ..uploads import detect_format, extract_text, read_limited, sanitize_filename
from .common import require_visible_case

router = APIRouter(tags=["documents"], responses=ERROR_RESPONSES)

_META = ("doc_id, case_id, hearing_no, title, doc_type, file_format, upload_date, file_path, analysis_status, "
         "analysis_error, file_name, file_size_bytes")


@router.post("/cases/{case_id}/documents", status_code=201,
             summary="Upload pdf/docx/txt (admin, assigned lawyer): text is extracted and stored via upload_document(), "
                     "then analysed by the NLP extractor in the background (status Pending -> Processing -> Done | Failed)")
def upload(case_id: int,
           background: BackgroundTasks,
           file: UploadFile = File(..., description="pdf, docx or txt, max 10 MB"),
           doc_type: DocType = Form(...),
           title: str | None = Form(None, max_length=250),
           hearing_no: int | None = Form(None, gt=0),
           _u=Depends(require_roles("admin", "lawyer")),
           # scope="function": COMMIT before the 201 is sent and before the analysis job is scheduled (B3)
           db=Depends(get_db, scope="function")):
    require_visible_case(db, case_id)
    name = sanitize_filename(file.filename)
    data = read_limited(file, get_settings().max_upload_bytes)
    fmt = detect_format(name, data)
    text = extract_text(fmt, data)
    title = (title or "").strip() or name.rsplit(".", 1)[0].replace("_", " ")
    if len(title) > 250:
        raise ApiError(422, "validation_error", "title is too long (max 250)", field="title")
    doc_id = scalar(db, "SELECT upload_document(%s, %s, %s::doc_type, %s::file_format, %s, %s, %s)",
                    (case_id, title, doc_type.value, fmt, text, name, hearing_no))
    row = fetch_one(db, f"SELECT {_META} FROM document WHERE doc_id = %s", (doc_id,))
    row["file_size_bytes"] = len(data)
    db.execute("UPDATE document SET file_size_bytes = %s WHERE doc_id = %s", (len(data), doc_id))
    row["extracted_chars"] = len(text)
    background.add_task(analyse_in_background, _u, doc_id)      # runs after this transaction commits
    return row


@router.get("/cases/{case_id}/documents", summary="Documents of a case (metadata only)")
def list_documents(case_id: int, pg: Pagination = Depends(), doc_type: DocType | None = None,
                   _u=Depends(require_roles(*ANY_ROLE)), db=Depends(get_db)):
    require_visible_case(db, case_id)
    where, params = ["case_id = %(c)s"], {"c": case_id}
    if doc_type:
        where.append("doc_type = %(dt)s::doc_type")
        params["dt"] = doc_type.value
    return paged(db, f"SELECT {_META} FROM document WHERE {' AND '.join(where)} ORDER BY upload_date, doc_id",
                 params, pg.page, pg.size)


def _get(db, doc_id: int) -> dict:
    row = fetch_one(db, f"SELECT {_META}, content_text FROM document WHERE doc_id = %s", (doc_id,))
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Document {doc_id} not found")
    return row


@router.get("/documents/{doc_id}", summary="One document including its full text")
def get_document(doc_id: int, _u=Depends(require_roles(*ANY_ROLE)), db=Depends(get_db)):
    return _get(db, doc_id)


@router.get("/documents/{doc_id}/download", response_class=PlainTextResponse,
            summary="Download the stored text (D7) as a .txt attachment")
def download(doc_id: int, _u=Depends(require_roles(*ANY_ROLE)), db=Depends(get_db)):
    row = _get(db, doc_id)
    stem = sanitize_filename(row["file_name"] or f"document_{doc_id}").rsplit(".", 1)[0]
    return PlainTextResponse(row["content_text"], headers={
        "Content-Disposition": f'attachment; filename="{doc_id}_{stem}.txt"'})
