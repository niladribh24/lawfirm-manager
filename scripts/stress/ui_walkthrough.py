"""Headless browser walkthrough of the Phase 2/3 screens (Playwright + the system Edge, no download).

Needs the API on :8000 and the web dev server on :5173 (`make dev`), on a freshly seeded database.
Roles: lawyer (Lead on CASE), admin, the client who owns CASE, and an unrelated client.
Covers: login, Dashboard "Urgent deadlines", Documents tab insights panel + Re-analyse, /search mode
toggle with scores and snippets, demo steps 3.7a/b (upload docs/demo_files/payment_demand_sunrise.txt ->
03 Dec 2026 urgent), and the XSS probe (HTML/script document text must render escaped in snippets).
Screenshots: docs/test_artifacts/ui_*.png. WRITES to the database (one upload + re-analyses + XSS probe).
"""
from __future__ import annotations

import os
import re
import sys
import time

from playwright.sync_api import Page, expect, sync_playwright

from common import ROOT, Results, client, hdr, q, username_for, wait_api

WEB = os.environ.get("WEB_BASE", "http://localhost:5173")
CASE = int(os.environ.get("UI_CASE", "26"))
OUT = ROOT / "docs" / "test_artifacts"
QUERY = "contract for renting commercial premises"
DEMO_FILE = ROOT / "docs" / "demo_files" / "payment_demand_sunrise.txt"


def shot(page: Page, name: str) -> None:
    page.screenshot(path=str(OUT / f"ui_{name}.png"), full_page=True)


def login(page: Page, username: str, password: str) -> None:
    page.goto(f"{WEB}/login")
    page.get_by_label("Username").fill(username)
    page.get_by_label("Password").fill(password)
    page.get_by_role("button", name="Sign in").click()
    page.wait_for_url(re.compile(r"^(?!.*/login).*$"), timeout=15000)
    page.wait_for_load_state("networkidle")


def urgent_card(page: Page):
    page.goto(f"{WEB}/")
    page.wait_for_load_state("networkidle")
    card = page.locator("div.card, section").filter(has_text="Urgent deadlines").first
    card.wait_for(timeout=10000)
    return card


def open_documents(page: Page, case_id: int) -> None:
    page.goto(f"{WEB}/cases/{case_id}?tab=documents")
    page.wait_for_load_state("networkidle")
    page.get_by_role("button", name=re.compile(r"^Show insights for")).first.wait_for(timeout=15000)


def search(page: Page, query: str, mode: str) -> list[str]:
    page.goto(f"{WEB}/search?q={query}&mode={mode}")
    page.wait_for_load_state("networkidle")
    page.locator("section[aria-label='Document results']").or_(page.get_by_text("No results")).first.wait_for(timeout=60000)
    return page.locator("section[aria-label='Document results'] p.font-mono, section[aria-label='Document results'] span.font-mono").all_inner_texts()


