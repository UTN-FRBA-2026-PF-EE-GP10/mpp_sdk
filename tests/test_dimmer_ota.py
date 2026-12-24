import socket
import threading

import pytest

from mpp_sdk.io.dimmer_ota import MAX_IMAGE_LEN, OtaError, build_header, upload

KEY = b"0123456789abcdef"
NONCE = bytes([7] * 32)
IMAGE = b"\xe9" + bytes(10_000)
# The same vector is in firmware/dimmer-link/src/ota.rs.
VECTOR = (
    "000000056105d6cc76af400325e94d588ce511be5bfdbb73b437dc51eca43917d7a43e3d"
    "86f802930c8079b06b8fc29448e28207f38184b452845ffa1620b5e41a63dc85"
)


def test_header_matches_the_firmware_vector():
    assert build_header(KEY, NONCE, b"image").hex() == VECTOR


def _fake_dimmer(sock, replies, received):
    with sock:
        sock.sendall(b"DOTA1" + NONCE)
        header = sock.recv(68, socket.MSG_WAITALL)
        received.append(header)
        sock.sendall(bytes([replies[0]]))
        if replies[0] == 0:
            received.append(sock.recv(len(IMAGE), socket.MSG_WAITALL))
            sock.sendall(bytes([replies[1]]))


def _run(replies, image=IMAGE):
    host, device = socket.socketpair()
    received = []
    thread = threading.Thread(target=_fake_dimmer, args=(device, replies, received))
    thread.start()
    try:
        with host:
            upload(host, KEY, image)
    finally:
        thread.join(timeout=5)
    return received


def test_upload_sends_header_then_image():
    header, body = _run([0, 0])
    assert header == build_header(KEY, NONCE, IMAGE)
    assert body == IMAGE


@pytest.mark.parametrize(("replies", "text"), [([1], "wrong key"), ([0, 4], "corrupt")])
def test_upload_reports_a_refusal(replies, text):
    with pytest.raises(OtaError, match=text):
        _run(replies)


@pytest.mark.parametrize("image", [b"", b"ELF", b"\xe9" * (MAX_IMAGE_LEN + 1)])
def test_bad_image_is_rejected_before_sending(image):
    host, device = socket.socketpair()
    with host, device, pytest.raises(ValueError):
        upload(host, KEY, image)
