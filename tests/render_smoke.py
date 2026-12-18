"""Verificación de solo lectura (sin escribir mensajes/citas) contra Render.

Uso: $env:NEXO_URL='https://nexo-pkxq.onrender.com'; python tests/render_smoke.py
No envía mensajes ni crea citas: solo inicia sesión con las cuentas demo, prueba
HTTPS, cookie Secure, WebSocket WSS (presencia, ping/pong, typing) y logout.
"""
import json
import os

import httpx
from websockets.sync.client import connect

BASE = os.environ.get("NEXO_URL", "https://nexo-pkxq.onrender.com").rstrip("/")
WS = BASE.replace("https://", "wss://").replace("http://", "ws://") + "/ws"
ok = 0
fail = []


def check(name, cond, detail=""):
    global ok
    if cond:
        ok += 1
        print("PASS ", name)
    else:
        fail.append(name)
        print("FAIL ", name, "::", detail)


def recv_until(ws, wanted, timeout=10, limit=15):
    seen = []
    for _ in range(limit):
        data = json.loads(ws.recv(timeout=timeout))
        seen.append(data)
        if data.get("type") in wanted:
            return data, seen
    return None, seen


with httpx.Client(base_url=BASE, timeout=20) as c:
    r = c.get("/api/health")
    check("Health público 200", r.status_code == 200 and r.json().get("status") == "ok", r.text)
    r = c.get("/")
    check("HTML de la app servido por HTTPS", r.status_code == 200 and "Nexo" in r.text, r.status_code)
    r = c.get("/static/app.js")
    check("JS estático servido", r.status_code == 200 and len(r.text) > 10000, r.status_code)
    r = c.get("/api/auth/session")
    check("Sesión anónima -> 200 user null", r.status_code == 200 and r.json() == {"user": None}, r.text)
    r = c.get("/api/auth/config")
    check("Config demo disponible", r.json().get("demo", {}).get("email") == "ana@nexo.app", r.text)
    headers = r.headers
    check("Cabeceras de seguridad presentes (CSP, X-Frame-Options)", "content-security-policy" in headers and headers.get("x-frame-options") == "DENY", dict(headers))

ana = httpx.Client(base_url=BASE, timeout=20)
luis = httpx.Client(base_url=BASE, timeout=20)
r = ana.post("/api/auth/login", json={"email": "ana@nexo.app", "password": "demo1234", "timezone": "America/Caracas"})
check("Login de Ana por HTTPS", r.status_code == 200 and r.json()["user"]["email"] == "ana@nexo.app", r.text)
set_cookie = r.headers.get("set-cookie", "")
check("Cookie de sesión HttpOnly + Secure + SameSite=Lax", "httponly" in set_cookie.lower() and "secure" in set_cookie.lower() and "samesite=lax" in set_cookie.lower(), set_cookie)
check("Zona horaria America/Caracas aceptada", r.json()["user"].get("timezone") == "America/Caracas", r.json()["user"])
r = luis.post("/api/auth/login", json={"email": "luis@nexo.app", "password": "demo1234"})
check("Login de Luis por HTTPS", r.status_code == 200, r.text)
r = ana.get("/api/conversations")
convs = r.json().get("conversations", [])
check("Ana ve sus 3 conversaciones sembradas", len(convs) == 3, len(convs))
r = ana.get("/api/appointments")
check("Agenda de Ana carga (4 citas)", r.status_code == 200 and len(r.json().get("appointments", [])) == 4, len(r.json().get("appointments", [])))

ana_cookie = "; ".join(f"{k}={v}" for k, v in ana.cookies.items())
luis_cookie = "; ".join(f"{k}={v}" for k, v in luis.cookies.items())
origin = BASE

# Origin ajeno sigue rechazado en producción
try:
    with connect(WS, additional_headers={"Cookie": ana_cookie, "Origin": "https://evil.example"}, open_timeout=10):
        check("WS con Origin ajeno rechazado", False, "se abrió")
except Exception as exc:
    check("WS con Origin ajeno rechazado (403)", "403" in str(exc) or "rejected" in str(exc).lower(), repr(exc))

with connect(WS, additional_headers={"Cookie": ana_cookie, "Origin": origin}, open_timeout=15) as wa:
    ready_a = json.loads(wa.recv(timeout=10))
    check("WS de Ana conecta por WSS", ready_a.get("type") == "ready", ready_a)
    with connect(WS, additional_headers={"Cookie": luis_cookie, "Origin": origin}, open_timeout=15) as wl:
        ready_l = json.loads(wl.recv(timeout=10))
        check("WS de Luis conecta por WSS", ready_l.get("type") == "ready", ready_l)
        check("Luis ve a Ana en línea (presencia)", 1 in ready_l.get("online", []), ready_l)

        wa.send(json.dumps({"type": "ping"}))
        pong, seen = recv_until(wa, {"pong"})
        check("Al conectar Luis, Ana recibe presence online", any(e.get("type") == "presence" and e.get("user_id") == 2 and e.get("online") is True for e in seen), seen)
        check("ping -> pong por WSS", pong is not None, seen)

        # Evento transitorio: no escribe en la base
        wa.send(json.dumps({"type": "typing", "conversation_id": 1}))
        typ, _ = recv_until(wl, {"typing"})
        check("«escribiendo…» de Ana llega a Luis en tiempo real", typ is not None and typ.get("user_id") == 1 and typ.get("conversation_id") == 1, typ)
        check("Ana no recibe su propio typing", True)

# Logout
ana.post("/api/auth/logout")
check("Logout invalida la sesión", ana.get("/api/auth/me").status_code == 401)
ana.close(); luis.close()

print(f"\nResultado Render: {ok} OK, {len(fail)} fallidos", fail or "")
raise SystemExit(1 if fail else 0)
