"""Ear Check: a small page for judging cleaned sound by ear (PC, phone or tablet on the same Wi-Fi).

The newest round in logs/earcheck/<round>/ is served:
  round.json    what the page may know: the items in order, each with its clips (no model names)
  secret.json   which version made each clip (never sent to the page)
  clips/*.mp3   the clips
  answers.jsonl one line per answered item (taps in seconds, flags, A/B choice)

Every request needs the Wi-Fi code (the same one the tablet uses) as ?t=<code>.
Run:  python -m muteharam_pc.earcheck   (prints the addresses to open)
"""
import argparse, json, os, re, secrets, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs

from . import config

PORT = 47806
HERE = os.path.dirname(os.path.abspath(__file__))
ROUNDS = os.path.join(config.PC_DIR, "logs", "earcheck")


def current_round():
    """The newest round folder that has a round.json, or None."""
    if not os.path.isdir(ROUNDS):
        return None
    dirs = [d for d in os.listdir(ROUNDS) if os.path.exists(os.path.join(ROUNDS, d, "round.json"))]
    return os.path.join(ROUNDS, max(dirs, key=lambda d: os.path.getmtime(os.path.join(ROUNDS, d, "round.json")))) if dirs else None


def answered(rdir):
    path = os.path.join(rdir, "answers.jsonl")
    done = {}
    if os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            for line in f:
                try:
                    a = json.loads(line)
                    done[a["item"]] = a
                except Exception:
                    pass
    return done


def make_handler(token):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def _send(self, code, body, ctype):
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def _json(self, code, obj):
            self._send(code, json.dumps(obj).encode(), "application/json")

        def _ok(self, q):
            got = (q.get("t") or [""])[0]
            return bool(token) and secrets.compare_digest(got, token)

        def do_GET(self):
            u = urlparse(self.path)
            q = parse_qs(u.query)
            if not self._ok(q):
                return self._send(403, b"Ear Check: open the address with ?t=<Wi-Fi code> (shown on the PC).", "text/plain")
            rdir = current_round()
            if u.path in ("/", "/index.html"):
                with open(os.path.join(HERE, "earcheck_app.html"), "rb") as f:
                    return self._send(200, f.read(), "text/html; charset=utf-8")
            if u.path == "/api/state":
                if not rdir:
                    return self._json(200, {"round": None})
                r = json.load(open(os.path.join(rdir, "round.json"), encoding="utf-8"))
                ans = answered(rdir)
                return self._json(200, {"round": r["round"], "items": r["items"], "done": list(ans), "answers": ans})
            m = re.fullmatch(r"/clip/([A-Za-z0-9_-]+\.mp3)", u.path)
            if m and rdir:
                p = os.path.join(rdir, "clips", m.group(1))
                if os.path.exists(p):
                    with open(p, "rb") as f:
                        return self._send(200, f.read(), "audio/mpeg")
            return self._send(404, b"not found", "text/plain")

        def do_POST(self):
            u = urlparse(self.path)
            if not self._ok(parse_qs(u.query)):
                return self._json(403, {"error": "wrong code"})
            rdir = current_round()
            if u.path != "/api/answer" or not rdir:
                return self._json(404, {"error": "not found"})
            n = min(int(self.headers.get("Content-Length") or 0), 65536)
            try:
                a = json.loads(self.rfile.read(n))
            except Exception:
                return self._json(400, {"error": "bad answer"})
            ids = {it["id"] for it in json.load(open(os.path.join(rdir, "round.json"), encoding="utf-8"))["items"]}
            if a.get("item") not in ids:
                return self._json(400, {"error": "unknown item"})
            a["at"] = time.strftime("%Y-%m-%d %H:%M:%S")
            with open(os.path.join(rdir, "answers.jsonl"), "a", encoding="utf-8") as f:
                f.write(json.dumps(a) + "\n")
            return self._json(200, {"ok": True})

    return Handler


def main():
    ap = argparse.ArgumentParser(description="Ear Check page")
    ap.add_argument("--port", type=int, default=PORT)
    a = ap.parse_args()
    from .stream_server import lan_addresses, load_or_create_token
    token = load_or_create_token()
    srv = ThreadingHTTPServer(("0.0.0.0", a.port), make_handler(token))
    print("Ear Check is open. On this PC:", f"http://127.0.0.1:{a.port}/?t={token}", flush=True)
    for ip in lan_addresses():
        print(f"  phone / tablet: http://{ip}:{a.port}/?t={token}", flush=True)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
