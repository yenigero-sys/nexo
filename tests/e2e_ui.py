"""E2E de Nexo con Chrome real contra un servidor aislado (por defecto 8011).

Cubre: login demo, login por formulario, presencia, typing, mensajes en
tiempo real, no leídos, acuses de lectura, grupo nuevo, cita + recordatorio
(toast, campana, notificación del navegador), panel de notificaciones,
editar/eliminar cita, registro, logout y vista móvil.

Requisitos antes de ejecutarlo (ver README):
  - Servidor de pruebas con base limpia:
      NEXO_DB_PATH=data/e2e.db  NEXO_REMINDER_POLL=1  uvicorn app.main:app --port 8011
  - Variables opcionales: NEXO_E2E_URL, NEXO_CHROME.
"""
from __future__ import annotations

import json
import os
import sqlite3
import sys
import time
from datetime import datetime, timedelta
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parent.parent
BASE = os.environ.get("NEXO_E2E_URL", "http://127.0.0.1:8011").rstrip("/")
CHROME = os.environ.get("NEXO_CHROME", r"C:\Program Files\Google\Chrome\Application\chrome.exe")
OUT = ROOT / "capturas"
OUT.mkdir(parents=True, exist_ok=True)
DB = ROOT / "data" / "e2e.db"

RESULTS: list[tuple[str, bool, str]] = []
EXPECTED_NET: list[str] = []
BAD_NET: list[str] = []
CONSOLE: list[str] = []

NOTIF_WRAPPER = """
(() => {
  window.__browserNotifs = [];
  const Orig = window.Notification;
  if (!Orig) return;
  function Fake(title, options) {
    window.__browserNotifs.push({ title: String(title), body: (options && options.body) || '' });
    try { return new Orig(title, options); } catch (e) { return {}; }
  }
  Fake.permission = 'granted';
  Fake.requestPermission = () => Promise.resolve('granted');
  try { Object.defineProperty(window, 'Notification', { value: Fake, configurable: true, writable: true }); } catch (e) {}
})();
"""


def check(name: str, cond, detail: str = "") -> bool:
    ok = bool(cond)
    RESULTS.append((name, ok, "" if ok else str(detail)))
    print(("PASS  " if ok else "FAIL  ") + name + (f"  [{detail}]" if (detail and not ok) else ""))
    return ok


def wait_until(fn, timeout: float = 8.0, interval: float = 0.12, desc: str = ""):
    end = time.time() + timeout
    err = None
    while time.time() < end:
        try:
            value = fn()
            if value:
                return value
        except Exception as exc:  # reintento durante la espera
            err = exc
        time.sleep(interval)
    raise AssertionError(f"Tiempo agotado esperando: {desc or fn} ({err or 'sin valor'})")


def attach(page, label: str):
    def on_console(msg):
        if msg.type in ("error", "warning"):
            # Chrome registra un "error" de consola por cada respuesta 4xx/5xx;
            # esas respuestas ya se validan aparte en on_response.
            if msg.text.startswith("Failed to load resource:"):
                return
            CONSOLE.append(f"[{label}] {msg.type}: {msg.text}")

    def on_response(resp):
        if resp.status >= 400:
            try:
                body = resp.text()[:220]
            except Exception as exc:
                body = f"<{exc}>"
            line = f"{resp.status} {resp.request.method} {resp.url} :: {body}"
            (EXPECTED_NET if resp.status in (401, 422) else BAD_NET).append(f"[{label}] {line}")

    page.on("console", on_console)
    page.on("pageerror", lambda exc: CONSOLE.append(f"[{label}] PAGEERROR: {exc}"))
    page.on("response", on_response)


def new_ctx(browser, label, viewport=None, **extra):
    ctx = browser.new_context(
        viewport=viewport or {"width": 1440, "height": 960},
        locale="es-VE",
        timezone_id="America/Caracas",
        **extra,
    )
    return ctx


def ws_ready(page, timeout=8.0):
    wait_until(lambda: page.evaluate("() => typeof state !== 'undefined' && state.wsConnected === true"), timeout=timeout, desc="websocket conectado")


def demo_login(page):
    page.goto(BASE, wait_until="domcontentloaded")
    page.wait_for_selector("#auth-screen:not([hidden])", timeout=10000)
    page.locator("#demo-login").click()
    page.wait_for_selector("#app:not([hidden])", timeout=10000)
    ws_ready(page)


def form_login(page, email, password):
    page.wait_for_selector("#auth-screen:not([hidden])", timeout=10000)
    page.fill("#login-email", email)
    page.fill("#login-password", password)
    page.locator("#login-submit").click()


