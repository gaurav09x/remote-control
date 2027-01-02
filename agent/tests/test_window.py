"""Desktop host window (step 2, D1-D5): pure helpers, state, page and tray menu."""
from __future__ import annotations

import json

from remotecontrol.host import Host, HostConfig
from remotecontrol.injector import RecordingInjector
from remotecontrol.tray import TrayIds, tray_menu_items
from remotecontrol.webui import BODY
from remotecontrol.window import (
    HostBridge,
    format_code,
    format_host_id,
    host_problems,
    icon_svg,
    mbps,
    page_html,
    qr_rows,
    quality_name,
    split_address,
    state_payload,
    transfer_row,
)


def _host(code="482917"):
    cfg = HostConfig(
        port=0,
        width=320,
        height=180,
        fps=30,
        bitrate=1_000_000,
        capture="synthetic",
        injector="recording",
        code=code,
        lan_beacon=False,
        verbose=False,
    )
    h = Host(cfg)
    h.injector = RecordingInjector()
    return h


class _FakeWindow:
    """Stands in for the pywebview Window: records hide/destroy calls."""

    def __init__(self):
        self.hidden = 0
        self.destroyed = 0

    def hide(self):
        self.hidden += 1

    def destroy(self):
        self.destroyed += 1


def test_close_button_hides_to_tray_and_close_destroys():
    import time

    from remotecontrol.window import HostWindow

    h = _host()
    try:
        w = HostWindow(h)
        fake = _FakeWindow()
        w.window = fake
        # X button: return False to cancel the close and hide to tray.
        assert w._on_closing() is False
        deadline = time.monotonic() + 2.0
        while fake.hidden == 0 and time.monotonic() < deadline:
            time.sleep(0.01)
        assert fake.hidden == 1 and fake.destroyed == 0
        # Real close: let the window go.
        w.close_to_tray = False
        assert w._on_closing() is True  # True lets the window close
        w.close()
        assert fake.destroyed == 1
    finally:
        h.stop()


def test_window_build_failure_writes_host_log(tmp_path, monkeypatch, capsys):
    import sys

    from remotecontrol.window import HostWindow

    monkeypatch.setenv("RC_PAIRING_FILE", str(tmp_path / "pairing.json"))
    monkeypatch.setitem(sys.modules, "webview", None)
    h = _host()
    try:
        w = HostWindow(h)
        assert w.build() is False
    finally:
        h.stop()
    out = capsys.readouterr().out
    assert "[host] window not available:" in out
    log = (tmp_path / "host.log").read_text("utf-8")
    assert "[host] window not available:" in log


def test_format_code_groups_by_three():
    assert format_code("482917") == "482 917"
    assert format_code("12345") == "12345"
    assert format_code("") == ""
    assert format_code(" 482917 ") == "482 917"


def test_pairing_page_fits_long_code_at_minimum_window_width():
    """The 26-character pairing token must not spill out of the card at 1000 px."""
    import re

    from remotecontrol.crypto import generate_pairing_code
    from remotecontrol.window import CSS

    token = generate_pairing_code()
    assert len(token) == 26
    assert format_code(token) == token  # a real token is not split or spaced
    page = page_html()
    code_rule = re.search(r"\.codebig\s*\{([^}]*)\}", CSS).group(1)
    assert "overflow-wrap: anywhere" in code_rule
    long_rule = re.search(r"\.codebig\.long\s*\{([^}]*)\}", CSS).group(1)
    size = float(re.search(r"font-size:\s*([\d.]+)px", long_rule).group(1))
    spacing = float(re.search(r"letter-spacing:\s*([\d.]+)em", long_rule).group(1))
    blocks = re.findall(r"@media\s*\(max-width:\s*(\d+)px\)\s*\{(.*?)\n\}", CSS, re.S)
    narrow = next((b for b in blocks if ".pairgrid" in b[1]), None)
    assert narrow and int(narrow[0]) >= 1000
    qr_col = int(re.search(r"\.pairgrid\s*\{[^}]*grid-template-columns:\s*(\d+)px", narrow[1]).group(1))
    gap = int(re.search(r"\.pairgrid\s*\{[^}]*gap:\s*(\d+)px", narrow[1]).group(1))
    # Width at the 1000 px minimum: window - side bar - content padding - card
    # padding and border - scroll bar - QR column - grid gap.
    column = 1000 - 217 - 56 - 34 - 8 - qr_col - gap
    # Widest common monospace advance is 0.602 em.
    assert 26 * size * (0.602 + spacing) <= column
    # The page adds the compact class when the code is long.
    assert "classList.toggle('long'" in page


def test_format_host_id_groups_by_four():
    assert format_host_id("0123456789abcdef") == "0123 4567 89ab cdef"
    assert format_host_id("") == ""


def test_quality_names_follow_adaptive_steps():
    assert quality_name(20, 1_500_000) == "Low"
    assert quality_name(30, 2_500_000) == "Balanced"
    assert quality_name(60, 8_000_000) == "Sharp"


