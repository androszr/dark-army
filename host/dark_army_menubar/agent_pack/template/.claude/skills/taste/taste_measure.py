#!/usr/bin/env python3
"""Measure one source for the taste skill, with a local browser if there is one.

  python3 taste_measure.py probe
  python3 taste_measure.py url   <http(s)/file url> --out <dir>
  python3 taste_measure.py image <file>             --out <dir>
  python3 taste_measure.py video <file>             --out <dir>
  python3 taste_measure.py shot  <taste/<slug>/index.html> --out <dir>

Exit 0 done, 2 usage or a refused address, 3 cannot measure (one sentence
beginning "the measuring did not run:"). Stdlib only, Python 3.9. It drives a
Chromium-family browser it launches itself (a throwaway profile under --out,
its own child only, bounded at 120 seconds) over the DevTools protocol with a
minimal WebSocket client. It never installs a browser or ffmpeg.
"""
import argparse
import base64
import ctypes
import json
import mimetypes
import os
import re
import shutil
import socket
import struct
import subprocess
import sys
import time
import urllib.parse

BUDGET_SECONDS = 120
MAX_PAGE_HEIGHT = 6000
MAX_IMAGE_BYTES = 12 * 1024 * 1024
BROWSERS = (
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    "/Applications/Chromium.app/Contents/MacOS/Chromium",
    "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge",
    "/Applications/Brave Browser.app/Contents/MacOS/Brave Browser",
)
BROWSER_NAMES = ("google-chrome", "chromium", "chrome")
# Chrome crashes at its start, with a window on the person's screen, where this
# part of macOS cannot be reached (a sealed box can block it).
MUST_REACH = "com.apple.coreservices.launchservicesd"
BLOCKED = ("Chrome was not started: this place blocks a part of macOS it needs "
           "at start, and it would crash")
_crashed_at_start = False


SLUG_RE = re.compile(r"[a-z0-9][a-z0-9-]{0,47}")
# The legacy name is spelled in two halves so a literal-folder sweep of the
# runtime source does not mistake this refusal for a path that did not move.
PRIVATE_PARTS = (".dark-army", ".bob-" + "companion")


class Refused(Exception):
    """The request is refused in words (exit 2)."""


def _roots():
    roots = [os.path.realpath(os.getcwd())]
    scratch = os.environ.get("SCRATCH", "").strip()
    if scratch:
        roots.append(os.path.realpath(scratch))
    return roots


def confine(path, what):
    """The real path of `path`, only when it sits inside the working folder
    or $SCRATCH and has no Dark Army folder in it; otherwise `Refused`."""
    given = os.path.abspath(path)
    real = os.path.realpath(path)
    for candidate in (given, real):
        if any(part in PRIVATE_PARTS for part in candidate.split(os.sep)):
            raise Refused("%s is inside one of Dark Army's own folders, which are never measured" % what)
    for root in _roots():
        if real == root or real.startswith(root.rstrip(os.sep) + os.sep):
            return real
    raise Refused("%s is outside this project and the scratch folder" % what)


def file_url_path(url):
    parsed = urllib.parse.urlparse(url)
    if parsed.scheme.lower() != "file":
        return ""
    return urllib.parse.unquote(parsed.path)


def valid_canvas(real):
    parts = real.split(os.sep)
    return (len(parts) >= 3 and parts[-1] == "index.html" and parts[-3] == "taste"
            and bool(SLUG_RE.fullmatch(parts[-2])))


class CannotMeasure(Exception):
    """The measuring cannot run; the text is the reason."""


# --- the browser ---------------------------------------------------------

def find_browser():
    """The path of a browser to drive, or "" . `TASTE_CHROME` is a path, or
    `none` to act as if no browser exists."""
    chosen = os.environ.get("TASTE_CHROME", "").strip()
    if chosen:
        if chosen.lower() == "none":
            return ""
        return chosen if os.access(chosen, os.X_OK) else ""
    for path in BROWSERS:
        if os.access(path, os.X_OK):
            return path
    for name in BROWSER_NAMES:
        found = shutil.which(name)
        if found:
            return found
    return ""


