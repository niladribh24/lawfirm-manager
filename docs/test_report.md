# Integration and test report: all phases

Date: 8 Dec 2026 · branch `integration/all-phases` · local only, nothing pushed.
Machine: Windows 11, PostgreSQL 18.6 (private cluster `.pgdata`, port 5433, `DB_MODE=local`),
pgvector 0.8.6 (prebuilt for PG 18), Python 3.11.0 venv, Node + Vite 6, MSYS2 make, Edge 158 for the browser run.

## 1. Branches and merge

Phase 3 and Phase 4 were **not** on a separate branch. They were pushed straight onto `origin/main`
as two commits on top of `feature/nlp-phase2`. The history is linear, and each phase fully contains the one before it.

| ref | tip | contains | adds |
|---|---|---|---|
| `backup/main-pre-ff` (tag) | `cbf523f` | baseline | old local main |
| `phase1` (tag), `origin/feature/nlp-phase1` | `61caba9` | main | db/07, rule-based extractor, worker pool, party roles, robustness set, seed-full |
| `phase2` (tag), `origin/feature/nlp-phase2` | `f7ff5e8` | phase1 | insight views, insights/analysis/reanalyse/deadlines API, insights panel, Urgent card, claim-token race guard |
| `phase3` (tag) | `b860db4` | phase2 | db/08 pgvector `vector(384)`, MiniLM embeddings, `/search?mode=keyword\|semantic`, `make search-index` |
| `phase4` (tag), `origin/main` | `60177bf` | phase3 | semantic RLS test, api_demo §6, demo_script part 4, `search_evaluation.md`, `make search-eval`, security demo S5 |

As agreed, local `main` was fast-forwarded to `60177bf` (no merge commits) and `integration/all-phases`
was created from it. There were **no conflicts**. Five fix branches (each off `60177bf`) were merged in
with `--no-ff`, so any one of them can be dropped; all five merged cleanly.
db/01→08 apply in numeric order, and no object is defined in two migrations (checked by script).
`make reset` was **not** changed (statements still run one by one with autocommit).

| fix branch | what |
|---|---|
| `fix/doc-passwords` | demo passwords removed from `docs/api_demo.md` (curl reads them from `data/users_plaintext.csv` via `pw`); second commit also README, demo_script, decisions |
| `fix/gitignore-logins` | `docs/LOGINS.md` ignored **and untracked** (it was committed). Teammates must run `make logins` after pulling |
| `fix/docs-phase3` | decisions 60–66 (Phase 3), pg16 Docker note removed, security_validation (NLP SECURITY DEFINER writes, semantic search under RLS), README pgvector-on-Windows steps + `DB_MODE=local`, Makefile help |
| `fix/nul-byte-500` | bug B1 (below) + test |
| `fix/search-mode-select-width` | bug B2 (below) + browser check |

## 2. Make targets

| target | result | count / detail | time |
|---|---|---|---|
| `make venv` | PASS | torch 2.15 cpu, spaCy 3.8.18, sentence-transformers 6.3.0 | 5 min 0 s |
| `make up` | PASS | local 18.6 on :5433 | 0.6 s |
| `make reset` ×2 (twice, start and end) | PASS ×4 | db/01..08 | 3.0–4.2 s |
| `make seed-full` | PASS (from PowerShell) / **FAIL from Git Bash**, see E1 | 158 analysed, 0 failed; 158/158 embedded | 70–71 s |
| robustness files after reseed | PASS | `data/nlp_robustness/r1..r6.txt` unchanged (md5) | |
| `make test` | PASS | validation + security demos | 1.2–1.6 s |
| `make demo-validation` | PASS | 120 checks | 0.5 s |
| `make demo-security` | PASS | S0–S5 | 0.4 s |
| `make api-test` | PASS | **66** on `60177bf` (handover: 65; +1 = `test_semantic_search_obeys_case_visibility`), **67** with fixes | 38–41 s |
| `make web-build` | PASS | strict TS | 16–22 s |
| `make nlp-eval` | PASS | output byte-identical to the committed `nlp_evaluation.md`; test split parties F1 0.996, deadline F1 0.984, case type 57/57 | 27 s |
| `make embed` | n/a | target does not exist; it is `make search-index`. 0 to backfill (nlp-run embeds inline) | |
| `make search-eval` | PASS | keyword P@5 0.500 / MRR@5 0.500 / Hit@5 0.500; semantic **P@5 0.950** / MRR@5 1.000 / Hit@5 1.000 (= `search_evaluation.md`) | 13 s |
| statuses after seed-full | PASS | Done 158, Pending 0, Processing 0, Failed 0 | |

