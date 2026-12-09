"""Shared helpers for tests/test_db.py and eval/nlp_eval.py: a throwaway test database.

    create_test_db()   DROP + CREATE the database TEST_DB (default legal_cms_test), apply db/01..08 with
                       psql (as scripts/db.sh does), then load the synthetic seed in data/csv/ the way
                       scripts/load_data.sh does (one transaction, audit suspended, app.today pinned).

The seed is the generator's fictional dataset (scripts/generate_data.py); no real client data exists in
this repo. The development database (POSTGRES_DB in .env, normally legal_cms) is never touched: the
helpers refuse to run if TEST_DB equals it.

Connections: owner_conn() is the table owner (setup and inspection only); app_conn() is app_api, the
API's own login, which gets privileges only through set_app_context() - so tests run with the same
roles, grants and Row-Level Security as the API.
"""
from __future__ import annotations

import csv
import os
import shutil
import subprocess
import sys
import zlib
from pathlib import Path

import psycopg
from psycopg import sql
from psycopg.rows import dict_row

ROOT = Path(__file__).resolve().parents[1]
REF_DATE = "2026-11-30"                       # the seed's pinned "today" (data/README.md)
SEED_TABLES = ("court judge client client_phone lawyer lawyer_specialization party legal_case case_assignment "
               "case_party case_note hearing document time_entry invoice payment app_user").split()


def env() -> dict[str, str]:
    """.env (or .env.example), overridden by the process environment."""
    path = ROOT / ".env" if (ROOT / ".env").exists() else ROOT / ".env.example"
    out: dict[str, str] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            k, v = line.split("=", 1)
            out[k.strip()] = v.strip().strip('"').strip("'")
    out.update({k: v for k, v in os.environ.items() if k in out or k in ("PG_BIN", "LEGAL_CMS_TEST_DB")})
    return out


E = env()
HOST = E.get("DB_HOST", "localhost")
PORT = int(E.get("DB_PORT", E.get("LOCAL_PGPORT", "5433")))
OWNER = E.get("POSTGRES_USER", "postgres")
DEV_DB = E.get("POSTGRES_DB", "legal_cms")
TEST_DB = E.get("LEGAL_CMS_TEST_DB", "legal_cms_test")
if TEST_DB == DEV_DB:
    raise RuntimeError(f"LEGAL_CMS_TEST_DB must not be the development database ({DEV_DB})")


def owner_conn(dbname: str = TEST_DB, autocommit: bool = True) -> psycopg.Connection:
    return psycopg.connect(host=HOST, port=PORT, dbname=dbname, user=OWNER, password=E.get("POSTGRES_PASSWORD", ""),
                           autocommit=autocommit, row_factory=dict_row, application_name="legal-cms-tests")


def app_conn(dbname: str = TEST_DB) -> psycopg.Connection:
    """app_api, like the API: autocommit + explicit conn.transaction() blocks."""
    return psycopg.connect(host=HOST, port=PORT, dbname=dbname, user=E.get("APP_DB_USER", "app_api"),
                           password=E.get("APP_DB_PASSWORD", ""), autocommit=True, row_factory=dict_row,
                           application_name="legal-cms-tests")


def _psql() -> str:
    cands = [E.get("PG_BIN", "")] + [rf"C:\Program Files\PostgreSQL\{v}\bin" for v in (18, 17, 16)] + \
            [f"/usr/lib/postgresql/{v}/bin" for v in (18, 17, 16)]
    for d in cands:
        for exe in ("psql.exe", "psql"):
            if d and (Path(d) / exe).exists():
                return str(Path(d) / exe)
    found = shutil.which("psql")
    if found:
        return found
    raise RuntimeError("psql not found: set PG_BIN in .env")


def pgvector_available() -> bool:
    """Is the pgvector extension installed in this PostgreSQL (db/08 and semantic search need it)?"""
    with owner_conn("postgres") as c:
        return c.execute("SELECT 1 FROM pg_available_extensions WHERE name = 'vector'").fetchone() is not None


def has_embeddings(conn: psycopg.Connection) -> bool:
    """Was db/08 applied (table document_chunk exists)?"""
    row = conn.execute("SELECT to_regclass('document_chunk') IS NOT NULL AS ok").fetchone()
    return bool(row["ok"] if isinstance(row, dict) else row[0])


def create_test_db(load_seed: bool = True) -> None:
    with owner_conn("postgres") as c:
        c.execute(sql.SQL("DROP DATABASE IF EXISTS {} WITH (FORCE)").format(sql.Identifier(TEST_DB)))
        c.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(TEST_DB)))
    penv = dict(os.environ, PGPASSWORD=E.get("POSTGRES_PASSWORD", ""), APP_DB_PASSWORD=E.get("APP_DB_PASSWORD", ""))
    for f in sorted((ROOT / "db").glob("0*.sql")):
        if f.name.startswith("08_") and not pgvector_available():
            continue                              # semantic search needs the pgvector extension (README)
        # one statement at a time, autocommit (db/07 needs it: ALTER TYPE ... ADD VALUE)
        r = subprocess.run([_psql(), "-X", "-q", "-v", "ON_ERROR_STOP=1", "-h", HOST, "-p", str(PORT), "-U", OWNER,
                            "-d", TEST_DB, "-f", str(f)], cwd=ROOT, env=penv, capture_output=True, text=True)
        if r.returncode != 0:
            raise RuntimeError(f"{f.name} failed: {r.stderr.strip()}")
    if load_seed:
        _load_seed()


