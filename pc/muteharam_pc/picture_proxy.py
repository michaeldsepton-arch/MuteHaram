"""
Picture pass-through for the tablet (2026-12-18).

Some film sites put the H.264 "how to decode" header (SPS/PPS) only in the FIRST piece of the film. A player that
starts in the middle (carrying on, or after a skip) then gets pictures it cannot decode, and the tablet's player
stops with "Unexpected IllegalStateException" (SampleQueue.sampleMetadata). This passes the picture through the PC:
each piece is fetched from the site, unlocked (AES-128, as the site's own player does) and gets that header put in
front of its first picture. Nothing is saved on the PC; pieces only pass through memory.

Used only when the site's pieces really lack the header (checked on piece 1), so other sites are untouched.
"""
import re
import subprocess
import threading
import urllib.error
import urllib.parse
import urllib.request
from collections import OrderedDict

TS = 188


class LinkExpired(Exception):
    """The site refused (403/410): its signed links ran out; the page has to be opened again on the PC."""


class PictureProxy:
    def __init__(self, master_url, headers, token, log=print):
        self.headers = dict(headers or {})
        self.token = token
        self.log = log
        self.cache = OrderedDict()
        self.lock = threading.Lock()
        self.key = None
        self.key_url = None
        self.iv = None
        self.media_url, playlist = self._media_playlist(master_url)
        self._parse(playlist)

    # ------------------------------------------------------------------ fetching

    def _get(self, url, timeout=30):
        req = urllib.request.Request(url, headers=self.headers)
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return r.read()
        except urllib.error.HTTPError as e:
            if e.code in (403, 410):
                raise LinkExpired(f"the site answered {e.code}")
            raise

    def _media_playlist(self, url):
        text = self._get(url).decode("utf-8", "replace")
        lines = text.splitlines()
        if not any(l.startswith("#EXT-X-STREAM-INF") for l in lines):
            return url, text
        best, best_bw = None, -1
        for i, l in enumerate(lines):
            if l.startswith("#EXT-X-STREAM-INF"):
                m = re.search(r"BANDWIDTH=(\d+)", l)
                bw = int(m.group(1)) if m else 0
                nxt = next((x for x in lines[i + 1:] if x and not x.startswith("#")), None)
                if nxt and bw > best_bw:
                    best, best_bw = nxt, bw
        media = urllib.parse.urljoin(url, best)
        return media, self._get(media).decode("utf-8", "replace")

    def _parse(self, text):
        self.head, self.segs = [], []          # segs: (extinf line, absolute url, other tag lines before it)
        self.seq0 = 0
        pending = []
        for l in text.splitlines():
            if l.startswith("#EXT-X-MEDIA-SEQUENCE"):
                self.seq0 = int(l.split(":")[1])
            if l.startswith("#EXT-X-KEY"):
                if "METHOD=NONE" in l:
                    self.key_url = None
                else:
                    if "METHOD=AES-128" not in l:
                        raise ValueError("this site locks its picture in a way the PC cannot pass through")
                    self.key_url = urllib.parse.urljoin(self.media_url, re.search(r'URI="([^"]+)"', l).group(1))
                    m = re.search(r"IV=0x([0-9a-fA-F]+)", l)
                    self.iv = bytes.fromhex(m.group(1).rjust(32, "0")) if m else None
                continue
            if l.startswith("#EXTINF"):
                pending.append(l)
            elif l and not l.startswith("#"):
                self.segs.append((pending, urllib.parse.urljoin(self.media_url, l)))
                pending = []
            elif l.startswith("#EXT-X-ENDLIST"):
                continue
            elif l.startswith("#") and not self.segs and not pending and not l.startswith("#EXT-X-BYTERANGE"):
                self.head.append(l)
            else:
                pending.append(l)
        if not self.segs:
            raise ValueError("no pieces in the playlist")

    # ------------------------------------------------------------------ unlocking

    def _decrypt(self, data, index):
        if not self.key_url:
            return data
        from cryptography.hazmat.primitives import padding
        from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
        if self.key is None:
            self.key = self._get(self.key_url)
        iv = self.iv or (self.seq0 + index).to_bytes(16, "big")
        d = Cipher(algorithms.AES(self.key), modes.CBC(iv)).decryptor()
        raw = d.update(data) + d.finalize()
        try:
            u = padding.PKCS7(128).unpadder()
            return u.update(raw) + u.finalize()
        except ValueError:
            return raw

    def _piece(self, index):
        return self._decrypt(self._get(self.segs[index][1]), index)

    # ------------------------------------------------------------------ the header

    @staticmethod
    def _pids(ts):
        """(video PID, its stream type) from the PAT/PMT at the start of a piece."""
        pmt = None
        for o in range(0, min(len(ts), TS * 50), TS):
            p = ts[o:o + TS]
            if p[0] != 0x47:
                continue
            pid = ((p[1] & 0x1F) << 8) | p[2]
            off = 4 + (p[4] + 1 if p[3] & 0x20 else 0)
            if not p[1] & 0x40:
                continue
            pl = p[off:]
            pl = pl[1 + pl[0]:]                 # pointer field
            if pid == 0 and pmt is None:
                pmt = ((pl[10] & 0x1F) << 8) | pl[11]
            elif pid == pmt:
                sec_len = ((pl[1] & 0x0F) << 8) | pl[2]
                info_len = ((pl[10] & 0x0F) << 8) | pl[11]
                i, end = 12 + info_len, 3 + sec_len - 4
                while i + 5 <= end:
                    st, epid = pl[i], ((pl[i + 1] & 0x1F) << 8) | pl[i + 2]
                    if st == 0x1B:
                        return epid
                    i += 5 + (((pl[i + 3] & 0x0F) << 8) | pl[i + 4])
        return None

    @staticmethod
    def _sps_pps(ts):
        """The SPS and PPS NAL units (with start codes) of a piece, via ffmpeg (no picture is decoded or kept)."""
        r = subprocess.run(["ffmpeg", "-v", "error", "-i", "pipe:0", "-map", "0:v:0", "-c", "copy", "-frames:v", "1",
                            "-bsf:v", "h264_mp4toannexb", "-f", "h264", "pipe:1"],
                           input=ts, capture_output=True, timeout=60)
        data = r.stdout
        out = b""
        for m in re.finditer(rb"\x00\x00\x01", data):
            s = m.end()
            if s < len(data) and (data[s] & 0x1F) in (7, 8):
                nxt = data.find(b"\x00\x00\x01", s)
                nal = data[s:nxt if nxt > 0 else len(data)].rstrip(b"\x00")
                out += b"\x00\x00\x00\x01" + nal
        return out

    @staticmethod
    def _has_sps(ts, vpid):
        """True if the first picture of the piece comes with its own SPS (then nothing needs adding)."""
        r = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=width",
                            "-of", "csv=p=0", "-i", "pipe:0"], input=ts, capture_output=True, timeout=60)
        w = r.stdout.decode().strip().split("\n")[0].strip()
        return w.isdigit() and int(w) > 0

    def needed(self):
        """Fetch piece 0 (for the header) and piece 1 (to see whether it lacks it). True: pass the picture through."""
        if len(self.segs) < 2:
            return False
        p0 = self._piece(0)
        self.vpid = self._pids(p0)
        if self.vpid is None:
            return False
        self.header = self._sps_pps(p0)
        if not self.header:
            return False
        p1 = self._piece(1)
        return not self._has_sps(p1, self.vpid)

    def _inject(self, ts):
        """Put a small PES carrying SPS+PPS (no time stamp) just before the first video packet of the piece."""
        first = None
        for o in range(0, len(ts) - TS + 1, TS):
            if ts[o] == 0x47 and (((ts[o + 1] & 0x1F) << 8) | ts[o + 2]) == self.vpid and ts[o + 1] & 0x40:
                first = o
                break
        if first is None:
            return ts
        cc0 = ts[first + 3] & 0x0F
        pes = b"\x00\x00\x01\xE0\x00\x00\x80\x00\x00" + self.header
        chunks = []
        while pes:
            chunks.append(pes[:183])
            pes = pes[183:]
        pkts = b""
        n = len(chunks)
        for k, c in enumerate(chunks):
            cc = (cc0 - n + k) % 16
            pusi = 0x40 if k == 0 else 0
            stuff = 184 - len(c)                 # adaptation field (length byte + flags + stuffing) fills the rest
            hdr = bytes([0x47, pusi | (self.vpid >> 8), self.vpid & 0xFF, 0x30 | cc])
            af = bytes([stuff - 1]) + (bytes([0x00]) + b"\xFF" * (stuff - 2) if stuff >= 2 else b"")
            pkts += hdr + af + c
        return ts[:first] + pkts + ts[first:]

    # ------------------------------------------------------------------ what the tablet asks

    def playlist(self):
        out = list(self.head)
        for i, (tags, _url) in enumerate(self.segs):
            out += tags
            out.append(f"/pic/{i}.ts?t={urllib.parse.quote(self.token)}")
        out.append("#EXT-X-ENDLIST")
        return ("\n".join(out) + "\n").encode()

    def piece(self, index):
        with self.lock:
            if index in self.cache:
                return self.cache[index]
        data = self._inject(self._piece(index))
        with self.lock:
            self.cache[index] = data
            while len(self.cache) > 6:
                self.cache.popitem(last=False)
        return data

    def get(self, path):
        """(status, content type, body) for /pic/index.m3u8 and /pic/<n>.ts, or None for other paths."""
        if path == "/pic/index.m3u8":
            return 200, "application/vnd.apple.mpegurl", self.playlist()
        m = re.fullmatch(r"/pic/(\d+)\.ts", path)
        if not m:
            return None
        i = int(m.group(1))
        if i >= len(self.segs):
            return 404, "text/plain", b"no such piece"
        try:
            return 200, "video/mp2t", self.piece(i)
        except LinkExpired as ex:
            self.log(f"[tablet] picture: {ex} (the film's page needs to be opened again on the PC)")
            return 410, "text/plain", b"the site's link has run out"
        except Exception as ex:
            self.key = None                     # a new key is fetched next time
            self.log(f"[tablet] picture piece {i} could not be passed through: {ex}")
            return 502, "text/plain", str(ex).encode()[:200]