## 3. Security and correctness (`scripts/stress/`)

| script | result | covers |
|---|---|---|
| `rls_isolation.py` | 90/90 | client A vs client B's case 12, and an unassigned lawyer vs it: case, documents, download, insights, analysis, hearings, invoice, notes, time entries all **404** (role-guarded notes/time for clients: 403); no title/case-no in any error; list totals equal the caller's own counts; `/reports/deadlines` (with and without `case_id`), `/hearings/upcoming`, dashboard, and **both search modes** (by case no, title, text) never return B's rows; positive controls for B and B's lawyer. Reanalyse: client 403, unrelated lawyer 404, case lawyer 202, admin 202; refused calls leave the document unchanged |
| `auth_checks.py` | 31/31 | no token, garbage, wrong scheme, tampered payload, foreign key, `alg=none`, expired, no `exp`, validly signed forged role → all 401; wrong role 403; wrong password = unknown user (same 401 body); SQL-ish / 5000-char / emoji logins no 5xx; lockout 5 failures → 429 + Retry-After for real **and** unknown users; correct password still 429 while locked; per username. Lockout is in memory per API process (a restart clears it), as documented |
| `input_validation.py` | 54/54 with fixes (49/54 before: the 4 NUL probes, see B1) | 45+ malformed payloads (missing fields, wrong types, 100 k strings, invalid enums, bad dates, year 9999/0001, negative/zero/1e308/NaN/Infinity amounts, overpayment, payment on Paid invoice, pay date before issue, hearing before filing, judge of another court, second Lead, reversed invoice period, `extra` fields, non-JSON) → clean 4xx with message; DB-only rules answered with `source: database`; **no row counts changed**. SQL-looking text and emoji are accepted and stored literally (bound parameters) |
| `search_upload.py` | 55/55 | search: empty/1-char → 422, whitespace ok, 200 ok / 201 / 10 k chars → 422, websearch oddities, html, sql-ish, emoji, RTL/zero-width, Devanagari: no 5xx in either mode; `mode=hybrid` → 422; bad `limit` → 422. Upload: empty 422, 11 MB 413, `.exe` 415, no extension 415, fake pdf 415, docx without body 415, Latin-1 txt 415, **scanned PDF without text → 422**, whitespace-only 422, invalid/disallowed doc type 422, client 403, unassigned lawyer 404, path traversal → `passwd_notes.txt`, duplicates → two documents (no de-dup, by design) |
| `ui_walkthrough.py` | 23/23 | see §5 |
| XSS in snippets | PASS | a document whose text is `<script>`, `<img onerror>`, `<mark onmouseover>`: the API returns the raw text in the semantic snippet (`docs/test_artifacts/xss_probe_snippets.json`); the page renders it **as text**: no element injected, `window.__xss` unset, no dialog, in both modes (`ui_xss_*.png`). `safeSnippet` works |

## 4. Stress

| test | result |
|---|---|
| 40 parallel uploads, 14 lawyers, 20 client threads | 40/40 201, **40/40 Done**, 0 stuck. Upload request p50 56 ms / p95 120 / max 143. Upload→Done incl. embedding p50 11.5 s / p95 15.8 / max 15.9 (queue on `NLP_WORKERS=2`); wall 23.6 s |
| sequential uploads (n=8) | upload→Done p50 **162 ms**, max 358 ms (handover: 0.2–0.4 s ✔) |
| re-analyse race: 6 rounds × 8 simultaneous callers (admin ×2, 3 lawyers ×2) on one document | 38× 202, 10× 422 "being analysed right now", 0 5xx. Audit: 8 claims = 6 Processing→Done + 2 admin re-queues; 6 new analyses; worker log: 2 runs **discarded** (late result of a re-queued run); final Done, no claim left, analysis_no unique |
| late save, live (`concurrency.py latesave`) | 4/4: re-queued run's `save_nlp_analysis` and `fail_document_analysis` refused (P0001 "no longer current"); current run's save accepted |
| stuck run → `make nlp-run` | doc 60 (aged 10 min) reclaimed and re-run **as its requester** (audit `changed_by` = that lawyer); doc 30 whose requester was removed from the case: "left Pending (Document 30 not found)", then the admin pass of the same run analysed it, as decision 58 says |
| stuck run → API startup sweep | doc 56 reclaimed and Done as its requester; orphaned doc 110 retried 6×, logged, **stays Pending** for `make nlp-run` (decision 58) ✔ |
| read load: 400 mixed GETs, concurrency 10, admin/lawyer/client | **0 errors**, 77 req/s. p50/p95/max ms: case 34/92/168 · cases 32/74/247 · insights 19/65/127 · deadlines 31/146/295 · dashboard 139/227/271 · keyword search 35/92/254 · semantic search 518/732/748 |
| EXPLAIN ANALYZE (lawyer context, RLS on) | keyword 9.6 ms, semantic 5.8 ms, deadline report 6.9 ms, case insights 0.4 ms. Semantic latency is model inference serialised behind one lock (8 ms per query when warm), not SQL. **GIN not used under RLS** (B6) and **no HNSW index** (decision 63) |
| integrity after all runs (`integrity.py`) | 12/12: all constraints VALID, no orphans across 25 FKs, all 45 CHECKs hold on every row, invoice status = payments for 128 invoices, Σ payments ≤ total, payment_no and analysis_no 1..n, every Done document has an analysis and a 384-d embedding, nothing stuck in Processing |