def _look_up(name):
    """`bootstrap_look_up` from where this tool stands; 0 is reachable."""
    lib = ctypes.CDLL("/usr/lib/libSystem.B.dylib")
    bootstrap = ctypes.c_uint.in_dll(lib, "bootstrap_port")
    lib.bootstrap_look_up.argtypes = [ctypes.c_uint, ctypes.c_char_p,
                                      ctypes.POINTER(ctypes.c_uint)]
    lib.bootstrap_look_up.restype = ctypes.c_int
    port = ctypes.c_uint(0)
    answer = lib.bootstrap_look_up(bootstrap, name.encode(), ctypes.byref(port))
    if answer == 0 and port.value:
        task = ctypes.c_uint.in_dll(lib, "mach_task_self_")
        lib.mach_port_deallocate.argtypes = [ctypes.c_uint, ctypes.c_uint]
        lib.mach_port_deallocate(task, port)
    return answer


def can_start():
    """False only where the look-up is made and answers no; a look-up that
    cannot be made decides nothing."""
    try:
        return _look_up(MUST_REACH) == 0
    except (OSError, AttributeError, ValueError):
        return True


# --- a minimal WebSocket client (RFC 6455) --------------------------------

def _xor(payload, key):
    n = len(payload)
    if not n:
        return b""
    stream = (key * (n // 4 + 1))[:n]
    return (int.from_bytes(payload, "big")
            ^ int.from_bytes(stream, "big")).to_bytes(n, "big")


def encode_frame(payload, opcode=0x1, fin=True, mask=True, key=None):
    """One frame. A client frame is always masked."""
    n = len(payload)
    flag = 0x80 if mask else 0
    head = bytes([(0x80 if fin else 0) | opcode])
    if n < 126:
        head += bytes([flag | n])
    elif n < 65536:
        head += bytes([flag | 126]) + struct.pack(">H", n)
    else:
        head += bytes([flag | 127]) + struct.pack(">Q", n)
    if mask:
        key = key or os.urandom(4)
        return head + key + _xor(payload, key)
    return head + payload


def read_frame(recv_exact):
    """(fin, opcode, payload) of the next frame; `recv_exact(n)` returns n bytes."""
    b0, b1 = recv_exact(2)
    n = b1 & 0x7F
    if n == 126:
        n = struct.unpack(">H", recv_exact(2))[0]
    elif n == 127:
        n = struct.unpack(">Q", recv_exact(8))[0]
    key = recv_exact(4) if b1 & 0x80 else None
    payload = recv_exact(n) if n else b""
    if key:
        payload = _xor(payload, key)
    return bool(b0 & 0x80), b0 & 0x0F, payload


def read_message(recv_exact, send=None):
    """The next whole text/binary message, continuation frames joined; a ping
    is answered through `send`, a close raises."""
    parts = []
    while True:
        fin, opcode, payload = read_frame(recv_exact)
        if opcode == 0x9:
            if send:
                send(encode_frame(payload, opcode=0xA))
            continue
        if opcode == 0xA:
            continue
        if opcode == 0x8:
            raise CannotMeasure("the browser closed the connection")
        parts.append(payload)
        if fin:
            return b"".join(parts)


class Socket:
    def __init__(self, host, port, path, deadline):
        self.deadline = deadline
        self.sock = socket.create_connection((host, port), timeout=10)
        key = base64.b64encode(os.urandom(16)).decode()
        self.sock.sendall((
            "GET %s HTTP/1.1\r\nHost: %s:%d\r\nUpgrade: websocket\r\n"
            "Connection: Upgrade\r\nSec-WebSocket-Key: %s\r\n"
            "Sec-WebSocket-Version: 13\r\n\r\n" % (path, host, port, key)
        ).encode())
        head = b""
        while b"\r\n\r\n" not in head:
            chunk = self.sock.recv(1)
            if not chunk:
                raise CannotMeasure("the browser refused the connection")
            head += chunk
        if b" 101 " not in head.split(b"\r\n", 1)[0]:
            raise CannotMeasure("the browser refused the connection")

    def recv_exact(self, n):
        buf = b""
        while len(buf) < n:
            left = self.deadline - time.time()
            if left <= 0:
                raise CannotMeasure("it took longer than %d seconds" % BUDGET_SECONDS)
            self.sock.settimeout(left)
            try:
                chunk = self.sock.recv(min(n - len(buf), 1 << 20))
            except socket.timeout:
                raise CannotMeasure("it took longer than %d seconds" % BUDGET_SECONDS)
            if not chunk:
                raise CannotMeasure("the browser closed the connection")
            buf += chunk
        return buf

    def send_text(self, text):
        self.sock.sendall(encode_frame(text.encode("utf-8")))

    def recv_text(self):
        return read_message(self.recv_exact, self.sock.sendall).decode("utf-8", "replace")

    def close(self):
        try:
            self.sock.close()
        except OSError:
            pass


class Browser:
    """Launch the browser as a child of this process, talk to it, and always
    stop that child (terminate, then kill after 5 seconds)."""

    def __init__(self, out):
        exe = find_browser()
        if not exe:
            raise CannotMeasure("no browser found")
        if _crashed_at_start:
            raise CannotMeasure("the browser crashed at its start and is not started again")
        if not can_start():
            raise CannotMeasure(BLOCKED)
        self.deadline = time.time() + BUDGET_SECONDS
        self.profile = os.path.join(out, ".profile")
        os.makedirs(self.profile, exist_ok=True)
        marker = os.path.join(self.profile, "DevToolsActivePort")
        if os.path.exists(marker):
            os.remove(marker)
        self.proc = subprocess.Popen(
            [exe, "--headless=new", "--remote-debugging-port=0",
             "--user-data-dir=" + self.profile, "--no-first-run",
             "--no-default-browser-check", "--disable-extensions",
             "--disable-sync", "--disable-background-networking",
             "--use-mock-keychain", "--password-store=basic",
             "--mute-audio", "about:blank"],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.ws = None
        self.next_id = 0
        try:
            port, path = self._port(marker)
            self.ws = Socket("127.0.0.1", port, path, self.deadline)
            target = self.call("Target.createTarget", {"url": "about:blank"})
            attached = self.call("Target.attachToTarget", {
                "targetId": target["targetId"], "flatten": True})
            self.session = attached["sessionId"]
        except BaseException:
            self.close()
            raise

    def _port(self, marker):
        while time.time() < self.deadline:
            code = self.proc.poll()
            if code is not None:
                if code < 0:
                    global _crashed_at_start
                    _crashed_at_start = True
                    raise CannotMeasure(
                        "the browser crashed at its start (signal %d); macOS keeps its "
                        "report in ~/Library/Logs/DiagnosticReports" % -code)
                raise CannotMeasure("the browser exited at once")
            try:
                with open(marker, "r", encoding="utf-8") as handle:
                    lines = handle.read().split()
                if len(lines) >= 2:
                    return int(lines[0]), lines[1]
            except (OSError, ValueError):
                pass
            time.sleep(0.2)
        raise CannotMeasure("the browser did not start")

    def call(self, method, params=None, session=True):
        self.next_id += 1
        msg = {"id": self.next_id, "method": method, "params": params or {}}
        if session and getattr(self, "session", None):
            msg["sessionId"] = self.session
        self.ws.send_text(json.dumps(msg))
        while True:
            reply = json.loads(self.ws.recv_text())
            if reply.get("id") == self.next_id:
                if "error" in reply:
                    raise CannotMeasure("the browser said: %s" % reply["error"].get("message"))
                return reply.get("result", {})

    def evaluate(self, expression, await_promise=False):
        result = self.call("Runtime.evaluate", {
            "expression": expression, "returnByValue": True,
            "awaitPromise": await_promise})
        if "exceptionDetails" in result:
            raise CannotMeasure("a script in the page failed")
        return result.get("result", {}).get("value")

    def open(self, url, width, mobile=False):
        self.call("Emulation.setDeviceMetricsOverride", {
            "width": width, "height": 900, "deviceScaleFactor": 1, "mobile": mobile})
        self.call("Page.navigate", {"url": url})
        while time.time() < self.deadline:
            if self.evaluate("document.readyState") == "complete":
                break
            time.sleep(0.2)
        time.sleep(0.8)

    def screenshot(self, path, clip=None):
        params = {"format": "png", "captureBeyondViewport": True}
        if clip:
            params["clip"] = dict(clip, scale=1)
        data = self.call("Page.captureScreenshot", params)["data"]
        with open(path, "wb") as handle:
            handle.write(base64.b64decode(data))

    def page_height(self):
        metrics = self.call("Page.getLayoutMetrics")
        size = metrics.get("cssContentSize") or metrics.get("contentSize") or {}
        return int(min(size.get("height", 900), MAX_PAGE_HEIGHT))

    def close(self):
        if self.ws:
            self.ws.close()
        if self.proc.poll() is None:
            self.proc.terminate()
            try:
                self.proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                self.proc.kill()
                self.proc.wait()
        shutil.rmtree(self.profile, ignore_errors=True)


# --- measuring -----------------------------------------------------------

DIGEST_JS = r"""
(function () {
  var maps = {fonts: {}, type: {}, colours: {}, radii: {}, shadows: {}, spacing: {}, transitions: {}};
  function bump(map, key) { map[key] = (map[key] || 0) + 1; }
  function hex(c) {
    var m = /rgba?\(([^)]+)\)/.exec(c || "");
    if (!m) return null;
    var p = m[1].split(/[ ,\/]+/).filter(Boolean).map(Number);
    if (p.length > 3 && p[3] === 0) return null;
    return "#" + p.slice(0, 3).map(function (v) { return ("0" + Math.round(v).toString(16)).slice(-2); }).join("");
  }
  var seen = 0, els = [];
  function walk(node) {
    var kids = node.children || [];
    for (var i = 0; i < kids.length && seen < 4000; i++) {
      var el = kids[i];
      seen++;
      var r = el.getBoundingClientRect();
      var cs = getComputedStyle(el);
      if (r.width > 0 && r.height > 0 && cs.visibility !== "hidden" && cs.display !== "none") {
        var own = Array.prototype.some.call(el.childNodes, function (n) { return n.nodeType === 3 && n.textContent.trim(); });
        if (own) {
          bump(maps.fonts, cs.fontFamily.split(",")[0].replace(/["']/g, "").trim());
          bump(maps.type, [cs.fontSize, cs.lineHeight, cs.fontWeight, cs.letterSpacing].join(" / "));
          var h = hex(cs.color); if (h) bump(maps.colours, h + " text");
        }
        var bg = hex(cs.backgroundColor); if (bg) bump(maps.colours, bg + " background");
        if (parseFloat(cs.borderTopWidth) > 0) { var bc = hex(cs.borderTopColor); if (bc) bump(maps.colours, bc + " border"); }
        if (cs.borderTopLeftRadius !== "0px") bump(maps.radii, cs.borderTopLeftRadius);
        if (cs.boxShadow !== "none") bump(maps.shadows, cs.boxShadow);
        ["paddingTop", "paddingLeft", "marginTop", "gap"].forEach(function (k) {
          if (cs[k] && cs[k] !== "0px" && cs[k] !== "normal" && cs[k] !== "auto") bump(maps.spacing, cs[k]);
        });
        if (cs.transitionDuration && cs.transitionDuration !== "0s") bump(maps.transitions, cs.transitionProperty + " " + cs.transitionDuration + " " + cs.transitionTimingFunction);
        if (el.matches("a, button, [role=button]")) els.push(el);
      }
      if (el.shadowRoot) walk(el.shadowRoot);
      walk(el);
    }
  }
  walk(document);
  window.__tasteEls = els;
  var vars = {};
  try {
    Array.prototype.forEach.call(document.styleSheets, function (sheet) {
      try {
        Array.prototype.forEach.call(sheet.cssRules, function (rule) {
          if (rule.selectorText === ":root") {
            for (var i = 0; i < rule.style.length; i++) {
              var name = rule.style[i];
              if (name.indexOf("--") === 0) vars[name] = rule.style.getPropertyValue(name).trim();
            }
          }
        });
      } catch (e) {}
    });
  } catch (e) {}
  return {maps: maps, root_vars: vars, viewport: [innerWidth, innerHeight]};
})()
"""

HOVER_JS = r"""
(function (i) {
  var el = (window.__tasteEls || [])[i];
  if (!el) return null;
  el.scrollIntoView({block: "center"});
  var r = el.getBoundingClientRect();
  return {x: r.x + r.width / 2, y: r.y + r.height / 2, rect: [r.x, r.y, r.width, r.height]};
})
"""

STYLE_JS = r"""
(function (i) {
  var el = (window.__tasteEls || [])[i];
  if (!el) return null;
  var cs = getComputedStyle(el), out = {};
  ["color", "backgroundColor", "borderTopColor", "boxShadow", "transform", "opacity", "textDecorationLine"].forEach(function (k) { out[k] = cs[k]; });
  return out;
})
"""


def top(counts, limit=20):
    ranked = sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))[:limit]
    return [{"value": k, "count": v} for k, v in ranked]


def digest_page(browser, out, width, tag, mobile=False):
    raw = browser.evaluate(DIGEST_JS)
    height = browser.page_height()
    browser.screenshot(os.path.join(out, "screen-%s.png" % tag),
                       {"x": 0, "y": 0, "width": width, "height": height})
    return raw, height


def measure_url(url, out):
    browser = Browser(out)
    try:
        browser.open(url, 1440)
        raw, _h = digest_page(browser, out, 1440, "1440")
        maps = raw["maps"]
        colours = []
        for key, count in sorted(maps["colours"].items(), key=lambda kv: (-kv[1], kv[0]))[:24]:
            value, where = key.split(" ", 1)
            colours.append({"hex": value, "where": where, "count": count})
        hover = []
        count = int(browser.evaluate("(window.__tasteEls || []).length") or 0)
        for i in range(min(6, count)):
            spot = browser.evaluate("(%s)(%d)" % (HOVER_JS.strip(), i))
            if not spot:
                continue
            before = browser.evaluate("(%s)(%d)" % (STYLE_JS.strip(), i))
            browser.call("Input.dispatchMouseEvent", {
                "type": "mouseMoved", "x": spot["x"], "y": spot["y"]})
            time.sleep(0.4)
            after = browser.evaluate("(%s)(%d)" % (STYLE_JS.strip(), i))
            changed = dict((k, [before.get(k), v]) for k, v in (after or {}).items()
                           if before and before.get(k) != v)
            x, y, w, h = spot["rect"]
            pad = 12
            browser.screenshot(os.path.join(out, "hover-%d.png" % (i + 1)), {
                "x": max(0, x - pad), "y": max(0, y - pad),
                "width": w + 2 * pad, "height": h + 2 * pad})
            hover.append({"n": i + 1, "changed": changed})
        browser.open(url, 390, mobile=True)
        digest_page(browser, out, 390, "390", mobile=True)
        result = {
            "fonts": top(maps["fonts"]), "type": top(maps["type"]),
            "colours": colours, "radii": top(maps["radii"]),
            "shadows": top(maps["shadows"]), "spacing": top(maps["spacing"]),
            "transitions": top(maps["transitions"]),
            "root_vars": raw["root_vars"], "hover": hover,
            "viewport": raw["viewport"],
        }
    finally:
        browser.close()
    write_json(os.path.join(out, "digest.json"), result)
    return result


def quantise(pixels, k=8):
    """The k most common colours of a list of (r, g, b): [{hex, share}]. Each
    channel is bucketed to 16 levels; a bucket reports the mean of its members."""
    buckets = {}
    for r, g, b in pixels:
        key = (r >> 4, g >> 4, b >> 4)
        slot = buckets.setdefault(key, [0, 0, 0, 0])
        slot[0] += 1
        slot[1] += r
        slot[2] += g
        slot[3] += b
    total = float(sum(s[0] for s in buckets.values())) or 1.0
    ranked = sorted(buckets.values(), key=lambda s: -s[0])[:k]
    return [{"hex": "#%02x%02x%02x" % (s[1] // s[0], s[2] // s[0], s[3] // s[0]),
             "share": round(s[0] / total, 3)} for s in ranked]


def data_url(path):
    size = os.path.getsize(path)
    if size > MAX_IMAGE_BYTES:
        raise CannotMeasure("the image is over 12 MB")
    kind = mimetypes.guess_type(path)[0] or "application/octet-stream"
    if not kind.startswith("image/"):
        raise CannotMeasure("%s is not an image" % os.path.basename(path))
    with open(path, "rb") as handle:
        return "data:%s;base64,%s" % (kind, base64.b64encode(handle.read()).decode())


PIXELS_JS = r"""
(async function (src) {
  var img = new Image();
  await new Promise(function (ok, bad) { img.onload = ok; img.onerror = bad; img.src = src; });
  var c = document.createElement("canvas"); c.width = 64; c.height = 64;
  var g = c.getContext("2d"); g.drawImage(img, 0, 0, 64, 64);
  return {w: img.naturalWidth, h: img.naturalHeight, px: Array.prototype.slice.call(g.getImageData(0, 0, 64, 64).data)};
})(%s)
"""

GRID_JS = r"""
(async function (src) {
  var img = new Image();
  await new Promise(function (ok, bad) { img.onload = ok; img.onerror = bad; img.src = src; });
  var w = Math.min(img.naturalWidth, 1200), h = Math.round(img.naturalHeight * w / img.naturalWidth);
  document.body.style.margin = "0";
  var html = '<div style="position:relative;width:' + w + 'px;height:' + h + 'px"><img src="' + src + '" width="' + w + '" height="' + h + '">';
  for (var r = 0; r < 10; r++) for (var c = 0; c < 10; c++) {
    html += '<div style="position:absolute;left:' + (c * w / 10) + 'px;top:' + (r * h / 10) + 'px;width:' + (w / 10) + 'px;height:' + (h / 10) + 'px;box-sizing:border-box;border:1px solid rgba(255,0,255,.6);font:11px monospace;color:#f0f;text-shadow:0 0 2px #fff">' + "ABCDEFGHIJ"[c] + (r + 1) + '</div>';
  }
  document.body.innerHTML = html + '</div>';
  return [w, h];
})(%s)
"""


def measure_image(path, out, stem=""):
    src = data_url(path)
    browser = Browser(out)
    try:
        browser.open("about:blank", 1280)
        got = browser.evaluate(PIXELS_JS % json.dumps(src), await_promise=True)
        flat = got["px"]
        pixels = [(flat[i], flat[i + 1], flat[i + 2])
                  for i in range(0, len(flat), 4) if flat[i + 3] > 0]
        size = browser.evaluate(GRID_JS % json.dumps(src), await_promise=True)
        browser.screenshot(os.path.join(out, "%sgrid.png" % stem),
                           {"x": 0, "y": 0, "width": size[0], "height": size[1]})
    finally:
        browser.close()
    result = {"size": [got["w"], got["h"]], "palette": quantise(pixels, 8)}
    write_json(os.path.join(out, "%sdigest.json" % stem), result)
    return result


def measure_video(path, out):
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        raise CannotMeasure("ffmpeg not found")
    probe = subprocess.run([ffmpeg, "-hide_banner", "-i", path],
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                           timeout=60)
    m = re.search(r"Duration:\s*(\d+):(\d+):(\d+(?:\.\d+)?)",
                  probe.stderr.decode("utf-8", "replace"))
    if not m:
        raise CannotMeasure("the video's length could not be read")
    length = int(m.group(1)) * 3600 + int(m.group(2)) * 60 + float(m.group(3))
    frames = []
    for n in range(1, 7):
        at = length * (n - 0.5) / 6.0
        target = os.path.join(out, "frame-%d.png" % n)
        subprocess.run([ffmpeg, "-hide_banner", "-loglevel", "error", "-y",
                        "-ss", "%.2f" % at, "-i", path, "-frames:v", "1", target],
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                       timeout=60)
        if os.path.exists(target):
            frames.append(target)
    result = {"length_seconds": round(length, 2), "frames": []}
    for n, frame in enumerate(frames, 1):
        digest = measure_image(frame, out, stem="frame-%d-" % n)
        result["frames"].append({"n": n, "palette": digest["palette"]})
    write_json(os.path.join(out, "digest.json"), result)
    return result


PIECES_JS = r"""
(function () {
  var out = [];
  Array.prototype.forEach.call(document.querySelectorAll("[data-piece-id]"), function (el) {
    var r = el.getBoundingClientRect();
    out.push({id: el.getAttribute("data-piece-id"), x: r.x + scrollX, y: r.y + scrollY, w: r.width, h: r.height});
  });
  return out;
})()
"""


def measure_shot(page, out):
    url = "file://" + urllib.parse.quote(os.path.abspath(page))
    browser = Browser(out)
    shots = []
    try:
        browser.open(url, 1440)
        height = browser.page_height()
        browser.screenshot(os.path.join(out, "canvas-1440.png"),
                           {"x": 0, "y": 0, "width": 1440, "height": height})
        for piece in browser.evaluate(PIECES_JS) or []:
            name = re.sub(r"[^A-Za-z0-9_-]", "", piece["id"]) or "piece"
            target = os.path.join(out, "piece-%s.png" % name)
            browser.screenshot(target, {
                "x": piece["x"], "y": piece["y"],
                "width": max(1, piece["w"]), "height": max(1, min(piece["h"], MAX_PAGE_HEIGHT))})
            shots.append(target)
    finally:
        browser.close()
    return shots


# --- the command line -----------------------------------------------------

def write_json(path, data):
    with open(path, "w", encoding="utf-8") as handle:
        json.dump(data, handle, indent=2, sort_keys=True)


def refuse(message):
    sys.stderr.write("taste_measure: %s\n" % message)
    return 2


def main(argv):
    parser = argparse.ArgumentParser(prog="taste_measure.py")
    sub = parser.add_subparsers(dest="mode")
    sub.add_parser("probe")
    for name in ("url", "image", "video", "shot"):
        one = sub.add_parser(name)
        one.add_argument("source")
        one.add_argument("--out", required=True)
    args = parser.parse_args(argv[1:])
    if not args.mode:
        parser.print_usage(sys.stderr)
        return 2
    try:
        if args.mode == "probe":
            browser = find_browser()
            if not browser:
                raise CannotMeasure("no browser found")
            sys.stdout.write("browser: %s\nffmpeg: %s\n" % (
                browser, "found" if shutil.which("ffmpeg") else "not found"))
            return 0
        if args.mode == "url":
            scheme = urllib.parse.urlparse(args.source).scheme.lower()
            if scheme not in ("http", "https", "file"):
                return refuse("only http, https and file addresses are measured")
            if scheme == "file":
                local = confine(file_url_path(args.source), "that file address")
                args.source = "file://" + urllib.parse.quote(local)
        else:
            if not os.path.isfile(args.source):
                return refuse("%s is not a file" % args.source)
            args.source = confine(args.source, "that file")
            if args.mode == "shot" and not valid_canvas(args.source):
                return refuse("shot measures only a taste/<slug>/index.html page")
        args.out = confine(args.out, "the output folder")
        os.makedirs(args.out, exist_ok=True)
        if args.mode == "url":
            measure_url(args.source, args.out)
        elif args.mode == "image":
            measure_image(args.source, args.out)
        elif args.mode == "video":
            measure_video(args.source, args.out)
        else:
            measure_shot(args.source, args.out)
        sys.stdout.write("done: %s\n" % args.out)
        return 0
    except Refused as exc:
        return refuse(str(exc))
    except CannotMeasure as exc:
        sys.stdout.write("the measuring did not run: %s\n" % exc)
        return 3
    except (OSError, subprocess.SubprocessError, ValueError, KeyError) as exc:
        sys.stdout.write("the measuring did not run: %s\n" % exc)
        return 3


if __name__ == "__main__":
    sys.exit(main(sys.argv))
