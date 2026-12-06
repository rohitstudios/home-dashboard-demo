"""Standalone Home dashboard demo server (Python stdlib HTTP server).

Run:
    python server.py

Serves a localhost-only showcase of the Home dashboard using seeded,
relative-to-now sample data and generated audio/artwork assets.
"""
from __future__ import annotations

import hmac
import html
import json
import os
import re
import secrets
import sys
import threading
from datetime import datetime, timedelta, timezone
from email.utils import format_datetime, formatdate
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, unquote
from xml.sax.saxutils import escape as xesc

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
if BASE_DIR not in sys.path:
    sys.path.insert(0, BASE_DIR)

import push_service
import sample_data

SLUG_RE = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*$")
ART_RE = re.compile(r"^[A-Za-z0-9._-]+\.png$")
TOKEN_RE = re.compile(r"^[A-Za-z0-9_-]{16,64}$")

SW_JS = r"""/* Home dashboard demo service worker */
const CACHE = "home-demo-v1";
self.addEventListener("install", () => self.skipWaiting());
self.addEventListener("activate", e => e.waitUntil(self.clients.claim()));
self.addEventListener("push", e => {
  e.waitUntil((async () => {
    let data = {};
    try { data = e.data ? e.data.json() : {}; } catch (_) {}
    await self.registration.showNotification(data.title || "Home Demo", {
      body: data.body || "",
      data: { url: data.url || "/" },
      tag: data.tag || "home-demo"
    });
  })());
});
self.addEventListener("notificationclick", e => {
  e.notification.close();
  const dest = (e.notification.data && e.notification.data.url) || "/";
  e.waitUntil(self.clients.openWindow(dest));
});
"""


def _load_env(path: str) -> None:
    if not os.path.isfile(path):
        return
    with open(path, encoding="utf-8-sig") as f:
        for line in f:
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                os.environ.setdefault(k.strip(), v.strip())


def parse_range(header: str | None, size: int):
    if not header:
        return None
    m = re.fullmatch(r"\s*bytes\s*=\s*(\d*)\s*-\s*(\d*)\s*", header)
    if not m or (m.group(1) == "" and m.group(2) == ""):
        return "bad" if header.strip().startswith("bytes") and "," not in header else None
    a, b = m.group(1), m.group(2)
    if a == "":
        n = int(b)
        return "bad" if n == 0 else (max(0, size - n), size - 1)
    start = int(a)
    end = min(int(b), size - 1) if b != "" else size - 1
    if start >= size or end < start:
        return "bad"
    return (start, end)


