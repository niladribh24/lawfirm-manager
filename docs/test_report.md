# Integration and test report: all phases

Date: 8 Dec 2026 (final re-run 17:51–18:01 from cmd/PowerShell) · branch `integration/all-phases`, fast-forwarded to `main` and pushed with the phase1–phase4 tags.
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
was created from it. There were **no conflicts**. Twelve fix branches were merged in with `--no-ff`, so any
one of them can be dropped; all merged cleanly. The first five branch off `60177bf`, the rest off
`integration/all-phases`.
db/01→08 apply in numeric order, and no object is defined in two migrations (checked by script).
`make reset` was **not** changed (statements still run one by one with autocommit).

| fix branch | what |
|---|---|
| `fix/doc-passwords` | demo passwords removed from `docs/api_demo.md` (curl reads them from `data/users_plaintext.csv` via `pw`); second commit also README, demo_script, decisions |
| `fix/gitignore-logins` | `docs/LOGINS.md` ignored **and untracked** (it was committed). Teammates must run `make logins` after pulling |
| `fix/docs-phase3` | decisions 60–66 (Phase 3), pg16 Docker note removed, security_validation (NLP SECURITY DEFINER writes, semantic search under RLS), README pgvector-on-Windows steps + `DB_MODE=local`, Makefile help |
| `fix/nul-byte-500` | bug B1 (below) + test |
| `fix/search-mode-select-width` | bug B2 (below) + browser check |
| `fix/line-endings` | `.gitattributes` (`* text=auto eol=lf`, images binary): LF in every working copy whatever `core.autocrlf` says (§2a) |
| `fix/readme-make-from-powershell` | README, USER_GUIDE (Help page) and demo_script: run `make` from PowerShell/cmd, MSYS2 **first** on PATH (E1, §2a) |
| `fix/warm-embedding-model` | bug B4 (below) + test |
| `fix/generator-lf` | `generate_data.py` writes LF; new self-check 16.11 (§2a) |
| `fix/eval-doc-lf` | `eval_nlp.py` writes `nlp_evaluation.md` with LF (§2a); output only, scoring untouched |
| `fix/upload-commit-before-response` | bug B3 (below) + test, approved after §7a |
| `fix/documents-analysis-column` | bug B8 (below) + browser check, approved |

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
| `make dev` | PASS (cmd) | API + web; startup log: spaCy loaded 5.3 s, embedding model 11.7 s (in the background, API answers meanwhile) | |
| `make search-eval` | PASS | keyword P@5 0.500 / MRR@5 0.500 / Hit@5 0.500; semantic **P@5 0.950** / MRR@5 1.000 / Hit@5 1.000 (= `search_evaluation.md`) | 13 s |
| statuses after seed-full | PASS | Done 158, Pending 0, Processing 0, Failed 0 | |

Final run (after all fixes): every target above run again **from cmd.exe** (`set PATH=C:\msys64\usr\bin;%PATH%`,
then `make ...`), on the LF working copy: down, up, reset 3.3 s, seed-full 74 s (158 analysed, 0 failed),
logins, test, demo-validation, demo-security, api-test 68 passed, nlp-eval (doc unchanged), search-eval
(same numbers), web-build, dev: all exit 0. The stress and UI scripts in §3 to §5 were run from PowerShell/cmd too.
After the B3/B8 fixes, again from cmd: reset, seed-full (158 analysed, 0 failed), logins, **api-test 69 passed**,
web-build, dev (embedding model loaded 7.5 s after start); `git status` clean after seeding.

## 2a. Windows environment: line endings and Git Bash

* **Line endings.** Git for Windows sets `core.autocrlf=true` system-wide (`C:/Program Files/Git/etc/gitconfig`),
  and there was no `.gitattributes`. The repository stores LF, but the checkout was CRLF: 2 `.sh`, the
  Makefile, 4 `.sql`, `.env.example`, both Dockerfiles, the CSVs, `nlp_gold.jsonl`, the demo `.txt` files and
  more (264 files). Bash then failed on `scripts/db_env.sh` (`$'\r': command not found`, `make seed` error 127).
  `fix/line-endings` adds `.gitattributes` with `* text=auto eol=lf` (images binary). `git add --renormalize`
  changed nothing in the repository, because it is already LF; after a fresh checkout **0 files are CRLF**.