def api_get(page, path):
    return page.evaluate("(p) => fetch(p, {credentials: 'same-origin'}).then(r => r.json())", path)


def browser_local_slot(minutes_ahead: int, duration_minutes: int = 15):
    """Devuelve date/start/end locales del navegador para dentro de N minutos (redondeado al minuto)."""
    return_val = None
    return return_val


def main():
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=CHROME, headless=True)
        try:
            run(browser)
        finally:
            browser.close()

    print("\n================ RESUMEN ================")
    passed = sum(1 for _, ok, _ in RESULTS if ok)
    failed = [item for item in RESULTS if not item[1]]
    print(f"Checks: {passed}/{len(RESULTS)} OK, {len(failed)} fallidos")
    for name, _, detail in failed:
        print(f"  FALLO: {name} :: {detail}")
    print("Respuestas 4xx esperadas (401 inicial / negativos):", len(EXPECTED_NET))
    for line in EXPECTED_NET:
        print("  esperado:", line)
    print("Respuestas 4xx/5xx inesperadas:", len(BAD_NET))
    for line in BAD_NET:
        print("  INESPERADO:", line)
    print("Consola (errores/warnings):", len(CONSOLE))
    for line in CONSOLE:
        print("  CONSOLA:", line)
    if failed or BAD_NET or CONSOLE:
        sys.exit(1)


