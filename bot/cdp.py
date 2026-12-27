"""Control a dedicated Brave game tab without taking Windows keyboard focus."""

from __future__ import annotations

import base64
import hashlib
from http.client import HTTPConnection
import io
import json
from pathlib import Path
import secrets
import socket
import struct
import subprocess
import time
from urllib.parse import urlsplit

from PIL import Image


GAME_URL = "https://wow.aethus.pl/"
DEFAULT_PROFILE = Path("artifacts/background-brave")
VIEW_WIDTH = 1727
VIEW_HEIGHT = 1271
CHROME_TOP = 100


def _read_exact(sock: socket.socket, size: int) -> bytes:
    chunks = bytearray()
    while len(chunks) < size:
        part = sock.recv(size - len(chunks))
        if not part:
            raise ConnectionError("Brave closed the DevTools connection")
        chunks.extend(part)
    return bytes(chunks)


class _WebSocket:
    """Small RFC 6455 client for the loopback DevTools connection."""

    def __init__(self, url: str) -> None:
        parsed = urlsplit(url)
        if parsed.scheme != "ws" or parsed.hostname != "127.0.0.1":
            raise ValueError("Only the local Brave DevTools socket is allowed")
        self.sock = socket.create_connection((parsed.hostname, parsed.port or 80), timeout=15)
        self.sock.settimeout(15)
        key = base64.b64encode(secrets.token_bytes(16)).decode("ascii")
        request = (f"GET {parsed.path} HTTP/1.1\r\n"
                   f"Host: 127.0.0.1:{parsed.port}\r\n"
                   "Upgrade: websocket\r\nConnection: Upgrade\r\n"
                   f"Sec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n\r\n")
        self.sock.sendall(request.encode("ascii"))
        response = bytearray()
        while b"\r\n\r\n" not in response:
            if len(response) > 32768:
                raise ConnectionError("Brave returned an oversized WebSocket handshake")
            response.extend(_read_exact(self.sock, 1))
        headers = bytes(response).decode("latin1")
        expected = base64.b64encode(hashlib.sha1(
            (key + "258EAFA5-E914-47DA-95CA-C5AB0DC85B11").encode("ascii")
        ).digest()).decode("ascii")
        if not headers.startswith("HTTP/1.1 101 ") or f"Sec-WebSocket-Accept: {expected}".lower() not in headers.lower():
            self.sock.close()
            raise ConnectionError("Brave refused the DevTools WebSocket handshake")

    def send(self, message: str, opcode: int = 1) -> None:
        payload = message.encode("utf-8") if isinstance(message, str) else message
        length = len(payload)
        header = bytearray([0x80 | opcode])
        if length < 126:
            header.append(0x80 | length)
        elif length < 65536:
            header.extend((0x80 | 126,))
            header.extend(struct.pack("!H", length))
        else:
            header.extend((0x80 | 127,))
            header.extend(struct.pack("!Q", length))
        mask = secrets.token_bytes(4)
        masked = bytearray(payload)
        for i in range(length):
            masked[i] ^= mask[i % 4]
        self.sock.sendall(header + mask + masked)

    def receive(self) -> str:
        parts: list[bytes] = []
        while True:
            first, second = _read_exact(self.sock, 2)
            fin, opcode = bool(first & 0x80), first & 0x0F
            length = second & 0x7F
            if length == 126:
                length = struct.unpack("!H", _read_exact(self.sock, 2))[0]
            elif length == 127:
                length = struct.unpack("!Q", _read_exact(self.sock, 8))[0]
            if length > 32 * 1024 * 1024:
                raise ConnectionError("Brave sent an oversized DevTools frame")
            mask = _read_exact(self.sock, 4) if second & 0x80 else None
            payload = bytearray(_read_exact(self.sock, length))
            if mask:
                for i in range(length):
                    payload[i] ^= mask[i % 4]
            if opcode == 8:
                raise ConnectionError("Brave closed the DevTools tab")
            if opcode == 9:
                self.send(bytes(payload), opcode=10)
                continue
            if opcode not in (0, 1):
                continue
            parts.append(bytes(payload))
            if fin:
                return b"".join(parts).decode("utf-8")

    def close(self) -> None:
        self.sock.close()