* **`data/` after `make seed`.** The data generator wrote CRLF on Windows (text mode, and `csv`'s default
  `\r\n`). Once checkouts were LF, every seed left 195 tracked files modified, with the same content (`git diff`
  empty), so I restored them. `fix/generator-lf` makes it write LF: a re-run now gives byte-identical files,
  and self-check 16.11 fails on any CR (it failed with 194 files before the fix). The database load is
  unchanged. `fix/eval-doc-lf` does the same for `nlp_evaluation.md` (`make nlp-eval` left it ` M`).
  `data/nlp_robustness/` is untouched (same md5 before and after).
* **Git Bash (E1, confirmed on your machine: 7 vs 79 variables).** Run `make` from PowerShell or cmd. Put
  `C:\msys64\usr\bin` **in front of** PATH: if it comes last, `bash` resolves to the WSL launcher
  (`WindowsApps\bash.exe`) and the recipes run in Linux (checked: `uname` = `Linux`, no `USERPROFILE`). The
  README section "Run make from PowerShell or cmd, not Git Bash" gives the per-window commands and how to set
  it permanently. USER_GUIDE and demo_script now say the same.

## 3. Security and correctness (`scripts/stress/`)

| script | result | covers |
|---|---|---|
| `rls_isolation.py` | 90/90 | client A vs client B's case 12, and an unassigned lawyer vs it: case, documents, download, insights, analysis, hearings, invoice, notes, time entries all **404** (role-guarded notes/time for clients: 403); no title/case-no in any error; list totals equal the caller's own counts; `/reports/deadlines` (with and without `case_id`), `/hearings/upcoming`, dashboard, and **both search modes** (by case no, title, text) never return B's rows; positive controls for B and B's lawyer. Reanalyse: client 403, unrelated lawyer 404, case lawyer 202, admin 202; refused calls leave the document unchanged |
| `auth_checks.py` | 31/31 | no token, garbage, wrong scheme, tampered payload, foreign key, `alg=none`, expired, no `exp`, validly signed forged role → all 401; wrong role 403; wrong password = unknown user (same 401 body); SQL-ish / 5000-char / emoji logins no 5xx; lockout 5 failures → 429 + Retry-After for real **and** unknown users; correct password still 429 while locked; per username. Lockout is in memory per API process (a restart clears it), as documented |
| `input_validation.py` | 54/54 with fixes (49/54 before: the 4 NUL probes, see B1) | 45+ malformed payloads (missing fields, wrong types, 100 k strings, invalid enums, bad dates, year 9999/0001, negative/zero/1e308/NaN/Infinity amounts, overpayment, payment on Paid invoice, pay date before issue, hearing before filing, judge of another court, second Lead, reversed invoice period, `extra` fields, non-JSON) → clean 4xx with message; DB-only rules answered with `source: database`; **no row counts changed**. SQL-looking text and emoji are accepted and stored literally (bound parameters) |
| `search_upload.py` | 55/55 | search: empty/1-char → 422, whitespace ok, 200 ok / 201 / 10 k chars → 422, websearch oddities, html, sql-ish, emoji, RTL/zero-width, Devanagari: no 5xx in either mode; `mode=hybrid` → 422; bad `limit` → 422. Upload: empty 422, 11 MB 413, `.exe` 415, no extension 415, fake pdf 415, docx without body 415, Latin-1 txt 415, **scanned PDF without text → 422**, whitespace-only 422, invalid/disallowed doc type 422, client 403, unassigned lawyer 404, path traversal → `passwd_notes.txt`, duplicates → two documents (no de-dup, by design) |
| `ui_walkthrough.py` | 24/24 (final run; 23 + the B8 check) | see §5 |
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

**Final re-run from cmd (after all fixes, freshly seeded DB):** rls_isolation 90/90, input_validation 54/54,
search_upload 55/55, 40 parallel uploads 4/4 (40/40 Done; request p50 76 ms; upload→Done p50 23.0 s / max 31.9 s,
wall 46 s, twice the first run), re-analyse race 6/6 (5 rounds: 35× 202, 5× 422, 0 5xx), latesave 4/4,
read load 0 errors (p50 37 ms, semantic p50 537 ms, 76.5 req/s), stuck doc 60 → `make nlp-run` → Done.
Only 1.3 GB of 23.7 GB RAM was free during that run, and Claude Code stopped `make dev` and the stress batch
for low memory before `verify-reclaim`, `integrity.py` and `auth_checks.py`.

