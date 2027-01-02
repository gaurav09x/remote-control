# Changelog

## 0.10.0 — unreleased

### Added
- **Virtual mouse edge pan and the one-object pad (D8):** the floating mouse
  pad and the pointer are now one object: the view's top-left corner is the
  pointer tip, the 24 dp arrow sits at the pad's left corner with an 8 dp gap,
  and the pad is bigger (96 x 120 dp; 128 x 120 dp with the arrow), so drag is
  easy and the finger does not always hit a key. The top half holds the left,
  right and wheel keys; a pressed key glows in the accent color. The lower half
  is the body: drag it (gain 1) or slide on the left key to move the pointer;
  the touch deltas use raw screen coordinates. The pointer tip stays inside its
  area (left of the right strip minus the whole pad width and 4 dp, above the
  bottom minus the pad height and 4 dp) and a push past it pans the view under
  the pad (`SessionUi.padMoveWithEdgePan`), at 100% and above, until the laptop
  edge (65535) reaches the area edge with black beyond it. The separate arrow
  hides in Virtual mouse mode. `docs/SCREEN_AND_POINTER.md` records the rules.
  New JVM tests in `SessionUiTest.kt` (now 41); test counts 402 Python and 178
  JVM. No wire change.
- **Top bar and right strip are a little transparent:** `bg_topbar` and
  `bg_strip` now use `rc_panel_glass` (`#CC191C21`, 80% opaque) instead of the
  solid `rc_panel`, so the video shows through both panels a little.
