"""Write docs/LOGINS.md: every demo login with its password, linked person/company and visible cases.

    make logins          (or: .venv/Scripts/python.exe scripts/export_logins.py)

Passwords come from data/users_plaintext.csv (written by generate_data.py; the database only stores
bcrypt hashes). Everything else is read live from the database as the owner, so run it after `make seed`.
"Visible cases" uses the same rule as the RLS helper _case_readable(): admin = every case, lawyer =
cases with a case_assignment row (Lead or Associate), client = cases whose client_id is theirs.
"""
from __future__ import annotations

import csv
import os
import sys
from datetime import date
from pathlib import Path

import psycopg
from psycopg.rows import dict_row

ROOT = Path(__file__).resolve().parent.parent
CSV_PATH = ROOT / "data" / "users_plaintext.csv"
OUT = ROOT / "docs" / "LOGINS.md"


def load_env() -> dict[str, str]:
    env: dict[str, str] = {}
    for name in (".env.example", ".env"):          # .env overrides the example
        p = ROOT / name
        if p.exists():
            for line in p.read_text(encoding="utf-8").splitlines():
                line = line.strip()
                if line and not line.startswith("#") and "=" in line:
                    k, v = line.split("=", 1)
                    env[k.strip()] = v.strip().strip('"').strip("'")
    env.update({k: v for k, v in os.environ.items() if k.startswith(("POSTGRES_", "DB_"))})
    return env


USERS_SQL = """
SELECT u.user_id, u.username, u.role::text AS role, u.is_active, u.lawyer_id, u.client_id,
       CASE u.role
         WHEN 'admin'  THEN 'Administrator'
         WHEN 'lawyer' THEN l.fname || ' ' || l.lname
         ELSE concat_ws(' ', c.fname, c.lname) END                         AS linked_name,
       CASE u.role
         WHEN 'lawyer' THEN l.bar_id
         WHEN 'client' THEN c.client_type::text END                        AS detail,
       CASE u.role
         WHEN 'admin'  THEN (SELECT count(*) FROM legal_case)
         WHEN 'lawyer' THEN (SELECT count(DISTINCT a.case_id) FROM case_assignment a WHERE a.lawyer_id = u.lawyer_id)
         ELSE (SELECT count(*) FROM legal_case x WHERE x.client_id = u.client_id) END AS visible_cases,
       CASE u.role
         WHEN 'lawyer' THEN (SELECT count(*) FROM case_assignment a WHERE a.lawyer_id = u.lawyer_id AND a.role = 'Lead')
         END                                                               AS lead_cases,
       CASE u.role
         WHEN 'client' THEN (SELECT count(*) FROM invoice i
                             WHERE i.client_id = u.client_id AND i.status = 'Overdue') END AS overdue_invoices,
       CASE u.role
         WHEN 'client' THEN (SELECT coalesce(sum(i.total_amount - coalesce(
                                    (SELECT sum(p.amount) FROM payment p WHERE p.invoice_id = i.invoice_id), 0)), 0)
                             FROM invoice i WHERE i.client_id = u.client_id AND i.status = 'Overdue') END AS overdue_amount,
       CASE u.role
         WHEN 'client' THEN (SELECT string_agg(x.court_case_no, ', ' ORDER BY x.case_id)
                             FROM legal_case x WHERE x.client_id = u.client_id) END AS case_numbers
FROM app_user u
LEFT JOIN lawyer l ON l.lawyer_id = u.lawyer_id
LEFT JOIN client c ON c.client_id = u.client_id
ORDER BY u.role, u.user_id
"""


def inr(v) -> str:
    """Indian digit grouping: 123456.5 -> ₹1,23,456.50"""
    s = f"{float(v):.2f}"
    whole, frac = s.split(".")
    neg = whole.startswith("-")
    whole = whole.lstrip("-")
    if len(whole) > 3:
        head, tail = whole[:-3], whole[-3:]
        groups = []
        while len(head) > 2:
            groups.insert(0, head[-2:])
            head = head[:-2]
        if head:
            groups.insert(0, head)
        whole = ",".join(groups) + "," + tail
    return f"{'-' if neg else ''}₹{whole}.{frac}"