**After the B3/B8 fixes (5.4 GB free, freshly seeded DB):**

| check | result |
|---|---|
| `read_after_write.py` (B3, new) | **15/15** uploads readable by an immediate `GET` after the 201 (before the fix: 11/15, 4× 404); **15/15** re-analyses show Pending/Processing immediately after the 202 |
| 40 parallel uploads | 4/4, 40/40 Done, request p50 53 ms / max 106 ms; upload→Done **p50 17.3 s** / p95 24.7 / max 25.7 s, wall 35 s. Better than the 23 s under memory pressure, **not back to 11.5 s**. The B3 fix only moves the COMMIT, not the analysis work. The machine sat at 26 % CPU while idle (OneDrive syncing), and the worker pool (2) shares the CPU with it, so I treat 11–17 s as run-to-run spread on this laptop |
| stuck doc 60 → `make nlp-run` → `verify-reclaim` | 2/2: Done, re-run saved as the original requester (user 3) |
| `integrity.py` | 12/12 (215 documents, all Done) |
| `auth_checks.py` | 31/31 |
| `ui_walkthrough.py` / `ui_search_bar.py` | **25/25** / 6/6 |

## 5. UI (headless Edge, `scripts/stress/ui_walkthrough.py`, screenshots `docs/test_artifacts/ui_*.png`)

Case 26 (H.R.C. 2495/2026, Property; Lead adv.chakradhar.rai). Case 4 is Criminal, so a Legal Notice cannot be filed there.

* Lawyer: Dashboard card visible (empty on seeded data, as expected); insights panel opens; **Re-analyse → Analysis #n+1**;
  **3.7a** upload of `payment_demand_sunrise.txt` → Done, row "in 3 d", chip **03 Dec 2026 · urgent · in 3 d**,
  parties Sunrise Builders Private Limited (Addressee) / Asha Deshpande (Notice sender); **3.7b** Dashboard lists 03 Dec 2026;
  /search keyword → Semantic toggle keeps the query and shows relevance scores.
* Admin: Urgent card lists it; Re-analyse present. Owner client: Urgent card lists it (own case), **no Re-analyse button**,
  semantic hits only from own cases. Unrelated client: card does not list it; the case page shows not found, with no case number.