def test_mbps_and_split_address():
    assert mbps(2_500_000) == 2.5
    assert mbps(0) == 0.0
    assert split_address("192.168.1.20:47800") == ("192.168.1.20", "47800")
    assert split_address("none") == ("none", "")


def test_state_payload_has_live_values_and_pairing():
    h = _host()
    try:
        info = h.pairing_info()
        rows = qr_rows(info)
        assert len(rows) == 33  # QR version 4 for the pairing payload
        assert all(len(r) == 33 and set(r) <= {"0", "1"} for r in rows)
        s = state_payload(h, keep_awake=True, start_at_login=False, now=1.0)
        # JSON safe: the page reads it through pywebview.
        json.dumps(s)
        assert s["state"] == "running"
        assert s["clients"] == 0
        assert s["version"]
        assert s["pairing"]["code"] == format_code(info["code"])
        assert s["pairing"]["hostIdRaw"] == info["host_id"]
        assert s["pairing"]["qr"] == rows
        assert s["config"]["capture"] == "synthetic"
        assert s["config"]["lanBeacon"] is False
        assert s["config"]["keepAwake"] is True
        assert s["config"]["startAtLogin"] is False
        assert s["inputs"] == {"taps": 0, "moves": 0, "keys": 0, "texts": 0, "wheel": 0}
        assert s["quality"] in ("Low", "Balanced", "Sharp")
    finally:
        h.stop()


def test_state_payload_transfer_row():
    class FakeFiles:
        def __init__(self, data):
            self.data = data

        def progress(self):
            return self.data

    assert transfer_row(FakeFiles(None)) is None
    assert transfer_row(None) is None
    row = transfer_row(FakeFiles({"name": "a.bin", "size": 200, "received": 50}))
    assert row == {"name": "a.bin", "received": 50, "size": 200, "percent": 25}
    # Received past the size is clamped; a zero size gives 0%.
    assert transfer_row(FakeFiles({"name": "b", "size": 10, "received": 50}))["percent"] == 100
    assert transfer_row(FakeFiles({"name": "c", "size": 0, "received": 5}))["percent"] == 0
    h = _host()
    try:
        assert state_payload(h)["transfer"] is None
    finally:
        h.stop()


def test_state_payload_when_paused_and_stopped():
    h = _host()
    try:
        h.set_paused(True)
        assert state_payload(h)["state"] == "paused"
        assert state_payload(h, running=False)["state"] == "stopped"
    finally:
        h.stop()


def test_qr_rows_bad_info_is_empty():
    assert qr_rows({}) == []


def test_page_html_inlines_icons_and_has_no_placeholders():
    page = page_html()
    assert "{i:" not in page
    assert "<svg" in page
    assert "pywebview.api" in page
    assert "http://" not in page and "https://" not in page
    assert icon_svg("ActivityIcon", 18).startswith("<svg")
    assert icon_svg("NoSuchIcon").startswith("<svg")
    for screen in ("status", "pairing", "session", "settings"):
        assert 'data-screen="%s"' % screen in page
        assert 'data-page="%s"' % screen in BODY
    assert 'id="xferCard"' in page and "cancel_transfer" in page


def test_bridge_actions_use_host_and_callbacks():
    h = _host()
    calls = []
    try:
        bridge = HostBridge(
            h,
            keep_awake=True,
            start_at_login=True,
            on_restart=lambda: calls.append("restart"),
            on_stop=lambda: calls.append("stop"),
        )
        s = bridge.state()
        assert s["config"]["keepAwake"] is True
        assert s["config"]["startAtLogin"] is True
        assert bridge.end_session()["message"] == "No phone is connected."
        old = h.pairing_info()["code"]
        msg = bridge.rotate_code()
        assert "message" in msg
        assert h.pairing_info()["code"] != old
        paused = bridge.toggle_pause()
        assert h.paused is True and paused["message"] == "Control paused."
        bridge.toggle_pause()
        assert h.paused is False
        bridge.restart_host()
        bridge.stop_host()
        assert calls == ["restart", "stop"]
        # No window: the window API calls are safe no-ops.
        assert bridge.show_page("pairing") == {}
        assert bridge.window_hide() == {}
        assert bridge.cancel_transfer()["message"] == "File transfer cancelled."
    finally:
        h.stop()


def test_tray_menu_with_window_has_show_pairing_and_stop_count():
    rows = tray_menu_items("connected", 1, host_name="LAPTOP", has_window=True)
    labels = [r[1] for r in rows if r[0] == "item"]
    assert labels == [
        "Show window",
        "Pairing",
        "Rotate pairing code",
        "Settings",
        "Pause control",
        "Restart host",
        "Stop host (stops 1 phone)",
    ]
    assert ("header", "Remote Control " + __import__("remotecontrol").__version__, 0) in rows
    assert any(r[0] == "note" and "LAPTOP" in r[1] and "1 phone connected" in r[1] for r in rows)
    ids = {r[1]: r[2] for r in rows if r[0] == "item"}
    assert ids["Pairing"] == TrayIds.PAIRING
    assert ids["Settings"] == TrayIds.SETTINGS
    assert ids["Show window"] == TrayIds.SHOW


