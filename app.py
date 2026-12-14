#!/usr/bin/env python3
"""Catàleg de vídeos didàctics — app local.

Servidor HTTP amb només llibreries estàndard de Python. Executa `python app.py`
i obre http://localhost:8000 al navegador.
"""

import json
import os
import re
import sqlite3
import threading
import time
import urllib.request
import urllib.error
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs, unquote

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
APP_VERSION = "11"
DATA_DIR = os.path.join(BASE_DIR, "data")
STATIC_DIR = os.path.join(BASE_DIR, "static")
DB_PATH = os.path.join(DATA_DIR, "catalog.db")
CONFIG_PATH = os.path.join(DATA_DIR, "config.json")

PROVIDERS = {
    "gemini": {
        "name": "Google Gemini (gratuït)",
        "base_url": "https://generativelanguage.googleapis.com/v1beta/openai/",
        "model": "gemini-3.8-flash",
        "key_url": "https://aistudio.google.com/apikey",
        "pace": 4.5,
    },
    "groq": {
        "name": "Groq (gratuït)",
        "base_url": "https://api.groq.com/openai/v1/",
        "model": "llama-3.3-70b-versatile",
        "key_url": "https://console.groq.com/keys",
        "pace": 2.5,
    },
    "mistral": {
        "name": "Mistral (cal pla de pagament)",
        "base_url": "https://api.mistral.ai/v1/",
        "model": "mistral-small-latest",
        "key_url": "https://console.mistral.ai/api-keys",
        "pace": 1.0,
    },
}


class ConfigError(RuntimeError):
    """Error de configuració (clau, crèdit, pla): atura el processament en lot."""


class RateLimitError(RuntimeError):
    """El servei ha arribat al límit gratuït: atura el lot deixant el vídeo pendent."""

COURSES = {
    "ciberseguretat": "Ciberseguretat",
    "ia": "Intel·ligència Artificial",
    "whatsapp": "WhatsApp",
    "tecnologia": "Tecnologia sense por",
    "altres": "Altres",
    "revisar": "Cal revisar",
}

COURSES_PROMPT = """- ciberseguretat: contrasenyes, phishing, estafes, privadesa, seguretat al mòbil i a internet
- ia: intel·ligència artificial, chatbots, eines d'IA, notícies o explicacions sobre IA
- whatsapp: trucs, novetats, privadesa o ús de WhatsApp
- tecnologia: tecnologia general per a gent gran: mòbil, ordinador, internet, apps del dia a dia, sense por de la tecnologia
- altres: interessant però no encaixa en cap curs anterior
- revisar: no hi ha prou informació per decidir"""

DB_LOCK = threading.Lock()


def now_iso():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


# ---------------------------------------------------------------- base de dades

def db():
    os.makedirs(DATA_DIR, exist_ok=True)
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    return conn


def init_db():
    with DB_LOCK, db() as conn:
        conn.execute(
            """CREATE TABLE IF NOT EXISTS videos (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                url TEXT UNIQUE NOT NULL,
                message_date TEXT,
                added_at TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'pending',
                course TEXT,
                summary TEXT,
                fitxa TEXT,
                title TEXT,
                author TEXT,
                thumb TEXT,
                used INTEGER NOT NULL DEFAULT 0,
                notes TEXT NOT NULL DEFAULT '',
                nota_original TEXT,
                updated_at TEXT
            )"""
        )
        cols = {r[1] for r in conn.execute("PRAGMA table_info(videos)")}
        if "nota_original" not in cols:
            conn.execute("ALTER TABLE videos ADD COLUMN nota_original TEXT")


# ---------------------------------------------------------------- configuració

def load_config():
    try:
        with open(CONFIG_PATH, "r", encoding="utf-8") as f:
            return json.load(f)
    except (OSError, json.JSONDecodeError):
        return {}


def save_config(cfg):
    os.makedirs(DATA_DIR, exist_ok=True)
    with open(CONFIG_PATH, "w", encoding="utf-8") as f:
        json.dump(cfg, f, ensure_ascii=False, indent=2)


def api_key():
    cfg = load_config()
    if cfg.get("provider") == "mistral" and os.environ.get("MISTRAL_API_KEY"):
        return os.environ["MISTRAL_API_KEY"]
    return cfg.get("api_key") or ""