* One console error per run, the expected 404 for the unrelated client.
* `ui_search_bar.py` (B2): 4/6 before the fix, 6/6 after (final run 6/6: query box 819 px next to a 160 px select at 1440 px).
* Final run (PowerShell, after all fixes incl. B3 and B8, freshly seeded DB): walkthrough **25/25**. B8 checks: the
  Analysis column is visible at 1440 px without scrolling, and every row's badge is inside the visible table area.
  **All screenshots in `docs/test_artifacts/` are from this run** (B2 and B8 fixes visible; `ui_lawyer_4_*` shows
  the "deadline in 3 days" badge next to the document name).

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
| B3 | Low–Medium | Upload (201) and reanalyse (202) **respond before their transaction commits**. `get_db` is a yield dependency with the default `scope="request"`, so its COMMIT runs after the response is sent, and the background task runs before that. In 4/15 uploads an immediate `GET /documents/{id}` gave 404 (lag up to 0.3 s). A commit failure after the response would be a false success. Plain writes are fine (0/30) | upload, then GET the id at once | **fixed** `fix/upload-commit-before-response`: `Depends(get_db, scope="function")` on these two routes only (§7a). Test `test_upload_and_reanalyse_commit_before_the_job_is_scheduled` (failed before: the job saw no document). `read_after_write.py`: 15/15 (was 11/15) |
| B4 | Low–Medium (demo) | Embedding model was loaded lazily: the first semantic search after an API start took 9–10.5 s (18 s in a new process incl. HF Hub check); spaCy was warmed at startup, MiniLM was not | `make api`, then one semantic search | **fixed** `fix/warm-embedding-model`: `_warm_up` also embeds a short string; a load failure is logged, and search retries on first use. Fresh API, after warm-up: first semantic search **9.25 s → 0.09 s**. Test `test_startup_warm_up_loads_spacy_and_the_embedding_model`. The warm-up takes about 7–12 s after start, in the background |
| B5 | Low | `trg_audit` strips `search_vector` but **not `embedding`**: every document UPDATE after indexing stores the 384-float vector in old/new data (158 rows after seed; also shown in the audit diff panel) | `SELECT new_data->'embedding' FROM audit_log WHERE table_name='document'` | **open**: one-line `- 'embedding'` in `trg_audit`, but it is the audit design, your call |
| B6 | Low (scale) | Keyword search never uses the GIN index for app roles: `@@` (`ts_match_vq`) is not LEAKPROOF, so RLS evaluates it after the policy; superuser plan uses the index. 9.6 ms at 229 docs | EXPLAIN as lawyer vs superuser | **open** (RLS design) |
| B7 | Low (scale) | No ANN (HNSW) index on `embedding`; exact scan | | by design (decision 63) |
| B8 | Low (UI) | Documents table (865 px) scrolls inside its 737 px card at 1440 px with the upload card shown; the **Analysis badge column starts off-screen**, which demo step 3.7 asks the presenter to watch | case Documents tab at 1440 px | **fixed** `fix/documents-analysis-column`: Analysis is now the column after Document, so the badge is visible without scrolling (the wrapper was already `overflow-auto`, so Type/Uploaded/Size scroll instead). `ui_walkthrough.py` checks it: failed before, passes now |
| B9 | Low (UX) | Semantic mode has no relevance cut-off: always returns `limit` hits, even unrelated ones (client gets their family-court order for "renting commercial premises") | | **open**, note for the demo narration |
| E1 | Medium (setup) | **Environment:** MSYS2 programs started from this session's Git Bash receive only 7 environment variables (PATH, HOME, MSYSTEM, TERM, SYSTEMROOT, WINDIR, SYSTEMDRIVE). Python under `make` then has no `USERPROFILE`, Hugging Face cannot find a home → `make seed-full` failed at `search-index`, and during `nlp-run` each embedding failure was only logged (documents Done without vectors). From PowerShell all 71 variables pass and everything works | in Git Bash: `/c/msys64/usr/bin/env \| wc -l` vs `env \| wc -l` | **confirmed** on your machine (7 vs 79). Documented: run `make` from PowerShell/cmd with MSYS2 first on PATH (§2a) |
| E2 | Medium (setup) | CRLF checkouts (`core.autocrlf=true`, no `.gitattributes`): `make seed` from cmd failed in `db_env.sh` with `$'\r'` | `make seed-full` from cmd | **fixed** `fix/line-endings` (+ `fix/generator-lf`, `fix/eval-doc-lf` so make leaves git clean), §2a |
| I1 | Info | `web/src/pages/LoginPage.tsx` dev quick-fill buttons still contain the three demo passwords; `data/users_plaintext.csv` is committed (by design); old commits still contain them (no history rewrite) | | left as is |
| I2 | Cosmetic | sentence-transformers progress bars and "unauthenticated requests to the HF Hub" warnings in the API log | | left (the `make seed` line-ending churn noted here earlier is fixed, §2a) |

### 7a. B3: why the API responded before the commit, and the fix (applied after your OK)

**Why.** `get_db` is `with pool.connection(): with conn.transaction(): set_context(); yield conn`, used
as a plain `Depends(get_db)`. For a yield dependency FastAPI's default scope is `"request"`: the code after
`yield`, which is the COMMIT, runs only after the response has been sent. Background tasks are part of
sending the response. So the order is: route body → response sent → background task → COMMIT. The authors knew
this (docstring of `api/app/analysis.py`). That is why `analyse_in_background` only hands the job to the
worker pool and returns, and why `_analyse` retries "not found" 6 times with a growing sleep: the worker, on another
pooled connection, cannot see the row until the request's COMMIT lands.

**What would break if we committed first in the obvious ways.**
* *Running the analysis inline in the route, or in the background task, before the commit*: it holds the
  request's transaction and connection open for the whole NLP run (0.2 s to 15 s under load), and the
  worker-pool design is lost.
* *Committing inside the route (`db.commit()`)*: it breaks `get_db`'s `with conn.transaction()` block (psycopg
  refuses a commit inside a transaction block), and the tests' savepoint override (`conftest._db`) would commit
  test data for real.
* *Moving the job to an "after commit" hook in `get_db`*: it works, but it needs new plumbing
  (`request.state` queue, two code paths, and the `inline` fixture to rework).

