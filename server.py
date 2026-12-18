import hashlib
import hmac
import os
import secrets
import sqlite3
import time
import requests
from flask import Flask, jsonify, make_response, request, send_from_directory

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.environ.get("DATA_DIR", BASE_DIR)
DB_PATH = os.path.join(DATA_DIR, "settok_web.db")

app = Flask(__name__, static_folder=None)

LOCK_HTML = """<!doctype html>
<html lang="ko">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
  <meta name="theme-color" content="#111214">
  <link rel="manifest" href="/manifest.json">
  <link rel="icon" href="/icon.svg" type="image/svg+xml">
  <title>셋톡 잠금</title>
  <style>
    body { margin:0; min-height:100dvh; display:grid; place-items:center; background:#F6F7F9; color:#111214; font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,sans-serif; padding:20px; }
    @media (prefers-color-scheme: dark) { body { background:#101114; color:#F4F5F7; } .card { background:#1B1D22 !important; } input { background:#262930 !important; color:#F4F5F7 !important; border-color:#353942 !important; } button { background:#F4F5F7 !important; color:#111214 !important; } }
    .card { width:100%; max-width:340px; background:#fff; border-radius:20px; padding:28px 22px; box-shadow:0 8px 28px rgb(0 0 0 / .08); text-align:center; }
    h1 { margin:0 0 8px; font-size:20px; }
    p { margin:0 0 18px; font-size:14px; color:#6B7078; line-height:1.45; }
    input { width:100%; box-sizing:border-box; padding:13px 14px; border-radius:12px; border:1px solid #D9DCE1; font-size:16px; margin-bottom:10px; }
    button { width:100%; padding:13px; border:0; border-radius:12px; background:#111214; color:#fff; font-size:15px; font-weight:600; cursor:pointer; }
    .err { color:#D9383A; font-size:13px; margin-top:10px; min-height:18px; }
  </style>
</head>
<body>
  <form class="card" id="f">
    <h1>🔒 나만의 셋톡</h1>
    <p>설정한 접근 암호를 입력하면 들어갈 수 있어요.</p>
    <input id="pin" type="password" autocomplete="current-password" placeholder="접근 암호 입력" autofocus required>
    <button type="submit">들어가기</button>
    <div class="err" id="err"></div>
  </form>
  <script>
    document.getElementById('f').addEventListener('submit', async (e) => {
      e.preventDefault();
      const err = document.getElementById('err');
      err.textContent = '';
      const res = await fetch('/api/auth', {
        method: 'POST',
        headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({pin: document.getElementById('pin').value})
      });
      if (res.ok) { location.reload(); return; }
      const data = await res.json().catch(() => ({}));
      err.textContent = data.error || '암호가 맞지 않아요.';
    });
  </script>
</body>
</html>"""


def get_access_pin():
    return os.environ.get("ACCESS_PIN", "").strip()


def expected_auth_token(pin):
    return hmac.new(pin.encode("utf-8"), b"settok-owner-auth", hashlib.sha256).hexdigest()


def is_authorized():
    pin = get_access_pin()
    if not pin:
        return True
    cookie = request.cookies.get("settok_auth", "")
    return bool(cookie) and secrets.compare_digest(cookie, expected_auth_token(pin))


@app.before_request
def require_access_pin():
    if request.path.startswith("/api/rooms") and not is_authorized():
        return jsonify(error="접근 암호가 필요해요."), 401


