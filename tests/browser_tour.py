"""Logs in as every role and opens every page in a real browser (Playwright).

Used by tests/test_browser.py (fails on any console error / HTTP error) and by
tests/take_screenshots.py (saves a screenshot of each page to screenshots/).
Map tiles are answered locally with a blank tile so the tour works offline.
"""
import glob
import os
import re

from playwright.sync_api import sync_playwright

def _transparent_png():
    """A valid 1x1 fully transparent PNG, built here so no binary blob is needed."""
    import struct
    import zlib

    def chunk(tag, data):
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", 1, 1, 8, 6, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(b"\x00\x00\x00\x00\x00")) + chunk(b"IEND", b""))


BLANK_PNG = _transparent_png()

LAB = ["/guide/"]   # the Role guide replaced the DBMS Laboratory pages
TOUR = {
    "IO": ("KA-IO-101", ["/", "/cases/", "/cases/1", "/vault/", "/vault/?view=spotlight", "/vault/?view=list",
                         "/vault/?view=detailed", "/seizure/new", "/evidence/1", "/evidence/12", "/evidence/20",
                         "/custody/", "/corrections/", "/search/", "/search/?q=phone&sort=evidence_id", "/profile"] + LAB),
    "ANALYST": ("KA-AN-201", ["/", "/vault/", "/evidence/5", "/evidence/1/derive", "/evidence/1/report", "/search/", "/guide/"]),
    "CUSTODIAN": ("KA-CU-301", ["/", "/evidence/12", "/custody/", "/corrections/"]),
    "COURT": ("KA-CT-401", ["/", "/verify/", "/verify/?evidence_id=1", "/evidence/1", "/guide/"]),
    "ADMIN": ("KA-ADM-001", ["/", "/admin/", "/reports/", "/verify/", "/cases/", "/guide/"]),
    "AUDITOR": ("KA-AU-501", ["/", "/audit/", "/audit/?outcome=DENIED", "/reports/", "/verify/?evidence_id=8",
                              "/evidence/8", "/guide/"]),
}
MOBILE = {"IO": ["/", "/evidence/1", "/seizure/new", "/vault/?view=spotlight", "/guide/"],
          "AUDITOR": ["/verify/?evidence_id=8", "/audit/"]}
INTERACT = []   # the DBMS Laboratory pages (and their in-browser runs) were retired


def slug(path):
    s = re.sub(r"[^a-z0-9]+", "-", path.lower()).strip("-")
    return s or "dashboard"


def launch(p):
    """Default Playwright Chromium; if that exact build isn't installed, any cached headless shell."""
    try:
        return p.chromium.launch()
    except Exception:
        found = sorted(glob.glob(os.path.expanduser("~/Library/Caches/ms-playwright/chromium_headless_shell-*/*/chrome-headless-shell"))
                       + glob.glob(os.path.expanduser("~/.cache/ms-playwright/chromium_headless_shell-*/*/chrome-headless-shell")))
        if not found:
            raise
        return p.chromium.launch(executable_path=found[-1])


def tour(base, shots=None, password="Demo@123", mobile=True, intro=True, log=print):
    problems = []
    with sync_playwright() as p:
        browser = launch(p)

        def session(role, badge, viewport, scheme="light"):
            ctx = browser.new_context(viewport=viewport, color_scheme=scheme, device_scale_factor=1)
            ctx.route(re.compile(r"https://tile\.openstreetmap\.org/.*"),
                      lambda route: route.fulfill(status=200, content_type="image/png", body=BLANK_PNG))
            page = ctx.new_page()
            page.on("console", lambda m: m.type == "error" and problems.append(f"{role} console: {m.text}"))
            page.on("pageerror", lambda e: problems.append(f"{role} page error: {e}"))
            page.goto(base + "/login")
            if shots and role == "IO" and viewport["width"] > 800:
                page.wait_for_timeout(400)
                page.screenshot(path=str(shots / "00_login.png"))
            page.fill("#badge", badge)
            page.fill("#password", password)
            page.click("button:has-text('Sign in')")
            page.wait_for_url(re.compile(r".*/$"))
            return ctx, page

        def visit(page, role, path, prefix=""):
            resp = page.goto(base + path)
            if resp is None or resp.status >= 400:
                problems.append(f"{role} {path}: HTTP {resp.status if resp else '??'}")
            page.wait_for_load_state("networkidle")
            page.wait_for_timeout(1900 if "verify" in path else 900)   # let signature animations finish
            if shots:
                page.screenshot(path=str(shots / f"{prefix}{role.lower()}_{slug(path)}.png"), full_page=True)
            log(f"  {prefix}{role:<9} {path}")

        for role, (badge, paths) in TOUR.items():
            ctx, page = session(role, badge, {"width": 1440, "height": 900})
            for path in paths:
                visit(page, role, path)
            if role == "IO":
                # Ctrl+K command palette
                page.goto(base + "/")
                page.keyboard.press("Control+k")
                page.fill(".palette input", "Redmi")
                page.wait_for_timeout(600)
                if not page.locator(".palette li a").count():
                    problems.append("command palette returned no results for 'Redmi'")
                if shots:
                    page.screenshot(path=str(shots / "io_command-palette.png"))
                page.keyboard.press("Escape")
                for path, button in INTERACT:
                    page.goto(base + path)
                    page.wait_for_load_state("networkidle")
                    with page.expect_response(lambda r: "/api/lab/" in r.url and r.request.method == "POST",
                                              timeout=30000) as resp:
                        page.locator(button).first.click()
                    if resp.value.status >= 400:
                        problems.append(f"lab {path}: API answered HTTP {resp.value.status}")
                    page.wait_for_timeout(1200)
                    if shots:
                        page.screenshot(path=str(shots / f"io_lab-run_{slug(path)}.png"), full_page=True)
                    log(f"  IO        {path} (ran)")
            ctx.close()
        if mobile:
            for role, paths in MOBILE.items():
                ctx, page = session(role, TOUR[role][0], {"width": 375, "height": 812})
                for path in paths:
                    visit(page, role, path, prefix="mobile_")
                    overflow = page.evaluate("document.documentElement.scrollWidth - window.innerWidth")
                    if overflow > 1:
                        problems.append(f"mobile {role} {path}: horizontal overflow of {overflow}px")
                ctx.close()
        if intro:
            # first visit, signed out: the scroll story at /welcome, then the light sign-in page
            ctx = browser.new_context(viewport={"width": 1440, "height": 900}, device_scale_factor=1)
            page = ctx.new_page()
            page.on("console", lambda m: m.type == "error" and problems.append(f"intro console: {m.text}"))
            page.on("pageerror", lambda e: problems.append(f"intro page error: {e}"))
            page.goto(base + "/")
            if "/welcome" not in page.url:
                problems.append(f"first visit to / went to {page.url}, not the intro")
            for i, frac in enumerate((0, .3, .55, .85, 1)):
                page.evaluate(f"window.scrollTo(0, (document.body.scrollHeight - innerHeight) * {frac})")
                page.wait_for_timeout(1300)
                if shots:
                    page.screenshot(path=str(shots / f"intro_{i}.png"))
            log("  intro     /welcome (5 scroll positions)")
            ctx.close()
        browser.close()
    return problems