def provider_config():
    cfg = load_config()
    pid = cfg.get("provider") if cfg.get("provider") in PROVIDERS else "mistral"
    prov = dict(PROVIDERS[pid])
    prov["id"] = pid
    prov["model"] = cfg.get("model") or prov["model"]
    prov["key"] = api_key()
    return prov


# ---------------------------------------------------------------- parser WhatsApp

TS_RE = re.compile(
    r"^\[?(\d{1,2})[/.\-](\d{1,2})[/.\-](\d{2,4}),?\s+"
    r"(\d{1,2}:\d{2}(?::\d{2})?)(?::\d{1,3})?\]?\s*[-–]?\s*(.*)$"
)
URL_RE = re.compile(r"https?://\S+", re.IGNORECASE)


def canonical_instagram(url):
    """Normalitza un link d'Instagram a la seva forma canònica, o None."""
    url = url.rstrip(".,;:!?»\")'")
    parsed = urlparse(url)
    host = parsed.netloc.lower().removeprefix("www.")
    if host not in ("instagram.com", "instagr.am", "ddinstagram.com"):
        return None
    parts = [p for p in parsed.path.split("/") if p]
    if not parts:
        return None
    if parts[0] in ("reel", "reels", "p", "tv") and len(parts) >= 2:
        kind = "reel" if parts[0].startswith("reel") else parts[0]
        return f"https://www.instagram.com/{kind}/{parts[1]}/"
    if parts[0] == "share" and len(parts) >= 3:
        return f"https://www.instagram.com/share/{parts[1]}/{parts[2]}/"
    if parts[0] == "reel" or parts[0] == "p":
        return f"https://www.instagram.com/{parts[0]}/{parts[1]}/"
    return None


def parse_whatsapp_export(text):
    """Torna una llista de (data_missatge, url) dels links d'Instagram de l'export."""
    messages = []
    current_date = None
    current_body = []
    for line in text.splitlines():
        line = line.lstrip("\u200e\u200f")
        m = TS_RE.match(line)
        if m:
            if current_date is not None:
                messages.append((current_date, "\n".join(current_body)))
            day, month, year = m.group(1), m.group(2), m.group(3)
            if len(year) == 2:
                year = "20" + year
            hour = m.group(4)
            rest = m.group(5)
            colon = rest.find(":")
            body = rest[colon + 1:].strip() if colon != -1 else rest.strip()
            current_date = f"{year.zfill(4)}-{month.zfill(2)}-{day.zfill(2)} {hour}"
            current_body = [body]
        elif current_date is not None:
            current_body.append(line)
    if current_date is not None:
        messages.append((current_date, "\n".join(current_body)))

    found = []
    seen = set()
    for date, body in messages:
        for url in URL_RE.findall(body):
            canon = canonical_instagram(url)
            if canon and canon not in seen:
                seen.add(canon)
                note = URL_RE.sub("", body)
                note = re.sub(r"\s+", " ", note).strip()
                found.append((date, canon, url, note[:300] or None))
    return found


# ---------------------------------------------------------------- metadades Instagram

def fetch_og_metadata(url, timeout=8):
    """Torna dict amb title/description/image del link, o {} si Instagram el bloqueja."""
    try:
        html = _fetch_html(url, timeout=timeout)
    except (urllib.error.URLError, OSError, ValueError):
        return {}
    meta = {}
    tags = re.findall(r"<meta\b[^>]*>", html, re.IGNORECASE)

    def pick(prop):
        for tag in tags:
            if not re.search(
                r'(?:property|name)=["\']' + re.escape(prop) + r'["\']', tag, re.IGNORECASE
            ):
                continue
            m = re.search(r'content=["\'](.*?)["\']', tag, re.IGNORECASE | re.DOTALL)
            if m and m.group(1).strip():
                return m.group(1).strip()
        return ""

    title = pick("og:title")
    desc = pick("og:description")
    image = pick("og:image")
    if not title:
        title = extract_title(html)
    for key, val in (("title", title), ("description", desc), ("image", image)):
        if val:
            meta[key] = val
    return meta