def get_db():
    conn = sqlite3.connect(DB_PATH, timeout=5.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    return conn


def init_db():
    with get_db() as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS rooms (
                id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                kind TEXT NOT NULL DEFAULT 'general',
                owner_key TEXT NOT NULL,
                invite_code TEXT NOT NULL,
                lead_ai TEXT DEFAULT 'claude',
                retention_days INTEGER NOT NULL DEFAULT 30,
                created_at INTEGER NOT NULL
            );
            CREATE TABLE IF NOT EXISTS messages (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                room_id TEXT NOT NULL,
                sender_id TEXT NOT NULL,
                sender_name TEXT NOT NULL,
                sender_type TEXT NOT NULL DEFAULT 'human',
                body TEXT NOT NULL,
                created_at INTEGER NOT NULL
            );
            CREATE TABLE IF NOT EXISTS room_ais (
                room_id TEXT NOT NULL,
                ai_id TEXT NOT NULL,
                ai_name TEXT NOT NULL,
                enabled INTEGER NOT NULL DEFAULT 1,
                is_lead INTEGER NOT NULL DEFAULT 0,
                api_key TEXT DEFAULT '',
                PRIMARY KEY (room_id, ai_id)
            );
            """
        )


def make_room(conn, name, kind="general"):
    room_id = secrets.token_urlsafe(6)
    owner_key = secrets.token_urlsafe(12)
    invite_code = secrets.token_urlsafe(8)
    now = int(time.time())
    conn.execute(
        "INSERT INTO rooms (id, name, kind, owner_key, invite_code, lead_ai, retention_days, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        (room_id, name, kind, owner_key, invite_code, "claude", 30, now),
    )
    default_ais = [
        (room_id, "claude", "클로드", 1, 1, ""),
        (room_id, "chatgpt", "챗GPT", 1, 0, ""),
        (room_id, "gemini", "제미나이", 1, 0, ""),
    ]
    conn.executemany(
        "INSERT INTO room_ais (room_id, ai_id, ai_name, enabled, is_lead, api_key) VALUES (?, ?, ?, ?, ?, ?)",
        default_ais,
    )
    conn.execute(
        "INSERT INTO messages (room_id, sender_id, sender_name, sender_type, body, created_at) VALUES (?, ?, ?, ?, ?, ?)",
        (
            room_id,
            "system",
            "셋톡",
            "ai",
            f"'{name}' 방이 열렸어요! 초대 링크를 공유해서 친구를 부르거나, @클로드 · @챗GPT · @제미나이 를 불러 보세요.",
            now,
        ),
    )
    return room_id, owner_key, invite_code


def serialize_room(conn, room_id, key="", invite=""):
    room = conn.execute(
        "SELECT id, name, kind, owner_key, invite_code, lead_ai, retention_days, created_at FROM rooms WHERE id = ?",
        (room_id,),
    ).fetchone()
    if not room:
        return None, False
    is_owner = bool(key and secrets.compare_digest(key, room["owner_key"]))
    is_invited = bool(invite and secrets.compare_digest(invite, room["invite_code"]))
    if not (is_owner or is_invited):
        return None, False

    cutoff = int(time.time()) - room["retention_days"] * 86400
    messages = conn.execute(
        "SELECT id, room_id, sender_id, sender_name, sender_type, body, created_at FROM messages WHERE room_id = ? AND created_at >= ? ORDER BY id ASC LIMIT 300",
        (room_id, cutoff),
    ).fetchall()
    ais = conn.execute(
        "SELECT ai_id, ai_name, enabled, is_lead, CASE WHEN api_key != '' THEN 1 ELSE 0 END AS has_key FROM room_ais WHERE room_id = ?",
        (room_id,),
    ).fetchall()

    room_dict = {
        "id": room["id"],
        "name": room["name"],
        "kind": room["kind"],
        "lead_ai": room["lead_ai"],
        "retention_days": room["retention_days"],
        "invite_code": room["invite_code"],
        "is_owner": is_owner,
    }
    return {
        "room": room_dict,
        "messages": [dict(m) for m in messages],
        "ais": [dict(a) for a in ais],
    }, True


def call_gemini(api_key, history_rows, prompt_text):
    lines = [f"{r['sender_name']}: {r['body']}" for r in history_rows[-12:]]
    lines.append(f"현재 질문: {prompt_text}")
    payload = {
        "contents": [
            {
                "parts": [
                    {
                        "text": "너는 '제미나이'라는 이름의 AI로, 사람과 여러 AI가 함께 대화하는 '셋톡' 방에 참여하고 있다. 한국어로 자연스럽고 간결하게 답해라.\n\n"
                        + "\n".join(lines)
                    }
                ]
            }
        ]
    }
    headers = {"x-goog-api-key": api_key, "Content-Type": "application/json"}
    last_exc = None
    for model in ("gemini-flash-latest", "gemini-flash-lite-latest"):
        try:
            url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
            resp = requests.post(url, headers=headers, json=payload, timeout=25)
            if resp.status_code in (429, 500, 502, 503, 504):
                last_exc = requests.HTTPError(f"{resp.status_code} for {model}", response=resp)
                continue
            resp.raise_for_status()
            return resp.json()["candidates"][0]["content"]["parts"][0]["text"].strip()
        except requests.Timeout as exc:
            last_exc = exc
            continue
    raise last_exc


def call_openai(api_key, history_rows, prompt_text):
    msgs = [
        {
            "role": "system",
            "content": "너는 '챗GPT'라는 이름의 AI로, 사람과 여러 AI가 함께 대화하는 '셋톡' 방에 참여하고 있다. 한국어로 자연스럽고 간결하게 답해라.",
        }
    ]
    for r in history_rows[-12:]:
        role = "assistant" if r["sender_id"] == "ai:chatgpt" else "user"
        msgs.append({"role": role, "content": f"{r['sender_name']}: {r['body']}"})
    msgs.append({"role": "user", "content": prompt_text})
    resp = requests.post(
        "https://api.openai.com/v1/chat/completions",
        headers={"Authorization": f"Bearer {api_key}"},
        json={"model": "gpt-4o-mini", "messages": msgs},
        timeout=12,
    )
    resp.raise_for_status()
    return resp.json()["choices"][0]["message"]["content"].strip()


def call_anthropic(api_key, history_rows, prompt_text):
    lines = [f"{r['sender_name']}: {r['body']}" for r in history_rows[-12:]]
    lines.append(prompt_text)
    resp = requests.post(
        "https://api.anthropic.com/v1/messages",
        headers={
            "x-api-key": api_key,
            "anthropic-version": "2023-06-01",
            "content-type": "application/json",
        },
        json={
            "model": "claude-3-5-haiku-latest",
            "max_tokens": 600,
            "system": "너는 '클로드'라는 이름의 AI로, 사람과 여러 AI가 함께 대화하는 '셋톡' 방에 참여하고 있다. 한국어로 자연스럽고 간결하게 답해라.",
            "messages": [{"role": "user", "content": "\n".join(lines)}],
        },
        timeout=12,
    )
    resp.raise_for_status()
    return resp.json()["content"][0]["text"].strip()


@app.get("/")
def index():
    if not is_authorized():
        return LOCK_HTML, 200, {"Content-Type": "text/html; charset=utf-8"}
    return send_from_directory(BASE_DIR, "index.html")


@app.post("/api/auth")
def auth():
    pin = get_access_pin()
    if not pin:
        return jsonify(ok=True)
    data = request.get_json(silent=True) or {}
    submitted = str(data.get("pin") or "").strip()
    if not submitted or not secrets.compare_digest(submitted, pin):
        return jsonify(error="암호가 맞지 않아요."), 401
    resp = make_response(jsonify(ok=True))
    resp.set_cookie(
        "settok_auth",
        expected_auth_token(pin),
        max_age=30 * 86400,
        httponly=True,
        samesite="Lax",
        secure=request.is_secure,
    )
    return resp


@app.get("/manifest.json")
def manifest():
    return send_from_directory(BASE_DIR, "manifest.json", mimetype="application/manifest+json")


@app.get("/icon.svg")
def icon():
    return send_from_directory(BASE_DIR, "icon.svg", mimetype="image/svg+xml")


@app.post("/api/rooms")
def create_room():
    init_db()
    data = request.get_json(silent=True) or {}
    name = (data.get("name") or "").strip()[:40] or "우리들의 셋톡방"
    kind = data.get("kind", "general")
    with get_db() as conn:
        room_id, owner_key, invite_code = make_room(conn, name, kind)
        payload, _ = serialize_room(conn, room_id, key=owner_key)
    payload["owner_key"] = owner_key
    return jsonify(payload)


@app.get("/api/rooms/<room_id>")
def get_room(room_id):
    init_db()
    key = request.args.get("k", "")
    invite = request.args.get("invite", "")
    with get_db() as conn:
        payload, ok = serialize_room(conn, room_id, key=key, invite=invite)
    if not ok:
        return jsonify(error="방을 찾을 수 없거나 접근 열쇠가 맞지 않아요."), 403
    return jsonify(payload)


@app.post("/api/rooms/<room_id>/messages")
def post_message(room_id):
    init_db()
    data = request.get_json(silent=True) or {}
    key = data.get("k", "")
    invite = data.get("invite", "")
    body = (data.get("body") or "").strip()[:4000]
    if not body:
        return jsonify(error="내용을 입력해 주세요."), 400

    with get_db() as conn:
        payload, ok = serialize_room(conn, room_id, key=key, invite=invite)
        if not ok:
            return jsonify(error="권한이 없어요."), 403

        as_ai = data.get("as_ai")
        now = int(time.time())
        if as_ai and isinstance(as_ai, dict):
            ai_id = str(as_ai.get("ai_id", "ai"))[:20]
            ai_name = str(as_ai.get("ai_name", "AI"))[:24]
            sender_id = f"ai:{ai_id}"
            sender_name = ai_name
            sender_type = "ai"
        else:
            sender_id = str(data.get("sender_id") or "guest")[:40]
            sender_name = str(data.get("sender_name") or "익명")[:24]
            sender_type = "human"

        conn.execute(
            "INSERT INTO messages (room_id, sender_id, sender_name, sender_type, body, created_at) VALUES (?, ?, ?, ?, ?, ?)",
            (room_id, sender_id, sender_name, sender_type, body, now),
        )

        if sender_type == "human":
            history = conn.execute(
                "SELECT sender_id, sender_name, body FROM messages WHERE room_id = ? ORDER BY id DESC LIMIT 15",
                (room_id,),
            ).fetchall()
            history = list(reversed(history))
            ais = conn.execute(
                "SELECT ai_id, ai_name, api_key FROM room_ais WHERE room_id = ? AND enabled = 1 AND api_key != ''",
                (room_id,),
            ).fetchall()
            for ai in ais:
                mention = f"@{ai['ai_name']}"
                if mention in body or (len(ais) == 1 and "@" not in body):
                    try:
                        reply = ""
                        if ai["ai_id"] == "gemini":
                            reply = call_gemini(ai["api_key"], history, body)
                        elif ai["ai_id"] == "chatgpt":
                            reply = call_openai(ai["api_key"], history, body)
                        elif ai["ai_id"] == "claude":
                            reply = call_anthropic(ai["api_key"], history, body)
                        if reply:
                            conn.execute(
                                "INSERT INTO messages (room_id, sender_id, sender_name, sender_type, body, created_at) VALUES (?, ?, ?, ?, ?, ?)",
                                (room_id, f"ai:{ai['ai_id']}", ai["ai_name"], "ai", reply[:4000], int(time.time())),
                            )
                    except Exception as exc:
                        conn.execute(
                            "INSERT INTO messages (room_id, sender_id, sender_name, sender_type, body, created_at) VALUES (?, ?, ?, ?, ?, ?)",
                            (
                                room_id,
                                f"ai:{ai['ai_id']}",
                                ai["ai_name"],
                                "ai",
                                f"(API 응답 오류: {str(exc)[:80]})",
                                int(time.time()),
                            ),
                        )

        payload, _ = serialize_room(conn, room_id, key=key, invite=invite)
    return jsonify(payload)


@app.post("/api/rooms/<room_id>/ai")
def update_ai(room_id):
    init_db()
    data = request.get_json(silent=True) or {}
    key = data.get("k", "")
    with get_db() as conn:
        payload, ok = serialize_room(conn, room_id, key=key)
        if not ok or not payload["room"]["is_owner"]:
            return jsonify(error="방 주인만 AI 설정을 바꿀 수 있어요."), 403
        ai_id = (data.get("ai_id") or "").strip()[:20]
        row = conn.execute(
            "SELECT ai_id, enabled, is_lead, api_key FROM room_ais WHERE room_id = ? AND ai_id = ?",
            (room_id, ai_id),
        ).fetchone()
        if not row:
            return jsonify(error="AI를 찾을 수 없어요."), 404
        enabled = int(bool(data.get("enabled", row["enabled"])))
        is_lead = int(bool(data.get("is_lead", row["is_lead"])))
        api_key = row["api_key"]
        if "api_key" in data:
            api_key = (data.get("api_key") or "").strip()
        if is_lead:
            conn.execute("UPDATE room_ais SET is_lead = 0 WHERE room_id = ?", (room_id,))
            conn.execute("UPDATE rooms SET lead_ai = ? WHERE id = ?", (ai_id, room_id))
        conn.execute(
            "UPDATE room_ais SET enabled = ?, is_lead = ?, api_key = ? WHERE room_id = ? AND ai_id = ?",
            (enabled, is_lead, api_key, room_id, ai_id),
        )
        payload, _ = serialize_room(conn, room_id, key=key)
    return jsonify(payload)


@app.delete("/api/rooms/<room_id>/messages/<int:msg_id>")
def delete_message(room_id, msg_id):
    init_db()
    key = request.args.get("k", "")
    invite = request.args.get("invite", "")
    sender_id = request.args.get("sender_id", "")
    with get_db() as conn:
        payload, ok = serialize_room(conn, room_id, key=key, invite=invite)
        if not ok:
            return jsonify(error="권한이 없어요."), 403
        msg = conn.execute(
            "SELECT sender_id FROM messages WHERE id = ? AND room_id = ?",
            (msg_id, room_id),
        ).fetchone()
        if not msg:
            return jsonify(error="메시지를 찾을 수 없어요."), 404
        if not payload["room"]["is_owner"] and msg["sender_id"] != sender_id:
            return jsonify(error="본인 메시지만 지울 수 있어요."), 403
        conn.execute("DELETE FROM messages WHERE id = ?", (msg_id,))
        payload, _ = serialize_room(conn, room_id, key=key, invite=invite)
    return jsonify(payload)


init_db()


if __name__ == "__main__":
    port = int(os.environ.get("PORT", 8080))
    app.run(host="0.0.0.0", port=port)