def main() -> int:
    wait_api()
    OUT.mkdir(parents=True, exist_ok=True)
    from common import USERS
    r = Results("UI walkthrough")
    case = q("SELECT court_case_no, client_id FROM legal_case WHERE case_id = %s", (CASE,))[0]
    lawyer = username_for(lawyer_id=q("SELECT lawyer_id FROM case_assignment WHERE case_id = %s AND role = 'Lead'", (CASE,))[0]["lawyer_id"])
    owner = username_for(client_id=case["client_id"])
    other_client = q("SELECT u.username FROM app_user u WHERE u.client_id IS NOT NULL AND u.client_id <> %s ORDER BY u.client_id LIMIT 1",
                     (case["client_id"],))[0]["username"]
    admin = next(u for u, x in USERS.items() if x["role"] == "admin")
    print(f"  case {CASE} {case['court_case_no']}; lawyer {lawyer}, owner client {owner}, other client {other_client}")
    console_errors: list[str] = []
    dialogs: list[str] = []

    with sync_playwright() as p:
        browser = p.chromium.launch(channel="msedge", headless=True)

        def new_page() -> Page:
            ctx = browser.new_context(viewport={"width": 1440, "height": 1000})
            page = ctx.new_page()
            page.on("console", lambda m: console_errors.append(f"{m.type}: {m.text[:200]}") if m.type == "error" else None)
            page.on("dialog", lambda d: (dialogs.append(d.message), d.dismiss()))
            return page

        # ------------------------------------------------ lawyer
        page = new_page()
        login(page, lawyer, USERS[lawyer]["password"])
        card = urgent_card(page)
        shot(page, "lawyer_1_dashboard_before")
        r.check("lawyer: Dashboard shows the Urgent deadlines card", card.is_visible())
        open_documents(page, CASE)
        # B8: at 1440 px (upload card shown) the table is wider than its card. The Analysis column sits next
        # to Document, so its badge must be fully visible without scrolling the table
        reach = page.evaluate("""() => {
            const t = document.querySelector('table'), w = t.parentElement;
            const th = () => [...t.querySelectorAll('th')].find((h) => h.textContent.trim() === 'Analysis');
            const before = th().getBoundingClientRect(), wr = w.getBoundingClientRect();
            w.scrollLeft = w.scrollWidth;
            const after = th().getBoundingClientRect();
            const out = {overflowX: getComputedStyle(w).overflowX, scrollW: w.scrollWidth, clientW: w.clientWidth,
                         visibleBefore: before.right <= wr.right, inside: after.left >= wr.left && after.right <= wr.right};
            w.scrollLeft = 0;
            return out; }""")
        print(f"    documents table at 1440px: {reach}")
        r.check("lawyer: Documents table Analysis column visible at 1440 px without scrolling", reach["visibleBefore"])
        badge_ok = page.evaluate("""() => { const w = document.querySelector('table').parentElement.getBoundingClientRect();
            const cells = [...document.querySelectorAll('table tbody tr')].map((tr) => tr.children[2]).filter(Boolean);
            return cells.length > 0 && cells.every((td) => { const b = td.getBoundingClientRect();
                return b.left >= w.left && b.right <= w.right && /Done|Pending|Processing|Failed/.test(td.textContent); }); }""")
        r.check("lawyer: every row's Analysis badge is inside the visible table area", badge_ok)
        page.get_by_role("button", name=re.compile(r"^Show insights for")).first.click()
        panel_text = page.locator("text=Analysis #").first
        panel_text.wait_for(timeout=10000)
        before_no = int(re.search(r"Analysis #(\d+)", page.locator("text=Analysis #").first.inner_text()).group(1))
        shot(page, "lawyer_2_insights_panel")
        r.check("lawyer: insights panel shows Analysis #n", before_no >= 1)
        page.get_by_role("button", name="Re-analyse").first.click()
        expect(page.locator(f"text=Analysis #{before_no + 1}").first).to_be_visible(timeout=30000)
        shot(page, "lawyer_3_after_reanalyse")
        r.check(f"lawyer: Re-analyse -> Analysis #{before_no + 1}", True)

        # demo 3.7a: upload the payment demand
        page.locator("input[type=file]").set_input_files(str(DEMO_FILE))
        page.locator("select").filter(has=page.locator("option", has_text="Legal Notice")).first.select_option("Legal Notice")
        page.get_by_role("button", name="Upload").click()
        row_btn = page.get_by_role("button", name=re.compile(r"Show insights for payment demand sunrise", re.I))
        row_btn.wait_for(timeout=20000)
        t0 = time.time()
        row = page.locator("tr").filter(has=row_btn)
        expect(row).to_contain_text("Done", timeout=30000)
        print(f"  3.7a badge reached Done {time.time() - t0:.1f}s after the row appeared")
        row_btn.click()
        page.wait_for_timeout(500)
        shot(page, "lawyer_4_demo_3_7a_upload")
        body = page.locator("main").inner_text()
        r.check("3.7a: row/panel shows 03 Dec 2026", "03 Dec 2026" in body, body[:300])
        r.check("3.7a: deadline marked urgent", re.search(r"urgent", body, re.I) is not None)
        r.check("3.7a: 'deadline in 3 days' on the row", re.search(r"in 3 d", body) is not None)
        r.check("3.7a: parties Sunrise Builders / Asha Deshpande extracted",
                "Sunrise Builders" in body and "Asha Deshpande" in body)
        # 3.7b: dashboard card
        card = urgent_card(page)
        expect(card).to_contain_text("03 Dec 2026", timeout=10000)
        shot(page, "lawyer_5_demo_3_7b_dashboard_urgent")
        r.check("3.7b: lawyer Dashboard Urgent deadlines lists 03 Dec 2026", True)

        # search mode toggle
        search(page, QUERY, "keyword")
        shot(page, "lawyer_6_search_keyword")
        page.get_by_label("Search mode").select_option("semantic")
        page.wait_for_url(re.compile("mode=semantic"))
        page.locator("text=relevance").first.wait_for(timeout=60000)
        shot(page, "lawyer_7_search_semantic")
        rel = page.locator("text=/relevance \\d\\.\\d{3}/").count()
        r.check("search: Semantic toggle keeps the query and shows relevance scores", rel > 0 and QUERY in page.url.replace("+", " ").replace("%20", " "))
        page.context.close()

        # ------------------------------------------------ admin
        page = new_page()
        login(page, admin, USERS[admin]["password"])
        card = urgent_card(page)
        expect(card).to_contain_text("03 Dec 2026", timeout=10000)
        shot(page, "admin_1_dashboard_urgent")
        r.check("admin: Dashboard Urgent deadlines lists 03 Dec 2026", True)
        open_documents(page, CASE)
        page.get_by_role("button", name=re.compile(r"^Show insights for")).first.click()
        page.locator("text=Analysis #").first.wait_for(timeout=10000)
        r.check("admin: Re-analyse button present", page.get_by_role("button", name="Re-analyse").count() > 0)
        shot(page, "admin_2_insights_panel")
        search(page, QUERY, "semantic")
        page.locator("text=relevance").first.wait_for(timeout=60000)
        shot(page, "admin_3_search_semantic")
        page.context.close()

        # ------------------------------------------------ owner client
        page = new_page()
        login(page, owner, USERS[owner]["password"])
        card = urgent_card(page)
        expect(card).to_contain_text("03 Dec 2026", timeout=10000)
        shot(page, "client_1_dashboard_urgent")
        r.check("owner client: Dashboard Urgent deadlines lists 03 Dec 2026 (own case)", True)
        open_documents(page, CASE)
        page.get_by_role("button", name=re.compile(r"^Show insights for")).first.click()
        page.locator("text=Analysis #").first.wait_for(timeout=10000)
        r.check("owner client: no Re-analyse button", page.get_by_role("button", name="Re-analyse").count() == 0)
        shot(page, "client_2_insights_panel")
        nos = search(page, QUERY, "semantic")
        shot(page, "client_3_search_semantic")
        r.check("owner client: semantic hits only from own cases",
                set(nos) <= {case["court_case_no"]} | {x["court_case_no"] for x in q("SELECT court_case_no FROM legal_case WHERE client_id = %s", (case["client_id"],))},
                str(set(nos)))
        page.context.close()

        # ------------------------------------------------ unrelated client
        page = new_page()
        login(page, other_client, USERS[other_client]["password"])
        card = urgent_card(page)
        page.wait_for_timeout(1000)
        shot(page, "other_client_1_dashboard")
        r.check("unrelated client: Urgent deadlines does NOT list 03 Dec 2026", "03 Dec 2026" not in card.inner_text())
        page.goto(f"{WEB}/cases/{CASE}")
        page.wait_for_load_state("networkidle")
        shot(page, "other_client_2_case_hidden")
        r.check("unrelated client: case page shows not found, no case number", case["court_case_no"] not in page.locator("main").inner_text())
        page.context.close()

        # ------------------------------------------------ XSS probe in snippets
        from search_upload import XSS_MARKER, XSS_TEXT
        http = client()
        resp = http.post(f"/cases/{CASE}/documents", headers=hdr(lawyer), data={"doc_type": "Legal Notice"},
                         files={"file": ("xss_probe.txt", XSS_TEXT.encode(), "text/plain")})
        doc_id = resp.json()["doc_id"]
        for _ in range(240):
            rows = q("SELECT analysis_status::text AS s, embedding IS NOT NULL AS e FROM document WHERE doc_id = %s", (doc_id,))
            if rows and rows[0]["s"] == "Done" and rows[0]["e"]:
                break
            time.sleep(0.25)
        page = new_page()
        login(page, lawyer, USERS[lawyer]["password"])
        for mode, query in (("keyword", XSS_MARKER), ("semantic", f"{XSS_MARKER} notice premises script")):
            search(page, query, mode)
            page.wait_for_timeout(1500)
            res = page.locator("section[aria-label='Document results']")
            injected = res.locator("script, img, b").count()
            marks_with_handlers = res.locator("mark[onmouseover]").count()
            xss = page.evaluate("window.__xss")
            text = res.inner_text()
            shot(page, f"xss_{mode}")
            r.check(f"XSS[{mode}]: snippet shown as text (escaped tags visible)", "<script>" in text or "<img" in text or mode == "keyword", text[:200])
            r.check(f"XSS[{mode}]: no <script>/<img>/<b> element injected, no handler on <mark>", injected == 0 and marks_with_handlers == 0,
                    f"elements={injected} marks={marks_with_handlers}")
            r.check(f"XSS[{mode}]: no script ran (window.__xss unset)", xss is None, str(xss))
        r.check("XSS: no alert() dialog fired", not dialogs, str(dialogs))
        page.context.close()
        browser.close()

    print(f"  console errors: {len(console_errors)}")
    for e in console_errors[:10]:
        print("    ", e)
    return r.done()


if __name__ == "__main__":
    sys.exit(main())