def run(browser):
    # ------------------------------------------------------------------
    # 1. Ana (demo) y Luis (formulario) en contextos separados
    # ------------------------------------------------------------------
    print("\n== 1. Acceso y presencia ==")
    ana_ctx = new_ctx(browser, "ana")
    ana_ctx.add_init_script(NOTIF_WRAPPER)
    ana_ctx.grant_permissions(["notifications"], origin=BASE)
    ana = ana_ctx.new_page()
    attach(ana, "ana")
    demo_login(ana)
    wait_until(lambda: ana.locator(".conv-item").count() == 3, desc="3 conversaciones de Ana")
    check("Ana: login demo entra a la app", ana.locator("#app").is_visible())
    check("Ana: 3 conversaciones sembradas", ana.locator(".conv-item").count() == 3)
    check("Ana: se abre el chat de Sofía", ana.locator("#chat-title").inner_text() == "Sofía Ramírez", ana.locator("#chat-title").inner_text())
    check("Ana: WebSocket conectado", ana.evaluate("() => state.wsConnected") is True)
    check("Ana: hora local en America/Caracas", ana.evaluate("() => Intl.DateTimeFormat().resolvedOptions().timeZone") == "America/Caracas")
    check("Ana: sin banner de desconexión", not ana.locator("#connection-banner").is_visible())

    luis_ctx = new_ctx(browser, "luis")
    luis = luis_ctx.new_page()
    attach(luis, "luis")
    luis.goto(BASE, wait_until="domcontentloaded")
    luis.wait_for_selector("#auth-screen:not([hidden])", timeout=10000)
    form_login(luis, "luis@nexo.app", "demo1234")
    luis.wait_for_selector("#app:not([hidden])", timeout=10000)
    ws_ready(luis)
    wait_until(lambda: luis.locator(".conv-item").count() == 2, desc="2 conversaciones de Luis")
    wait_until(lambda: luis.locator("#chat-title").inner_text() == "Ana Torres", desc="chat de Ana abierto en Luis")
    check("Luis: login por formulario", luis.locator("#app").is_visible())
    wait_until(lambda: "En línea" in luis.locator("#chat-subtitle").inner_text(), desc="Luis ve a Ana en línea")
    check("Luis ve a Ana en línea (presencia WS)", "En línea" in luis.locator("#chat-subtitle").inner_text(), luis.locator("#chat-subtitle").inner_text())

    ana.locator(".conv-item", has_text="Luis Gómez").click()
    wait_until(lambda: ana.locator("#chat-title").inner_text() == "Luis Gómez", desc="Ana abre chat de Luis")
    wait_until(lambda: "En línea" in ana.locator("#chat-subtitle").inner_text(), desc="Ana ve a Luis en línea")
    check("Ana ve a Luis en línea (presencia WS)", True)

    # ------------------------------------------------------------------
    # 2. Typing + mensaje en tiempo real + acuse de lectura
    # ------------------------------------------------------------------
    print("\n== 2. Mensajería en tiempo real ==")
    luis.locator("#message-input").click()
    luis.locator("#message-input").type("¿Nos vemos a las 5?", delay=25)
    wait_until(lambda: "Luis Gómez está escribiendo" in ana.locator("#chat-subtitle").inner_text(), timeout=4, desc="indicador de escritura en Ana")
    check("Ana ve «Luis Gómez está escribiendo…»", "Luis Gómez está escribiendo" in ana.locator("#chat-subtitle").inner_text(), ana.locator("#chat-subtitle").inner_text())
    luis.locator("#message-input").press("Enter")
    wait_until(lambda: ana.locator(".message-row .bubble.theirs", has_text="¿Nos vemos a las 5?").count() >= 1, timeout=4, desc="mensaje entrante en Ana")
    check("Mensaje de Luis llega a Ana sin recargar (WS)", True)
    check("Luis ve su propio mensaje", luis.locator(".message-row.mine", has_text="¿Nos vemos a las 5?").count() >= 1)
    wait_until(lambda: luis.locator(".message-row.mine .check-icon.read").count() >= 1, timeout=5, desc="acuse de lectura en Luis")
    check("Acuse de lectura (doble check) llega a Luis", luis.locator(".message-row.mine .check-icon.read").count() >= 1)
    check("Typing se limpia al llegar el mensaje", "escribiendo" not in ana.locator("#chat-subtitle").inner_text(), ana.locator("#chat-subtitle").inner_text())

    # ------------------------------------------------------------------
    # 3. No leídos mientras Ana está en Agenda
    # ------------------------------------------------------------------
    print("\n== 3. No leídos ==")
    ana.locator('.rail-btn[data-view="agenda"]').click()
    ana.wait_for_selector("#view-agenda:not([hidden])", timeout=4000)
    luis.locator("#message-input").fill("¿Confirmas la hora?")
    luis.locator("#send-btn").click()
    wait_until(lambda: ana.locator('.conv-item', has_text="Luis Gómez").locator(".unread-badge").count() == 1, timeout=4, desc="badge de no leído en Ana")
    check("Badge de no leído en la conversación de Luis", ana.locator('.conv-item', has_text="Luis Gómez").locator(".unread-badge").inner_text() == "1")
    # 1 mensaje sin leer + 1 notificación sembrada sin leer = (2)
    check("Título de pestaña suma mensajes y avisos sin leer", ana.title().startswith("(2) "), ana.title())
    ana.screenshot(path=str(OUT / "05-no-leidos.png"))

    ana.locator('.rail-btn[data-view="chats"]').click()
    ana.wait_for_selector("#view-chats:not([hidden])", timeout=4000)
    ana.locator('.conv-item', has_text="Luis Gómez").click()
    wait_until(lambda: ana.locator('.conv-item', has_text="Luis Gómez").locator(".unread-badge").count() == 0, timeout=4, desc="badge limpio al abrir")
    check("Al abrir la conversación desaparece el no leído", ana.locator('.conv-item', has_text="Luis Gómez").locator(".unread-badge").count() == 0)
    wait_until(lambda: luis.locator(".message-row.mine", has_text="¿Confirmas la hora?").locator(".check-icon.read").count() == 1, timeout=5, desc="doble check del segundo mensaje")
    check("Segundo mensaje también queda leído en Luis", True)

    # ------------------------------------------------------------------
    # 4. Grupo nuevo desde la UI + broadcast a Luis
    # ------------------------------------------------------------------
    print("\n== 4. Grupo nuevo ==")
    ana.locator("#new-chat-btn").click()
    ana.wait_for_selector("#new-chat-title", timeout=4000)
    check("Modal de nueva conversación con 2 personas", ana.locator("#user-picker .user-option").count() == 2, ana.locator("#user-picker .user-option").count())
    ana.locator(".user-option", has_text="Luis Gómez").click()
    ana.locator(".user-option", has_text="Sofía Ramírez").click()
    ana.wait_for_selector("#group-name-wrap:not([hidden])", timeout=3000)
    ana.fill("#group-name-input", "Cena del viernes")
    check("Botón de grupo habilitado", ana.locator("#create-conversation-btn").inner_text().strip() == "Crear grupo (2)", ana.locator("#create-conversation-btn").inner_text())
    ana.locator("#create-conversation-btn").click()
    wait_until(lambda: ana.locator("#chat-title").inner_text() == "Cena del viernes", timeout=6, desc="grupo abierto en Ana")
    check("Ana crea y abre el grupo «Cena del viernes»", True)
    wait_until(lambda: ana.locator(".conv-item", has_text="Cena del viernes").count() == 1, desc="grupo en la lista de Ana")
    wait_until(lambda: "miembros" in ana.locator("#chat-subtitle").inner_text(), desc="subtítulo de grupo")
    check("Subtítulo del grupo: 3 miembros · 2 en línea", "3 miembros" in ana.locator("#chat-subtitle").inner_text() and "2 en línea" in ana.locator("#chat-subtitle").inner_text(), ana.locator("#chat-subtitle").inner_text())
    wait_until(lambda: luis.locator(".conv-item", has_text="Cena del viernes").count() == 1, timeout=5, desc="grupo llega a Luis por WS")
    check("Luis recibe el grupo nuevo sin recargar (conversation.created)", True)

    ana.locator("#message-input").fill("¿Reservamos para las 8?")
    ana.locator("#send-btn").click()
    wait_until(lambda: ana.locator(".message-row.mine", has_text="¿Reservamos para las 8?").count() == 1, desc="mensaje propio en grupo")
    wait_until(lambda: luis.locator('.conv-item', has_text="Cena del viernes").locator(".unread-badge").count() == 1, timeout=5, desc="no leído del grupo en Luis")
    check("Mensaje del grupo genera no leído en Luis", luis.locator('.conv-item', has_text="Cena del viernes").locator(".unread-badge").inner_text() == "1")
    luis.locator('.conv-item', has_text="Cena del viernes").click()
    wait_until(lambda: luis.locator("#chat-title").inner_text() == "Cena del viernes", desc="Luis abre el grupo")
    wait_until(lambda: luis.locator(".message-author", has_text="Ana Torres").count() >= 1, desc="autor del mensaje en grupo")
    check("Luis ve el mensaje grupal con autor", luis.locator(".bubble.theirs", has_text="¿Reservamos para las 8?").count() >= 1)
    # En grupos el doble check exige que TODOS los demás miembros hayan leído;
    # Sofía está desconectada, así que el mensaje de Ana sigue con un solo check.
    wait_until(lambda: luis.locator(".conv-item", has_text="Cena del viernes").locator(".unread-badge").count() == 0, timeout=4, desc="no leído del grupo limpio en Luis")
    ana.wait_for_timeout(600)
    check("Grupo: sin doble check mientras Sofía no lo lea", luis.locator(".message-row .check-icon.read").count() == 0, luis.locator(".message-row .check-icon").count())
    ana.screenshot(path=str(OUT / "04-grupo.png"))

    # ------------------------------------------------------------------
    # 5. Cita + recordatorio (toast, campana, panel)
    # ------------------------------------------------------------------
    print("\n== 5. Agenda y recordatorios ==")
    ana.locator('.rail-btn[data-view="agenda"]').click()
    ana.wait_for_selector("#view-agenda:not([hidden])", timeout=4000)
    wait_until(lambda: ana.locator(".appt-card").count() >= 2, desc="citas de hoy visibles")
    check("Agenda: tarjetas de citas de hoy", ana.locator(".appt-card").count() >= 2, ana.locator(".appt-card").count())
    unread_before = api_get(ana, "/api/notifications")["unread_count"]
    check("Notificaciones sin leer iniciales (seed)", unread_before == 1, unread_before)
    check("Campana muestra 1 sin leer", ana.locator("#agenda-bell-btn .bell-badge").inner_text() == "1", ana.locator("#agenda-bell-btn .bell-badge").inner_text())

    ana.locator("#new-appt-btn").click()
    ana.wait_for_selector("#appointment-form", timeout=4000)
    slot = ana.evaluate("""() => {
        const fmt = (d) => `${d.getFullYear()}-${String(d.getMonth()+1).padStart(2,'0')}-${String(d.getDate()).padStart(2,'0')}`;
        const t = (d) => `${String(d.getHours()).padStart(2,'0')}:${String(d.getMinutes()).padStart(2,'0')}`;
        const s = new Date(Date.now() + 2 * 60000); s.setSeconds(0, 0);
        const e = new Date(s.getTime() + 20 * 60000);
        return { date: fmt(s), start: t(s), end: t(e), startIso: s.toISOString(), endIso: e.toISOString() };
    }""")
    if slot["date"] != ana.evaluate("() => new Date().toLocaleDateString('sv-SE')"):
        print("  (cerca de medianoche: la cita cae en el día siguiente)", slot)
    ana.fill("#appt-title", "Prueba E2E recordatorio")
    ana.fill("#appt-date", slot["date"])
    ana.fill("#appt-start", slot["start"])
    ana.fill("#appt-end", slot["end"])
    ana.select_option("#appt-reminder", "5")
    ana.fill("#appt-location", "Sala E2E")
    ana.fill("#appt-description", "Cita creada por la prueba automática.")
    ana.locator("#appt-submit").click()
    wait_until(lambda: ana.locator("#appointment-form").count() == 0, timeout=5, desc="modal de cita cerrado")
    wait_until(lambda: ana.locator(".appt-card", has_text="Prueba E2E recordatorio").count() == 1, timeout=5, desc="tarjeta de cita nueva")
    check("Cita creada desde la UI y visible en la agenda", ana.locator(".appt-card", has_text="Prueba E2E recordatorio").count() == 1)

    wait_until(lambda: any("Recordatorio de cita" in t for t in ana.locator(".toast-title").all_inner_texts()), timeout=10, desc="toast de recordatorio")
    toast_text = " | ".join(ana.locator(".toast").all_inner_texts())
    check("Toast de recordatorio llega por WS", "Recordatorio de cita" in toast_text, toast_text)
    check("Toast menciona la cita", "Prueba E2E recordatorio" in toast_text, toast_text)
    check("Toast indica que comienza en X min", "comienza en" in toast_text, toast_text)
    wait_until(lambda: ana.locator("#agenda-bell-btn .bell-badge").inner_text() == "2", timeout=4, desc="campana en 2")
    check("Campana sube a 2 sin leer", ana.locator("#agenda-bell-btn .bell-badge").inner_text() == "2", ana.locator("#agenda-bell-btn .bell-badge").inner_text())
    check("Título de pestaña pasa a (2)", ana.title().startswith("(2) "), ana.title())

    # Comprobar en SQLite que el recordatorio quedó marcado como gestionado
    conn = sqlite3.connect(str(DB))
    conn.row_factory = sqlite3.Row
    row = conn.execute("SELECT * FROM appointments WHERE title = ?", ("Prueba E2E recordatorio",)).fetchone()
    check("BD: cita guardada en UTC", row is not None and row["starts_at"].endswith("Z"), dict(row) if row else None)
    check("BD: reminder_handled_at marcado (sin duplicados)", row is not None and row["reminder_handled_at"] is not None)
    notif_row = conn.execute("SELECT * FROM notifications WHERE appointment_id = ?", (row["id"],)).fetchone()
    check("BD: notificación creada y sin leer", notif_row is not None and notif_row["read_at"] is None)
    check("BD: texto con hora local de Caracas", notif_row is not None and "comienza en" in notif_row["body"], notif_row["body"] if notif_row else None)
    conn.close()
    ana.screenshot(path=str(OUT / "06-recordatorio.png"))

    # ------------------------------------------------------------------
    # 6. Notificación del navegador con la pestaña en segundo plano
    # ------------------------------------------------------------------
    print("\n== 6. Notificación del navegador ==")
    # En headless, abrir otra pestaña no oculta la primera; simulamos que Ana
    # cambió de pestaña (visibilityState hidden y sin foco) para ejercitar
    # exactamente la misma rama de notifyBrowser que usa un Chrome real.
    ana.evaluate("""() => {
        Object.defineProperty(document, 'visibilityState', { configurable: true, get: () => 'hidden' });
        document.hasFocus = () => false;
    }""")
    check("Simulación: pestaña de Ana en segundo plano", ana.evaluate("() => [document.visibilityState, document.hasFocus()]") == ["hidden", False])
    created = ana.evaluate("""(slot) => {
        const s = new Date(Date.now() + 2 * 60000); s.setSeconds(0, 0);
        const e = new Date(s.getTime() + 20 * 60000);
        return fetch('/api/appointments', {
            method: 'POST', credentials: 'same-origin', headers: {'Content-Type': 'application/json'},
            body: JSON.stringify({ title: 'Prueba E2E navegador', description: '', location: '',
                starts_at: s.toISOString(), ends_at: e.toISOString(), reminder_minutes: 5 })
        }).then(r => r.json());
    }""", slot)
    browser_appt = created.get("appointment", {})
    check("Cita creada en segundo plano vía API", bool(browser_appt.get("id")), created)
    try:
        wait_until(lambda: ana.evaluate("() => window.__browserNotifs.length") >= 1, timeout=10, desc="Notification del navegador")
        notifs = ana.evaluate("() => window.__browserNotifs")
        check("Notificación del navegador disparada en segundo plano", any("Prueba E2E navegador" in n.get("body", "") for n in notifs), notifs)
        check("Notificación del navegador con título correcto", any(n.get("title") == "Recordatorio de cita" for n in notifs), notifs)
        check("Aviso interno (toast) también aparece en segundo plano", any("Prueba E2E navegador" in t for t in ana.locator(".toast").all_inner_texts()), ana.locator(".toast").all_inner_texts())
    except AssertionError as exc:
        check("Notificación del navegador disparada en segundo plano", False, str(exc))
    ana.evaluate("() => { delete document.visibilityState; delete document.hasFocus; }")
    check("Pestaña de Ana vuelve a primer plano", ana.evaluate("() => [document.visibilityState, document.hasFocus()]") == ["visible", True])

    # ------------------------------------------------------------------
    # 7. Panel de notificaciones: leer una y marcar todas
    # ------------------------------------------------------------------
    print("\n== 7. Panel de notificaciones ==")
    ana.locator("#agenda-bell-btn").click()
    ana.wait_for_selector("#notif-panel:not([hidden])", timeout=3000)
    items = ana.locator("#notif-list .notif-item")
    check("Panel con 3 notificaciones", items.count() == 3, items.count())
    check("La más reciente es la cita de prueba", "Prueba E2E navegador" in items.first.inner_text(), items.first.inner_text())
    check("Notificaciones nuevas marcadas como no leídas", items.first.get_attribute("class").find("unread") >= 0)
    ana.screenshot(path=str(OUT / "07-notificaciones.png"))
    items.first.click()
    wait_until(lambda: ana.locator("#notif-panel").is_hidden(), timeout=3000, desc="panel se cierra al abrir aviso")
    check("Al pulsar un aviso se abre la Agenda", ana.locator("#view-agenda").is_visible())
    wait_until(lambda: ana.locator("#agenda-bell-btn .bell-badge").inner_text() == "2", timeout=4, desc="badge baja a 2")
    check("Badge baja a 2 tras leer un aviso", ana.locator("#agenda-bell-btn .bell-badge").inner_text() == "2", ana.locator("#agenda-bell-btn .bell-badge").inner_text())

    ana.locator("#agenda-bell-btn").click()
    ana.wait_for_selector("#notif-panel:not([hidden])", timeout=3000)
    wait_until(lambda: not ana.locator("#notif-read-all").is_disabled(), desc="botón marcar todas activo")
    ana.locator("#notif-read-all").click()
    wait_until(lambda: ana.locator("#agenda-bell-btn .bell-badge").is_hidden(), timeout=4, desc="badge oculto tras marcar todas")
    check("«Marcar todas» limpia la campana", ana.locator("#agenda-bell-btn .bell-badge").is_hidden())
    after_read = api_get(ana, "/api/notifications")
    check("API: 0 notificaciones sin leer", after_read["unread_count"] == 0, after_read["unread_count"])
    check("API: todas las notificaciones tienen read_at", all(n["read_at"] for n in after_read["notifications"]))
    ana.keyboard.press("Escape")
    wait_until(lambda: ana.locator("#notif-panel").is_hidden(), timeout=3000, desc="Escape cierra panel")
    check("Escape cierra el panel de notificaciones", True)
    check("Título de pestaña vuelve a la normalidad", not ana.title().startswith("("), ana.title())
    ana.screenshot(path=str(OUT / "08-agenda-final.png"))

    # ------------------------------------------------------------------
    # 8. Editar y eliminar cita
    # ------------------------------------------------------------------
    print("\n== 8. Editar y eliminar cita ==")
    card = ana.locator(".appt-card", has_text="Prueba E2E recordatorio")
    card.locator("[data-edit-appt]").click()
    ana.wait_for_selector("#appointment-form", timeout=4000)
    check("Modal de edición con datos precargados", ana.input_value("#appt-title") == "Prueba E2E recordatorio" and ana.input_value("#appt-date") == slot["date"], ana.input_value("#appt-title"))
    ana.fill("#appt-title", "Prueba E2E editada")
    ana.fill("#appt-location", "Sala 9")
    ana.locator("#appt-submit").click()
    wait_until(lambda: ana.locator("#appointment-form").count() == 0, timeout=5, desc="modal de edición cerrado")
    wait_until(lambda: ana.locator(".appt-card", has_text="Prueba E2E editada").count() == 1, timeout=5, desc="tarjeta editada")
    edited_card = ana.locator(".appt-card", has_text="Prueba E2E editada")
    check("Cita editada se muestra en la agenda", edited_card.count() == 1 and "Sala 9" in edited_card.inner_text(), edited_card.inner_text())
    before_edit_notifs = api_get(ana, "/api/notifications")["notifications"]
    check("Editar solo título/ubicación no duplica el recordatorio", len([n for n in before_edit_notifs if n["appointment_id"] == row["id"]]) == 1, len(before_edit_notifs))

    edited_card.locator("[data-delete-appt]").click()
    ana.wait_for_selector("#confirm-action-btn", timeout=3000)
    check("Modal de confirmación de borrado", "¿Eliminar esta cita?" in ana.locator("#confirm-title").inner_text())
    ana.locator("#confirm-action-btn").click()
    wait_until(lambda: ana.locator(".appt-card", has_text="Prueba E2E editada").count() == 0, timeout=5, desc="tarjeta eliminada")
    check("Cita eliminada de la agenda", ana.locator(".appt-card", has_text="Prueba E2E editada").count() == 0)
    remaining = api_get(ana, "/api/appointments")["appointments"]
    check("API: cita eliminada de la base", all(a["id"] != row["id"] for a in remaining), [a["title"] for a in remaining])

    if browser_appt.get("id"):
        ana.evaluate("(id) => fetch(`/api/appointments/${id}`, {method: 'DELETE', credentials: 'same-origin'})", browser_appt["id"])
        remaining2 = api_get(ana, "/api/appointments")["appointments"]
        check("Limpieza: cita de notificación del navegador eliminada", all(a["id"] != browser_appt["id"] for a in remaining2))

    # ------------------------------------------------------------------
    # 9. Registro, logout, error de login y login con la cuenta nueva
    # ------------------------------------------------------------------
    print("\n== 9. Registro y sesión ==")
    nueva_ctx = new_ctx(browser, "carla")
    nueva = nueva_ctx.new_page()
    attach(nueva, "carla")
    nueva.goto(BASE, wait_until="domcontentloaded")
    nueva.wait_for_selector("#auth-screen:not([hidden])", timeout=10000)
    nueva.locator('.auth-tab[data-auth-mode="register"]').click()
    nueva.wait_for_selector("#register-form:not([hidden])", timeout=3000)
    nueva.fill("#register-name", "Carla Prueba")
    nueva.fill("#register-email", "carla.e2e@nexo.app")
    nueva.fill("#register-password", "claveSegura1")
    nueva.fill("#register-confirm", "claveSegura2")
    nueva.locator("#register-submit").click()
    check("Registro: valida contraseñas distintas", "no coinciden" in nueva.locator("#auth-error").inner_text(), nueva.locator("#auth-error").inner_text())
    nueva.fill("#register-confirm", "claveSegura1")
    nueva.locator("#register-submit").click()
    nueva.wait_for_selector("#app:not([hidden])", timeout=10000)
    ws_ready(nueva)
    check("Registro: crea cuenta y entra", nueva.locator("#app").is_visible())
    me = api_get(nueva, "/api/auth/me")["user"]
    check("Registro: guarda zona horaria detectada", me["timezone"] == "America/Caracas", me.get("timezone"))
    wait_until(lambda: nueva.locator(".chat-list-empty").count() == 1, timeout=4, desc="estado vacío de conversaciones")
    check("Cuenta nueva: estado vacío de conversaciones", nueva.locator(".chat-list-empty").is_visible())
    check("Cuenta nueva: sin citas hoy", "Hoy no tienes citas" in nueva.locator("#today-card-title").inner_text(), nueva.locator("#today-card-title").inner_text())
    nueva.screenshot(path=str(OUT / "09-cuenta-nueva.png"))
    nueva.locator("#logout-btn").click()
    nueva.wait_for_selector("#auth-screen:not([hidden])", timeout=5000)
    check("Logout vuelve a la pantalla de acceso", nueva.locator("#auth-screen").is_visible() and nueva.locator("#app").is_hidden())
    form_login(nueva, "carla.e2e@nexo.app", "malaClave99")
    nueva.wait_for_selector("#auth-error:not([hidden])", timeout=5000)
    check("Login con contraseña incorrecta muestra error", "incorrectos" in nueva.locator("#auth-error").inner_text(), nueva.locator("#auth-error").inner_text())
    form_login(nueva, "carla.e2e@nexo.app", "claveSegura1")
    nueva.wait_for_selector("#app:not([hidden])", timeout=8000)
    ws_ready(nueva)
    check("Login por formulario con la cuenta nueva", api_get(nueva, "/api/auth/me")["user"]["email"] == "carla.e2e@nexo.app")
    nueva_ctx.close()

    # ------------------------------------------------------------------
    # 10. Vista móvil
    # ------------------------------------------------------------------
    print("\n== 10. Vista móvil ==")
    mov_ctx = new_ctx(browser, "movil", viewport={"width": 390, "height": 844}, is_mobile=True, has_touch=True, device_scale_factor=2)
    mov = mov_ctx.new_page()
    attach(mov, "movil")
    demo_login(mov)
    wait_until(lambda: mov.locator(".conv-item").count() == 4, desc="conversaciones en móvil (3 sembradas + grupo E2E)")
    check("Móvil: lista de conversaciones visible sin desbordes", mov.locator(".conv-item").first.is_visible() and mov.evaluate("() => document.documentElement.scrollWidth <= window.innerWidth + 1"), mov.evaluate("() => [document.documentElement.scrollWidth, window.innerWidth]"))
    mov.screenshot(path=str(OUT / "10-movil-mensajes.png"))
    mov.locator('.conv-item', has_text="Luis Gómez").click()
    wait_until(lambda: mov.locator("#view-chats.chat-open").count() == 1, timeout=4000, desc="chat abierto en móvil")
    wait_until(lambda: mov.locator("#chat-title").inner_text() == "Luis Gómez", desc="título de chat en móvil")
    check("Móvil: abrir chat muestra el panel de conversación", mov.locator("#chat-active").is_visible() and mov.locator("#chat-back").is_visible())
    check("Móvil: historial del chat presente", mov.locator(".message-row").count() >= 2, mov.locator(".message-row").count())
    mov.screenshot(path=str(OUT / "11-movil-chat.png"))
    mov.locator("#chat-back").click()
    wait_until(lambda: mov.locator("#view-chats.chat-open").count() == 0, timeout=3000, desc="volver a la lista en móvil")
    check("Móvil: botón volver regresa a la lista", mov.locator(".conv-item").first.is_visible())

    luis.locator('.conv-item', has_text="Ana Torres").click()
    wait_until(lambda: luis.locator("#chat-title").inner_text() == "Ana Torres", desc="Luis reabre chat con Ana")
    luis.locator("#message-input").fill("¿Sigo por ahí?")
    luis.locator("#send-btn").click()
    wait_until(lambda: mov.locator('.conv-item', has_text="Luis Gómez").locator(".unread-badge").count() == 1, timeout=5, desc="no leído en móvil con la lista visible")
    check("Móvil: mensaje con la lista visible genera no leído", mov.locator('.conv-item', has_text="Luis Gómez").locator(".unread-badge").inner_text() == "1")
    mov.screenshot(path=str(OUT / "10b-movil-no-leido.png"))
    mov.locator('.conv-item', has_text="Luis Gómez").click()
    wait_until(lambda: mov.locator("#chat-title").inner_text() == "Luis Gómez", desc="reabrir chat en móvil")
    wait_until(lambda: mov.locator(".message-row .bubble.theirs", has_text="¿Sigo por ahí?").count() == 1, timeout=4, desc="mensaje nuevo visible en móvil")
    wait_until(lambda: mov.locator('.conv-item', has_text="Luis Gómez").locator(".unread-badge").count() == 0, timeout=4, desc="no leído limpio en móvil")
    check("Móvil: al abrir el chat se limpia el no leído", mov.locator('.conv-item', has_text="Luis Gómez").locator(".unread-badge").count() == 0)
    wait_until(lambda: luis.locator(".message-row.mine", has_text="¿Sigo por ahí?").locator(".check-icon.read").count() == 1, timeout=5, desc="leído en móvil")
    check("Móvil: acuse de lectura llega a Luis", True)
    mov.locator("#chat-back").click()
    wait_until(lambda: mov.locator("#view-chats.chat-open").count() == 0, timeout=3000, desc="volver a la lista tras el chat móvil")

    mov.locator('.rail-btn[data-view="agenda"]').click()
    mov.wait_for_selector("#view-agenda:not([hidden])", timeout=4000)
    wait_until(lambda: mov.locator(".appt-card").count() >= 1, desc="citas visibles en móvil")
    check("Móvil: agenda visible sin desbordes", mov.locator(".calendar-card").is_visible() and mov.evaluate("() => document.documentElement.scrollWidth <= window.innerWidth + 1"), mov.evaluate("() => [document.documentElement.scrollWidth, window.innerWidth]"))
    mov.screenshot(path=str(OUT / "12-movil-agenda.png"), full_page=True)
    mov_ctx.close()

    ana_ctx.close()
    luis_ctx.close()


if __name__ == "__main__":
    main()
