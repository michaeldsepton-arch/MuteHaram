"""
Serves the cleaned audio of a Session as a virtual 16-bit stereo 44.1 kHz WAV
file over HTTP (with Range support so players can seek). Nothing is stored as a
WAV: bytes are produced on demand from the engine's blocks.
"""
import json
import os
import re
import secrets
import struct
import sys
import threading
import time
from urllib.parse import parse_qs, urlparse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from .engine import CHANNELS
from .model import SAMPLE_RATE

BYTES_PER_FRAME = CHANNELS * 2
HEADER_LEN = 44


def wav_header(frames):
    data = frames * BYTES_PER_FRAME
    return (b"RIFF" + struct.pack("<I", 36 + data) + b"WAVEfmt " +
            struct.pack("<IHHIIHH", 16, 1, CHANNELS, SAMPLE_RATE, SAMPLE_RATE * BYTES_PER_FRAME,
                        BYTES_PER_FRAME, 16) + b"data" + struct.pack("<I", data))


def make_server(session, host="127.0.0.1", port=0, token=None, routes=None):
    """token: if set, every request must carry it (?t=... or header X-MuteHaram-Token).
    routes: {"/session.json": callable(query) -> dict} extra JSON documents / actions (tablet mode, mode switch)."""
    # the length is looked up per request: in tablet mode the server starts (to show progress) before the film is open
    def sizes():
        n = session.total_frames
        return HEADER_LEN + n * BYTES_PER_FRAME, wav_header(n)

    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, *a):
            pass

        def _range(self, total):
            m = re.match(r"bytes=(\d*)-(\d*)", self.headers.get("Range", ""))
            if not m:
                return 0, total - 1, False
            a, b = m.groups()
            if a == "":
                start, end = max(0, total - int(b)), total - 1
            else:
                start = int(a)
                end = int(b) if b else total - 1
            return start, min(end, total - 1), True

        def _head(self, start, end, partial, total):
            self.send_response(206 if partial else 200)
            self.send_header("Content-Type", "audio/wav")
            self.send_header("Accept-Ranges", "bytes")
            self.send_header("Content-Length", str(end - start + 1))
            if partial:
                self.send_header("Content-Range", f"bytes {start}-{end}/{total}")
            self.end_headers()

        def _file(self, fpath):
            """A finished file (a library film's cleaned sound, compressed: ~8x less Wi-Fi than the raw sound)."""
            total = os.path.getsize(fpath)
            start, end, partial = self._range(total)
            if start >= total:
                self.send_error(416)
                return
            self.send_response(206 if partial else 200)
            self.send_header("Content-Type", "audio/ogg")
            self.send_header("Accept-Ranges", "bytes")
            self.send_header("Content-Length", str(end - start + 1))
            if partial:
                self.send_header("Content-Range", f"bytes {start}-{end}/{total}")
            self.end_headers()
            try:
                with open(fpath, "rb") as f:
                    f.seek(start)
                    left = end - start + 1
                    while left > 0:
                        chunk = f.read(min(left, 1 << 20))
                        if not chunk:
                            break
                        self.wfile.write(chunk)
                        left -= len(chunk)
            except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
                pass

        def do_HEAD(self):
            self.server.last_request = time.time()
            if not self._authorised():
                self.send_error(401)
                return
            total, _ = sizes()
            if total <= HEADER_LEN:
                self.send_error(503, "not ready yet")
                return
            self._head(0, total - 1, False, total)

        def _authorised(self):
            if not token:
                return True
            q = parse_qs(urlparse(self.path).query)
            got = (q.get("t") or [self.headers.get("X-MuteHaram-Token", "")])[0]
            return secrets.compare_digest(got, token)

        def do_GET(self):
            self.server.last_request = time.time()
            path = self.path.split("?")[0]
            if not self._authorised():
                self.send_error(401)
                return
            if routes and path in routes:
                body = json.dumps(routes[path](parse_qs(urlparse(self.path).query))).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(body)
                return
            raw = getattr(session, "raw_get", None)
            if raw and path.startswith("/pic/"):
                r = raw(path)
                if r:
                    status, ctype, body = r
                    try:
                        self.send_response(status)
                        self.send_header("Content-Type", ctype)
                        self.send_header("Content-Length", str(len(body)))
                        self.send_header("Cache-Control", "no-store")
                        self.end_headers()
                        self.wfile.write(body)
                    except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
                        pass
                    return
            served = (getattr(session, "files", None) or {}).get(path)
            if served:
                return self._file(served)
            if path != "/audio.wav":
                self.send_error(404)
                return
            total, header = sizes()
            if total <= HEADER_LEN:
                self.send_error(503, "not ready yet")
                return
            start, end, partial = self._range(total)
            if start >= total:
                self.send_error(416)
                return
            self._head(start, end, partial, total)
            try:
                pos = start
                if pos < HEADER_LEN:
                    n = min(HEADER_LEN, end + 1) - pos
                    self.wfile.write(header[pos:pos + n])
                    pos += n
                while pos <= end:
                    f0 = (pos - HEADER_LEN) // BYTES_PER_FRAME
                    f1 = min(f0 + SAMPLE_RATE * 2, (end - HEADER_LEN) // BYTES_PER_FRAME + 1)
                    frames = session.read_frames(f0, f1)
                    raw = frames.tobytes()
                    skip = (pos - HEADER_LEN) - f0 * BYTES_PER_FRAME
                    chunk = raw[skip:skip + (end - pos + 1)]
                    if not chunk:
                        break
                    self.wfile.write(chunk)
                    pos += len(chunk)
            except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
                pass
            except Exception as ex:  # engine failure / timeout: drop the connection
                session.log(f"server: stopping a request: {ex!r}")
                self.close_connection = True

    class Server(ThreadingHTTPServer):
        daemon_threads = True
        # On Windows SO_REUSEADDR lets several programs share one port (and then the OLDEST one answers),
        # so a second server on a busy port must fail loudly instead.
        allow_reuse_address = False

        def handle_error(self, request, client_address):
            # the player closing its connection (seek, exit) is normal, not an error worth a traceback
            et = sys.exc_info()[0]
            if et is not None and issubclass(et, OSError):
                return
            super().handle_error(request, client_address)

    srv = Server((host, port), Handler)
    srv.last_request = time.time()
    threading.Thread(target=srv.serve_forever, name="audio-http", daemon=True).start()
    return srv