Afterwards: `make reset && make seed-full` (then the final suite run in §2), so the DB is back to the demo state.

## 5. UI (headless Edge, `scripts/stress/ui_walkthrough.py`, screenshots `docs/test_artifacts/ui_*.png`)

Case 26 (H.R.C. 2495/2026, Property; Lead adv.chakradhar.rai). Case 4 is Criminal, so a Legal Notice cannot be filed there.

* Lawyer: Dashboard card visible (empty on seeded data, as expected); insights panel opens; **Re-analyse → Analysis #n+1**;
  **3.7a** upload of `payment_demand_sunrise.txt` → Done, row "in 3 d", chip **03 Dec 2026 · urgent · in 3 d**,
  parties Sunrise Builders Private Limited (Addressee) / Asha Deshpande (Notice sender); **3.7b** Dashboard lists 03 Dec 2026;
  /search keyword → Semantic toggle keeps the query and shows relevance scores.
* Admin: Urgent card lists it; Re-analyse present. Owner client: Urgent card lists it (own case), **no Re-analyse button**,
  semantic hits only from own cases. Unrelated client: card does not list it; the case page shows not found, with no case number.
* One console error per run, the expected 404 for the unrelated client.
* `ui_search_bar.py` (B2): 4/6 before the fix, 6/6 after. The walkthrough screenshots were taken **before** this fix.

## 6. Docs

* `api_demo.md`: every curl in §0 and §6 ran against the dev server and worked (health, login via `pw`, insights, analysis,
  reanalyse 202, analysis, deadlines `status=urgent`, keyword / semantic / client semantic search, client reanalyse 403).
* `demo_script.md` part 4 (2 min) covers upload → insights → Re-analyse → Urgent deadlines → keyword vs semantic → client.
  Small inaccuracy, not changed: step 2 says "if the list is empty, use the deadline report from the API demo". On seeded
  data the API report is just as empty; the card only has a row after step 3.7a.
* decisions.md and security_validation.md now cover Phase 3 (`fix/docs-phase3`). Not verified: the dashboard figures in
  demo step 3.13 (they depend on the full live part 3 flow, which I did not run end to end).

## 7. Bugs and findings