def _brave_executable() -> Path:
    for path in (Path(r"C:\Program Files\BraveSoftware\Brave-Browser\Application\brave.exe"),
                 Path(r"C:\Program Files (x86)\BraveSoftware\Brave-Browser\Application\brave.exe")):
        if path.is_file():
            return path
    raise FileNotFoundError("Brave is niet gevonden in Program Files")


def _endpoint(profile: Path) -> str:
    lines = (profile / "DevToolsActivePort").read_text(encoding="ascii").splitlines()
    port = int(lines[0])
    browser = _devtools_json(port, "/json/version")
    if not browser["webSocketDebuggerUrl"].endswith(lines[1]):
        raise ConnectionError("DevTools port belongs to another Brave process")
    tabs = _devtools_json(port, "/json/list")
    pages = [tab for tab in tabs if tab.get("type") == "page" and tab.get("url", "").startswith(GAME_URL)]
    if len(pages) == 1:
        return pages[0]["webSocketDebuggerUrl"]
    if not pages:
        raise RuntimeError("Geen Azeroth Survivors-tabblad gevonden in achtergrond-Brave")
    visible = [tab for tab in pages if _tab_visibility(tab) == "visible"]
    if len(visible) == 1:
        return visible[0]["webSocketDebuggerUrl"]
    raise RuntimeError(
        f"{len(pages)} speltabbladen gevonden. Activeer het gewenste tabblad in Brave "
        "of sluit de extra speltabbladen en start de bewaker opnieuw.")


def _tab_visibility(tab: dict) -> str | None:
    """Probe a page without activating it or changing desktop focus."""
    connection = None
    try:
        connection = _WebSocket(tab["webSocketDebuggerUrl"])
        connection.sock.settimeout(2)
        connection.send(json.dumps({
            "id": 1, "method": "Runtime.evaluate",
            "params": {"expression": "document.visibilityState", "returnByValue": True},
        }))
        while True:
            response = json.loads(connection.receive())
            if response.get("id") == 1:
                return response.get("result", {}).get("result", {}).get("value")
    except (OSError, ConnectionError, KeyError, ValueError):
        return None
    finally:
        if connection is not None:
            connection.close()


def _devtools_json(port: int, path: str) -> dict | list:
    connection = HTTPConnection("127.0.0.1", port, timeout=2)
    try:
        connection.request("GET", path)
        response = connection.getresponse()
        if response.status != 200:
            raise ConnectionError(f"DevTools returned HTTP {response.status}")
        return json.load(response)
    finally:
        connection.close()