**Smallest safe fix (applied).** Change `db=Depends(get_db)` to `db=Depends(get_db, scope="function")` in
the two routes that schedule analysis: `POST /cases/{id}/documents` and `POST /documents/{id}/reanalyze`.
FastAPI documents that, with `scope="function"`, the code after `yield` runs when the route function returns and
**before the response is sent** (FastAPI 0.121+, we pin 0.165). The order becomes: route body → COMMIT →
response → background task. This has four effects:
* the 201/202 only goes out after the row is committed;
* a commit failure becomes a proper error response instead of a false success;
* the worker always finds the row, so the retry loop stays only as a safety net;
* the connection goes back to the pool earlier.

Nothing else changes. Other routes keep `"request"` scope, `get_current_user` has no yield (allowed under a
function-scoped dependency), and `app.dependency_overrides[get_db]` keeps the scope of the `Depends`, so the
conftest savepoint override and the `inline` fixture behave as before.
Test (`api/tests/test_commit_before_response.py`): it uses the real `get_db` with no override and replaces the scheduled
job with a probe that reads the document from a **separate** connection. Before the fix the probe saw nothing
after the upload. Now it sees `Pending` after the upload and `Pending` after a re-analyse of a Failed document.
The test commits for real and deletes its document again; the audit rows stay. The `analysis.py` docstring now
describes the new order, and the retry on "not found" is kept as a safety net. Checked in the FastAPI 0.165
source: an override is rebuilt with the scope of its `Depends`, and the exit stack is chosen by that scope.
Upload and re-analyse responses are otherwise unchanged (same codes and bodies). The 201/202 now also waits for the COMMIT,
which takes a few milliseconds (request p50 53 ms in the 40-upload run).

### 7b. Future work (not fixed, as agreed)

* **B5**: drop `embedding` from the audit row in `trg_audit`, as `search_vector` already is (audit design decision).
* **B6**: keyword search can't use the GIN index under RLS (`@@` is not LEAKPROOF). Matters only at scale; options
  are a SECURITY DEFINER search function with an explicit visibility filter, or accepting it.
* **B7**: no HNSW/IVFFlat index on `document.embedding` (decision 63). Add one when the corpus grows past a few
  thousand documents.
* **B9**: semantic search has no relevance cut-off. A minimum-score threshold (tuned on a held-out query set,
  not on the test docs) or a "low relevance" label in the UI.

## 8. Still open from the handover

* **pgvector**: installed (0.8.6) and working; no float8[] fallback (decision 60).
* **Phase 3/4**: present, but pushed directly to main. **Hybrid mode: not implemented, confirm with the Phase 3 owner**
  (`mode=hybrid` → 422 treated as expected). `make embed` is `make search-index`.
* **Pitch mentioning MongoDB**: the pitch is not in the repo or in `C:\Projects\lawfirm`; not checked. The repo itself
  mentions MongoDB only to say it is not used.
* **Rehearsal**: not done. Before it, run `make logins` (LOGINS.md is no longer tracked) and start `make dev`
  about 15 s early so the models finish loading (B4).
* **Docker path**: still never run; `docker-compose.yml` still uses `pgvector/pgvector:pg16`.

## 9. Re-running

From PowerShell or cmd (not Git Bash, E1), MSYS2 first on PATH: API on :8000 and web on :5173 (`make dev`),
freshly seeded DB, then from `legal-cms/` (shown in bash syntax, the commands are the same):

```bash
py=.venv/Scripts/python.exe
$py scripts/stress/rls_isolation.py;  $py scripts/stress/auth_checks.py   # auth locks one client login for 15 min in that API process
$py scripts/stress/input_validation.py; $py scripts/stress/search_upload.py; $py scripts/stress/read_after_write.py
$py scripts/stress/concurrency.py uploads --n 40 --workers 20; $py scripts/stress/concurrency.py race; $py scripts/stress/concurrency.py latesave
$py scripts/stress/concurrency.py stuck --doc 60 [--orphan]   # then make nlp-run (or restart the API), then verify-reclaim
$py scripts/stress/read_load.py --n 400 --concurrency 10; $py scripts/stress/integrity.py
$py scripts/stress/ui_walkthrough.py; $py scripts/stress/ui_search_bar.py     # UI_CASE=26 (needs a case with documents)
make reset && make seed-full && make logins                                     # back to the demo state
```
