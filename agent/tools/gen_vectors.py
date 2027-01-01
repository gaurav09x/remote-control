"""Generate cross-language test vectors for the Android unit tests.

    python tools/gen_vectors.py

Writes:
  android/app/src/test/resources/vectors.properties  (read by the Kotlin test)
  docs/protocol_vectors.json                          (human-readable copy)

If the Python protocol changes, rerun this and commit both files.
"""
from __future__ import annotations

import json
import os
import struct
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from remotecontrol.crypto import (  # noqa: E402
    DIR_C2H,
    DIR_H2C,
    derive_master_key,
    derive_session_key,
    derive_wake_key,
)
from remotecontrol.inputs import InputEvent, encode_input  # noqa: E402
from remotecontrol.protocol import (  # noqa: E402
    T_HELLO,
    T_HELLO_ACK,
    T_WAKE,
    T_WAKE_ACK,
    WAKE_STATE_STARTED,
    SecureChannel,
    WakeChannel,
    encode_clipboard_text,
    fragment_frame,
    pack_audio,
    pack_audio_config,
    pack_audio_state,
    pack_clipboard_ack,
    pack_clipboard_data,
    pack_codec_req,
    pack_codec_state,
    pack_file_accept,
    pack_file_chunk,
    pack_file_chunk_ack,
    pack_file_done,
    pack_file_offer,
    pack_file_result,
    pack_idle,
    pack_monitors_result,
    pack_power,
    pack_power_result,
    pack_wake,
    pack_wake_ack,
)
from remotecontrol.qr import make_qr_matrix, pairing_payload  # noqa: E402

CODE = "123456"
HOST_ID_HEX = "0011223344556677"
SESSION = 0x11223344
WAKE_SESSION = 0x55667788
WAKE_TIME_NS = 1_797_000_000_000_000_000
WAKE_NONCE_HEX = "000102030405060708090a0b0c0d0e0f"
QR_PAIRING = pairing_payload(
    CODE, HOST_ID_HEX, "192.168.1.20", 47800, 47822, "aabbccddeeff"
)
QR_LONG = pairing_payload(
    "k" * 64, HOST_ID_HEX, "192.168.100.200", 47800, 0, ""
)