def extract_title(html):
    m = re.search(r"<title[^>]*>(.*?)</title\s*>", html, re.IGNORECASE | re.DOTALL)
    if m:
        return m.group(1).strip()
    low = html.lower()
    i = low.find("<title")
    if i == -1:
        return ""
    j = html.find(">", i)
    k = low.find("</title", j)
    if j == -1 or k == -1:
        return ""
    return html[j + 1:k].strip()


def fetch_instagram_data(url, timeout=8):
    """Metadades completes d'un vídeo: pàgina d'embed pública primer, OpenGraph de reforç.

    Torna un dict amb title/description/author/image, o {} si no s'hi arriba.
    """
    meta = {}
    try:
        html = _fetch_html(url.rstrip("/") + "/embed/captioned/", timeout=timeout)
    except (urllib.error.URLError, OSError, ValueError):
        html = ""
    if html:
        m = re.search(
            r'"edge_media_to_caption":\s*\{"edges":\s*\[\s*\{"node":\s*\{"text":'
            r'("(?:[^"\\]|\\.)*")',
            html,
        )
        caption = _json_string(m.group(1)) if m else ""
        if caption:
            meta["description"] = caption
            meta["title"] = caption[:80]
        m = re.search(r'"username":"((?:[^"\\]|\\.)*)"', html)
        if m:
            meta["author"] = _json_string(m.group(1))
        m = re.search(r'"display_url":"((?:[^"\\]|\\.)*)"', html)
        if m:
            meta["image"] = _json_string(m.group(1))
    if not meta.get("description"):
        for key, val in fetch_og_metadata(url, timeout=timeout).items():
            meta.setdefault(key, val)
    return meta


def _json_string(quoted):
    """Decodifica un string JSON/JS entre cometes ('\\n', '\\uXXXX', '\\' ...)."""
    if not quoted:
        return ""
    raw = quoted.group(1) if hasattr(quoted, "group") else quoted
    if len(raw) >= 2 and raw.startswith('"') and raw.endswith('"'):
        raw = raw[1:-1]
    try:
        return json.loads(f'"{raw}"')
    except json.JSONDecodeError:
        pass
    out = []
    i = 0
    escapes = {"n": "\n", "t": "\t", "r": "\r", "b": "\b", "f": "\f",
               '"': '"', "'": "'", "\\": "\\", "/": "/"}
    while i < len(raw):
        c = raw[i]
        if c == "\\" and i + 1 < len(raw):
            n = raw[i + 1]
            if n in escapes:
                out.append(escapes[n])
                i += 2
                continue
            if n == "u" and i + 5 < len(raw):
                try:
                    out.append(chr(int(raw[i + 2:i + 6], 16)))
                    i += 6
                    continue
                except ValueError:
                    pass
            out.append(n)
            i += 2
            continue
        out.append(c)
        i += 1
    text = "".join(out)
    try:
        text = text.encode("utf-16", "surrogatepass").decode("utf-16")
    except (UnicodeDecodeError, UnicodeEncodeError):
        pass
    return text


def _fetch_html(url, timeout=8):
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                "(KHTML, like Gecko) Chrome/124.0 Safari/537.36"
            ),
            "Accept-Language": "ca,es;q=0.9,en;q=0.8",
        },
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read(500_000).decode("utf-8", errors="replace")


# ---------------------------------------------------------------- IA de Mistral