- **First connection guide (#176):** the main screen shows a short text-only guide on first launch with the 3 steps: start the host on the laptop, scan the QR code or type the address and code, then Connect. A saved laptop skips the guide, and a new Help button opens it again. Error messages on the main screen now show a `Show help` button that opens the troubleshooting dialog, and a line above the form shows the laptop address and port that are filled in from a found host or a saved laptop. 2 new JVM tests in `MainFormTest.kt`; no wire change. Not checked on a real phone.
- **Large screens and tablets (#174):** the main screen form now stops at 560 dp and stays in the centre on a tablet or an unfolded foldable, so the fields and buttons no longer stretch across the screen. A new `res/values-sw600dp/dimens.xml` makes the session panel 380 dp wide and the right strip targets 64 dp on large screens. The Files sheet stops at 520 dp and stays centred. Direct touch still maps to the video rect, not the letterboxed window, on any aspect ratio; the video stays centred. The session keeps `sensorLandscape`, so a portrait tablet turns the session to landscape; the main screen follows the device orientation. 2 new JVM tests (1 in `WindowUiTest.kt`, 1 in `SessionUiTest.kt`); test counts 167 JVM. No wire change. Not checked on an emulator or real tablet.
- **Private mode on Linux (#95):** private mode now blanks the screen and mutes sound on Linux too. The blanker is the same black full-screen tkinter window with the note and stop button as on Windows. Mute uses `pactl` on the default sink and falls back to `amixer` Master; if no tool works the state still changes and `[host] private mode mute: ...` goes to `host.log`. No new package. 5 new tests in `test_private_mode.py`; test counts 399 Python. No wire change.
- **Main screen screenshot (#144):** `docs/images/saved-laptops.png` shows the main screen with a saved laptop card, and the README shows it under the session screenshot. Docs only. No code change.

### Fixed
- **Capture loop could starve a monitor, capture size or codec change:** the capture thread held `_pipeline_lock` for each grab and took it again with no gap when it fell behind, so the video thread waited seconds for the lock (more than 20 s on a slow CI runner) before it could apply a size switch. This is why `test_capture_size_switch_keeps_the_capture_source` failed on `main`. `Host._pipeline_waiters` now counts the threads waiting for the lock and the capture loop yields one frame (`time.sleep(0.002)`) while it is not zero. In a slow Linux container the five switches of the test took 0.10-0.51 s after the change (0.1-4.9 s and one timeout over 5 s before), and 3 of 3 runs passed. No wire change.
- **Android reconnect loop on a still screen:** the 3 s video watchdog ended the session and reconnected when the laptop screen was still, because the host sends no video while the picture does not change, and every reconnect reset the 20 s idle timer so the loop repeated every ~4 s. The app now treats any valid packet from the host as proof of life: `linkWatchdogExpired` checks `lastHostNs`, which every opened packet updates, and the host answers the phone's PING with PONG every 500 ms even on a still screen. PING also runs from the input loop, so slow decoding on a low-end phone does not let the host time out the session. The network callback now reconnects only when the default network really changes. `IdleWatchdogTest.kt` updated (2 tests; counts stay 402 Python / 178 JVM). Not checked on a real phone.
- **No virtual cursor in simple touch mode:** the session screen drew a `pointerCursor` arrow at the `T_CURSOR` echo position in direct touch mode. That overlay is removed (view, fields, callback code and `SessionUi.pointerShown` / `pointerPosition`). The arrow cursor now exists only in Virtual mouse mode, where `MouseShapeView` draws it at the pad tip. `SessionUiTest.kt` updated (41 tests; 178 JVM total). `docs/SCREEN_AND_POINTER.md` records the rule. Not checked on a real phone.
- **Python test waited too little for a capture size switch on slow CI:** `test_capture_size_switch_keeps_the_capture_source` in `agent/tests/test_monitor.py` waited 5 s for each `T_CAPTURE_SIZE_RESULT`. The capture thread holds the pipeline lock while it grabs a frame, so on a slow or loaded runner one switch can take longer and the test failed; it failed on `main` too. The wait is now 20 s, with a comment. The test still checks the same result size, host size and that the source is not reopened. No production code change. Test count stays 402 Python.
- **Host pairing screen showed `[::]` as the address:** with the default
  dual-stack bind the busy socket name is `::`, so `pairing_info()` sent
  `[::]:47800` and the host window Pairing page (and the QR payload) showed
  `[::]`. `advertise_host` now returns the laptop LAN address for a wildcard
  bind (`0.0.0.0` or `::`), the same address the CLI QR code uses; a specific
  bind address stays as it is. 1 new test in `test_ipv6.py` (now 7).
- **Virtual mouse from the phone:** the floating mouse shape keeps its old look (left and right buttons, wheel strip between them, body below) but is much bigger: 132 x 156 dp. Before, it was 60 x 84 dp and the buttons were thin slivers. The cursor arrow is bigger (36 dp) and sits at the top-left corner of the shape with a small gap. The arrow and the shape move together with the pointer. Dragging the body moved the pointer wrong because the shape moved with the pointer and its own touch coordinates jumped; the drag now uses screen coordinates. The wheel strip scrolls smoothly with small steps.
- **Scale reset button states:** tapping the zoom percent label on the Display page reset the zoom to 100% but left the `−` and label states from the old zoom: `−` stayed dim at 100% and the label stayed bright. The action states now update after the reset. Found in a phone test of the Display page.
- **Virtual mouse middle click:** a tap on the mouse wheel strip did nothing; only a drag scrolled. A tap on the wheel strip now sends a middle click, and a drag still sends smooth wheel steps (8 px per step) with no click.
- **Virtual mouse left drag:** holding the left button and moving the finger did not move the pointer, so a window or text drag did not work. Moving the finger while the left button is held now moves the pointer with the button down.
- **Virtual mouse cursor stopped in the lower half:** the arrow sat at the top-left corner of the 132 x 156 dp shape, but the shape was clamped at the bottom and right edges of the video, so the arrow stopped near the middle of the screen and did not follow the pointer in the lower half or at the right edge. The arrow now stays on the pointer, and the mouse shape flips to the left or above the arrow near the right or bottom edge.
- **Virtual mouse cursor size and right edge:** the arrow is now 24 dp (was 36 dp). At any edge of the remote picture a further push slides the video into the black strip by the overflow amount, on both axes (also diagonal at a corner), up to the strip width, so the desktop pans to follow the cursor and the cursor reaches the phone screen edge; a push back undoes the slide first. The shape shows the pressed button in color: white at rest, blue for left, amber for right, green for the wheel strip. 1 new JVM test in `SessionUiTest.kt`; test counts 167 JVM.
- **Host crashed when switching 720p back to 1080p:** a capture size switch opened a second screen capture (a second DXGI camera on the same output) and closed the shared one, so the host exited right after a size change. The host now keeps one open capture source (`_base_capture`) and only wraps it in a new size; a monitor change or a capture restart swaps the source. 1 new Python test in `test_monitor.py`; test counts 401 Python. Checked on the test laptop with the real DXGI capture (1920x1080, `PhoneClient`): 1280x720, 1920x1080, 1280x720, 1920x1080, Native and 1920x1080 all set and the host stayed up (before the fix it exited with code 127 after the first switch).
- **Pairing approval from the command line:** `pairing --approve` now reaches a running host. Before, the host read the approved list only at start, so the waiting phone timed out even after the command printed success. The host reloads the list from `pairing.json` when a new phone says hello. 1 new test in `test_pairing.py`; test counts 400 Python.
- **Keys button crash in a session:** tapping the Keys strip in a session crashed the app with `ClassCastException` (the keyboard manager came from the wrong system service constant). The strip now opens the phone keyboard. Found on a Xiaomi Mi A1 (Android 13).
- **Main screen after a session:** the main screen stayed landscape after a session ended on a phone with auto-rotate on. The main screen is now fixed to portrait, like the QR scan screen.
- **Missing spaces in labels:** leading spaces were dropped from string resources, so the saved laptop list showed `192.168.1.9(last used)`, the share screen dialog showed `1280x720(main)` with the tick, and the clipboard cut note missed its space. The strings now keep their spaces.

## 0.9.0 — 2027-01-02

### Added
**Real phone and host window checklists (#90, H3, H4):** `docs/TESTING.md` now has an Android 15 real phone checklist (#90: install, direct session, session after a wake, session over 10 minutes, edge-to-edge, keyboard on touch, link quality chip, disabled actions, HEVC fallback) and a host window manual check for the H3 empty states and the H4 narrow layout at 1280 px and 1000 px. Both tables are empty: no Android 15 phone run and no host window screenshot yet. Docs only, no code change.
**Android emulator smoke test in CI (#30):** `.github/workflows/emulator-smoke.yml` runs daily at 03:17 UTC and by hand. It builds the debug APK, boots an API 30 x86_64 emulator, starts a host with `--capture synthetic --injector recording --code smokecode`, fills the connect form with `scripts/android_ui_connect.py`, and checks that `SessionActivity` opens, the host logs `client connected`, and the app logs `first frame rendered`. It uses only the Android SDK tools, no third-party emulator action. Limits: no touch, text, key, audio or hardware decoder checks. First seen green on GitHub Actions on 2027-01-02 (run 53238226915). The first runs found and fixed these faults: `avdmanager` config path needs `ANDROID_USER_HOME`/`ANDROID_AVD_HOME`; the host pairing line has a timestamp prefix; `android_ui_connect.py` now hides the soft keyboard before each tap and scrolls to Connect; `MouseShapeView` and `TypingEditText` now have XML constructors, so `SessionActivity` inflates and does not crash on open; the failure step captures more logcat lines. No test count change.
- **Host window empty states and narrow layout (H3, H4):** each missing item now shows a Needs attention card on Status: host stopped, no LAN address, no encoder yet, no capture source or screen size, wake helper off. Each row names the page and the next step in common words. When the window cannot read the host state, a notice says the window tries again every second. Under 1120 px the QR code shrinks to 160 px, and the Session and Settings pages keep two columns down to the 1000 px minimum width. Layout change, not viewed by the agent; no screenshot yet. 2 new Python tests in `test_window.py` (now 18); test counts 394 Python. No wire change.
- **Disabled actions in the session screen (#193):** `SessionUi.zoomOutEnabled`, `zoomInEnabled` and `zoomResetEnabled` are pure rules. `SessionActivity.updateActionStates()` disables and dims Paste, Get clip, Rotate code, Power, Share screen, Mute host, Files, Report, the Quality/FPS presets and the resolution buttons until the session is connected, and Zoom out at 80%, Zoom in at 400% and the zoom label at 100% with no pan. The off state puts the reason in the content description. The app has no Send button: keys are sent as you type. 2 new JVM tests in `SessionUiTest.kt` (now 31); test counts 389 Python and 165 JVM. No wire change, `AdaptiveBitrate.kt` unchanged. Not checked on a real phone.
- **Relay room expiry and rate limit (#130):** `relay.py` now drops a room with no `reg` or `join` for 30 s (`RELAY_ROOM_TTL_S`) and drops `reg`/`join` messages over 30 per 10 s from one address (`RELAY_RATE_LIMIT`, `RELAY_RATE_WINDOW_S`). `RelayServer` takes a `monotonic` clock for tests. A host sends about 5 `reg` in 10 s and a phone about 7 `join` while connecting, so normal use is not limited. 3 new tests in `test_relay.py`; test counts 392 Python. No wire change.
- **Link quality indicator in the session top bar (#200):** `LinkStats.linkQualityMark` turns the `summarizeConnection()` score into a word and a shape (`Good` filled circle, `Fair` half circle, `Poor` empty circle), never color alone. `RemoteSession.linkSummary()` returns the live report; the connection report uses it too. The chip sits in the top bar and hides with it. 2 new JVM tests in `LinkStatsTest.kt` (score boundaries at 50/120 ms ping, 15 ms jitter, 1/5% loss; marker words and shapes); test counts 389 Python and 163 JVM. No wire change, `AdaptiveBitrate.kt` unchanged. Not checked on a real phone.
- **Close the phone keyboard on a desktop touch (#184):** a new touch on the video area or the black bars calls `hideTyping()`, so the keyboard and the smaller video area go away at once. The touch then maps to the visible video. `Keyboard` on the right strip opens the keyboard again. The rule is a pure helper, `SessionUi.hideTypingOnTouch`. 1 new JVM test in `SessionUiTest.kt`; test counts 389 Python and 161 JVM. No wire change. Not checked on a real phone.
- **Edge-to-edge layout for Android 15 (#175):** the main screen, the QR scan screen and the session screen now draw behind the system bars and add the bar and camera cutout size to their content padding. The session video stays full screen; the top bar, right strip, panel sheet, Files sheet, stats line and drag marker stay clear of the bars. New pure helpers in `WindowUi.kt` and the platform-only glue in `EdgeToEdge.kt` (no AndroidX). Predictive back is on in the manifest; the Back rule in a session is documented in `android/README.md`. No wire change. 3 new JVM tests in `WindowUiTest.kt`; test counts 389 Python and 160 JVM. Not checked on a real phone.
- **HEVC auto fallback (PR 4):** the phone now lists H.265 only when it has a hardware HEVC decoder on API 29+ (or any HEVC decoder on older APIs) and the model is not in the blocked list. New capability `CAP_CODEC_SWITCH` (`0x20`) and messages `CODEC_REQ` (`0x2E`) and `CODEC_STATE` (`0x2F`). When the decoder fails to open, a MediaCodec error occurs, or no HEVC frame is decoded 3 s after the first keyframe, the phone sends `CODEC_REQ(H264)` once. The host switches the encoder with `_switch_codec`, sets the keyframe flag and replies. On status 0 the phone rebuilds its decoder. The next connection to the same laptop lists H.264 only. An old host ignores both messages and an old phone never sends them. 5 new Python tests in `test_codec_switch.py`, 1 new JVM test in `ProtocolVectorsTest.kt` and 8 in new `HevcFallbackTest.kt`; test counts 389 Python and 157 JVM. Not checked on a real phone.
- **Floating virtual mouse (PR 3):** the mouse circle on the right strip now shows a white mouse icon in a dark circle and is the Virtual mouse switch. A tap turns Virtual mouse on and off; the Input page `Virtual mouse` switch stays in sync. When on, the circle grows with a scale and fade animation into a floating mouse shape next to the arrow cursor: left and right button zones on top, a wheel strip between them, and a body. The shape moves with the arrow and stays inside the video rect. Drag the body for relative move (same gain as the touchpad), tap a button zone for a click, drag the wheel strip for wheel steps. The `Show mouse buttons` switch is gone. No wire change. 2 new JVM tests in `SessionUiTest.kt`; test count 148 JVM. Not checked on a real phone.
- **Right strip and panel merge (PR 1):** the session screen now has one dark strip on the right edge, always on. It holds five controls: `Panel`, `Keys`, mouse circle (placeholder until PR 3), `Desktop` (Win+D) and `Windows` (Win+Tab, Task View). Each control is 56 dp with a 24 dp icon and a 12 sp label. The bottom bar, key row, text field and old rail are gone. `Panel` and `Keys` open the panel sheet with four tabs: Display, Input, Tools and Shortcuts. Security merged into Tools (clipboard, Files, Power, Rotate code, Report, privacy, mute, lock on leave, view only). The key buttons (Esc, Tab, Backspace, Enter, Space, modifiers, F1-F24, media, Copy info) moved to Shortcuts. The double tap on the black strip is gone; the top bar and stats still hide and show on a swipe from the bottom edge. No wire change, so old hosts work. 1 updated and 2 new JVM tests in `SessionUiTest.kt`; test count 147 JVM. Not checked on a real phone.
- **Live typing through the phone keyboard (PR 2):** the right strip `Keyboard` button now opens the phone keyboard at once. A hidden `TypingEditText` (`typingField`) takes the input; there is no Send button, no PC keyboard grid and no Keyboard panel page. Only committed text goes to the laptop, through the existing `T_INPUT` `EV_TEXT` message. Composing text waits for the keyboard to commit it. Backspace and Enter go as `EV_KEY` (`KEY_BACKSPACE`, `KEY_RETURN`), one backspace per removed unit (up to 16). A second tap on `Keyboard`, the Back key, the panel or PiP closes the keyboard. On the host, `WinSendInput` now sends `EV_TEXT` with `KEYEVENTF_UNICODE`, one UTF-16 unit down and up at a time, so symbols and non-Latin text arrive; control characters are skipped. X11 still uses `xdotool type`. 3 new Python tests in `test_injector.py`; test count 384 Python. Not checked on a real phone.
- **Virtual mouse mode (#262, D1/D3):** the session Input page switch `Touchpad mode` is now `Virtual mouse`. When it is on, a finger move moves a 24 dp arrow cursor (white with a dark edge) on the video at once, also before the host cursor echo arrives. In Direct touch mode the same arrow follows the host cursor echo. The line above the switch reads `Touch mode: Virtual mouse`. The `Left`, `Right` and `Middle` buttons show on the rail while it is on, and the `Show mouse buttons` switch still works for direct touch. No wire change. 1 updated JVM test in `SessionUiTest.kt`; test count 145 JVM. Not checked on a real phone.
- **Host window file progress row (#138):** the desktop host window Session page now shows a `File from phone` card while a file arrives. It has the file name, a percent chip, a 6 dp accent progress bar, the received and total size, and a `Cancel` button that sends `FILE_CANCEL` through the bridge. The card stays out when no file is arriving. No wire change. 1 new Python test in `test_files.py` and 1 in `test_window.py`; test counts 381 Python and 145 JVM. Not checked in a live window.
- **External devices on the phone (#263, E):** the session Input page now has a device card under the switches. It lists the connected Gamepad, Keyboard and Mouse from the Android `InputDevice` list, with the device name at the right, and a Microphone row that shows `None` until the audio work. Rows for missing devices stay out and the card updates when a device is attached or removed. An external keyboard sends keys with Shift, Ctrl, Alt and Win through the existing `EV_KEY` message (letters, digits, punctuation, Enter, Esc, Tab, Bksp, arrows, F1-F24), keys typed in the text field stay local, and an external mouse sends hover moves, buttons and wheel through the existing `EV_MOUSE_MOVE`, `EV_MOUSE_BUTTON` and `EV_WHEEL` messages. A gamepad maps to keys (A Enter, B Esc, X Space, Y Tab, L1 Left, R1 Right, Start Enter, DPAD arrows). No wire change. 3 new JVM tests in `SessionUiTest.kt`; test counts 379 Python and 145 JVM. Not checked on a real phone.
- **Tablet touch mode (#262, D6):** the session Input page now has a `Tablet touch mode` switch. When it is on, a touch in the black bars goes to the same touch handler, shifted by the video offset, so the bars map to the nearest laptop edge and pinch, pan and scroll gestures work anywhere on the screen. No wire change. 2 new JVM tests in `SessionUiTest.kt`; test count 140 JVM. Not checked on a real phone.
- **Scroll at any zoom (#262, D5):** a three-finger vertical drag now sends `WHEEL` on the vertical axis at any zoom. A two-finger drag stays pan when zoomed in, and scroll at 100%. No wire change. 2 new JVM tests in `SessionUiTest.kt`; test counts 377 Python and 140 JVM. Not checked on a real phone.
- **Refuse a second phone (#128):** new `host --single-client` flag refuses a new phone while a session is active, and the active session keeps running. Default behaviour is unchanged: a new `HELLO` replaces the active session. Refused phone gets `HELLO_REJECT` reason `5` (new `REJECT_IN_USE` in `protocol.py` and `Protocol.kt`) and the Android app shows `Another phone is already connected to this laptop. Close that session and try again.` 2 new Python tests in `test_caps.py`; test count 379 Python. No wire change for old builds.
- **Horizontal scroll (#262, D4):** a two-finger drag now sends `WHEEL` on both axes. A horizontal drag sends `dx`. The Windows host sends `MOUSEEVENTF_HWHEEL` for `dx`, and the X11 test backend clicks xdotool buttons 6 and 7. Old hosts ignore `dx`, so no wire change. 2 new Python tests in `test_injector.py` and 1 new JVM test in `SessionUiTest.kt`; test counts 377 Python and 134 JVM. Not checked on a real phone.
- **Touchpad mode (#262, D1):** the session Input page now has a `Touchpad mode` switch over the touch mode line. When it is on, a finger move sends a relative mouse move from the last pointer position (1.5x gain, clamped to the screen), a tap is a left click, a two-finger tap is a right click, a one-finger move after a short hold is a left drag, and a two-finger vertical drag is the wheel (24 px per notch). It uses the existing MOUSE_MOVE, MOUSE_BUTTON and WHEEL messages through the pointer position, so the host needs no change. Direct touch stays the default. 2 new JVM tests in `SessionUiTest.kt`; test count 135 JVM. Not checked on a real phone.
- **Show mouse buttons (#262, D2):** the session Input page now has a `Show mouse buttons` switch. When it is on, `Left`, `Right` and `Middle` buttons sit on a row above the right rail and send MOUSE_BUTTON at the last pointer position. `Middle click` moved from the Input page to this row. The row hides when the switch is off or the session is view-only (#193: no dead buttons). No wire change. 1 new JVM test in `SessionUiTest.kt`; test count 136 JVM. Not checked on a real phone.
- **Virtual mouse pointer (#262, D3):** the session video overlay now draws a small pointer dot (18 dp accent dot with a 1 dp white edge) from the `T_CURSOR` echo packets the host already sends. It stays inside the video rect at any zoom and pan, and hides when the session is not connected or the host says not visible. No new wire message, so old hosts work. 1 new JVM test in `SessionUiTest.kt`; test count 134 JVM. Not checked on a real phone.
- **File transfer on the phone (#138, C step 4):** the session Tools page now has a `Files` button that opens a bottom sheet. `Send file` opens the Android document picker (`ACTION_OPEN_DOCUMENT`, no storage permission). The phone copies the file to its cache, computes the crc32, sends `FILE_OFFER` and then chunks in a 16-chunk window paced at 15.6 ms, and resends from the last acked offset after a 400 ms timeout. The sheet stops at 70% of the screen height and scrolls. The transfer row shows the file name, size, a 4 dp accent progress bar, percent, speed, time left, and `Cancel` or `Retry`. The phone lists `CAP_FILE_TRANSFER` in `HELLO`; the host answers only when it was started with `--file-transfer`. Back closes the sheet first. 8 new JVM tests in `FileTransferTest.kt`; test count 133 JVM. Not checked on a real phone.
- **File transfer on the host (#138, C step 3):** the host now has a file receiver in `agent/remotecontrol/files.py`. It checks an offer, joins the name to the save folder safely, writes chunks to a `.part` file, checks the size and crc32, then renames the file. A `.part` file resumes on a later offer with the same name and size. Cancel removes the `.part` file. One transfer runs at a time; other offers wait in a small queue. File transfer stays off by default: start the host with `--file-transfer` to turn on `CAP_FILE_TRANSFER` and accept files from the phone into `Downloads/RemoteControl` (or the folder given with `--files-dir`). 23 new Python tests. No wire change for old builds.
- **File transfer protocol (#138, C step 2):** the encrypted session now has the seven file transfer payload types from `docs/FILE_TRANSFER_DESIGN.md`: `FILE_OFFER`, `FILE_ACCEPT`, `FILE_CHUNK`, `FILE_CHUNK_ACK`, `FILE_DONE`, `FILE_RESULT` and `FILE_CANCEL` (0x30 to 0x36). Python and Android (Kotlin) codecs match byte for byte, with 13 new Python tests and 2 new Kotlin vector tests. Transfer stays off because both sides keep `CAP_FILE_TRANSFER` (`0x08`) out of `HELLO` and `HELLO_ACK` until the host and phone steps land. No wire change for old builds.
- **Pairing approval by phone id (#58):** a phone now sends its own 8-byte id in `HELLO`. A new phone waits for approval on the laptop and the phone shows `Waiting for approval on the laptop...`. The host window shows an Approve / Deny prompt, `pairing --approve PHONE_ID` approves from the command line, and the wait times out after 60 s. Approved ids are stored in the `phones` list of `pairing.json` and survive a code rotation. A known phone connects with no prompt, and an old phone without an id keeps the single-code flow.
- **Saved laptop card status (#265):** each saved laptop card shows a status chip (Online from the LAN beacon, else the last link line, else Offline) and two buttons: Connect and `⋯` (opens the saved laptop menu with Rename and Delete). The main screen listens for LAN beacons every 5 s while it is in front. 1 new JVM test in `LaptopListTest.kt`; 122 JVM tests. No wire change.
- **Android view-only mode (#129):** the Security panel now has a `View only: Off` / `View only: On` switch with the note `Video plays. The laptop cursor does not move.` While it is on, the app drops touch, mouse, wheel and key input, and the 20 s idle timer stays off so the host keeps sending video. The switch stays on across a reconnect. No wire change. 1 new test in `SessionUiTest.kt`; test count 120 JVM.
- **Android mini window mode (#261):** Back or Home on a live session moves it to a small window over other apps. Video and sound continue. The small window shows video only; the rail and controls come back when it expands. If the phone cannot show a small window, a short note shows and Back closes the session as before. No wire change. 1 new test in `SessionUiTest.kt`; test count 121 JVM.

- **Old-session packet test (#121):** new `test_e2e.py` test connects a second phone while the first is active, then sends input, ping, keyframe request, idle and rotate-code packets from the first session and checks that the host ignores them. Test count 325 Python.
- **Android design guide follow-up:** a bad input field on the main screen now gets a 1.5 dp danger red border (`bg_input_error`). The border goes back to the plain input style when the user edits the field or sends the form again. All remaining hex colors in `UiMotion.kt` and the button drawables moved into `res/values/colors.xml` (`rc_accent_press`, `rc_accent_spot`, `rc_accent_shine`, `rc_ripple`, `rc_glare`). `docs/ANDROID_DESIGN.md` lists the new tokens and the error drawable.
- **Video pacer:** the host now spreads the datagrams of one video frame over at most 25 % of a frame period instead of sending them in one burst, so a slow link queues less. Small gaps are grouped in batches with a 1 ms wait (OS timer step). A one-datagram frame or a bad fps sends at once. New `pacer.py`; 3 tests in `test_pacer.py`; test count 318 Python. No wire change.
- **Higher quality ceiling:** the top quality preset (High) now asks for 8 Mbps at 60 fps, up from 4 Mbps, on both the phone and the desktop host. The protocol already accepts up to 20 Mbps, so no wire change.
- **Android audio playback (#137):** the app now decodes Opus with the platform MediaCodec `audio/opus` decoder and plays it with `AudioTrack` (48 kHz stereo, streaming, low-latency mode), behind `CAP_AUDIO` and off by default. The Security panel has a `Sound: Off` / `Sound: On` switch with a clear text state and a `Sound: Not available` state. Switching on sends `AUDIO_CONFIG` (64 kbps) and `AUDIO_STATE(1)`; switching off sends `AUDIO_STATE(0)`. The app lists `CAP_AUDIO` in HELLO only when the phone has an Opus decoder. Playback uses the `AudioJitterBuffer`: it waits for 3 frames before play, keeps at most 5 frames and drops old or duplicate sequence numbers; frames that arrive more than 100 ms late are dropped using the PING clock offset. The Opus decoder now gets `csd-0` OpusHead, `csd-1` codec delay and `csd-2` seek pre-roll, so `OMX.google.opus.decoder` configures and outputs PCM. Audio stops when the session ends or the host answers unavailable. No new library. 5 tests in new `AudioSyncTest.kt` and 1 new test in `SessionUiTest.kt`; test count 116 JVM. Checked on a real Xiaomi Mi A1 (Android 13): AudioTrack wrote PCM frames on the speaker and stopped cleanly at session end; mute keys worked. Not checked: sync within 100 ms, Bluetooth route, sound heard by ear. See `docs/TESTING.md`.
- **Host audio capture and Opus encode (#137):** the host now streams laptop sound behind `CAP_AUDIO`, off by default. `AUDIO_STATE(1)` starts WASAPI loopback capture of the default playback device and encodes Opus 48 kHz stereo 20 ms frames into `AUDIO` packets (`AUDIO_STATE(0)` stops). `AUDIO_CONFIG` sets the bitrate (clamped to 16..128 kbps, stereo only). Audio is dropped while the phone is idle or the host is paused. If capture or encode cannot start, the host sends `AUDIO_STATE(2, reason)` and video keeps running. `AUDIO_REASON_NOT_SUPPORTED` (`3`) is new for a phone without `CAP_AUDIO`. Windows capture uses `soundcard` (added to `agent/requirements.txt`); Opus encode uses the existing PyAV `libopus`. 6 new tests in `test_audio.py` (was 5); test count 315 Python. No Android audio code yet.
- **Audio protocol (#137):** Phase 3 starts with the audio wire format behind `CAP_AUDIO` (`0x04`), off by default. New packet types: `AUDIO` (`0x28`, `<u32 seq, u64 host_ns, u8 flags, u16 frame_size, bytes opus>`), `AUDIO_STATE` (`0x29`, `<u8 state, u8 reason>`) and `AUDIO_CONFIG` (`0x2A`, `<u16 bitrate_kbps, u8 channels, u8 reserved>`). Bitrate is clamped to 16..128 kbps and channels is always 2. The Python host, Python phone and Android app now list `CAP_AUDIO` in HELLO / HELLO_ACK. 5 tests in new `test_audio.py` and 1 new vector test in `ProtocolVectorsTest.kt`; test count 309 Python and 110 JVM. No capture or playback code yet.
- **Android decoder low-latency keys:** `H264Decoder` now sets `KEY_PRIORITY = 0` (realtime) on the decoder format, and on API 30+ also sets `KEY_OPERATING_RATE` to the stream fps (15..120, 60 when unset) next to `KEY_LOW_LATENCY`. `decoderOperatingRate()` helper; 3 JVM tests in new `DecoderTuningTest.kt`; test count 109 Android JVM. Not checked on a phone.- **Skip convert and scale on a still screen:** `Host._prepare_frame()` reuses the last converted frame when the capture returns the same object (DXGI does this while the desktop does not change). A new object or a new encoder runs the convert again. 1 test in `test_change_detection.py` (was 5); test count 304 Python. No wire change.
- **Lock on leave live check fixes (#258):** the Android app now sends the final `POWER` lock packet on a short worker thread and waits for it before closing the socket. `onDestroy` runs on the main thread, where Android blocks UDP sends (`NetworkOnMainThreadException`). A successful connect now cancels a stale reconnect retry, and the network callback reconnects only a live session. This stops a first-handshake retry from cancelling a connected session.
- **Adaptive FEC:** the host sends the FEC repeat and parity datagrams only while the phone reports lost frames in `T_STATS`, and for 10 s after the last report (`FEC_HOLD_S`). A clean link carries no extra datagrams. `fec_wanted()` helper; 2 tests in `test_fec.py` (was 5); test count 303 Python. No wire change.
- **Finer rate control:** host follows a phone bitrate request from 6 % (was 10 %). When the phone sends no request but the queue delay (jitter) is 40 ms or more, the host lowers the bitrate by 25 % (max) once, until the delay drops to 20 ms or less. 2 tests in `test_feedback.py` (was 7); test count 301 Python. No wire change.
- **Bitrate change without encoder rebuild:** `H264Encoder.set_bitrate()` sets `bit_rate` on the open codec (libx264 and libx265 read it each frame). `_apply_quality()` uses it first and rebuilds the encoder only when the codec rejects the value. 2 tests in `test_rate_control.py` (was 4); test count 299 Python. No wire change.
- **Cheaper frame compare:** change detection compares every 8th row and column first and runs the full byte compare only when the sample matches. A small change (a cursor or one pixel) is still found by the full compare. No wire change.
- **Per-stage percentiles and jank cause:** host stats keep the last 300 capture and encode times and report `capture_stats` / `encode_stats` with p50, p90 and p99, plus `jank_cause` (`capture`, `encode` or `none`) when a stage p99 is over one frame period. `stats_snapshot()` keeps the old averages. The Android stats overlay shows decode and e2e p50/p90/p99, and the diagnostics block adds Decode p99 and E2E p99. 4 tests in new `test_stats.py`; test count 296 Python. No wire change.
- **Idle does not pause video:** `T_IDLE` no longer stops capture and encode on the host. Change detection already skips a still screen, so a video or download keeps streaming while the phone has no input. Input or `T_IDLE(0)` clears `client_idle`; the old keyframe on resume is gone. 5 tests in `test_idle.py` (was 4); test count 292 Python. No wire change.
- **Capture resolution list (#259):** the Display page has a `Resolution` row with `Native`, `1080p` and `720p`. The phone sends `CAPTURE_SIZE`, gated by the new `CAP_CAPTURE_SIZE` (`0x40`) capability. The host rebuilds capture, encoder and pointer mapping, sends a keyframe, and answers `CAPTURE_SIZE_RESULT` with the new size and a status. Bad sizes and old hosts are rejected without a stream change. No new Android library.
- **Lock on leave (#258):** new `host --lock-on-disconnect` flag locks the laptop when the phone closes the session. The Android Security page now has a `Lock on leave: On/Off` toggle. When it is on, the app asks the laptop to lock as the session ends. No wire change; it uses the existing `POWER` lock action. The lock packet is sent before the session closes, after the input thread stops, with no fixed sleep.
- **Android mute host button (#260):** the Security page has a `Mute host` button. It sends the existing media mute key, so no wire change is needed.
- **Android keyboard page (#257):** the rail `Keys` button and a new `Keyboard` panel tab open a keyboard page with three tabs: `Text` (type and send), `Shortcuts` (the same Windows shortcut rows) and `PC keyboard` (letters, digits, punctuation, Esc, Tab, Bksp, Enter and Space). It uses the existing text and key messages. No wire change.
- **Change detection and adaptive frame rate in the host:** the video loop now compares each grabbed frame with the last encoded frame and encodes and sends only when the screen changes. A still screen sends one frame and then stops, and the phone keeps the last frame on screen. A keyframe request, a new session, a codec, quality or monitor change still sends a frame at once. The host stats report the new `frames_unchanged` count. 4 new tests in `test_change_detection.py`; test count 289 Python. No wire change.
- **Android Windows shortcuts page (#256):** new Shortcuts rail button and panel page with Copy, Paste, Cut, Select all, Undo, Save, Start, Show desktop, Switch windows, Lock screen, Close window, Screen snip and Escape. It sends the existing key and modifier messages. New injector test proves Win+D, Win+L, Win+Shift+S and Alt+F4 strokes; no wire change.
- **Android Display page (#255):** the session panel Display page now has quality presets (Low, Medium, High) and frame rate choices (20, 30, 60 fps). Both use the existing `QUALITY` message and stay in step with the quality button on the bottom row. No wire change.
- **Android session rail and panel (#254, #172):** the session screen now has a right rail with `Panel`, `Keys`, `Desktop` (Win+D) and `Windows` (Alt+Tab). The panel sheet has Display, Input, Security and Tools pages. Screens, full screen, scale, middle click, private mode, get clip, rotate code, power and report moved from the bottom row into the panel. The bottom row keeps the text field and Send, Paste, Esc, Tab, Enter, Bksp, zoom and quality. The keys row can be shown or hidden from the rail. No wire change.
- **Clipboard ack and one retry (#127):** new `CLIPBOARD_ACK` message (0x2D) from host to phone with one status byte for `CLIPBOARD_SET`; `CLIPBOARD_DATA` is the ack for `CLIPBOARD_GET`. The host sends the ack after it tries to write the laptop clipboard (0 = ok, 1 = unavailable or failed). The Python phone and the Android app resend a clipboard request once when no ack arrives within 300 ms, or within one ping RTT when that is longer. A repeated request is handled like a new one. The Android session shows the clipboard-unavailable message when a SET ack has status 1. `docs/PROTOCOL.md`, the protocol vectors and the cross-language checks now include the ack; tests in `test_clipboard.py` (17 tests) and new `ClipboardRetryTest.kt` (3 tests).
- **Advanced field help text (#201):** each field in the collapsed Advanced section on the Android main screen now has a short explanation under it, as a string resource.
- **Torch button on the QR scan screen (#119):** `QrScanActivity` now has a Torch button in the bottom row. It turns the camera flash on and off through `FLASH_MODE_TORCH` in the preview request. It stays disabled until the camera preview is ready, and reads **No flash** when the phone has no flash. The torch turns off in `onPause` and when the scan succeeds. The square viewfinder frame from #178 marks where to put the QR code.
- **Ruff linting in CI (#197):** new `agent/pyproject.toml` with project metadata, pytest settings and Ruff config (E, F, I), plus `agent/requirements-dev.txt`; the Python CI job now runs `ruff check agent`. Unused imports and import order are fixed; long lines (E501) and ambiguous short names (E741) are ignored with reasons in the config. No runtime behaviour changes.

- **Android icon (Step E):** the Android app now has an adaptive launcher icon: the accent color as the background and one white screen shape with a pointer cut out, plus a monochrome layer for themed icons (`mipmap-anydpi-v26/ic_launcher.xml`, `ic_launcher_round.xml`, `drawable/ic_launcher_foreground.xml`). `AndroidManifest.xml` now sets `android:icon` and `android:roundIcon`. The Android 15 phone check for the foreground service rules is still open.
- **Android QR scan, dialogs and empty states (Step D):** the QR scan screen now follows the preview: dark top bar with a back button and the status line, a 230 dp frame with corner brackets and a slow scan line (`QrFrameView`, off when the phone animations are off), a footer note and a `Cancel` button. Problem messages use the danger color through `QrUi.kt`, and new `QrUiTest.kt` covers it (72 JVM tests). The About dialog uses a small layout (`dlg_about.xml`) and every dialog on the main and session screens uses the `HostDialog` dark theme. The main screen shows an empty-state card when no laptop is saved.
- **Android session screen restyle (Step C):** the session screen now follows the preview: top bar with the laptop name and a link state pill, stats line on the right under the top bar, bottom panel with the key row and a scrollable command row (`KeyButton` style, `item_key.xml`), sticky modifier keys with an accent fill and on/off description. `SessionUi.kt` holds the pill and modifier helpers, and new `SessionUiTest.kt` covers them (68 JVM tests).
- **Android main screen restyle (Step B):** the main screen now follows the preview: title and status chips, laptop address, port and pairing code in one row, the advanced fields folded under `Show advanced fields` (host id, name, Tailscale, relay and room, MAC, helper port, LAN wake-up check box), one SpotlightCard per saved laptop, and the main actions in cards. MainForm.kt holds the pure form checks and new MainFormTest.kt covers them (64 JVM tests).
- **Android design tokens and light motion (#171, #181):** new `res/values/colors.xml`, `dimens.xml` and `themes.xml` with the preview tokens (bg `#0E1013`, surface `#191C21`, surface high `#242830`, line `#2E333C`, accent `#4C8DFF`, text `#F2F4F7`, dim `#9BA3AF`, ok, warn, danger), the `AppTheme` and `HostDialog` themes, the styles `Card`, `Input`, `Chip`, `ChipSoft`, `ButtonPrimary`, `ButtonSecondary`, `ButtonGhost`, a 4 dp spacing scale, radius 12/10 dp and 48 dp touch targets. New rounded drawables for cards, inputs, chips, buttons and a back arrow. `AndroidManifest.xml` now uses `@style/AppTheme`. New `docs/ANDROID_DESIGN.md` design guide. The same simple animations as the preview live in `UiMotion.kt` (framework only, no new libraries): `ShinyTextView` on the main title, `blurIn` and `staggerIn` on the main screen entrance, glare sweep on the Connect and Find buttons, `SpotlightDrawable` for cards, and CountUp for the session zoom percent. All motion is off when the phone has animations turned off, and the session screen has no decorative motion.
- **Desktop window light motion:** the host window now has a short set of animations from the preview: BlurText on page open, CountUp on the Status numbers, SpotlightCard on cards and GlareHover on primary buttons. There is no LineWaves loop, the Session screen has no motion, and everything is off when Windows reduce motion is on.
- **Desktop host window and tray menu:** the Windows host now opens a desktop window (pywebview, Edge WebView2) with the D1 to D5 designs. D1 shows the host status, live stats and the connected phone. D2 shows the pairing QR code, the pairing code, the host id, the address, the port and the wake helper port, with a rotate button. A long 26-character pairing token uses a smaller size and can wrap, and the QR column shrinks at narrow window widths, so the token fits at the 1000 px minimum window width. D3 shows the session, the quality preset and live stats. D5 shows the settings in read-only form. The close button hides the window to the tray, and the tray menu (D4) opens the status, pairing, session and settings pages. `--no-window` starts the host without the window. New files `window.py`, `webui.py` and `webicons.py`, tests in `test_window.py`, and `pywebview` in `agent/requirements.txt` (Windows only).
- **Docs link check in CI (#191):** new `scripts/check_doc_links.py` (Python standard library) checks every relative link and image path in the repository Markdown files outside code blocks. External links are skipped. The Linux Python CI job runs the check, so a broken relative link fails CI.
- **Run logs for codec and FEC checks:** the host verbose log now prints the phone's `HELLO` capability flags and codec list, the chosen codec and encoder, and whether FEC is on. The Android app logs the chosen codec and caps flags, the first rendered frame and its MediaCodec MIME type, and each video fragment rebuilt by FEC. Checked on a real phone (HEVC playback and one lost fragment rebuilt); see `docs/TESTING.md`.
- **Android HEVC and video loss repair (Phase 2):** the Android app lists H.265 in `HELLO` when the phone has an HEVC decoder, picks the codec from `HELLO_ACK` (H.264 fallback) and creates the MediaCodec decoder for that codec. It also advertises `CAP_FEC`, accepts `VIDEO_FEC` parity datagrams (0x17) and rebuilds one lost fragment from the parity XOR in `FrameReassembler`. It now also advertises `CAP_FEEDBACK` in `HELLO` (it was missing). 8 new JVM tests in `HevcFecTest.kt`; 85 JVM tests.
- **Video loss repair (Phase 2c, #135):** when the phone advertises `CAP_FEC`, the host repeats the last fragment of a multi-fragment video frame and adds one `VIDEO_FEC` parity datagram. `FrameReassembler` rebuilds one lost fragment from the parity XOR and counts it (`recovered`). The Python phone advertises `CAP_FEC`; the Android app does not, so its stream is unchanged. 5 new tests in `test_fec.py`.
- **HEVC with H.264 fallback (Phase 2b):** the host can encode H.265 (HEVC) with `hevc_nvenc`, `hevc_qsv`, `hevc_amf` or `libx265`; `--encoder auto` tries HEVC first and keeps H.264 when no HEVC encoder works. The host picks HEVC only when the phone lists it in `HELLO`; a phone that does not (the Android app today) still gets H.264. The Python phone advertises and decodes HEVC. 6 new tests in `test_hevc.py`; test count 264 Python.
- **Rate control (Phase 2d):** the host skips a frame when the last encode took longer than one frame period (`frames_skipped` in stats). Forced keyframes from phone requests now have a 0.25 s cooldown. `should_skip_frame()`, `keyframe_allowed()` and 4 tests in `test_rate_control.py`.
- **Encoder probe (#91):** `remotecontrol host --probe-encoders` times each H.264 encoder (NVENC, Quick Sync, AMF, Media Foundation, libx264) on a test pattern and prints ms per frame, or why the encoder failed. `probe_encoders()` and `format_probe()` in `encoder.py`, 3 new tests in `test_encoder_capture.py`.
- **Link feedback and host bitrate control (Phase 1b):** the phone sends `STATS` every 250 ms with frames received, frames lost, jitter, decode time, RTT and the bitrate it asks for. The host keeps the last report (`client_feedback` in `stats_snapshot()`) and moves the encoder bitrate when the request differs by 10 % or more, clamped to 200 kbps..20 Mbps. Old hosts (no feedback flag) get no `STATS` packets. New helpers `pack_stats` / `unpack_stats` in `protocol.py` and `packStats` / `unpackStats` in `Protocol.kt`, new tests in `test_feedback.py` (7) and `FeedbackTest.kt` (3).
- **Handshake capabilities and reject reason:** `HELLO` and `HELLO_ACK` can carry a capability block (protocol version, feature flags, codec list). The host answers with the set both sides support; an old phone or old host gets the v1 short form. `HELLO_REJECT` now carries one reason byte (bad code, busy, waiting for approval, old version). New helpers in `protocol.py` and `Protocol.kt`, new tests in `test_caps.py` (10) and `CapsTest.kt` (6).
- **Release guide (#192):** new `docs/RELEASE.md` gives the numbered release checklist for maintainers, linked from `CONTRIBUTING.md` and `docs/ROADMAP.md`.
- **Main-screen form rules in pure Kotlin (#208):** the form parsing and checks in `MainActivity.kt` now live in `MainForm.kt` (no Android view code): address and port, pairing code and host id, relay and room, wake address, helper port, MAC, UDP port, saved laptop from form texts, and form fields from a saved laptop. `MainActivity` shows the same messages and saves the same `Saved` values. New JVM tests in `MainFormTest.kt` (9 tests).
- **Android About section (#186):** the main screen has an About button. It shows the app version from the package (same as `versionName` in `build.gradle.kts`), the MIT license note, the project URL, a Project page button that opens the repository, and a Troubleshooting button that opens an in-app help dialog with the text from `docs/TROUBLESHOOTING.md` (text only, no web request). All text is in `res/values/strings.xml`.
- **Android text in string resources (#170):** all user-facing text in `activity_main.xml`, `activity_session.xml`, `MainActivity.kt`, `SessionActivity.kt`, `QrScanActivity.kt` and the session notification now comes from `res/values/strings.xml` (about 200 entries, with format placeholders for dynamic text). No user-facing English text is hardcoded in layouts or activities, so the app can be translated. Added missing content descriptions for the private-mode and quality buttons.
- **Python tests on Windows CI (#120):** `.github/workflows/ci.yml` now has a `python-windows` job on `windows-latest` that installs `agent/requirements.txt` and runs `pytest`, next to the existing Linux job. The Windows-only code paths (`WinSendInput`, clipboard, DXGI) now run in CI.
- **Relay end-to-end tests (#198):** new `agent/tests/test_relay_e2e.py` covers the host-to-client relay path with frames and input, rejects a wrong room and a wrong pairing code, and checks the host `--relay` / `--room` flags. No new dependency.
- **IPv6 support (#126):** the agent sockets (host, client, relay and wake helper) now use a dual-stack UDP socket: one socket takes IPv4 and IPv6 (`net.py`, `open_udp`). IPv4 addresses go out as IPv4-mapped IPv6 and mapped senders come back as plain IPv4, so the wire format does not change. Bind to `::` or an IPv6 address to listen on IPv6; `--bind 0.0.0.0` listens on both. The client `--host` and `--relay` take an IPv6 address or `[IPv6]:port`. The QR payload carries an IPv6 host in brackets (`[2001:db8::1]`); `QrPairing.kt` parses it and strips the brackets. The Android LAN wake-up fallback also sends the magic packet to the laptop address, so an IPv6 laptop gets it without IPv4 broadcast. New tests in `agent/tests/test_ipv6.py` and `QrUnitTest.kt`.
- **Keyboard row: F13-F24 and media keys (#139):** the phone keyboard row now has F13..F24, plus Play/Pause, Prev, Next, Stop, Mute, Vol- and Vol+. F13..F24 use the existing `KEY` event (keysym `0xFFCA..0xFFD5`). Media keysyms are above `0xFFFF`, so they use a new input event type `KEY_EXT` (7) with a 32-bit keysym. The host maps F13..F24 to `VK_F13..VK_F24` and the media keys to `VK_MEDIA_*` and `VK_VOLUME_*`. New constants and `encodeInputKeyExt` in `Protocol.kt`, `sendKeyExt` in `RemoteSession.kt`, buttons in `SessionActivity.kt`, and tests in `test_inputs.py` and `test_injector.py`.
- **Chosen monitor per laptop (#136):** the app now saves the monitor it shares with each laptop. After the session starts it selects that monitor again, so the choice comes back on the next connect. `Saved.monitor` and `updateMonitor()` in `Laptops.kt`, `PairingStore.updateMonitor()`, `preferredMonitor` in `RemoteSession.kt`, and a new JVM test in `LaptopListTest.kt`.
- **Wayland clipboard (#132):** `WaylandClipboard` in `agent/remotecontrol/clipboard.py` uses `wl-copy` and `wl-paste`. The auto backend selects it when `WAYLAND_DISPLAY` is set on Linux, else it keeps `xclip`. A missing `wl-copy` or `wl-paste` is reported like a missing `xclip`. Tests in `test_clipboard.py`.
- **Windows pairing file protection (#125):** on Windows, `pairing.json` now stores the code as `code_dpapi`, a base64 DPAPI blob (`CryptProtectData`) for the current user, so the file alone does not show the code. The same user reads it again after a restart. Old files with a plain `code` are still read, and the next save writes the protected form. Linux and macOS keep the owner-only plain file. Tests in `test_pairing.py`.
- **Last ping and path on the main screen (#140):** after a session ends, the app saves the last ping and the path (`direct` or `relay`) with the saved laptop. The main screen shows one line for the last used laptop, for example `Last session: 23 ms ping, direct path`. The line is hidden when nothing is known yet or the laptop is deleted. New text helpers `lastLinkText()` in `LinkStats.kt`, `updateLastLink()` in `Laptops.kt` and `PairingStore.kt`. JVM tests in `LinkStatsTest.kt` and `LaptopListTest.kt`.
- A `Dockerfile` for the relay rendezvous server (Python standard library plus `cryptography` only, UDP 47801) with a small `remotecontrol.relay_main` entry point that avoids the host-only `av`/`numpy` imports, and relay run notes in the README (#131).

### Fixed

- **Visible DXGI capture fallback:** the DXGI test child now keeps its error output, and `--capture auto` prints one `[host]` line with the reason when it uses `mss` instead of DXGI. Found on this laptop: with one host already running, a second DXGI capture opens but gets no frame, and DXGI answers `AcquireNextFrame` with timeout `0x887A0027` on every try. Before this change the reason was lost and the second host switched to `mss` with no message. The error text now says that another app may hold the screen capture. 6 new tests in `test_monitor.py` (was 13); test count 332 Python. No wire change.
- **HEVC on Quick Sync:** `hevc_qsv` now sets `forced_idr=1`. Without it, a forced keyframe after the first frame was a TRAIL_R picture, not an IDR. The encoder self-test then rejected `hevc_qsv`, so `auto` with HEVC fell back to software `libx265` (about 45 ms/frame instead of about 17 ms). A phone that lost frames also got no keyframe. 1 test in `test_hevc.py`; test count 326 Python.
- **Window failure line in host.log (#247):** when the desktop host window cannot start, the reason (`[host] window not available: ...`, `window not created` or `window failed`) now goes to `host.log` as well as the terminal, so a hidden start keeps it. The stdout log tee does not write the line twice. New test in `test_window.py`.
- **Android QR permission prompt (#178):** when the camera permission is denied, the QR scan screen no longer closes after 2.5 seconds. It stays open and shows an `Open settings` button that opens the app settings page, so the user can allow the camera and return to scan.

- **Android notification icon (#169):** the foreground service notification now uses the app icon shape (`drawable/ic_notification.xml`) as its small icon instead of the system Bluetooth drawable.

- **Merge cleanup:** removed leftover duplicates from the `origin/main` merge: the unused `validCodeAndHost()` in `MainActivity.kt`, the extra `frameGate.onGap()` before `recoverDecoder()` in `RemoteSession.kt`, duplicate `MainForm` code-length and host-id rules (they now call `isValidCode`, `isValidHostId` and `parsePort`), a second doc comment over `FormError`, and a repeated #191 CHANGELOG entry.
- **Android decoder waits for a keyframe after a frame gap:** `SessionUi.FrameGate`
  in `SessionUi.kt` holds the same rule as the Python decoder. After a frame
  gap, a decode error or a decoder restart, `RemoteSession.onFrame()` does not
  submit P-frames to MediaCodec until the next keyframe. New JVM test in
  `SessionUiTest.kt` covers the gate (101 JVM tests).
- **Decoder waits for a keyframe after a frame loss:** `H264Decoder.mark_loss()`
  makes the decoder skip P-frames and keep only IDR keyframes until the next
  keyframe, so PyAV (libav) never decodes frames without their reference frames.
  The client calls `mark_loss()` when it finds a gap in the frame ids and when a
  decode raises an error. `contains_idr()` moved from `host.py` to `encoder.py`
  and is shared. New test in `test_encoder_capture.py` checks that skipped
  P-frames do not reach the codec and that a keyframe recovers the stream.
- **Stable lossy-link adaptive test:** `test_lossy_link_adapts_down_and_tells_host`
  now runs with video decode off (`decode=False`), like the other loopback tests
  that do not check video. The lossy proxy drops reference frames on purpose,
  and PyAV can crash the whole test process with an access violation when it
  decodes P-frames without their reference frames. The test checks the adaptive
  quality step and the host preset only, so it does not need the decoder.
- **Android reconnect loop while idle:** after 20 s without input the phone sends `T_IDLE(1)` and the host stops video on purpose, but the phone's 3 s "No video" watchdog did not know about idle, so it ended the session and the app reconnected every ~24-27 s. The watchdog now ignores idle time and gets a fresh 3 s window when input resumes. New `videoWatchdogExpired` helper and 2 tests in `IdleWatchdogTest.kt`; 87 JVM tests.

- **Host writes host.log itself (#190):** the host entry point now appends its output to `host.log` next to `pairing.json` (the `RC_PAIRING_FILE` directory, else the app data directory), with a date and time per line, keeps the output on stdout, rotates to `host.log.1` when the file is over 5 MB, and replaces the pairing code with `<redacted>` in the log. `scripts/start_host.cmd` and the wake helper no longer redirect stdout to the log, so lines are not doubled. New tests in `test_pairing.py`.

- **Input length checks for every event type (#139):** `decode_input` in `inputs.py` now raises `ValueError` for a short body on every event type (MOUSE_MOVE, MOUSE_BUTTON, WHEEL, KEY, KEY_EXT and TEXT), and for TEXT when the declared length is longer than the body. Before, only KEY_EXT had this check; the other types raised `struct.error` or `IndexError`. The host catches `ValueError` and ignores the packet, and an unknown input type is ignored too, so an old host drops a media key event without a crash. New tests in `test_inputs.py` (every type) and `test_e2e.py` (unknown and short input through a real session).
- **Documentation test counts are accurate again (#179):** `docs/PROTOCOL.md` now says `ProtocolVectorsTest.kt` has 23 JVM tests, and `docs/ROADMAP.md` and the README show the current 227 Python tests and 59 JVM tests. `scripts/check_testing_counts.py` now checks the Android `@Test` counts per file and in total against `docs/TESTING.md`, so the JVM count cannot drift without a CI failure.
- Documentation test counts are up to date again: `docs/ROADMAP.md`, `docs/TESTING.md` and the README now report 198 Python tests and 52 JVM tests, and `docs/TESTING.md` lists `test_clipboard.py`, `test_power.py` and `test_smoke.py` (#114).

- **Relay rooms are tied to the pairing key:** every relay control message now carries a proof made with the pairing key. A stranger who knows the room code cannot claim or join the room, and datagrams from unpaired addresses are dropped.
- **Tray tooltip shows the app version (#117):** the Windows tray tooltip now includes the installed RemoteControl version alongside its current state and connected-client count.
- **QR scan clears old optional fields:** a scan for a new laptop (new host id) now clears Tailscale, relay, room and the LAN fallback box, so values from the last laptop do not stay. A scan for a saved laptop loads its saved values. Checked on a real phone.
- **Find on Wi-Fi clears old optional fields:** when **Find laptop on this Wi-Fi** picks a laptop that is not saved, the Tailscale, relay, room and LAN fallback fields from the last laptop are now cleared. Saved laptops still load their saved values.
- **Error messages say what to do next (#92):** phone and host errors now add one short next step, for example "Not connected yet. Wait for the laptop screen, then try again." and the helper port errors on the laptop.

- **More than one laptop (#24):** the app saves a list of laptops instead of one. Each entry has a name (for example "Home PC") and its own encrypted blob (Android Keystore). New **Saved laptops** button on the main screen: pick one to fill the form, **Rename current**, **Delete current**. The last used laptop still fills in and connects on a fresh launch. An old saved single laptop moves into the list on first read. **Find laptop on this Wi-Fi** loads the saved entry when a beacon host id matches. No third-party libraries. JVM tests in `LaptopListTest.kt`.
- **Scheduled task at logon (issue #29):** `setup_windows.ps1` now offers a scheduled task that starts the host at logon with the highest available rights (`/RL HIGHEST`), so the host starts with an admin token. New `-Uninstall` switch removes the Startup shortcut and the scheduled tasks.
- **Copy diagnostics (#56):** a `Copy info` button at the end of the keyboard
  row copies a short plain-text block to paste into an issue: app and Android
  version, phone model, host address and port, and the numbers of the session.
  The pairing code, the host id and the relay room stay out
  (`diagnosticsText()`, `LinkStats.kt`). JVM tests in `LinkStatsTest.kt`.
- **Pick the monitor (#64, step 1):** `host --monitor N` shares screen `N`
  (0 = main, the default), and a number that does not exist stops the host with
  a message. The pointer lands on the shared screen: until now `WinSendInput`
  spread the phone screen over all monitors, and `X11Xdotool` counted from the
  corner of the desktop. Tests in `test_monitor.py`.
- **Note when not on Wi-Fi (#61):** the main screen shows "Not on Wi-Fi. Use the
  Tailscale address, or join the laptop Wi-Fi." while the active network is not
  Wi-Fi, and hides it when Wi-Fi is back. Connect is never blocked. No new
  permission.
- **Rotate the pairing code from the phone (#63):** the phone can ask the host
  to rotate the pairing code during a live session. The host saves the new code
  (so new connections and the wake helper use it) and replies with it; the
  current session stays open on the old key. Old code is rejected for new
  connections. New packet types `T_ROTATE_CODE` (0x22) and
  `T_ROTATE_CODE_RESULT` (0x23). Python tests in `test_pairing.py`.

- **Docs (#93):** note in the README quick start about accepting the Windows
  firewall prompt (private networks only) and how to fix it if cancelled.

## 0.8.0 — 2026-12-28

- **Input resend timer (#48):** `RemoteSession.inputLoop()` now uses
  `max(30 ms, ping RTT)` (`inputResendNs()`) so a slow link does not send every
  input twice. Host dedupe window unchanged. JVM tests in `InputResendTest.kt`.
- **Connection report (#49):** a `Report` button shows ping (min and average),
  jitter, frame loss and a Good/Fair/Poor score with a one-line reason
  (`summarizeConnection()`, `LinkStats.kt`). Read-only, no new settings. JVM
  tests in `LinkStatsTest.kt`.
- **Auto-update check (#54):** new `agent/remotecontrol/updates.py`. On start
  and once a day the host asks GitHub Releases for the latest tag and logs
  `Update available: vX (running Y)` when it is newer. Network errors stay
  quiet. Versions compare by number (`0.10.0` > `0.9.0`); pre-release and bad
  tags are ignored. Off with `--no-update-check`. Tests in
  `test_update_check.py`.
- **Host tray icon (#57):** on Windows the host shows a tray icon whose icon
  and tooltip follow the state (running, connected, paused, stopped). Menu:
  state, pause/resume control, open `host.log`, restart host, stop host. No
  new package (`ctypes` + `Shell_NotifyIcon`). Off with `--no-tray`. Host
  gains `set_paused()`; stats show `paused`. State mapping tests in
  `test_tray.py`.
- **Private mode (#51):** new `T_PRIVATE` (0x1C) packet, `<u8 on>`. The phone
  toggle in the control bar asks the host to blank and mute. On Windows the
  host shows a black always-on-top tkinter window with a clear note and a stop
  button, and mutes sound with the mute key on enter and on exit. Off or
  disconnect restores the screen and sound. Host stats show `private`, the
  phone stats overlay shows `private` and the button shows `Priv:on/off`.
  New `agent/remotecontrol/private_mode.py`; Python tests in
  `test_private_mode.py`.
- **Keyboard row (#59):** a scrollable row above the control bar with Ctrl,
  Alt, Shift, Win and F1..F12. Modifiers are sticky: they apply to the next key
  and then clear. `WinSendInput` and `X11Xdotool` now hold the modifier keys
  down around the key event; `key_sequence()` and `MODIFIER_VKS` are unit
  tested. No wire change (the modifier byte already existed).
- **Mouse gestures (#60):** long press then a small move locks the left button
  down until the next tap and shows a "drag locked" marker. A new `Mid` button
  sends a middle click at the last touched point. No wire change.
- **Fix host start crash (#54):** `HostConfig` was missing the `update_check`
  field, so `host` stopped on start with `TypeError`. The field is back, with
  default on and off with `--no-update-check`.
- **Roadmap:** `docs/ROADMAP.md` lists the runs on real phones and on Windows
  hardware as done, and gives the current test counts. Two code comments no
  longer cite `docs/STATUS.md`, which is not in the repository (#62).

## 0.7.0 — 2026-12-26

Wake-on-LAN: start the host from the phone over LAN or Tailscale, plus an
optional LAN magic packet for sleep and hibernate.

### Protocol and host

- **Wake test vectors and Kotlin parity tests:** `agent/tools/gen_vectors.py`
  now also writes the wake keys, a sealed `T_WAKE` and a sealed `T_WAKE_ACK`.
  `Crypto.kt` gains `hkdfWake`, `Protocol.kt` gains the wake payload helpers
  (`packWake`, `unpackWake`, `packWakeAck`, `unpackWakeAck`) and
  `WakeChannel`. `ProtocolVectorsTest.kt` opens the Python-sealed wake packets,
  parses them and seals byte-identical ones from the same inputs (17 tests).
- **Beacon and pairing output:** the LAN beacon is now
  `RC1 <host_id> <port> <hostname> <mac> <helper_port>`. `mac` is 12 lowercase
  hex characters; `helper_port` is 47822, or `0` when the helper is off. Old
  3-field and 4-field beacons still parse (`agent/remotecontrol/beacon.py`).
  `python -m remotecontrol pairing` and the host PAIRING line print `mac` and
  `helper_port`; host gains `--helper-port` and `--no-helper`. The MAC is LAN
  data only and is never sent in wake packets.
- **DXGI capture works on a fresh install:** `requirements.txt` listed
  `dxcam` without the `[cv2]` extra. `DxgiCapture` needs OpenCV, so on
  Windows it failed with `No module named 'cv2'` and `--capture auto` fell
  back to `mss` without a message. The requirement is now
  `dxcam[cv2]>=0.3.0; sys_platform == "win32"`.
- **Live helper port switch:** `pairing --helper-port N` now saves
  `helper_port` in `pairing.json` (default 47822, 0 = helper off);
  `pairing --no-helper` saves 0. A running host updates its LAN beacon and a
  running helper moves to the new port within about one second, without a
  restart. Saved 0 keeps the current helper socket. An explicit
  `helper --port N` or `host --helper-port N` stays fixed.

### QR pairing

- **Pairing QR code:** `pairing --qr` (and `host --qr`) prints a terminal QR
  code with the laptop LAN address, port, code, host id, MAC and helper port
  (`agent/remotecontrol/qr.py`, pure Python, QR versions 1..6, ECC L, up to
  134 bytes). `pairing --qr-port N` sets the host port in the code (default
  47800). When the `host` bind is loopback (`127.0.0.1`, the default), `--qr`
  binds `0.0.0.0` instead so the phone can reach the host. The payload is
  `rc1:<code>:<host_id>:<host>:<port>:<helper_port>:<mac>`.
- **Phone scan:** the Android app has a **Scan QR code** button and a camera
  scan screen (`QrScanActivity.kt`, `QrDecoder.kt`, `QrPairing.kt`). It reads
  the same payload with a pure-Kotlin decoder, parses it once, fills the
  fields and connects. An empty MAC in the QR code clears the saved MAC.
  The decoder tries the best few finder triples and versions, so a tilted or
  partly blurred frame can still decode. The app asks for the camera
  permission on first use; without it, manual entry still works.
- **Tests:** `agent/tests/test_qr.py` (9 tests) covers the payload, the
  encoder and the CLI output. `QrUnitTest.kt` (4 tests) checks the parser and
  decodes Python-generated matrices, both directly and from a luma image.
  `gen_vectors.py` writes the QR text and matrices to their own files
  (`docs/qr_vectors.json` and `android/app/src/test/resources/qr_vectors.properties`),
  not to the wire-protocol vectors.
- **Verified:** Python full pytest suite passes (136 collected, 1 skip on
  Windows); Android `assembleDebug testDebugUnitTest` is BUILD SUCCESSFUL
  (33 JVM tests). The phone scan is not yet tested on a real device.

### Android 0.7.0

- **Wake laptop button** on the main screen (`WakeClient.kt`). It sends the
  sealed `T_WAKE` every 1 s with the same bytes for up to 20 s, then asks
  again every second while the host is starting until it reports RUNNING,
  and connects. The screen shows plain messages: waking, laptop is starting,
  laptop is awake, could not reach the laptop.
- **Tailscale address field** (optional): the wake request and connection go
  to this address if set, else to the laptop address field, on the helper
  port.
- **Saved wake fields:** `PairingStore` also saves the MAC, helper port,
  Tailscale address and LAN fallback option, encrypted like the other fields.
  Old saved data loads with safe defaults.
- **LAN fallback (off by default):** when there is no ACK within 20 s, the
  phone is on Wi-Fi, a MAC is saved and the checkbox is on, the app sends 3
  magic packets to `255.255.255.255:9` and notes that this works only from
  sleep or hibernate. No new permission.
- **Beacon discovery** reads the MAC and helper port from the new fields and
  still works with old beacons (`Beacon.kt`).
- **Idle-aware streaming (`T_IDLE`, 0x1B):** after 20 s without input the
  Android app sends `IDLE(1)`; the next input sends `IDLE(0)`. Any input packet
  also resumes on the host. The host stops capture and encode while idle and
  resumes at once with a keyframe (`client_idle` in host stats; the stats
  overlay shows `idle`). Python reference client: `idle_after_s`,
  `send_idle()`; `pack_idle`/`unpack_idle` in `protocol.py`, `packIdle`/
  `unpackIdle` in `Protocol.kt`.
- **Adaptive bitrate:** the phone watches frame loss and ping RTT over 2 s
  windows and steps fps/bitrate down one step when loss >= 8% or RTT >= 180 ms,
  and up one step when loss <= 1% and RTT <= 80 ms, with a 6 s cooldown
  between changes. Steps are the Low/Med/High presets; the request is the
  existing `T_QUALITY` packet. New `adaptive.py` and `AdaptiveBitrate.kt`
  (JVM tests in `AdaptiveBitrateTest.kt`). The manual Quality button resets
  the cooldown.
- **Direct path first, relay fallback:** host `--relay HOST:PORT --room CODE`
  registers the room every 2 s and sends hole-punch probes from its session
  socket to the phone's public address while no session is up. The phone joins
  the room, tries a direct path for 1.5 s, then falls back to sending the
  session through the relay. Host prints `[host] path: direct|relay` and shows
  `path` in stats; the Android stats overlay shows `path direct`/`path relay`
  and the session log has `RemoteSession: path=...`. Relay address and room
  fields on the main screen are saved with the pairing. `relay.py` exports
  `encode_control` and `parse_control`.
- **Protocol vectors:** `gen_vectors.py` adds the idle payload (`idle_idle`,
  `idle_active`); the Android parity tests cover it (now 18 tests).
- **Screenshots in debug builds:** `FLAG_SECURE` now applies only to
  non-debuggable builds (`MainActivity.kt`, `SessionActivity.kt`). Release
  builds still block screenshots and screen recording. README gets a demo
  GIF and a session screenshot in `docs/images/`.

### Setup script and docs

- **Setup script:** adds an inbound UDP 47822 rule and limits both UDP 47800
  and 47822 to `LocalSubnet`, `100.64.0.0/10` and `fd7a:115c:a1e0::/48`.
  Setup asks whether to start the wake helper; `-NoHelper` turns it off and
  removes the helper rule. The Startup launcher starts the host and the
  helper (helper is a normal user process, no service, no admin rights).
  The script checks `powercfg /a` and `wake_armed` and prints the steps to
  enable Wake-on-LAN. README, PROTOCOL, ARCHITECTURE, SECURITY and TESTING
  describe the wake flow and its limits. Python version 0.7.0, Android
  versionName 0.7.0 / versionCode 8.
- **Testing docs:** the README shows the current number of Python tests (114).
  `docs/TESTING.md` has an updated "What is NOT tested" list and normal line
  endings.

### Verified

- Python: 114 tests pass (1 skip on Windows), including 12 beacon tests.
- DXGI capture: Windows 10 laptop (Intel Core i3-6006U, 1366x768), host
  `--capture dxgis --injector win`, reference client 10 s on loopback:
  599 frames, 59.9 fps, 0 dropped, 0 keyframe requests, 0 inputs lost, e2e
  avg 9.35-10.15 ms, host avg capture 0.0 ms, avg encode 4.9 ms (libx264).
  Before the fix, `--capture dxgis` failed with
  `ModuleNotFoundError: No module named 'cv2'`.
- Android: `assembleDebug testDebugUnitTest` passes with 23 JVM tests
  (17 protocol parity tests and 6 beacon/magic-packet tests).
- `scripts/setup_windows.ps1` parses without errors.
- Phone (Xiaomi, Android 12, MIUI 14) on Wi-Fi to a Windows 10 laptop, app
  0.7.0: the new 6-field beacon filled address, port, MAC and helper port
  47822; an old 4-field beacon from the running 0.6.1 host still worked.
  Connect over LAN succeeded (`client connected`, 266 frames sent) and the
  phone controlled the PC. The wake helper started and listened on UDP 47822.
  The two firewall rules were checked with `netsh` (enabled, inbound, right
  port and remote scope). **Wake laptop button, both LAN cases passed:** with
  the host running the helper answered `acks=1, hosts_started=0` and the app
  reconnected in a new session; with the host stopped the helper logged
  `host started (pid 10980)`, `hosts_started=1, acks=7`, started the new host
  on UDP 47800 and the app reconnected and streamed 1452 frames. **Tailscale
  wake passed:** phone on mobile data (LTE), host stopped, laptop Tailscale
  address in the field; helper logged `host started (pid 12240)`,
  `hosts_started=2, acks=11` and the host saw the client from the phone's
  Tailscale address in a new session (497 frames, 19 touches). The sleep
  magic packet was not exercised on the phone; details are in
  `docs/TESTING.md`.

### Direct/relay path, idle streaming and adaptive bitrate — verified

- Python: full pytest suite passes (127 tests collected, 126 pass + 1 skip on
  Windows), including `test_path.py` (2), `test_idle.py` (4) and
  `test_adaptive.py` (7).
- Protocol vectors regenerated with the idle payload.
- Android: code and JVM tests updated (18 protocol parity tests, 5 adaptive
  step tests, 6 beacon tests = 29). **Not built or run here: no JDK is
  installed on this machine.** Run `cd android && ./gradlew testDebugUnitTest
  assembleDebug`.

## 0.6.1 — 2026-12-25

Fixes for a fresh Windows install and for shared networks.

### Host

- **Startup launcher works on a fresh install:** `scripts/start_host.cmd`
  forced DXGI capture (`--capture dxgis`), but `dxcam` was not in
  `requirements.txt`, so the host exited at once. This also broke the Startup
  shortcut and `host_hidden.vbs`. The launcher now uses `--capture auto`,
  which falls back to `mss`, and `dxcam` is listed for Windows in
  `requirements.txt`. The launcher also logs a clear line when `.venv` is
  missing.
- **Setup after winget Python:** reloads PATH after installing Python and
  stops with a clear message if Python is still not found.
- **LAN beacon:** adds the laptop hostname after the port
  (`RC1 <host_id> <port> <hostname>`). Older clients ignore the extra field.

### Android 0.6.1

- **Shared-network discovery:** the app listens for the full timeout and
  matches beacons by host id. A typed or saved host id is never replaced by
  another laptop. With no host id yet, a list shows each laptop name, IP and
  host id so the user picks their own.

### Verified

- Python: 65 tests (64 pass, 1 skip on Windows).
- Android: `assembleDebug testDebugUnitTest` passes.
- Beacon check: a host sends `RC1 <host_id> <port> <hostname>`.

## 0.6.0 — 2026-12-25

First batch: always-ready host, quality presets,
encoder choice, auto-connect and auto-reconnect.

### Host

- **Keeps the laptop awake** while it runs (`SetThreadExecutionState` on
  Windows; `--no-keep-awake` turns it off).
- **Single instance:** a lock file (`host.lock` next to `pairing.json`) stops
  a second host; the second one prints "another host is already running" and
  exits. The OS releases the lock if the host dies.
- **Log rotation:** the Startup launcher moves `host.log` to `host.log.1`
  when it passes 5 MB.
- **Encoder choice:** `--encoder auto` (default for the CLI) probes NVENC,
  Quick Sync, AMF, then times each working encoder on a desktop-like 1080p
  pattern and picks the fastest; libx264 is the fallback. `--encoder libx264`
  and explicit names work too. The chosen encoder shows in the PAIRING line
  and in the host stats.
  - Measured here (Intel UHD 620, i5-8265U, 1080p60, real desktop): libx264
    16.97 ms/frame (49 fps) vs Quick Sync 21.37 ms (39 fps). The software
    encoder wins on this laptop, so auto picks libx264. Hardware will win on
    machines where the upload path is faster.
- **Quality presets (T_QUALITY, 0x16):** the phone asks for a new fps and
  bitrate (`<HI`, fps, bits/s); the host applies them on the next frame.
  FPS pacing skips capture ticks; a bitrate change rebuilds the encoder and
  forces a keyframe. Resolution stays the same. Host stats show `encoder`,
  `quality_fps` and `target_bitrate`.

### Android 0.6.0

- **Zoom out to 80%:** the zoom buttons and pinch go from 80% to 400%
  (default 100%). Below 100% the video stays centred on the phone screen.
- **Overlays auto-hide:** the control bar and the stats overlay hide after
  4 s without use, so the whole desktop is visible and clicks reach it. A
  swipe up from the bottom edge shows them again; a tap there still clicks
  the laptop. A **double tap on the black strip** at either side of the
  video also shows them or hides them at once. The bar stays while the text
  field has focus and comes back with connection messages.
- **Auto-connect on a fresh launch** when a laptop is saved (returning with
  Back does not loop).
- **Auto-reconnect** in the session: on an error, a 3 s stall with no video,
  or a network change (Wi-Fi / mobile data / VPN via
  `registerDefaultNetworkCallback`), it rebuilds the socket and handshakes
  again with backoff 1, 2, 4, 8, then every 10 s. The stats overlay shows
  "Disconnected: ... Reconnecting in N s...". Back still closes the session.
- **No retry after a rejected code:** the host answers a HELLO it cannot
  open with a plaintext `HELLO_REJECT` (0x17). The phone then stops the
  retry loop and returns to the laptop details screen after a short message,
  so a bad code cannot trip the host's 10-failure IP lockout. No answer at
  all (host down, wrong address, no network) still retries with backoff.
  HELLO is re-sent once per second during an attempt (at most 3 per
  attempt).
- **Quality button** in the control bar cycles Low (20 fps, 1.5 Mbps), Med
  (30 fps, 2.5 Mbps), High (60 fps, 4 Mbps); the preset is re-sent after a
  reconnect. The fps values divide the host's 60 Hz timer, so the host
  delivers the rate shown (45 fps used to come out as 30). The quality
  packet is sent from the background input thread because Android blocks
  socket sends on the main thread.
- Stats overlay adds the received bitrate (kbps).
- Needs the new normal permission `ACCESS_NETWORK_STATE`.

### Verified

- Host: `tests/test_features_060.py` (5 tests: encoder auto encode/decode,
  fallback, quality preset changes fps and bitrate, instance lock, keep
  awake) and the full pytest suite pass.
- Host CLI: Startup launcher started the host with `"encoder": "libx264"`
  and `keeping the laptop awake`; a second launch exited and the process
  count stayed 1.
- Android: `assembleDebug testDebugUnitTest` passes. On-phone checks of
  auto-connect, quality button and auto-reconnect are pending (USB link).

## 0.5.0 — 2026-12-25

Remembered pairing, so you do not need to copy the code from the laptop.

### Host

- The host saves its host id and pairing code in
  `%LOCALAPPDATA%\RemoteControl\pairing.json` (user profile; owner-only on
  Linux/macOS) and reuses them on every start. The phone details are typed
  once.
- New command: `python -m remotecontrol pairing` shows the saved pair;
  `pairing --rotate` writes a new code (same host id). A running host reads
  the file each second, switches to the new code, closes the old session,
  and rejects the old code.
- With saved pairing the host stays ready after the phone disconnects (the
  client-close message only drops the session). If the close message gets
  lost on the network, an 8 s idle timeout drops the silent session so the
  laptop stops encoding. `--code` test mode is unchanged.
- Windows auto-start: `scripts/start_host.cmd` + `scripts/host_hidden.vbs`
  run the host hidden and log to `%LOCALAPPDATA%\RemoteControl\host.log`.
  A copy of the launcher in the Startup folder starts it at login.

### Android 0.5.0

- After you tap Connect, the app saves the laptop address, port, code and
  host id, encrypted with an Android Keystore key (`PairingStore`). Next
  launch fills the fields for you; tap Connect.

### Verified

- `agent/tests/test_pairing.py` (5 tests): create/reuse, rotate, corrupt
  file, host survives client close and applies rotation, explicit code
  ignores the file. Full pytest suite passes.
- On the laptop: hidden Starter started the host; restart gave the same
  host id and code; `pairing --rotate` changed the code while the host ran
  (log: `pairing code changed; old sessions closed`); the new code connected
  and streamed, the previous code failed; the host stayed alive after the
  client closed.
- Android build passes. 0.5.0 installed on the phone; it connected to the
  host over Tailscale (`client connected from 100.x.y.z`, session
  `0xf00542f6`, streamed about 3000 frames up to 58 fps) and saved the
  laptop in `shared_prefs/pairing.xml` as an encrypted blob (no plain code
  in the file). Cold-start prefill was not scripted because the USB link
  dropped; the fields are checked by hand on the phone.

## 0.4.0 — 2026-12-24

Centred full-screen video and zoom.

### Changed

- Video area is now the whole screen; the control bar is a thin overlay at
  the bottom. At 100% the 16:9 video is centred (1920x1080 at x=240..2160 on
  the 2400x1080 display; 240 px black bar on each side, none top/bottom).
- **Zoom in/out**: `−` and `+` buttons step the zoom by 1.25x around the
  screen centre; the percentage label (for example `125%`) resets to 100%.
  Range 100%..400%. Pinch with two fingers zooms around the pinch point.
- When zoomed, two-finger drag pans the zoomed view (clamped so no gap
  appears). At 100% two fingers still scroll the wheel as before.
- Touch mapping divides by the video view size, so taps stay exact at every
  zoom and pan. The TV-like surface is resized by the compositor; the decoder
  buffer stays 1920x1080.

### Verified on the real phone (Android 14, 5 GHz, Windows host)

- 100%: view 1920x1080 at (240,0), centred.
- `+` -> 125% (2400x1350 at 0,-135); `+` -> 156% (3000x1688 at -300,-304);
  max 400% (7680x4320 at -2640,-1620); `−` -> 320%; label resets to 100%;
  `−` at 100% stays at 100%.
- Taps at 125%, 156% and 400% hit the expected laptop points (within 1.2 px
  of the probe's rounding), including the screen centre staying on the
  desktop centre.
- Host stayed 48-60 fps and kept decoding at 400% zoom.
- Pinch and pan need real fingers; adb cannot inject two fingers on this
  phone, so they were not scripted.

## 0.3.0 — 2026-12-24

Landscape direct-touch UI, overlay fix, and security hardening.

### Changed (UI)

- Session is fixed to **landscape** (`sensorLandscape`), full screen, video
  letterboxed to the desktop aspect ratio (16:9 centred, black side bars).
  Bottom bar holds text field, Send, Esc, Tab, Enter, Bksp in one row.
- **Direct touch** instead of trackpad mode: tap = left click at that exact
  point, press + drag = left-button drag, long press = right click, two fingers
  = scroll wheel. Coordinates are absolute over the video rect, so any point
  on the phone maps to the same point on the laptop screen.
- Stats overlay is a `PassThroughTextView`: it ignores touches, so taps on the
  top-left overlay reach the laptop.

### Security

- **128-bit pairing token by default**: the host generates a 26-character
  lowercase base32 token (a-z, 2-7) per run. `--code` stays for tests only.
  The app accepts a token or code (6-64 chars) and the field is no longer
  digits-only.
- PBKDF2-SHA256 rounds raised from 200,000 to **600,000** (Python and Kotlin).
  Cross-language vectors regenerated.
- Host blocks a source IP for 60 s after 10 failed pairing opens in 60 s.
- Android: `FLAG_SECURE` on both activities (no screenshots/recents preview),
  `allowBackup=false`, `fullBackupContent=false`,
  `usesCleartextTraffic=false`, autofill off for code/host id, and the code
  and host id are not written to saved instance state.
- Host stats now include `inputs_detail` (moves, left/right/middle down/up,
  wheel, keys, texts) so tests can check the injected event types.

### Verified on the real phone (Android 14, 5 GHz, Windows host)

- Connected with the 26-character token; 1920x1080@60, 46-62 fps on host.
- Tap points mapped to the laptop to the pixel, including taps on the overlay.
- Long press = right click; drag = left down + moves + left up at end;
  bottom-bar Esc/Tab/Enter/Bksp = 2 key events each; Send = 1 text event.
- `adb screencap` returns no image (FLAG_SECURE active).
- Wrong token rejected; 10 failed attempts from an IP blocked it for 60 s while
  the phone session kept running.
- Two-finger scroll: adb cannot inject multi-touch on this phone (`sendevent`
  is denied). The host wheel counter went to 4 from real two-finger gestures
  during the run; not scripted.

## 0.2.0 — 2026-12-24

Landscape direct-touch session UI (first cut): sensorLandscape, aspect-fit
video in `viewContainer` above a compact control bar, absolute touch mapping
with tap/drag/long-press/scroll. Tested on the real phone; found the stats
overlay swallowed taps (fixed in 0.3.0).

## 0.1.2 — 2026-12-24

First run on a real phone (Android 14) over Wi-Fi, with the
host on the real Windows PC.

### Fixed (found on real hardware)

- **WinSendInput**: nested `INPUT` class used `self._U`, so every mouse, key
  and text event on Windows raised `AttributeError`. Use the local `_U`.
- **Windows UDP reset**: ICMP port-unreachable raised `ConnectionResetError`
  on `recvfrom` and killed the host receive loop (no reconnects). Disable
  `SIO_UDP_CONNRESET` in host, client and relay; continue on the error.
- **`scripts/android_ui_connect.py`**: support Android 14 `topResumedActivity`
  and read `adb` output as UTF-8 on Windows.

### Verified

- Real phone on 5 GHz (5220 MHz, 866 Mbps) talking to the Windows host
  (2.4 GHz only, same router): 1920x1080@60, `c2.mtk.avc.decoder`, drop 0,
  decode p50 4.96-5.36 ms, e2e p50 30.1-30.8 ms, ping 10-18 ms, input RTT p50
  52.5 ms, cursor moved by touch, text and keys typed into a real Windows app,
  foreground service alive with HOME and screen off. Details in
  test logs (not included in this repo).
- Python tests on Windows: 46 passed, 1 skipped.

## 0.1.1 — 2026-12-24

Test environment and fixes found by running the app.

### Added

- **Android connecting state and Retry (#183):** while a session connects, the session screen shows a centered progress spinner, the laptop name and a short phase message (finding the laptop, handshake, waiting for the first frame). The overlay hides when the first decoded frame is on screen. On a pairing error the screen no longer closes by itself; it shows the error with a Retry button.
- **Android session path label (#182):** the session top bar shows a small `Direct` or `Relay` chip next to the connection pill when a session is connected. It hides on disconnect and with the controls.
- **Android stats and quality label (#177):** the stats overlay now shows two short lines (fps, kbps, drop, keyframes, ping and input RTT) instead of the full block. The full stats text is in the Connection report dialog with the Report button. The quality button shows the preset, the current FPS and the current bitrate.
- **Android key row groups (#194):** the session keyboard row is split into labelled groups: Modifiers, F1-F12, F13-F24, Media and Info (Copy info), with a gap between groups. Key codes, order and labels are unchanged; the row still scrolls sideways.
- **Android large session controls (#188):** Send, Enter, Esc and the zoom buttons now use larger 56 dp targets (`KeyButtonLarge`, `KeyButtonPrimaryLarge`) than the other session buttons. Every button keeps at least the 48 dp minimum target.

- **Test environment** (Linux VM, no root): `scripts/test_env.sh` downloads and
  sets up the toolchain, an Xvfb virtual display, Android 11 (API 30) emulator
  with KVM, an 800 MB AVD and X11 libs under `/tmp/rc-tools`.
- **Network emulator**: `agent/tools/netem_proxy.py` (delay, jitter, loss,
  reordering) and `agent/bench/netem_demo.py` (host + proxy + client run).
- **Android UI driver**: `scripts/android_ui_connect.py` fills the connect form
  through `adb` and opens the session.
- `mss` added to `agent/requirements.txt` for X11 capture.
- JVM test for the host-to-client clock conversion (11 Android tests now).

### Fixed (found by the emulator test)

- **E2E clock sign**: `RemoteSession` added the ping clock offset instead of
  subtracting it. The emulator showed `e2e p50 = -5984882 ms`. New helper
  `hostNsToClientNs(hostNs, offset) = hostNs - offset`; e2e now reads a sane
  positive value on the emulator.
- **Keyframe storm**: an empty MediaCodec drain (normal for a pipelined
  hardware decoder) triggered a keyframe request. During keyboard animation the
  emulator showed `kf 96/99`. Now a keyframe is requested only after 500 ms
  with no rendered frame (or at once on a frame gap / decoder error).

### Verified

- Python: 47 tests pass.
- Android JVM: 11 tests pass; debug APK builds (`android/app/build/outputs/apk/debug/app-debug.apk`).
- X11 rig: host with `mss` capture + `xdotool` injector against Xvfb; 115 frames,
  0 dropped, 40 inputs applied, pointer moved via injected events.
- Emulator: APK installs, connects to the host at `10.0.2.2`, decodes H.264 into
  a SurfaceView (software `goldfish` decoder), shows live stats, receives touch,
  text and key input, and runs the foreground service. 640x360@15 is what the
  emulator holds on 2 vCPU.
- Netem: 720p60 through 20 ms delay, +-5 ms jitter, 0.2% loss: 55 fps, e2e p50
  38.6 ms, p99 65.8 ms, inputs not lost.

## 0.1.0 — 2026-12-24

First working prototype of the fast remote-control design.

### Added

- **Python agent** (`agent/remotecontrol`)
  - ChaCha20-Poly1305 encrypted UDP protocol with replay window, PBKDF2 pairing, per-direction HKDF keys.
  - Video fragmentation (MTU 1200) and dropping reassembler; on-demand keyframes; gap detection.
  - Low-latency H.264 settings (`preset=ultrafast`, `tune=zerolatency`, no B-frames, CBR, long GOP, lookahead 0).
  - Fixed-rate capture loop with synthetic capture, optional mss (X11) and dxcam (DXGI, untested).
  - Input events (mouse, buttons, wheel, keys, text, close) with ack/resend/dedupe, separate input thread.
  - Cursor echo packets, ping/pong with host clock for cross-device clock offset.
  - Injectors: recording, Windows SendInput (untested), X11 xdotool (untested).
  - CLI: `host`, `client`, `relay`.
  - Relay server with room rendezvous and fallback datagram forwarding.
- **Android client** (`android/`)
  - Kotlin, minSdk 28, targetSdk 35, no AndroidX, no third-party runtime libraries.
  - Same protocol: crypto, header, secure channel, reassembler, input encoders.
  - MediaCodec low-latency H.264 decoder into SurfaceView.
  - RemoteSession: handshake, receive loop, ping/clock offset, decode recovery, input resend, stats.
  - Touch trackpad (move, tap, long-press right click, two-finger scroll), key buttons, text send.
  - Foreground keep-alive service (`connectedDevice`).
- **Tests and tools**
  - 47 Python tests (unit + loopback end-to-end, including loss recovery through a dropping proxy).
  - `bench/latency_bench.py`, `bench/interprocess_demo.py`.
  - `tools/gen_vectors.py` + 10 Android JVM parity tests against Python-generated vectors.
- **Docs**
  - `docs/ARCHITECTURE.md`, `docs/PROTOCOL.md`, `docs/TESTING.md`, `docs/protocol_vectors.json`.

### Measured

- 1280x720@60 software encode, two processes, loopback UDP: 59.98 fps, 0 dropped, e2e median 8.61 ms, p99 22.20 ms, input RTT median 0.55 ms.
- Loss recovery: one dropped frame -> one keyframe request -> recovery; 74 frames in 2.5 s.
- `gradle assembleDebug` and `gradle testDebugUnitTest` pass; APK in `android/app/build/outputs/apk/debug/`.

### Known limits

- Not run on an Android device, Windows, or a real network. See the testing notes in docs/TESTING.md.
- Prototype pairing crypto; must move to a QR token or PAKE.
- No hardware encoding, no adaptive bitrate, no hole punching, no local cursor drawing yet.