def main() -> int:
    host_id = bytes.fromhex(HOST_ID_HEX)
    master = derive_master_key(CODE, host_id)
    key_c2h = derive_session_key(master, SESSION, DIR_C2H)
    key_h2c = derive_session_key(master, SESSION, DIR_H2C)

    c2h = SecureChannel(master, SESSION, DIR_C2H)
    hello_packet = c2h.seal(T_HELLO, b"\x01")

    h2c = SecureChannel(master, SESSION, DIR_H2C)
    hello_ack_payload = struct.pack("<HHHB", 1280, 720, 60, 0)
    hello_ack_packet = h2c.seal(T_HELLO_ACK, hello_ack_payload)

    # Wake packets use their own session, keys and sequence. The phone seals a
    # T_WAKE (direction C2H); the helper seals a T_WAKE_ACK (direction H2C).
    key_wake_c2h = derive_wake_key(master, WAKE_SESSION, DIR_C2H)
    key_wake_h2c = derive_wake_key(master, WAKE_SESSION, DIR_H2C)
    wake_nonce = bytes.fromhex(WAKE_NONCE_HEX)
    phone_tx = WakeChannel(master, WAKE_SESSION, DIR_C2H)
    wake_packet = phone_tx.seal(T_WAKE, pack_wake(WAKE_TIME_NS, wake_nonce))
    helper_tx = WakeChannel(master, WAKE_SESSION, DIR_H2C)
    wake_ack_packet = helper_tx.seal(
        T_WAKE_ACK, pack_wake_ack(wake_nonce, WAKE_STATE_STARTED)
    )

    inputs = {
        "input_mouse_move": encode_input(7, InputEvent.mouse_move(6553, 13107)),
        "input_mouse_button": encode_input(8, InputEvent.mouse_button(1, True, 100, 200)),
        "input_wheel": encode_input(9, InputEvent.wheel(0, -3)),
        "input_key": encode_input(10, InputEvent.key(0xFF0D, True, 3)),
        "input_key_ext": encode_input(13, InputEvent.key_ext(0x1008FF14, True, 0)),
        "input_text": encode_input(11, InputEvent.text_event("hi")),
        "input_close": encode_input(12, InputEvent.close()),
    }

    video_data = bytes(range(256)) * 10  # 2560 bytes
    # Video flows host -> client, so seal with the h2c channel (seq continues
    # after hello_ack).
    fragments = fragment_frame(
        h2c, 5, video_data, 111, 222, 1280, 720, True, mtu=1200
    )

    qr_short = make_qr_matrix(QR_PAIRING.encode("ascii"))
    qr_long = make_qr_matrix(QR_LONG.encode("ascii"))

    props = {
        "code": CODE,
        "host_id": HOST_ID_HEX,
        "session": str(SESSION),
        "master": master.hex(),
        "key_c2h": key_c2h.hex(),
        "key_h2c": key_h2c.hex(),
        "hello_packet": hello_packet.hex(),
        "hello_ack_packet": hello_ack_packet.hex(),
        "wake_session": str(WAKE_SESSION),
        "wake_time_ns": str(WAKE_TIME_NS),
        "wake_nonce": WAKE_NONCE_HEX,
        "wake_state": str(WAKE_STATE_STARTED),
        "key_wake_c2h": key_wake_c2h.hex(),
        "key_wake_h2c": key_wake_h2c.hex(),
        "wake_packet": wake_packet.hex(),
        "wake_ack_packet": wake_ack_packet.hex(),
        "input_mouse_move": inputs["input_mouse_move"].hex(),
        "input_mouse_button": inputs["input_mouse_button"].hex(),
        "input_wheel": inputs["input_wheel"].hex(),
        "input_key": inputs["input_key"].hex(),
        "input_key_ext": inputs["input_key_ext"].hex(),
        "input_text": inputs["input_text"].hex(),
        "input_close": inputs["input_close"].hex(),
        "idle_idle": pack_idle(True).hex(),
        "idle_active": pack_idle(False).hex(),
        "power_lock": pack_power(1).hex(),
        "power_result_ok": pack_power_result(1, 0).hex(),
        "power_result_not_supported": pack_power_result(4, 1).hex(),
        "monitors_select": bytes([1]).hex(),
        "monitors_result": pack_monitors_result(
            0, [(1920, 1080, True), (2560, 1440, False)]
        ).hex(),
        "clipboard_set": encode_clipboard_text("hi \u2713").hex(),
        "clipboard_data_ok": pack_clipboard_data(0, "laptop text \u2713").hex(),
        "clipboard_data_error": pack_clipboard_data(1, "").hex(),
        "audio_frame": pack_audio(
            7, 1_797_000_000_000_000_000, 0x03, 4, bytes([0xF8, 0xFF, 0xFE, 0x01])
        ).hex(),
        "audio_state_off": pack_audio_state(0, 0).hex(),
        "audio_state_on": pack_audio_state(1, 0).hex(),
        "audio_state_unavailable": pack_audio_state(2, 1).hex(),
        "audio_config_default": pack_audio_config(64).hex(),
        "audio_config_clamped_low": pack_audio_config(1).hex(),
        "audio_config_clamped_high": pack_audio_config(999).hex(),
        "clipboard_ack_ok": pack_clipboard_ack(0).hex(),
        "codec_req_h264": pack_codec_req(1).hex(),
        "codec_req_hevc": pack_codec_req(2).hex(),
        "codec_state_ok": pack_codec_state(1, 0).hex(),
        "codec_state_failed": pack_codec_state(2, 2).hex(),
        "clipboard_ack_error": pack_clipboard_ack(1).hex(),
        # File transfer (#138): payloads only, no sealing. xid 0x01020304.
        "file_offer": pack_file_offer(
            0x01020304, "report \u2713.txt", 0x11223344, 0xDEADBEEF
        ).hex(),
        "file_accept_ok": pack_file_accept(0x01020304, 0).hex(),
        "file_accept_bad_path": pack_file_accept(0x01020304, 3).hex(),
        "file_chunk": pack_file_chunk(
            0x01020304, 0x00000400, bytes([0x41, 0x42, 0x00, 0xFF])
        ).hex(),
        "file_chunk_ack": pack_file_chunk_ack(0x01020304, 0x00000800).hex(),
        "file_done": pack_file_done(0x01020304).hex(),
        "file_result_ok": pack_file_result(0x01020304, 0).hex(),
        "file_result_checksum": pack_file_result(0x01020304, 1).hex(),
        "file_cancel": pack_file_done(0x01020304).hex(),
        "video_frame_id": "5",
        "video_data": video_data.hex(),
        "video_fragment_count": str(len(fragments)),
    }
    for i, frag in enumerate(fragments):
        props[f"video_fragment_{i}"] = frag.hex()

    # QR matrices are not wire vectors: keep them in their own files.
    qr_props = {
        "qr_pairing": QR_PAIRING,
        "qr_long": QR_LONG,
        "qr_short_version": str((len(qr_short) - 17) // 4),
        "qr_short_matrix": "".join(
            "1" if cell else "0" for row in qr_short for cell in row
        ),
        "qr_long_version": str((len(qr_long) - 17) // 4),
        "qr_long_matrix": "".join(
            "1" if cell else "0" for row in qr_long for cell in row
        ),
    }

    root = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
    res_dir = os.path.join(root, "android", "app", "src", "test", "resources")
    os.makedirs(res_dir, exist_ok=True)
    with open(os.path.join(res_dir, "vectors.properties"), "w", newline="\n") as f:
        f.write("# Generated by agent/tools/gen_vectors.py. Do not edit by hand.\n")
        for k, v in props.items():
            f.write(f"{k}={v}\n")
    docs_dir = os.path.join(root, "docs")
    os.makedirs(docs_dir, exist_ok=True)
    with open(os.path.join(docs_dir, "protocol_vectors.json"), "w", newline="\n") as f:
        json.dump(props, f, indent=2)
    with open(os.path.join(res_dir, "qr_vectors.properties"), "w", newline="\n") as f:
        f.write("# Generated by agent/tools/gen_vectors.py. Do not edit by hand.\n")
        for k, v in qr_props.items():
            f.write(f"{k}={v}\n")
    with open(os.path.join(docs_dir, "qr_vectors.json"), "w", newline="\n") as f:
        json.dump(qr_props, f, indent=2)
    print(
        f"wrote vectors: {len(fragments)} video fragments, {len(props)} keys, "
        f"QR versions {qr_props['qr_short_version']} and {qr_props['qr_long_version']}"
    )
    print("master", master.hex())
    print("hello_packet", hello_packet.hex())
    print("wake_packet", wake_packet.hex())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