class DemoState:
    """Thread-safe in-memory + runtime-media state for the demo server."""

    def __init__(self, root_dir: str = BASE_DIR, media_dir: str | None = None, seed: int = 42):
        self.root_dir = root_dir
        self.seed = seed
        self.media_dir = media_dir or os.path.join(root_dir, "data", "runtime", "media")
        self.lock = threading.RLock()
        self.deleted_slugs: set[str] = set()
        self.progress: dict[str, dict] = {}
        self.shares: list[dict] = []
        self.links: list[dict] = sample_data.generate_links_sample()
        self.push = push_service.PushService()
        self._base_episodes = sample_data.ensure_sample_media(self.media_dir)
        # Mark the second episode as partially listened for realistic UI preview
        if len(self._base_episodes) >= 2:
            ep2 = self._base_episodes[1]
            self.progress[ep2["slug"]] = {"pos": 4.0, "dur": ep2["duration_sec"], "done": False, "at": 1}

        self.home_tpl = self._read_tpl("home.html")
        self.baby_tpl = self._read_tpl("baby.html")
        self.share_tpl = self._read_tpl("share.html")

    def _read_tpl(self, name: str) -> str:
        with open(os.path.join(self.root_dir, "templates", name), encoding="utf-8") as f:
            return f.read()

    def episodes(self) -> list[dict]:
        with self.lock:
            return [dict(e) for e in self._base_episodes if e["slug"] not in self.deleted_slugs]

    def delete_episode(self, slug: str) -> bool:
        with self.lock:
            if not any(e["slug"] == slug for e in self._base_episodes):
                return False
            self.deleted_slugs.add(slug)
            self.progress.pop(slug, None)
            for s in self.shares:
                if s.get("slug") == slug:
                    s["revoked"] = True
            return True

    def create_share(self, slug: str, days: int, base_url: str) -> dict | None:
        if days not in (0, 1, 7, 30):
            return None
        with self.lock:
            ep = next((e for e in self.episodes() if e["slug"] == slug), None)
            if not ep:
                return None
            now = datetime.now(timezone.utc)
            tok = secrets.token_urlsafe(24)
            rec = {
                "token": tok,
                "slug": slug,
                "title": ep["title"],
                "producer": ep.get("producer") or "Home",
                "date_label": ep.get("date_et") or "",
                "summary": ep.get("summary") or ep.get("topic") or "",
                "artwork": ep.get("artwork") or "",
                "created": now.isoformat(),
                "expires": (now + timedelta(days=days)).isoformat() if days else None,
                "revoked": False,
                "url": f"{base_url.rstrip('/')}/s/{tok}",
            }
            self.shares.append(rec)
            return dict(rec)

    def active_shares(self, base_url: str) -> list[dict]:
        now = datetime.now(timezone.utc)
        out = []
        with self.lock:
            for s in self.shares:
                if s.get("revoked"):
                    continue
                exp = s.get("expires")
                if exp and datetime.fromisoformat(exp) <= now:
                    continue
                item = dict(s)
                item["url"] = f"{base_url.rstrip('/')}/s/{s['token']}"
                out.append(item)
        return out

    def find_share(self, token: str) -> dict | None:
        if not TOKEN_RE.match(token or ""):
            return None
        now = datetime.now(timezone.utc)
        with self.lock:
            for s in self.shares:
                if hmac.compare_digest(s["token"].encode(), token.encode()):
                    if s.get("revoked"):
                        return None
                    exp = s.get("expires")
                    if exp and datetime.fromisoformat(exp) <= now:
                        return None
                    return dict(s)
        return None

    def revoke_share(self, token: str) -> bool:
        if not isinstance(token, str) or not TOKEN_RE.match(token):
            return False
        with self.lock:
            for s in self.shares:
                if hmac.compare_digest(s["token"].encode(), token.encode()) and not s.get("revoked"):
                    s["revoked"] = True
                    return True
        return False

    def rss_xml(self, base_url: str) -> str:
        eps = self.episodes()
        art = f"{base_url}/podcasts/art/home-podcasts-512.png"
        items = []
        for e in eps:
            dt = datetime.fromisoformat(e["date"])
            audio_url = f"{base_url}{e['audio']}"
            ep_art = f"{base_url}/podcasts/{e['artwork']}" if e.get("artwork") else art
            items.append(
                "<item>"
                f"<title>{xesc(e['title'])}</title>"
                f"<guid isPermaLink=\"false\">demo-podcast:{xesc(e['slug'])}</guid>"
                f"<pubDate>{format_datetime(dt)}</pubDate>"
                f"<description>{xesc(e.get('summary') or e.get('topic') or '')}</description>"
                f"<enclosure url=\"{xesc(audio_url)}\" length=\"{int(e['bytes'])}\" type=\"audio/wav\"/>"
                f"<itunes:duration>{int(e['duration_sec'])}</itunes:duration>"
                f"<itunes:author>{xesc(e.get('producer') or 'Home')}</itunes:author>"
                f"<itunes:image href=\"{xesc(ep_art)}\"/>"
                "</item>"
            )
        return (
            "<?xml version=\"1.0\" encoding=\"UTF-8\"?>\n"
            "<rss version=\"2.0\" xmlns:itunes=\"http://www.itunes.com/dtds/podcast-1.0.dtd\">"
            "<channel>"
            "<title>Home Podcasts (Demo)</title>"
            f"<link>{xesc(base_url)}/#podcasts</link>"
            "<language>en-us</language>"
            "<description>Generated demo episodes for Home dashboard showcase.</description>"
            f"<itunes:image href=\"{xesc(art)}\"/>"
            + "".join(items)
            + "</channel></rss>\n"
        )