class CdpSession:
    """Screenshots and input for one game tab in an isolated Brave profile."""

    def __init__(self, profile: Path, websocket_url: str) -> None:
        self.profile = profile
        self.socket = _WebSocket(websocket_url)
        self.closed = False
        self.next_id = 0
        self.call("Page.enable")
        self.call("Emulation.setFocusEmulationEnabled", {"enabled": True})
        self._refresh_viewport()

    def _refresh_viewport(self) -> None:
        result = self.call("Runtime.evaluate", {
            "expression": "({width: innerWidth, height: innerHeight, dpr: devicePixelRatio})",
            "returnByValue": True,
        })["result"]["value"]
        self.css_width = float(result["width"])
        self.css_height = float(result["height"])
        self.dpr = float(result["dpr"])

    @classmethod
    def connect(cls, profile: Path = DEFAULT_PROFILE, *, launch: bool = False) -> "CdpSession":
        profile = profile.resolve()
        try:
            return cls(profile, _endpoint(profile))
        except (FileNotFoundError, ConnectionError, OSError, ValueError):
            if not launch:
                raise
        profile.mkdir(parents=True, exist_ok=True)
        subprocess.Popen([
            str(_brave_executable()), f"--user-data-dir={profile}",
            "--remote-debugging-port=0", "--new-window", "--no-first-run",
            "--no-default-browser-check", "--disable-background-timer-throttling",
            "--disable-renderer-backgrounding", "--disable-backgrounding-occluded-windows",
            f"--window-size={VIEW_WIDTH},{VIEW_HEIGHT + CHROME_TOP}", GAME_URL,
        ], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        deadline = time.monotonic() + 45
        while time.monotonic() < deadline:
            try:
                return cls(profile, _endpoint(profile))
            except (FileNotFoundError, ConnectionError, OSError, ValueError, RuntimeError):
                time.sleep(.5)
        raise TimeoutError("Background Brave did not open the game tab")

    def call(self, method: str, params: dict | None = None) -> dict:
        self.next_id += 1
        request_id = self.next_id
        try:
            self.socket.send(json.dumps({"id": request_id, "method": method, "params": params or {}}))
            while True:
                response = json.loads(self.socket.receive())
                if response.get("id") == request_id:
                    if "error" in response:
                        raise RuntimeError(f"DevTools {method}: {response['error']}")
                    return response.get("result", {})
        except (OSError, ConnectionError):
            self.closed = True
            raise

    def capture(self) -> Image.Image:
        raw = base64.b64decode(self.call("Page.captureScreenshot", {
            "format": "jpeg", "quality": 85, "fromSurface": True,
        })["data"])
        page = Image.open(io.BytesIO(raw)).convert("RGB")
        if (abs(page.width - round(self.css_width * self.dpr)) > 2 or
                abs(page.height - round(self.css_height * self.dpr)) > 2):
            self._refresh_viewport()
        page = page.resize((VIEW_WIDTH, VIEW_HEIGHT), Image.Resampling.BILINEAR)
        frame = Image.new("RGB", (VIEW_WIDTH, VIEW_HEIGHT + CHROME_TOP))
        frame.paste(page, (0, CHROME_TOP))
        return frame

    def key(self, vk: int, *, up: bool) -> None:
        if 65 <= vk <= 90:
            key, code = chr(vk).lower(), f"Key{chr(vk)}"
        elif 48 <= vk <= 57:
            key, code = chr(vk), f"Digit{chr(vk)}"
        else:
            key, code = {13: ("Enter", "Enter"), 27: ("Escape", "Escape"),
                         32: (" ", "Space"), 38: ("ArrowUp", "ArrowUp")}[vk]
        self.call("Input.dispatchKeyEvent", {
            "type": "keyUp" if up else "rawKeyDown", "key": key, "code": code,
            "windowsVirtualKeyCode": vk, "nativeVirtualKeyCode": vk,
        })

    def _css_point(self, x: int, y: int) -> tuple[float, float]:
        if not (0 <= x < VIEW_WIDTH and CHROME_TOP <= y < VIEW_HEIGHT + CHROME_TOP):
            raise ValueError(f"Position outside background game viewport: {(x, y)}")
        return x * self.css_width / VIEW_WIDTH, (y - CHROME_TOP) * self.css_height / VIEW_HEIGHT

    def move(self, x: int, y: int) -> None:
        px, py = self._css_point(x, y)
        self.call("Input.dispatchMouseEvent", {"type": "mouseMoved", "x": px, "y": py})

    def click(self, x: int, y: int, *, button: str = "left") -> None:
        self.move(x, y)
        if button not in {"left", "right"}:
            raise ValueError(f"Unsupported mouse button: {button}")
        px, py = self._css_point(x, y)
        for event in ("mousePressed", "mouseReleased"):
            self.call("Input.dispatchMouseEvent", {
                "type": event, "x": px, "y": py, "button": button,
                "buttons": (1 if button == "left" else 2) if event == "mousePressed" else 0,
                "clickCount": 1,
            })
            if event == "mousePressed":
                time.sleep(.05)

    def close(self) -> None:
        if not self.closed:
            self.socket.close()
            self.closed = True

    def __enter__(self) -> "CdpSession":
        return self

    def __exit__(self, *_exc: object) -> None:
        self.close()