def _load_seed() -> None:
    csv.field_size_limit(2**31 - 1)
    with owner_conn(autocommit=False) as c:
        c.execute("SELECT set_config('app.bulk_load', 'on', true), set_config('app.today', %s, true)", (REF_DATE,))
        for t in SEED_TABLES:
            path = ROOT / "data" / "csv" / f"{t}.csv"
            with open(path, encoding="utf-8", newline="") as fh:
                header = next(csv.reader(fh))
            cols = sql.SQL(", ").join(map(sql.Identifier, header))
            with c.cursor().copy(sql.SQL("COPY {} ({}) FROM STDIN WITH (FORMAT csv, HEADER true)")
                                 .format(sql.Identifier(t), cols)) as cp:
                cp.write(path.read_bytes())
        c.execute("""
            DO $$
            DECLARE r record; v bigint;
            BEGIN
                FOR r IN SELECT table_name, column_name FROM information_schema.columns
                         WHERE table_schema = 'public' AND (is_identity = 'YES' OR column_default LIKE 'nextval(%')
                LOOP
                    EXECUTE format('SELECT max(%I) FROM %I', r.column_name, r.table_name) INTO v;
                    PERFORM setval(pg_get_serial_sequence(format('public.%I', r.table_name), r.column_name),
                                   coalesce(v, 0) + 1, false);
                END LOOP;
            END $$""")
        c.commit()
    with owner_conn() as c:
        c.execute(sql.SQL("ALTER DATABASE {} SET app.today = {}").format(sql.Identifier(TEST_DB), sql.Literal(REF_DATE)))
        c.execute("ANALYZE")


# ------------------------------------------------------------------------------------------------
# App context (what the API does at the start of every transaction)
# ------------------------------------------------------------------------------------------------
def user(conn: psycopg.Connection, role: str, *, lawyer_id: int | None = None, client_id: int | None = None) -> dict:
    """An active app_user row (read through the SECURITY DEFINER login lookup, as the API does)."""
    with owner_conn() as o:
        q = "SELECT user_id, role::text, lawyer_id, client_id FROM app_user WHERE role = %s AND is_active"
        args: list = [role]
        if lawyer_id is not None:
            q += " AND lawyer_id = %s"; args.append(lawyer_id)
        if client_id is not None:
            q += " AND client_id = %s"; args.append(client_id)
        row = o.execute(q + " ORDER BY user_id LIMIT 1", args).fetchone()
    if row is None:
        raise LookupError(f"no {role} user (lawyer {lawyer_id}, client {client_id})")
    return row


def set_ctx(conn: psycopg.Connection, u: dict) -> None:
    conn.execute("SELECT set_app_context(%s, %s, %s, %s)", (u["role"], u["user_id"], u["lawyer_id"], u["client_id"]))


# ------------------------------------------------------------------------------------------------
# A minimal PDF writer (no extra dependency): Helvetica 9 pt, A4, lines wrapped at 100 characters.
# Real PDFs wrap paragraphs into lines too, so pypdf returns the text with those line breaks.
# ------------------------------------------------------------------------------------------------
def make_pdf(text: str, width: int = 100) -> bytes:
    import textwrap
    lines: list[str] = []
    for para in text.splitlines():
        lines.extend(textwrap.wrap(para, width) or [""])
    per_page = 80
    pages = [lines[i:i + per_page] for i in range(0, len(lines), per_page)] or [[]]

    def esc(s: str) -> str:
        s = s.encode("latin-1", "replace").decode("latin-1")
        return s.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")

    objs: list[bytes] = []
    page_ids = []
    n_fixed = 3                                   # 1 catalog, 2 pages, 3 font
    for i, pl in enumerate(pages):
        content = "BT /F1 9 Tf 11 TL 40 800 Td " + " ".join(f"({esc(l)}) Tj T*" for l in pl) + " ET"
        data = zlib.compress(content.encode("latin-1"))
        stream_id = n_fixed + 2 * i + 1
        page_id = n_fixed + 2 * i + 2
        page_ids.append(page_id)
        objs.append(b"<< /Length %d /Filter /FlateDecode >>\nstream\n" % len(data) + data + b"\nendstream")
        objs.append(b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Resources << /Font << /F1 3 0 R >> >> "
                    b"/Contents %d 0 R >>" % stream_id)
    head = [b"<< /Type /Catalog /Pages 2 0 R >>",
            b"<< /Type /Pages /Kids [" + b" ".join(b"%d 0 R" % p for p in page_ids) + b"] /Count %d >>" % len(page_ids),
            b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>"]
    out = bytearray(b"%PDF-1.4\n")
    offsets = []
    for n, body in enumerate(head + objs, 1):
        offsets.append(len(out))
        out += b"%d 0 obj\n" % n + body + b"\nendobj\n"
    xref = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(offsets) + 1)
    out += b"".join(b"%010d 00000 n \n" % o for o in offsets)
    out += b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(offsets) + 1, xref)
    return bytes(out)


def cpu_name() -> str:
    if sys.platform == "win32":
        try:
            import winreg
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"HARDWARE\DESCRIPTION\System\CentralProcessor\0") as k:
                name = winreg.QueryValueEx(k, "ProcessorNameString")[0].strip()
            return f"{name} ({os.cpu_count()} logical CPUs)"
        except OSError:
            pass
    try:
        for line in Path("/proc/cpuinfo").read_text().splitlines():
            if line.startswith("model name"):
                return f"{line.split(':', 1)[1].strip()} ({os.cpu_count()} logical CPUs)"
    except OSError:
        pass
    import platform
    return f"{platform.processor() or platform.machine()} ({os.cpu_count()} logical CPUs)"


def api_on_path() -> None:
    """Make `app.*` (api/app) and `nlp.*` importable, so tests call the API's own functions."""
    for p in (ROOT / "api", ROOT):
        if str(p) not in sys.path:
            sys.path.insert(0, str(p))
