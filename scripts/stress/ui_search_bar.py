"""Regression check for the /search form layout (needs `make dev`): at desktop width the query box must
be the wide element and the mode select narrow. Before the fix the select took ~930 px and the query
box ~50 px. Also checks the mobile layout still stacks full width.
"""
from __future__ import annotations

import os
import sys

from playwright.sync_api import sync_playwright

from common import USERS, Results, admin_username

WEB = os.environ.get("WEB_BASE", "http://localhost:5173")


def main() -> int:
    r = Results("Search bar layout")
    a = admin_username()
    with sync_playwright() as p:
        b = p.chromium.launch(channel="msedge")
        pg = b.new_page(viewport={"width": 1440, "height": 900})
        pg.goto(f"{WEB}/login")
        pg.get_by_label("Username").fill(a)
        pg.get_by_label("Password").fill(USERS[a]["password"])
        pg.get_by_role("button", name="Sign in").click()
        pg.wait_for_url("**/")
        for width in (1440, 1024, 390):
            pg.set_viewport_size({"width": width, "height": 900})
            for mode in ("keyword", "semantic"):
                pg.goto(f"{WEB}/search?q=lease&mode={mode}")
                pg.wait_for_load_state("networkidle")
                q = pg.get_by_role("textbox", name="Search query").bounding_box()
                s = pg.get_by_label("Search mode").bounding_box()
                if width >= 640:
                    r.check(f"{width}px {mode}: query box ({q['width']:.0f}px) wider than mode select ({s['width']:.0f}px) and >= 300px",
                            q["width"] > 2 * s["width"] and q["width"] >= 300)
                else:
                    r.check(f"{width}px {mode}: stacked, query box full width ({q['width']:.0f}px)", q["width"] >= 250)
        b.close()
    return r.done()


if __name__ == "__main__":
    sys.exit(main())
