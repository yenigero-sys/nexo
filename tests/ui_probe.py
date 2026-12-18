"""Sondeo rápido de solo lectura con Chrome real contra el servidor demo.

Abre la app, inicia sesión con la cuenta demo de Ana, revisa consola/errores
y guarda capturas (01-auth.png, 02-chat.png, 03-agenda.png) en capturas/.
No modifica conversaciones ni citas.

Uso: python tests/ui_probe.py
Variables opcionales: NEXO_URL (por defecto http://127.0.0.1:8010), NEXO_CHROME.
"""
from __future__ import annotations

import os
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parent.parent
BASE = os.environ.get("NEXO_URL", "http://127.0.0.1:8010").rstrip("/")
OUT = ROOT / "capturas"
OUT.mkdir(parents=True, exist_ok=True)
CHROME = os.environ.get("NEXO_CHROME", r"C:\Program Files\Google\Chrome\Application\chrome.exe")

console_errors = []
page_errors = []
failed_requests = []

with sync_playwright() as p:
    browser = p.chromium.launch(executable_path=CHROME, headless=True)
    context = browser.new_context(
        viewport={"width": 1440, "height": 960}, locale="es-VE", timezone_id="America/Caracas"
    )
    page = context.new_page()
    page.on("console", lambda msg: console_errors.append(f"{msg.type}: {msg.text}") if msg.type in {"error", "warning"} else None)
    page.on("pageerror", lambda exc: page_errors.append(str(exc)))
    page.on("requestfailed", lambda req: failed_requests.append(f"{req.method} {req.url} :: {req.failure}"))

    page.goto(BASE, wait_until="networkidle")
    page.wait_for_timeout(400)
    print("title:", page.title())
    print("auth visible:", page.locator("#auth-screen").is_visible())
    page.screenshot(path=str(OUT / "01-auth.png"), full_page=True)
    print("demo box visible:", page.locator("#demo-box").is_visible())

    page.locator("#demo-login").click()
    page.wait_for_selector("#app:not([hidden])", timeout=10000)
    page.wait_for_timeout(1200)
    print("after login title:", page.title())
    print("conversations:", page.locator(".conv-item").count())
    print("active conv:", page.locator("#chat-title").inner_text())
    print("chat open visible:", page.locator("#chat-active").is_visible())
    print("ws connected:", page.evaluate("() => typeof state !== 'undefined' && state.wsConnected === true"))
    page.screenshot(path=str(OUT / "02-chat.png"))

    page.locator('.rail-btn[data-view="agenda"]').click()
    page.wait_for_timeout(500)
    print("agenda visible:", page.locator("#view-agenda").is_visible())
    print("calendar cells:", page.locator(".cal-day").count())
    print("day cards:", page.locator(".appt-card").count())
    page.screenshot(path=str(OUT / "03-agenda.png"))

    print("console errors:", console_errors)
    print("page errors:", page_errors)
    print("failed requests:", failed_requests)
    browser.close()

raise SystemExit(1 if (console_errors or page_errors or failed_requests) else 0)