def make_handler(state: DemoState):
    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, fmt, *args):
            # Quiet standard console output without logging any sensitive fields
            pass

        def _base_url(self) -> str:
            host = self.headers.get("Host") or f"127.0.0.1:{self.server.server_port}"
            return f"http://{host}"

        def send_bytes(self, code: int, body: bytes, ctype: str, cache: str = "no-store") -> None:
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", cache)
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Referrer-Policy", "no-referrer")
            self.end_headers()
            if not getattr(self, "_head", False) and body:
                self.wfile.write(body)

        def send_text(self, code: int, text: str, ctype: str = "text/html; charset=utf-8", cache: str = "no-store") -> None:
            self.send_bytes(code, text.encode("utf-8"), ctype, cache=cache)

        def send_json(self, obj: dict, code: int = 200) -> None:
            self.send_text(code, json.dumps(obj), "application/json; charset=utf-8")

        def send_file(self, fp: str, ctype: str, cache: str = "no-cache") -> None:
            if not os.path.isfile(fp):
                return self.send_text(404, "not found", "text/plain; charset=utf-8")
            size = os.path.getsize(fp)
            etag = f'"{os.path.getmtime(fp):.0f}-{size}"'
            rng = parse_range(self.headers.get("Range"), size)
            if rng == "bad":
                self.send_response(416)
                self.send_header("Content-Range", f"bytes */{size}")
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            start, end = rng if rng else (0, size - 1)
            n = end - start + 1
            self.send_response(206 if rng else 200)
            self.send_header("Content-Type", ctype)
            self.send_header("Accept-Ranges", "bytes")
            self.send_header("Content-Length", str(n))
            self.send_header("Cache-Control", cache)
            self.send_header("ETag", etag)
            self.send_header("Last-Modified", formatdate(os.path.getmtime(fp), usegmt=True))
            if rng:
                self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            if getattr(self, "_head", False):
                return
            try:
                with open(fp, "rb") as f:
                    f.seek(start)
                    left = n
                    while left > 0:
                        chunk = f.read(min(65536, left))
                        if not chunk:
                            break
                        self.wfile.write(chunk)
                        left -= len(chunk)
            except (ConnectionResetError, BrokenPipeError, ConnectionAbortedError):
                pass

        def _read_json_body(self) -> dict | None:
            try:
                n = int(self.headers.get("Content-Length") or 0)
            except ValueError:
                return None
            if n <= 0 or n > 32768:
                return None
            try:
                data = json.loads(self.rfile.read(n).decode("utf-8"))
                return data if isinstance(data, dict) else None
            except Exception:
                return None

        def do_HEAD(self):
            self._head = True
            self.do_GET()

        def do_GET(self):
            path = self.path.split("?", 1)[0]
            if path in ("/", "/index.html", "/home"):
                return self.send_text(200, state.home_tpl)
            if path == "/sw.js":
                return self.send_text(200, SW_JS, "application/javascript; charset=utf-8")
            if path == "/healthz":
                return self.send_json({"ok": True, "mode": "demo", "push_mode": state.push.mode})
            if path == "/baby":
                boot = sample_data.generate_baby_dataset(seed=state.seed)
                page = state.baby_tpl.replace("/*BOOT*/null", json.dumps(boot).replace("</", "<\\/"))
                return self.send_text(200, page)
            if path == "/api/baby":
                return self.send_json({"ok": True, **sample_data.generate_baby_dataset(seed=state.seed)})
            if path == "/api/podcasts":
                eps = state.episodes()
                return self.send_json({
                    "ok": True,
                    "episodes": eps,
                    "served_at_et": sample_data.fmt_et(datetime.now(sample_data.ET)),
                })
            if path == "/api/podcasts/version":
                return self.send_json({"ok": True, "v": len(state.episodes())})
            if path == "/podcasts/feed.xml":
                return self.send_text(200, state.rss_xml(self._base_url()), "application/rss+xml; charset=utf-8")
            if path in ("/apple-touch-icon.png", "/favicon.ico"):
                return self.send_file(os.path.join(state.media_dir, "art", "home-touch-180.png"), "image/png", "max-age=86400")
            if path.startswith("/podcasts/art/"):
                name = unquote(path[len("/podcasts/art/"):])
                if ART_RE.match(name):
                    return self.send_file(os.path.join(state.media_dir, "art", name), "image/png", "max-age=86400")
                return self.send_text(404, "not found", "text/plain; charset=utf-8")
            if path.startswith("/podcasts/"):
                name = unquote(path[len("/podcasts/"):])
                if name.endswith(".wav") and SLUG_RE.match(name[:-4]):
                    return self.send_file(os.path.join(state.media_dir, name), "audio/wav")
                if ART_RE.match(name):
                    return self.send_file(os.path.join(state.media_dir, name), "image/png", "max-age=86400")
                return self.send_text(404, "not found", "text/plain; charset=utf-8")
            if path == "/api/progress":
                with state.lock:
                    return self.send_json({"ok": True, "progress": dict(state.progress)})
            if path == "/api/shares":
                return self.send_json({"ok": True, "shares": state.active_shares(self._base_url())})
            if path.startswith("/s/"):
                return self._handle_share_get(path)
            if path == "/api/push/config":
                return self.send_json(state.push.config_payload())
            if path == "/api/links":
                with state.lock:
                    return self.send_json({"ok": True, "links": list(state.links)})
            if path == "/docs/architecture.md":
                fp = os.path.join(state.root_dir, "docs", "architecture.md")
                return self.send_file(fp, "text/markdown; charset=utf-8")
            return self.send_text(404, "not found", "text/plain; charset=utf-8")

        def _handle_share_get(self, path: str) -> None:
            m = re.fullmatch(r"/s/([A-Za-z0-9_-]{16,64})", path)
            if m:
                rec = state.find_share(m.group(1))
                if not rec:
                    return self.send_text(404, "Share link not found or expired.", "text/plain; charset=utf-8")
                page = (
                    state.share_tpl
                    .replace("{{TOKEN}}", html.escape(rec["token"]))
                    .replace("{{TITLE}}", html.escape(rec["title"]))
                    .replace("{{PRODUCER}}", html.escape(rec["producer"]))
                    .replace("{{DATE}}", html.escape(rec["date_label"]))
                    .replace("{{SUMMARY}}", html.escape(rec["summary"]))
                )
                return self.send_text(200, page)
            m = re.fullmatch(r"/s/([A-Za-z0-9_-]{16,64})/audio", path)
            if m:
                rec = state.find_share(m.group(1))
                if not rec:
                    return self.send_text(404, "not found", "text/plain; charset=utf-8")
                return self.send_file(os.path.join(state.media_dir, f"{rec['slug']}.wav"), "audio/wav")
            m = re.fullmatch(r"/s/([A-Za-z0-9_-]{16,64})/art", path)
            if m:
                rec = state.find_share(m.group(1))
                if not rec:
                    return self.send_text(404, "not found", "text/plain; charset=utf-8")
                art_name = rec.get("artwork") or "art/home-podcasts-512.png"
                fp = os.path.join(state.media_dir, art_name)
                if not os.path.isfile(fp):
                    fp = os.path.join(state.media_dir, "art", "home-podcasts-512.png")
                return self.send_file(fp, "image/png", "max-age=86400")
            return self.send_text(404, "not found", "text/plain; charset=utf-8")

        def do_POST(self):
            path = self.path.split("?", 1)[0]
            body = self._read_json_body()
            if body is None:
                return self.send_json({"ok": False, "error": "invalid json"}, 400)
            if path == "/api/progress":
                slug = body.get("slug")
                if not isinstance(slug, str) or not SLUG_RE.match(slug):
                    return self.send_json({"ok": False}, 400)
                with state.lock:
                    state.progress[slug] = {
                        "pos": float(body.get("pos") or 0),
                        "dur": float(body.get("dur") or 0),
                        "done": bool(body.get("done")),
                        "at": int(body.get("at") or 0),
                    }
                return self.send_json({"ok": True})
            if path == "/api/podcasts/delete":
                slug = body.get("slug")
                if not isinstance(slug, str) or not state.delete_episode(slug):
                    return self.send_json({"ok": False}, 400)
                return self.send_json({"ok": True, "deleted": slug})
            if path == "/api/shares":
                rec = state.create_share(str(body.get("slug") or ""), int(body.get("days") or 7), self._base_url())
                if not rec:
                    return self.send_json({"ok": False}, 400)
                return self.send_json({"ok": True, "share": rec})
            if path == "/api/shares/revoke":
                if not state.revoke_share(body.get("token")):
                    return self.send_json({"ok": False}, 400)
                return self.send_json({"ok": True})
            if path == "/api/push/subscribe":
                res = state.push.subscribe(body)
                if not res:
                    return self.send_json({"ok": False, "error": "invalid subscription"}, 400)
                return self.send_json(res)
            if path == "/api/push/unsubscribe":
                state.push.unsubscribe(body.get("endpoint"))
                return self.send_json({"ok": True})
            if path == "/api/push/prefs":
                return self.send_json(state.push.set_prefs(body.get("prefs"), body.get("endpoint")))
            if path == "/api/push/test":
                return self.send_json(state.push.send_test(body.get("endpoint")))
            return self.send_json({"ok": False}, 404)

    return Handler


def create_server(host: str = "127.0.0.1", port: int = 8787, state: DemoState | None = None) -> ThreadingHTTPServer:
    st = state or DemoState()
    return ThreadingHTTPServer((host, port), make_handler(st))


if __name__ == "__main__":
    _load_env(os.path.join(BASE_DIR, ".env"))
    host = os.environ.get("HOME_HOST", "127.0.0.1")
    port = int(os.environ.get("HOME_PORT", "8787"))
    srv = create_server(host=host, port=port)
    print(f"Home Dashboard Demo listening on http://{host}:{port}/", flush=True)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        srv.server_close()