| # | severity | finding | reproduce | status |
|---|---|---|---|---|
| B1 | Medium | Any U+0000 in a JSON body, query string or login form → **500** "Internal database error" (psycopg refuses the parameter client-side, no SQLSTATE). Nothing stored | `GET /search?q=a%00b`, `POST /auth/login` with `username=a%00b` | **fixed** `fix/nul-byte-500` (→ 422 `invalid_value`), test `test_nul_character_is_a_clean_422_not_a_500` |
| B2 | Medium (on the demo screen) | Phase 3 mode `<select>` (`.input` = `w-full`) squeezes the /search query box to **50 px** at desktop widths | open /search at 1440 px | **fixed** `fix/search-mode-select-width`, check `scripts/stress/ui_search_bar.py` |
| B3 | Low–Medium | Upload (201) and reanalyse (202) **respond before their transaction commits** (FastAPI runs background tasks before the `get_db` yield teardown). In 4/15 uploads an immediate `GET /documents/{id}` gave 404 (lag up to 0.3 s). A commit failure after the response would be a false success. Plain writes are fine (0/30) | upload, then GET the id at once | **open**: the order is a documented choice in `api/app/analysis.py`; a fix means committing before scheduling the job |
| B4 | Low–Medium (demo) | Embedding model is loaded lazily: **first semantic search after an API start takes 10.5 s** (18 s in a new process incl. HF Hub check); spaCy is warmed at startup, MiniLM is not | `make api`, then one semantic search | **open**. Suggested: warm `nlp.embeddings.embed` in `analysis._warm_up`; for the demo, run one semantic search before presenting. Works offline from cache (`HF_HUB_OFFLINE=1` tested) |
| B5 | Low | `trg_audit` strips `search_vector` but **not `embedding`**: every document UPDATE after indexing stores the 384-float vector in old/new data (158 rows after seed; also shown in the audit diff panel) | `SELECT new_data->'embedding' FROM audit_log WHERE table_name='document'` | **open**: one-line `- 'embedding'` in `trg_audit`, but it is the audit design, your call |
| B6 | Low (scale) | Keyword search never uses the GIN index for app roles: `@@` (`ts_match_vq`) is not LEAKPROOF, so RLS evaluates it after the policy; superuser plan uses the index. 9.6 ms at 229 docs | EXPLAIN as lawyer vs superuser | **open** (RLS design) |
| B7 | Low (scale) | No ANN (HNSW) index on `embedding`; exact scan | | by design (decision 63) |
| B8 | Low (UI) | Documents table (865 px) scrolls inside its 737 px card at 1440 px with the upload card shown; the **Analysis badge column starts off-screen**, which demo step 3.7 asks the presenter to watch | case Documents tab at 1440 px | **open** |
| B9 | Low (UX) | Semantic mode has no relevance cut-off: always returns `limit` hits, even unrelated ones (client gets their family-court order for "renting commercial premises") | | **open**, note for the demo narration |
| E1 | Medium (setup) | **Environment:** MSYS2 programs started from this session's Git Bash receive only 7 environment variables (PATH, HOME, MSYSTEM, TERM, SYSTEMROOT, WINDIR, SYSTEMDRIVE). Python under `make` then has no `USERPROFILE`, Hugging Face cannot find a home → `make seed-full` failed at `search-index`, and during `nlp-run` each embedding failure was only logged (documents Done without vectors). From PowerShell all 71 variables pass and everything works | in Git Bash: `/c/msys64/usr/bin/env \| wc -l` vs `env \| wc -l` | **please check in your own terminal**; if it reproduces, run `make` from PowerShell/cmd or the MSYS2 shell |
| I1 | Info | `web/src/pages/LoginPage.tsx` dev quick-fill buttons still contain the three demo passwords; `data/users_plaintext.csv` is committed (by design); old commits still contain them (no history rewrite) | | left as is |
| I2 | Cosmetic | sentence-transformers progress bars and "unauthenticated requests to the HF Hub" warnings in the API log; `make seed` rewrites `data/csv/document.csv` with LF line endings (no content change) | | left |

## 8. Still open from the handover

* **pgvector**: installed (0.8.6) and working; no float8[] fallback (decision 60).
* **Phase 3/4**: present, but pushed directly to main. **Hybrid mode: not implemented, confirm with the Phase 3 owner**
  (`mode=hybrid` → 422 treated as expected). `make embed` is `make search-index`.
* **Pitch mentioning MongoDB**: the pitch is not in the repo or in `C:\Projects\lawfirm`; not checked. The repo itself
  mentions MongoDB only to say it is not used.
* **Rehearsal**: not done. Before it, run `make logins` (LOGINS.md is no longer tracked), warm semantic search (B4), and
  decide on B3/B5/B8.
* **Docker path**: still never run; `docker-compose.yml` still uses `pgvector/pgvector:pg16`.

## 9. Re-running

API on :8000 and web on :5173 (`make dev`), freshly seeded DB, then from `legal-cms/`:

```bash
py=.venv/Scripts/python.exe
$py scripts/stress/rls_isolation.py;  $py scripts/stress/auth_checks.py   # auth locks one client login for 15 min in that API process
$py scripts/stress/input_validation.py; $py scripts/stress/search_upload.py
$py scripts/stress/concurrency.py uploads --n 40 --workers 20; $py scripts/stress/concurrency.py race; $py scripts/stress/concurrency.py latesave
$py scripts/stress/concurrency.py stuck --doc 60 [--orphan]   # then make nlp-run (or restart the API), then verify-reclaim
$py scripts/stress/read_load.py --n 400 --concurrency 10; $py scripts/stress/integrity.py
$py scripts/stress/ui_walkthrough.py; $py scripts/stress/ui_search_bar.py     # UI_CASE=26 (needs a case with documents)
make reset && make seed-full && make logins                                     # back to the demo state
```
