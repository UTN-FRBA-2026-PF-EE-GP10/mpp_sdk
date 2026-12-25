"""Host side of the dimmer firmware update over Wi-Fi.

The frames mirror ``firmware/dimmer-link/src/ota.rs``. See docs/hardware_v1/dimmer_ota.md.
The current firmware has the update switched off.
"""

import hashlib
import hmac
import socket

OTA_PORT = 3232
MAGIC = b"DOTA1"
NONCE_LEN = 32
MAX_IMAGE_LEN = 0x1E0000
MIN_KEY_LEN = 16
# First byte of every ESP32 app image.
_IMAGE_MAGIC = 0xE9
_CHUNK = 4096

_REPLIES = {
    1: "wrong key",
    2: "wrong length, or the transfer stopped",
    3: "refused: the lamp is not off, or the update window is closing",
    4: "the image is corrupt or not an app",
    5: "flash write failed",
}


class OtaError(RuntimeError):
    """The update did not happen. The dimmer keeps its old firmware."""


def build_header(key: bytes, nonce: bytes, image: bytes) -> bytes:
    """Length, SHA-256 and HMAC of ``image`` for the dimmer's ``nonce``."""
    signed = len(image).to_bytes(4, "big") + hashlib.sha256(image).digest()
    return signed + hmac.new(key, nonce + signed, hashlib.sha256).digest()


def check_image(image: bytes) -> None:
    if not image or image[0] != _IMAGE_MAGIC:
        raise ValueError("not an ESP32 app image (make it with espflash save-image)")
    if len(image) > MAX_IMAGE_LEN:
        raise ValueError(f"image is {len(image)} bytes, the slot holds {MAX_IMAGE_LEN}")


def _read_exact(sock: socket.socket, length: int) -> bytes:
    data = b""
    while len(data) < length:
        chunk = sock.recv(length - len(data))
        if not chunk:
            raise OtaError("the dimmer closed the connection")
        data += chunk
    return data


def _expect_ok(sock: socket.socket) -> None:
    code = _read_exact(sock, 1)[0]
    if code != 0:
        raise OtaError(_REPLIES.get(code, f"unknown reply {code}"))


def upload(sock: socket.socket, key: bytes, image: bytes) -> None:
    """Send ``image`` over a fresh connection. Returns when the dimmer accepted it."""
    check_image(image)
    if len(key) < MIN_KEY_LEN:
        raise ValueError(f"the key needs at least {MIN_KEY_LEN} characters")
    greeting = _read_exact(sock, len(MAGIC) + NONCE_LEN)
    if not greeting.startswith(MAGIC):
        raise OtaError("not a dimmer, or another update protocol version")
    sock.sendall(build_header(key, greeting[len(MAGIC) :], image))
    _expect_ok(sock)
    try:
        for start in range(0, len(image), _CHUNK):
            sock.sendall(image[start : start + _CHUNK])
    except ConnectionError:
        # The dimmer says why before it closes.
        pass
    _expect_ok(sock)


def update(host: str, key: bytes, image: bytes, *, port: int = OTA_PORT) -> None:
    with socket.create_connection((host, port), timeout=15.0) as sock:
        upload(sock, key, image)
