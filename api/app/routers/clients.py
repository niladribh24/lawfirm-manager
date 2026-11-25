from fastapi import APIRouter, Depends, HTTPException, Query, status

from ..db import fetch_all, fetch_one, paged
from ..deps import ANY_ROLE, Pagination, get_db, require_roles
from ..schemas.common import ERROR_RESPONSES
from ..schemas.enums import ClientType
from ..schemas.requests import ClientCreate, ClientUpdate
from .common import like_pattern

router = APIRouter(prefix="/clients", tags=["clients"], responses=ERROR_RESPONSES)

_SELECT = """
    SELECT c.client_id, c.fname, c.lname, concat_ws(' ', c.fname, c.lname) AS name, c.client_type, c.email,
           c.street, c.city, c.pincode, c.reg_date,
           coalesce((SELECT array_agg(p.phone ORDER BY p.phone) FROM client_phone p WHERE p.client_id = c.client_id),
                    '{}') AS phones
    FROM client c
"""


@router.get("", summary="List clients (admin: all, lawyer: clients of own cases, client: self)")
def list_clients(pg: Pagination = Depends(), q: str | None = Query(None, max_length=100),
                 client_type: ClientType | None = None,
                 _u=Depends(require_roles(*ANY_ROLE)), db=Depends(get_db)):
    where, params = ["true"], {}
    if q:
        where.append("(c.fname ILIKE %(q)s OR c.lname ILIKE %(q)s OR c.email ILIKE %(q)s)")
        params["q"] = like_pattern(q)
    if client_type:
        where.append("c.client_type = %(ct)s::client_type")
        params["ct"] = client_type.value
    return paged(db, f"{_SELECT} WHERE {' AND '.join(where)} ORDER BY c.client_id", params, pg.page, pg.size)


@router.get("/{client_id}", summary="Client with phones and visible cases")
def get_client(client_id: int, _u=Depends(require_roles(*ANY_ROLE)), db=Depends(get_db)):
    row = fetch_one(db, f"{_SELECT} WHERE c.client_id = %s", (client_id,))
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Client {client_id} not found")
    row["cases"] = fetch_all(db, "SELECT case_id, court_case_no, title, case_type, status FROM legal_case "
                                 "WHERE client_id = %s ORDER BY filing_date DESC", (client_id,))
    return row


@router.post("", status_code=201, summary="Register a client (admin)")
def create_client(body: ClientCreate, _u=Depends(require_roles("admin")), db=Depends(get_db)):
    new_id = fetch_one(db, """
        INSERT INTO client (fname, lname, email, client_type, street, city, pincode, reg_date)
        VALUES (%s, %s, %s, %s::client_type, %s, %s, %s, app_today()) RETURNING client_id""",
        (body.fname, body.lname, body.email, body.client_type.value, body.street, body.city, body.pincode))["client_id"]
    with db.cursor() as cur:
        cur.executemany("INSERT INTO client_phone (client_id, phone) VALUES (%s, %s)",
                        [(new_id, p) for p in body.phones])
    return fetch_one(db, f"{_SELECT} WHERE c.client_id = %s", (new_id,))


_UPDATABLE = ("email", "street", "city", "pincode")


@router.patch("/{client_id}", summary="Update contact details (admin)")
def update_client(client_id: int, body: ClientUpdate, _u=Depends(require_roles("admin")), db=Depends(get_db)):
    data = body.model_dump(exclude_unset=True)
    cols = [c for c in _UPDATABLE if c in data]                 # column names from a fixed whitelist only
    if cols:
        sets = ", ".join(f"{c} = %({c})s" for c in cols)
        if fetch_one(db, f"UPDATE client SET {sets} WHERE client_id = %(id)s RETURNING client_id",
                     {**{c: data[c] for c in cols}, "id": client_id}) is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, f"Client {client_id} not found")
    elif fetch_one(db, "SELECT 1 FROM client WHERE client_id = %s", (client_id,)) is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Client {client_id} not found")
    if "phones" in data:
        db.execute("DELETE FROM client_phone WHERE client_id = %s", (client_id,))
        with db.cursor() as cur:
            cur.executemany("INSERT INTO client_phone (client_id, phone) VALUES (%s, %s)",
                            [(client_id, p) for p in data["phones"]])
    return fetch_one(db, f"{_SELECT} WHERE c.client_id = %s", (client_id,))
