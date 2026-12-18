"""Smoke test directo del protocolo WebSocket y la API.

Uso: uvicorn app.main:app --port 8011 (con NEXO_DB_PATH=data/e2e.db limpio)
     python tests/ws_smoke.py
Variable opcional: NEXO_E2E_URL (por defecto http://127.0.0.1:8011).
"""
import json
import os
import sys

import httpx
from websockets.sync.client import connect

BASE = os.environ.get("NEXO_E2E_URL", "http://127.0.0.1:8011").rstrip("/")
WS = BASE.replace("http://", "ws://").replace("https://", "wss://") + "/ws"
ok = 0
fail = []


def recv_until(ws, wanted, timeout=5, limit=10):
    """Lee eventos hasta encontrar el tipo esperado (descarta presence, etc.)."""
    seen = []
    for _ in range(limit):
        data = json.loads(ws.recv(timeout=timeout))
        seen.append(data)
        if data.get("type") in wanted:
            return data, seen
    return None, seen


def check(name, cond, detail=""):
    global ok
    if cond:
        ok += 1
        print("PASS ", name)
    else:
        fail.append(name)
        print("FAIL ", name, "::", detail)


with httpx.Client(base_url=BASE, timeout=10) as c:
    r = c.get("/api/auth/session")
    check("GET /api/auth/session sin cookie -> 200 user null", r.status_code == 200 and r.json() == {"user": None}, f"{r.status_code} {r.text}")
    r = c.get("/api/auth/me")
    check("GET /api/auth/me sin cookie -> 401", r.status_code == 401, r.status_code)
    r = c.post("/api/auth/login", json={"email": "ana@nexo.app", "password": "mala"})
    check("Login incorrecto -> 401 con mensaje en español", r.status_code == 401 and "incorrectos" in r.json()["detail"], r.text)

    # WebSocket sin sesión: el handshake se rechaza
    try:
        with connect(WS, open_timeout=5):
            check("WS sin cookie rechazado", False, "se abrió")
    except Exception as exc:
        check("WS sin cookie rechazado (403)", "403" in str(exc) or "rejected" in str(exc).lower(), repr(exc))

    # Login de Ana y Luis en clientes separados
    ana = httpx.Client(base_url=BASE, timeout=10)
    luis = httpx.Client(base_url=BASE, timeout=10)
    check("Login Ana", ana.post("/api/auth/login", json={"email": "ana@nexo.app", "password": "demo1234"}).status_code == 200)
    check("Login Luis", luis.post("/api/auth/login", json={"email": "luis@nexo.app", "password": "demo1234"}).status_code == 200)
    ana_cookie = "; ".join(f"{k}={v}" for k, v in ana.cookies.items())
    luis_cookie = "; ".join(f"{k}={v}" for k, v in luis.cookies.items())
    check("Cookie de sesión HttpOnly", "httponly" in ana.post("/api/auth/login", json={"email": "ana@nexo.app", "password": "demo1234"}).headers.get("set-cookie", "").lower())

    # WS con Origin ajeno -> rechazado
    try:
        with connect(WS, additional_headers={"Cookie": ana_cookie, "Origin": "http://evil.example"}, open_timeout=5):
            check("WS con Origin ajeno rechazado", False, "se abrió")
    except Exception as exc:
        check("WS con Origin ajeno rechazado (403)", "403" in str(exc) or "rejected" in str(exc).lower(), repr(exc))

    # Simula un proxy inverso (Render): Host interno + X-Forwarded-Host público.
    public_host = "nexo.onrender.com"
    try:
        with connect(
            WS,
            additional_headers={
                "Cookie": ana_cookie,
                "Origin": f"https://{public_host}",
                "X-Forwarded-Host": public_host,
            },
            open_timeout=5,
        ) as proxy_ws:
            ready_proxy = json.loads(proxy_ws.recv(timeout=5))
        check("WS detrás de proxy acepta el Origin del host reenviado", ready_proxy.get("type") == "ready", ready_proxy)
    except Exception as exc:
        check("WS detrás de proxy acepta el Origin del host reenviado", False, repr(exc))

    headers_ana = {"Cookie": ana_cookie, "Origin": BASE}
    headers_luis = {"Cookie": luis_cookie, "Origin": BASE}
    with connect(WS, additional_headers=headers_ana, open_timeout=5) as wa, connect(WS, additional_headers=headers_luis, open_timeout=5) as wl:
        ready_a = json.loads(wa.recv(timeout=5))
        ready_l = json.loads(wl.recv(timeout=5))
        check("ready de Ana incluye online", ready_a.get("type") == "ready" and isinstance(ready_a.get("online"), list), ready_a)
        check("ready de Luis incluye a Ana en online", 1 in ready_l.get("online", []), ready_l)

        # Ana recibe presence de Luis al conectarse este; queda en cola antes del pong.
        wa.send(json.dumps({"type": "ping"}))
        pong, seen = recv_until(wa, {"pong"})
        check("Al conectar Luis, Ana recibe presence online", any(e.get("type") == "presence" and e.get("user_id") == 2 and e.get("online") is True for e in seen), seen)
        check("ping -> pong", pong is not None and pong.get("type") == "pong", seen)

        wa.send(json.dumps({"type": "evento.invalido"}))
        err, _ = recv_until(wa, {"error"})
        check("Evento no soportado -> error en español", err is not None and "no soportado" in err.get("message", "").lower(), err)

        wa.send(json.dumps({"type": "message.send", "conversation_id": 1, "body": "PRUEBA-WS-SMOKE"}))
        ma, _ = recv_until(wa, {"message.new"})
        ml, _ = recv_until(wl, {"message.new"})
        check("message.send difunde message.new al emisor", ma is not None and ma["message"]["body"] == "PRUEBA-WS-SMOKE", ma)
        check("message.send difunde message.new al otro miembro", ml is not None and ml["message"]["sender_id"] == 1, ml)

        wa.send(json.dumps({"type": "message.send", "conversation_id": 1, "body": "   "}))
        err, _ = recv_until(wa, {"error"})
        check("Mensaje vacío por WS -> error de validación", err is not None and "vacío" in err.get("message", "").lower(), err)

        # Un miembro de otro chat (Sofía no pertenece a la conversación 1)
        sofia = httpx.Client(base_url=BASE, timeout=10)
        sofia.post("/api/auth/login", json={"email": "sofia@nexo.app", "password": "demo1234"})
        sofia_cookie = "; ".join(f"{k}={v}" for k, v in sofia.cookies.items())
        with connect(WS, additional_headers={"Cookie": sofia_cookie, "Origin": BASE}, open_timeout=5) as ws_s:
            json.loads(ws_s.recv(timeout=5))
            ws_s.send(json.dumps({"type": "message.send", "conversation_id": 1, "body": "intrusión"}))
            err = json.loads(ws_s.recv(timeout=5))
            check("No miembro no puede escribir en la conversación", err.get("type") == "error" and "no encontrada" in err.get("message", "").lower(), err)
        sofia.close()

    # Tras cerrar sesión, la cookie ya no sirve
    ana.post("/api/auth/logout")
    check("Logout invalida la sesión (me -> 401)", ana.get("/api/auth/me").status_code == 401)
    ana.close(); luis.close()

print(f"\nResultado WS/API: {ok} OK, {len(fail)} fallidos", fail or "")
sys.exit(1 if fail else 0)