def classify_video(meta):
    """Crida al proveïdor d'IA: classificació + resum + fitxa. Torna el dict del resultat."""
    prov = provider_config()
    if not prov["key"]:
        raise ConfigError(
            f"Falta la clau d'API de {prov['name']} (pestanya Configuració)."
        )
    info = "\n".join(f"{k}: {v}" for k, v in meta.items() if v) or "(sense informació)"
    payload = {
        "model": prov["model"],
        "temperature": 0.2,
        "response_format": {"type": "json_object"},
        "messages": [
            {
                "role": "system",
                "content": (
                    "Ets un assistent d'un professor que dona classes de tecnologia a gent gran "
                    "(tallers de ciberseguretat, IA, WhatsApp i ús de la tecnologia sense por). "
                    "Rebràs la informació pública d'un vídeo d'Instagram i l'has de classificar.\n\n"
                    "Cursos possibles:\n" + COURSES_PROMPT + "\n\n"
                    "Respon NOMÉS un JSON amb aquestes claus:\n"
                    '{"course": "una de: ciberseguretat|ia|whatsapp|tecnologia|altres|revisar", '
                    '"summary": "resum de 1-3 frases del contingut del vídeo, en català", '
                    '"fitxa": "fitxa didàctica en català: a quin moment del taller encaixa i una '
                    'activitat o pregunta per proposar a classe (3-5 frases). Si course és revisar '
                    'o altres, fitxa breu explicant què se sap del vídeo.", '
                    '"confidence": "alta|mitjana|baixa"}\n\n'
                    "IMPORTANT: només et pots basar en la informació rebuda. Si reps "
                    "'nota_del_professor' o 'notes_del_professor', són paraules del professor que "
                    "JA HA VIST el vídeo: fes-les servir com a font principal i parteix d'allí per "
                    "al resum i la fitxa, sense inventar detalls del vídeo que no constin. "
                    "Si no hi ha prou informació per saber de què tracta el vídeo, fes servir "
                    "course=revisar i no inventis contingut."
                ),
            },
            {"role": "user", "content": f"Informació del vídeo:\n{info}"},
        ],
    }
    req = urllib.request.Request(
        prov["base_url"] + "chat/completions",
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {prov['key']}",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=60) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        detail = e.read().decode("utf-8", errors="replace")[:300]
        if e.code in (401, 403) or "api key" in detail.lower() or "api_key" in detail.lower():
            raise ConfigError(
                f"La clau d'API de {prov['name']} no és vàlida (revisa la Configuració)."
            )
        if e.code == 429:
            retry = e.headers.get("Retry-After") if e.headers else None
            wait = min(float(retry), 30) if retry and retry.replace(".", "").isdigit() else 20
            time.sleep(wait)
            try:
                req2 = urllib.request.Request(
                    req.full_url, data=req.data, headers=req.headers, method="POST"
                )
                with urllib.request.urlopen(req2, timeout=60) as resp:
                    data = json.loads(resp.read().decode("utf-8"))
            except urllib.error.HTTPError as e2:
                if e2.code == 429:
                    raise RateLimitError(
                        f"{prov['name']} ha arribat al límit gratuït de peticions. "
                        "Continua més tard prenent «Tornar a processar vídeos pendents»."
                    )
                raise RuntimeError(f"Error {e2.code} de {prov['name']}.")
            except urllib.error.URLError as e2:
                raise RuntimeError(
                    f"No he pogut connectar amb {prov['name']}: {getattr(e2, 'reason', e2)}"
                )
        elif e.code == 402 or "billing" in detail or "quota" in detail.lower():
            raise ConfigError(
                f"{prov['name']} diu que el compte no té accés a l'API. Si fas servir Mistral, "
                "canvia de proveïdor (Gemini o Groq són gratuïts); si fas servir Gemini o Groq, "
                "comprova la clau a " + prov["key_url"]
            )
        else:
            raise RuntimeError(f"Error {e.code} de {prov['name']}: {detail}")
    except urllib.error.URLError as e:
        raise RuntimeError(
            f"No he pogut connectar amb {prov['name']}: {getattr(e, 'reason', e)}"
        )
    content = data["choices"][0]["message"]["content"]
    result = json.loads(content)
    course = result.get("course", "revisar")
    if course not in COURSES:
        course = "revisar"
    return {
        "course": course,
        "summary": result.get("summary", ""),
        "fitxa": result.get("fitxa", ""),
        "confidence": result.get("confidence", ""),
    }


# ---------------------------------------------------------------- servidor

class Handler(BaseHTTPRequestHandler):
    server_version = "CatalogVideos/1.0"

    def log_message(self, fmt, *args):
        pass

    def _send(self, code, body, ctype="application/json; charset=utf-8"):
        if isinstance(body, (dict, list)):
            body = json.dumps(body, ensure_ascii=False).encode("utf-8")
        elif isinstance(body, str):
            body = body.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _api(self, name):
        parsed = urlparse(self.path)
        return parsed.path == name

    def do_GET(self):
        parsed = urlparse(self.path)
        path = parsed.path
        if path == "/api/videos":
            qs = parse_qs(parsed.query)
            course = qs.get("course", [None])[0]
            q = qs.get("q", [""])[0].strip()
            self._send(200, self.list_videos(course, q))
        elif path == "/api/version":
            self._send(200, {"version": APP_VERSION})
        elif path == "/api/config":
            cfg = load_config()
            self._send(200, {
                "has_key": bool(api_key()),
                "provider": cfg.get("provider") or "mistral",
                "model": cfg.get("model") or "",
                "providers": [
                    {"id": pid, "name": p["name"], "key_url": p["key_url"]}
                    for pid, p in PROVIDERS.items()
                ],
            })
        elif path == "/api/courses":
            self._send(200, [{"id": k, "name": v} for k, v in COURSES.items()])
        elif path == "/api/stats":
            self._send(200, self.stats())
        elif path.startswith("/static/"):
            self.serve_static(path)
        elif path == "/":
            self.serve_static("/static/index.html")
        else:
            self._send(404, {"error": "No trobat"})

    def do_POST(self):
        length = int(self.headers.get("Content-Length", 0))
        raw = self.rfile.read(length) if length else b""
        self._last_body = raw
        m = re.match(r"^/api/fitxa/(\d+)$", urlparse(self.path).path)
        if m:
            self.handle_fitxa(m.group(1))
            return
        if self._api("/api/config"):
            cfg = json.loads(raw.decode("utf-8") or "{}")
            key = (cfg.get("api_key") or "").strip()
            model = (cfg.get("model") or "").strip()
            provider = cfg.get("provider") if cfg.get("provider") in PROVIDERS else None
            if not key and not model and not provider:
                self._send(400, {"error": "Res a desar"})
                return
            new = {**load_config()}
            if key:
                new["api_key"] = key
            if provider:
                new["provider"] = provider
            if model:
                new["model"] = model
            else:
                new.pop("model", None)
            save_config(new)
            self._send(200, {"ok": True, "has_key": bool(api_key())})
        elif self._api("/api/upload"):
            self.handle_upload(raw)
        elif self._api("/api/process"):
            self.handle_process()
        else:
            self._send(404, {"error": "No trobat"})

    def do_PATCH(self):
        m = re.match(r"^/api/videos/(\d+)$", urlparse(self.path).path)
        if not m:
            self._send(404, {"error": "No trobat"})
            return
        length = int(self.headers.get("Content-Length", 0))
        fields = json.loads(self.rfile.read(length).decode("utf-8") or "{}")
        allowed = {"course", "used", "notes", "summary", "fitxa"}
        updates = {k: v for k, v in fields.items() if k in allowed}
        if not updates:
            self._send(400, {"error": "Res a actualitzar"})
            return
        if "course" in updates and updates["course"] not in COURSES:
            self._send(400, {"error": "Curs desconegut"})
            return
        updates["updated_at"] = now_iso()
        with DB_LOCK, db() as conn:
            sets = ", ".join(f"{k} = ?" for k in updates)
            conn.execute(
                f"UPDATE videos SET {sets} WHERE id = ?", (*updates.values(), m.group(1))
            )
            row = conn.execute("SELECT * FROM videos WHERE id = ?", (m.group(1),)).fetchone()
        self._send(200, dict(row) if row else {})

    def do_DELETE(self):
        m = re.match(r"^/api/videos/(\d+)$", urlparse(self.path).path)
        if not m:
            self._send(404, {"error": "No trobat"})
            return
        with DB_LOCK, db() as conn:
            conn.execute("DELETE FROM videos WHERE id = ?", (m.group(1),))
        self._send(200, {"ok": True})

    # ---- accions

    def list_videos(self, course, q):
        sql = "SELECT * FROM videos"
        conds, params = [], []
        if course and course != "tots":
            conds.append("course = ?")
            params.append(course)
        if course == "sense_classificar":
            conds = ["(course IS NULL OR course = 'revisar')"]
            params = []
        if q:
            conds.append("(title LIKE ? OR summary LIKE ? OR fitxa LIKE ? OR notes LIKE ? "
                         "OR nota_original LIKE ? OR url LIKE ?)")
            like = f"%{q}%"
            params += [like] * 6
        if conds:
            sql += " WHERE " + " AND ".join(conds)
        sql += " ORDER BY message_date DESC, id DESC"
        with DB_LOCK, db() as conn:
            rows = conn.execute(sql, params).fetchall()
        return [dict(r) for r in rows]

    def stats(self):
        with DB_LOCK, db() as conn:
            rows = conn.execute(
                "SELECT course, COUNT(*) AS n FROM videos GROUP BY course"
            ).fetchall()
            pendents = conn.execute(
                "SELECT COUNT(*) AS c FROM videos WHERE status IN ('pending', 'error') "
                "OR (status = 'review' AND nota_original IS NOT NULL)"
            ).fetchone()["c"]
        counts = {r["course"] or "sense": r["n"] for r in rows}
        counts["tots"] = sum(counts.values())
        counts["pendents"] = pendents
        return counts

    def handle_upload(self, raw):
        ctype = self.headers.get("Content-Type", "")
        text = None
        if "multipart/form-data" in ctype:
            m = re.search(r'boundary="?([^";]+)"?', ctype)
            if m:
                boundary = m.group(1).encode()
                for part in raw.split(b"--" + boundary):
                    if b"filename=" in part:
                        body = part.split(b"\r\n\r\n", 1)
                        if len(body) == 2:
                            text = body[1].rsplit(b"\r\n", 1)[0].decode("utf-8", errors="replace")
                            break
        else:
            text = raw.decode("utf-8", errors="replace")
        if not text:
            self._send(400, {"error": "No he rebut el fitxer .txt"})
            return
        found = parse_whatsapp_export(text)
        new_count = 0
        with DB_LOCK, db() as conn:
            for date, canon, url, note in found:
                existing = conn.execute(
                    "SELECT nota_original FROM videos WHERE url = ?", (canon,)
                ).fetchone()
                if existing is None:
                    conn.execute(
                        "INSERT INTO videos (url, message_date, added_at, nota_original) "
                        "VALUES (?, ?, ?, ?)",
                        (canon, date or None, now_iso(), note),
                    )
                    new_count += 1
                elif note and not existing["nota_original"]:
                    conn.execute(
                        "UPDATE videos SET nota_original = ? WHERE url = ?", (note, canon)
                    )
        self._send(200, {"links_trobats": len(found), "nouvus": new_count})

    def handle_fitxa(self, vid):
        if not api_key():
            self._send(400, {"error": "Primer configura la clau d'API a la pestanya Configuració."})
            return
        with DB_LOCK, db() as conn:
            row = conn.execute("SELECT * FROM videos WHERE id = ?", (vid,)).fetchone()
        if row is None:
            self._send(404, {"error": "Vídeo no trobat"})
            return
        meta = {}
        if row["nota_original"]:
            meta["nota_del_professor"] = row["nota_original"]
        if row["notes"]:
            meta["notes_del_professor"] = row["notes"]
        if row["title"] and row["title"] != "Instagram":
            meta["title"] = row["title"]
        if row["author"]:
            meta["author"] = row["author"]
        if not meta:
            self._send(400, {
                "error": "No tinc cap nota teva per aquest vídeo. Escriu 3-4 paraules a "
                         "«Les teves notes» (a què serveix, de què va) i torna-ho a provar."
            })
            return
        try:
            result = classify_video(meta)
        except ConfigError as e:
            self._send(400, {"error": str(e)})
            return
        except Exception as e:
            self._send(500, {"error": str(e) or e.__class__.__name__})
            return
        status = "review" if result["course"] == "revisar" else "ready"
        with DB_LOCK, db() as conn:
            conn.execute(
                """UPDATE videos SET status=?, course=?, summary=?, fitxa=?,
                   updated_at=? WHERE id=?""",
                (status, result["course"], result["summary"], result["fitxa"],
                 now_iso(), vid),
            )
            updated = conn.execute("SELECT * FROM videos WHERE id = ?", (vid,)).fetchone()
        self._send(200, dict(updated))

    def handle_process(self):
        if not api_key():
            self._send(400, {"error": "Primer configura la clau d'API a la pestanya Configuració."})
            return
        try:
            limit = max(1, min(10, int(json.loads(self._last_body or b"{}").get("limit", 1))))
        except (json.JSONDecodeError, TypeError, ValueError):
            limit = 1
        prov = provider_config()
        with DB_LOCK, db() as conn:
            rows = conn.execute(
                "SELECT id, url, nota_original FROM videos "
                "WHERE status IN ('pending', 'error') "
                "OR (status = 'review' AND nota_original IS NOT NULL) "
                "ORDER BY id LIMIT ?", (limit,)
            ).fetchall()
        done, review, errors, stop = 0, 0, [], False
        for row in rows:
            vid, url = row["id"], row["url"]
            time.sleep(prov["pace"])
            try:
                meta = fetch_instagram_data(url)
                if row["nota_original"]:
                    meta["nota_del_professor"] = row["nota_original"]
                result = classify_video(meta)
                status = "review" if result["course"] == "revisar" else "ready"
                if status == "ready":
                    done += 1
                else:
                    review += 1
                with DB_LOCK, db() as conn:
                    conn.execute(
                        """UPDATE videos SET status=?, course=?, summary=?, fitxa=?,
                           title=?, author=?, thumb=?, updated_at=? WHERE id=?""",
                        (
                            status, result["course"], result["summary"], result["fitxa"],
                            meta.get("title"), meta.get("author"), meta.get("image"),
                            now_iso(), vid,
                        ),
                    )
            except RateLimitError as e:
                with DB_LOCK, db() as conn:
                    conn.execute(
                        "UPDATE videos SET status='pending', updated_at=? WHERE id=?",
                        (now_iso(), vid),
                    )
                errors.append(str(e))
                stop = True
                break
            except ConfigError as e:
                errors.append(str(e))
                with DB_LOCK, db() as conn:
                    conn.execute(
                        "UPDATE videos SET status='error', updated_at=? WHERE id=?",
                        (now_iso(), vid),
                    )
                stop = True
                break
            except Exception as e:
                msg = str(e) or e.__class__.__name__
                errors.append(msg)
                with DB_LOCK, db() as conn:
                    conn.execute(
                        "UPDATE videos SET status='error', updated_at=? WHERE id=?",
                        (now_iso(), vid),
                    )
        with DB_LOCK, db() as conn:
            remaining = conn.execute(
                "SELECT COUNT(*) AS c FROM videos WHERE status IN ('pending', 'error') "
                "OR (status = 'review' AND nota_original IS NOT NULL)"
            ).fetchone()["c"]
        self._send(200, {
            "processats": done,
            "a_revisar": review,
            "pendents_restants": remaining,
            "errors": errors,
            "stop": stop,
        })

    # ---- estàtics

    def serve_static(self, path):
        name = unquote(path[len("/static/"):])
        safe = os.path.normpath(name).lstrip("/\\")
        full = os.path.join(STATIC_DIR, safe)
        if not full.startswith(STATIC_DIR) or not os.path.isfile(full):
            self._send(404, {"error": "No trobat"})
            return
        ctypes = {
            ".html": "text/html; charset=utf-8",
            ".js": "text/javascript; charset=utf-8",
            ".css": "text/css; charset=utf-8",
            ".svg": "image/svg+xml",
            ".png": "image/png",
            ".ico": "image/x-icon",
        }
        ext = os.path.splitext(full)[1].lower()
        with open(full, "rb") as f:
            self._send(200, f.read(), ctypes.get(ext, "application/octet-stream"))


def open_browser(port):
    try:
        import webbrowser
        webbrowser.open(f"http://localhost:{port}")
    except Exception:
        pass


def main():
    init_db()
    port = int(os.environ.get("PORT", "8000"))
    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    url = f"http://localhost:{port}"
    print(f"\n  Catàleg de vídeos didàctics")
    print(f"  Obre {url} al navegador (s'obre automàticament...)")
    print(f"  Per aturar l'app: Ctrl+C\n")
    threading.Timer(0.8, open_browser, (port,)).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nFins la propera!")


if __name__ == "__main__":
    main()