def test_tray_menu_without_window_and_paused():
    rows = tray_menu_items("paused", 0, update="New version 0.9.1", paused=True,
                           log_path="host.log", has_window=False)
    labels = [r[1] for r in rows if r[0] == "item"]
    assert "Show window" not in labels
    assert "Resume control" in labels
    assert "Open host.log" in labels
    assert "Stop host" in labels
    assert any(r[0] == "note" and "New version" in r[1] for r in rows)
    assert any(r[0] == "note" and "State: paused, clients: 0" in r[1] for r in rows)


def test_startup_shortcut_helper_is_false_on_non_windows_or_missing(tmp_path, monkeypatch):
    from remotecontrol.__main__ import _startup_shortcut_exists

    monkeypatch.setenv("APPDATA", str(tmp_path))
    assert _startup_shortcut_exists() is False
    startup = tmp_path / "Microsoft" / "Windows" / "Start Menu" / "Programs" / "Startup"
    startup.mkdir(parents=True)
    (startup / "RemoteControl host.lnk").write_bytes(b"x")
    if __import__("sys").platform == "win32":
        assert _startup_shortcut_exists() is True


def test_problems_empty_for_a_healthy_host_and_explained_when_missing():
    """H3: an empty state names what is missing and the next step in common words."""
    from remotecontrol.webui import SCRIPT
    from remotecontrol.window import CSS

    h = _host()
    try:
        s = state_payload(h)
        assert s["problems"] == []
        # A stopped host says so and tells the user what to do.
        stopped = state_payload(h, running=False)
        assert any(p["screen"] == "status" and "stopped" in p["title"].lower() for p in stopped["problems"])
        # No LAN address: the Pairing page tells the user to connect a network.
        no_addr = host_problems({"address": ""}, {}, h.cfg, running=True, helper_port=47822)
        assert [p["screen"] for p in no_addr] == ["pairing"]
        assert "network" in no_addr[0]["text"].lower()
        # Wake helper off: Pairing tells the user how to start it.
        off = host_problems({"address": "10.0.0.2:47800"}, {}, h.cfg, running=True, helper_port=0)
        assert [p["screen"] for p in off] == ["pairing"]
        assert "--helper-port" in off[0]["text"]
        # No capture source and no screen size: Settings names the flag.
        bad = host_problems({"address": "10.0.0.2:47800"}, {}, _Cfg("", 0, 0), running=True, helper_port=47822)
        texts = " ".join(p["text"] for p in bad)
        assert "--capture auto" in texts and "--width" in texts
        assert all(p["screen"] == "settings" for p in bad)
        # Every row has a short title and a next step.
        for p in no_addr + off + bad:
            assert p["title"].endswith(".") and p["text"] and len(p["title"]) < 60
    finally:
        h.stop()
    # The page draws the card from the state list and shows it only when a row exists.
    assert 'id="problemCard"' in BODY and 'id="problemList"' in BODY
    assert "show('problemCard', probs.length > 0)" in SCRIPT
    assert ".prob {" in CSS


class _Cfg:
    def __init__(self, capture, width, height):
        self.capture = capture
        self.width = width
        self.height = height
        self.encoder = ""



def test_window_keeps_two_columns_and_shrinks_qr_under_1120():
    """H4: two columns down to the 1000 px minimum; QR 160 px under 1120 px."""
    import re

    from remotecontrol.webui import BODY
    from remotecontrol.window import CSS

    blocks = re.findall(r"@media\s*\(max-width:\s*(\d+)px\)\s*\{(.*?)\n\}", CSS, re.S)
    # QR code and its column are 160 px in the narrow block.
    qr_block = next(b[1] for b in blocks if ".qrbig" in b[1])
    assert re.search(r"\.qrbig\s*\{[^}]*width:\s*160px[^}]*height:\s*160px", qr_block)
    assert re.search(r"\.pairgrid\s*\{[^}]*grid-template-columns:\s*160px", qr_block)
    assert 1120 in [int(b[0]) for b in blocks]
    # The two-column grid keeps a side column of at least 240 px at 1000 px wide,
    # and no media rule stacks it into one column at the minimum width.
    cols_block = next(b[1] for b in blocks if ".cols" in b[1])
    side = int(re.search(r"\.cols\s*\{[^}]*grid-template-columns:\s*minmax\(0,\s*1fr\)\s*(\d+)px", cols_block).group(1))
    assert side >= 240
    assert not re.search(r"\.cols\s*\{[^}]*grid-template-columns:\s*(?:1fr|minmax\(0,\s*1fr\))\s*;", CSS)
    assert all(int(b[0]) >= 1000 for b in blocks if ".cols" in b[1])
    # No page hard-codes the old 320 px side column inline, which would beat the rule.
    assert 'grid-template-columns:minmax(0,1fr) 320px' not in BODY