def md_table(head: list[str], rows: list[list]) -> str:
    esc = lambda v: str(v).replace("|", "\\|")
    lines = ["| " + " | ".join(head) + " |", "|" + "|".join("---" for _ in head) + "|"]
    lines += ["| " + " | ".join(esc(c) for c in r) + " |" for r in rows]
    return "\n".join(lines)


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    if not CSV_PATH.exists():
        print(f"{CSV_PATH} not found: run `make seed` first", file=sys.stderr)
        return 1
    with CSV_PATH.open(encoding="utf-8", newline="") as f:
        passwords = {r["username"]: r["password"] for r in csv.DictReader(f)}

    env = load_env()
    dsn = dict(host=env.get("DB_HOST", "localhost"), port=int(env.get("DB_PORT", env.get("LOCAL_PGPORT", "5433"))),
               dbname=env.get("POSTGRES_DB", "legal_cms"), user=env.get("POSTGRES_USER", "postgres"),
               password=env.get("POSTGRES_PASSWORD", ""))
    try:
        with psycopg.connect(**dsn, row_factory=dict_row, connect_timeout=5) as conn:
            users = conn.execute(USERS_SQL).fetchall()
            today = conn.execute("SELECT app_today() AS d").fetchone()["d"]
    except psycopg.OperationalError as e:
        print(f"cannot connect to the database ({e}). Run `make up` (and `make seed`).", file=sys.stderr)
        return 1

    pw = lambda u: f"`{passwords[u['username']]}`" if u["username"] in passwords else "_(not in users_plaintext.csv)_"
    active = [u for u in users if u["is_active"]]
    admins = [u for u in users if u["role"] == "admin"]
    lawyers = [u for u in users if u["role"] == "lawyer"]
    clients = [u for u in users if u["role"] == "client"]

    rec_admin = next((u for u in active if u["role"] == "admin" and u["username"] in passwords), None)
    rec_lawyers = sorted((u for u in active if u["role"] == "lawyer" and u["username"] in passwords),
                         key=lambda u: (-u["visible_cases"], -(u["lead_cases"] or 0), u["user_id"]))[:2]
    rec_clients = sorted((u for u in active if u["role"] == "client" and u["username"] in passwords
                          and (u["overdue_invoices"] or 0) > 0),
                         key=lambda u: (-float(u["overdue_amount"]), u["user_id"]))[:2]

    rec_rows = []
    if rec_admin:
        rec_rows.append(["admin", f"`{rec_admin['username']}`", pw(rec_admin), "Administrator",
                         f"all {rec_admin['visible_cases']} cases, Users page, audit log"])
    for rank, u in zip(("most", "second-most"), rec_lawyers):
        rec_rows.append(["lawyer", f"`{u['username']}`", pw(u), u["linked_name"],
                         f"{u['visible_cases']} assigned cases, Lead on {u['lead_cases']} ({rank} assigned cases)"])
    for u in rec_clients:
        rec_rows.append(["client", f"`{u['username']}`", pw(u), u["linked_name"],
                         f"{u['visible_cases']} case(s) ({u['case_numbers']}); {u['overdue_invoices']} overdue invoice(s), "
                         f"{inr(u['overdue_amount'])} outstanding"])

    status = lambda u: "active" if u["is_active"] else "**disabled**"
    out = [
        "# Demo logins",
        "",
        f"Generated by `make logins` (`scripts/export_logins.py`) on {date.today():%d %b %Y} from "
        f"`data/users_plaintext.csv` and the live database (app today = {today:%d %b %Y}).",
        "",
        "> **These are synthetic demo credentials.** Every person, company and password here was produced by the",
        "> data generator (`scripts/generate_data.py`) for this lab project. They protect nothing real. Never reuse",
        "> them, and never put real credentials in this file. The database itself stores only bcrypt hashes.",
        "",
        f"{len(users)} logins: {len(admins)} admin, {len(lawyers)} lawyer, {len(clients)} client. "
        "\"Visible cases\" is what Row-Level Security lets the user see. Re-run `make logins` after `make seed` "
        "or after creating accounts; accounts created in the app (sign-up, Users page) have no stored plaintext password.",
        "",
        "## Recommended demo logins",
        "",
        md_table(["role", "username", "password", "name", "why"], rec_rows),
        "",
        "## Admins",
        "",
        md_table(["username", "password", "role", "linked to", "visible cases", "status"],
                 [[f"`{u['username']}`", pw(u), u["role"], u["linked_name"], u["visible_cases"], status(u)] for u in admins]),
        "",
        "## Lawyers",
        "",
        md_table(["username", "password", "role", "linked to", "bar id", "visible cases", "as Lead", "status"],
                 [[f"`{u['username']}`", pw(u), u["role"], u["linked_name"], u["detail"], u["visible_cases"],
                   u["lead_cases"], status(u)] for u in lawyers]),
        "",
        "## Clients",
        "",
        md_table(["username", "password", "role", "linked to", "type", "visible cases", "overdue invoices", "status"],
                 [[f"`{u['username']}`", pw(u), u["role"], u["linked_name"], u["detail"], u["visible_cases"],
                   u["overdue_invoices"] or "", status(u)] for u in clients]),
        "",
    ]
    OUT.write_text("\n".join(out), encoding="utf-8")
    print(f"wrote {OUT.relative_to(ROOT)}: {len(users)} logins")
    print("recommended demo logins:")
    for r in rec_rows:
        print(f"  {r[0]:<7} {r[1].strip('`'):<26} {r[2].strip('`'):<18} {r[3]}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
