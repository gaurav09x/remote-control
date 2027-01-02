# Plan: close the feature gap with Stardesk Remote Access

Tracking issue: #253.
Checked against the GitHub issues on 2027-01-02.

## Ground rules

- One topic per PR. One issue per feature. Update `CHANGELOG.md` for code changes.
- No WebView, no new Android libraries. Follow [ANDROID_DESIGN.md](ANDROID_DESIGN.md).
- Old builds must keep working. Every wire change sits behind a capability flag.
- A wire change needs `docs/PROTOCOL.md`, `docs/protocol_vectors.json`,
  `agent/tools/gen_vectors.py` and `ProtocolVectorsTest.kt`.
- Checks before every push: Python tests, `scripts/check_testing_counts.py`,
  `scripts/check_doc_links.py`, Android `./gradlew testDebugUnitTest assembleDebug`.
- Ask before merge, before a push to a protected branch, and before a release.

## Issue map

### Reused as a design step
- #137 Design doc: audio streaming. First step of Phase 3.
- #138 Design doc: file transfer. First step of Phase 4.
- #58 Pairing approval. Security step before Phase 4.

### Overlap, handled in the same PR
- #172 Overflow menu for the session control bar. Covered by the session panel
  in #254. The panel PR closes both #172 and #254.

### Closed after the merged fix was checked on `main`
- #177, #182, #183, #188, #194. Merged PRs #241, #239, #238, #237 and #240
  did the work.
- #128 single client flag. Merged PR #315 (`--single-client`, merged as
  `037a92e`, CI green). Closed on 2027-01-02. Not checked on a real phone.

### Design backlog, not duplicates
- #200 quality indicator, #199 color-safe colors, #196 main screen error state,
  #195 pair flow screens, #193 disable or dim actions, #189 first-run tour,
  #185 empty states, #184 hide the soft keyboard on touch, #187 TalkBack,
  #176 onboarding, #174 tablets, #175 edge-to-edge.
- Use #193 and #199 as rules in Phase 1 UI work.

### Independent backlog
- #129 view-only mode (optional Phase 1 extra),
  #127 clipboard retry, #130 relay expiry, #95 Linux private mode, #9 wake
  checks, #121 old-session test, #29 Windows service (PR #242 open), #91
  encoder timing, #122 setup script check,
  #30 emulator CI done (PR #333, seen green 2027-01-02), #90 Android 15
  checklist added to TESTING.md (no Android 15 phone run yet),
  #133 macOS notes, #144 main screenshot.
- PAKE and forward secrecy: see [ROADMAP.md](ROADMAP.md) and
  [PAKE_DESIGN.md](PAKE_DESIGN.md). Add one implementation issue when Phase 6
  starts.

## Phases in order

### Phase 1: Use the messages we already have (mostly Android)
1. #254 Session rail and panel sheet: Panel, Keyboard, Shortcuts, Windows.
   Show desktop (Win+D), Windows (Alt+Tab), Full screen, stats and the moved
   overflow controls. Closes #172.
2. #255 Display page: monitors list, quality presets, frame rate choice
   (existing `QUALITY` message), scale (existing zoom), private mode row.
3. #256 Windows shortcuts grid. First prove the Windows injector sends the
   combos. Fix the injector in a small PR if needed.
4. #257 Keyboard sheet: Text, Shortcuts and PC Keyboard tabs.
5. #261 Optional: mini window mode.
6. #129 Optional: view-only mode.

### Phase 2: Small host changes
7. #258 Auto-lock the laptop after a session ends.
8. #259 Capture resolution list: Native, 1080p and 720p.
9. #260 Mute host button. First step sends the media mute key.

### Phase 3: Audio (behind `CAP_AUDIO`)
1. Finish the design doc in #137.
2. Protocol: format, packets, start and stop, mute, sample rate, codec.
3. Agent: Windows audio capture and encode with tests.
4. Android: decode, play, sync, panel toggle and mute.
5. Docs and CHANGELOG.

### Phase 4: File transfer (behind `CAP_FILE_TRANSFER`)
1. Finish the design doc in #138.
2. Pairing approval (#58) as a security step.
3. Protocol: list, get, put, chunk, ack, cancel, size limit and path rules.
4. Agent: save folder, safe names, limits and tests.
5. Android: file picker, progress, cancel and retry. Never auto-run files.

### Phase 5: Input and display extras
- #262 Touch and cursor mode, tablet touch mode, show mouse buttons, virtual mouse.
- #263 External keyboard, mouse and gamepad. Microphone after audio.
- Capture scaling beyond presets; auto unlock host and anti-occlusion only after
  a design and security review.

### Phase 6: Product extras and roadmap
- #264 Quick Launch and Terminal with an allowlist and a clear warning.
- #265 Saved laptop card status and online state.
- Relay and NAT hole punching. PAKE forward secrecy from [ROADMAP.md](ROADMAP.md).

## PR workflow

1. Comment on the issue. Start a branch from fresh `main`.
2. One topic. Update `CHANGELOG.md` and the affected docs.
3. Run all checks. Fix failures; do not weaken tests.
4. Push the branch and open a PR with what, why, tests and `Closes #N` or `Refs #N`.
5. Wait for both CI checks to pass.
6. Ask the user before merge. Use a merge commit. Follow the thank-you rule in `AGENTS.md`.
7. Sync `main`, delete the branch, and update the progress list below.

## Progress

- [x] Step 0: sync repos, create issues, close stale issues
- [x] Phase 1: #254 session panel (PR #267, closes #172)
- [x] Phase 1: #255 display page (PR #268)
- [x] Phase 1: #256 shortcuts grid (PR #269)
- [x] Phase 1: #257 keyboard sheet (PR #270)
- [x] Phase 1: #261 mini window mode (optional), PR #301
- [x] Phase 1: #129 view-only mode (PR #299)
- [x] Phase 2: #258 auto-lock after session (PRs #273, #274, #275, #281)
- [x] Phase 2: #259 capture resolution list (PR #278)
- [x] Phase 2: #260 mute host button (PR #271)
- [x] Phase 3: audio (#137) — design (PR #276), protocol (PR #287), host (PR #289), Android (PRs #291, #293). Real phone checked: playback, mute, stop at session end. Still open: sync within 100 ms, Bluetooth route, sound heard by ear
- [ ] Phase 4: file transfer (#138) — design note done (PR #277), pairing approval #58 (#304), protocol behind `CAP_FILE_TRANSFER` (#305), host receiver behind `--file-transfer` (#306), Android Files sheet with send picker and progress (#307), host window progress row with Cancel; real phone check open
- [ ] Phase 5: input modes (#262) and external devices (#263) — input modes (#262) done: D1 to D7 built; external devices (#263) done: Input page device rows, external keyboard and mouse forwarding, gamepad to keys (PR #318), real phone check open

- [ ] Phase 6: quick launch (#264) — design and security review done ([QUICK_LAUNCH_DESIGN.md](QUICK_LAUNCH_DESIGN.md)), question open on the issue; saved-card state (#265, PR #303); relay and PAKE — open

## Host window visual design

Goal: one look for the host window that matches
[ANDROID_DESIGN.md](ANDROID_DESIGN.md). The host window already uses the same
tokens: bg `#0E1013`, surface `#191C21`, surface-hi `#242830`, line `#2E333C`,
text `#F2F4F7`, dim `#9BA3AF`, accent `#4C8DFF`, accent-soft `#1F3358`,
ok `#3FB950`, warn `#D29922`, danger `#F0555F`. Cards are 12 px, inputs
10 px, spacing is on the 4 dp grid. Font is Inter with Segoe UI and system-ui
as fallback, JetBrains Mono for codes, ports and host id.

Shape: one window, 1280 x 760, min size 1000 x 620. A 36 px top bar holds the
icon, the name `Remote Control`, the state word and the host name. A 216 px
sidebar holds the four pages and the host state at the foot. The main area
has a page head (title, one note line, state chip) and a scroll body.

Pages:
- Status: four readouts in one row (Frame rate, Encode, Bitrate, Phones).
  Left column: Connected device card (icon, name, note, End session) and
  Input in this session card. Right column: Host card and Session quality
  card.
- Pairing: left, a 240 px QR code on white with a note. Right, the pairing
  code in large mono, Host id with a copy button, then Address, Port, Wake
  helper, then a note on code rotate.
- Session: left, a 240 px view card with a live chip and a blank note when no
  phone is connected, then the phone control bar note. Right, Live stats card
  and Control card with Pause control.
- Settings: read only. Left, Host behaviour rows with chips. Right, Network
  and Video cards with read-only values. A note line shows restart hints.

Tray and dialogs: the tray menu uses the same words as the pages (Pairing,
Settings, Pause control, Stop host). Every dialog has one title, one note and
two buttons at most.

Motion: light only. Card light follows the pointer, page open fades in, the
primary button shows a soft glare. No motion on the Session page. All motion
is off when Windows says reduce motion.

### Host steps (one PR each)
- H1. File transfer card on Status: while a transfer runs, show the file
  name, a progress bar, speed and a Cancel button. Keep the card when idle
  only if a Files page is planned. See `docs/FILE_TRANSFER_DESIGN.md`.
- H2. Quick Launch allowlist page (with F): a list of allowed apps and
  folders, an Add row and a Remove button. Read only until the allowlist is
  saved by the host.
- [x] H3. Empty and error states: each card names what is missing and the next
  step in common words. A failed action shows a toast at the bottom right.
- [x] H4. Window size: keep the two-column layout down to 1000 px (the min
  size). The QR code shrinks to 160 px under 1120 px.

Checks: `agent/tests/test_window.py`, one real run of the window on Windows,
and the doc checks. A layout change needs a screenshot in the PR.

## Open screens plan

Goal: build the screens from the video that the app still misses. Use only
features the host already has, unless a step below says "protocol". Do not
add fake buttons (#253 ground rule). One topic per PR.

Order: A1, A2, then B, then C, D, E, F. A1 and A2 need no wire change. They
close the two open Phase 1 items.

### A1. View-only mode (#129, Phase 1, no wire change)
- Rule: `ViewOnly` flag in `SessionUi.kt`; `RemoteSession` does not send touch
  or key input and does not send `T_IDLE(1)` while the flag is on, so video
  keeps running (issue #129).
- UI: `View only` toggle in the Security panel page; label `View only: On`
  and a short note. The rail stays open. Touch on video does nothing.
- Tests: JVM test for the input drop and the idle rule (SessionUiTest.kt).
  Real phone check: video plays, laptop cursor does not move.
- Files: `SessionUi.kt`, `RemoteSession.kt`, `SessionActivity.kt`,
  `activity_session.xml`, `strings.xml`.
- Wireframe: Security panel page, one row `View only` with a switch and the
  note `Video plays. The laptop cursor does not move.` The video keeps the
  full area. No new button on the rail.

### A2. Mini window mode (#261, Phase 1, no wire change)
- Manifest: `android:supportsPictureInPicture="true"` and `configChanges`
  with `smallestScreenSize|screenLayout` on `SessionActivity`.
- On Back or Home, enter picture-in-picture (API 26+, minSdk is 28). Keep the
  session alive. If the phone says no, show a short note and keep the normal
  Back action.
- The small window shows video only. Actions come back on expand.
- Tests: JVM test for the enter/leave rule. Real phone check: small window
  over another app, video continues, expand works, audio keeps playing.
- Files: `AndroidManifest.xml`, `SessionActivity.kt`, `SessionUi.kt`.
- Wireframe: the small window is video only, no rail, no buttons. On expand
  the rail comes back at the bottom. A short note shows when the phone blocks
  the small window.

### B. Saved laptop cards: status and online state (#265, Phase 6, no wire change)
Video: card with laptop name, system, status word, `Open Desktop` and `...`.
- `MainActivity` already finds hosts with the LAN beacon (`discover()` in
  `MainActivity.kt`). Use the same beacon for the saved cards: when the host
  id in a saved entry matches a beacon, show `Online`; else show
  `Last connected <time>` from the stored last link text (#140).
- `item_laptop.xml`: add a status TextView and a primary `Connect` button
  inside the card. The `...` menu has Rename and Delete (existing dialog).
- Keep the empty state (#185) separate. Title line stays `Saved laptops`.
- Tests: JVM test in `LaptopListTest.kt` for the status word choice. Real
  phone check with the test host running and stopped.
- Files: `item_laptop.xml`, `MainActivity.kt`, `Laptops.kt`, `LaptopListTest.kt`.
- Wireframe: card rows in one list. Each card: laptop icon, name (14 sp),
  system line (12 sp, dim), status chip right (`Online` ok, `Last connected`
  dim), then two buttons: `Connect` (filled, accent) and `...` (icon only).
  The empty state stays a centred note with one `Add laptop` button.

### C. File transfer screen (#138, Phase 4, protocol change)
Video: `File Transfer` in Quick Actions and a transfer list.
- Step 1: pairing approval (#58) as the security step.
- Step 2: protocol from `docs/FILE_TRANSFER_DESIGN.md` behind
  `CAP_FILE_TRANSFER` (`0x08`), off by default, with vectors.
- Step 3: host save folder, safe names, limits, tests.
- Step 4: Android screen: a `Files` entry in the session Tools page opens a
  sheet with Send file (system picker), the active transfer row, progress
  bar, Cancel and Retry. Never auto-run files.
- The `Quick Actions` row on the home screen comes last, with only File
  Transfer, View Mode and Terminal. Add each button only when its step is
  merged.
- Wireframe: bottom sheet, title `Files`, one primary row `Send file`, then
  transfer rows. Each row: file name, size, progress bar (4 dp, accent), speed
  and time left, `Cancel` and `Retry` buttons. The sheet stops at 70% of the
  screen height and scrolls.

### D. Mouse and scroll (#262, Phase 5, no wire change or small host fix)
Video: Input page with `Touch Mode` / `Cursor Mode`, `Tablet Touch Mode`,
`Virtual Mouse`, `Show mouse buttons`.
- Wireframe: Input page, top row `Touch mode` with the switch and the note
  `Direct touch` or `Touchpad`. `Show mouse buttons` is a switch. When it is
  on, a row of 44 dp buttons (Left, Right, Middle) sits above the rail. The
  pointer is a 24 dp arrow cursor, white with a dark edge, drawn in the
  video overlay. `Right click` (D7) is the `Right` button of the same row. Show a control only
  when its switch is on (#253).

Built now (direct touch): tap = left click, drag = left drag, long press =
right click, long press + small move = drag lock, `Middle click` button in
the Input page, two-finger vertical drag = wheel at 100% (24 px per notch),
pinch = zoom 80%..400%, two-finger drag = pan when zoomed. The host gets
MOUSE_MOVE, MOUSE_BUTTON and WHEEL.

Gaps to build, one PR each:
- D1. [done] Touchpad mode (`Cursor Mode`): a switch in the Input page over the
  current `Touch mode: Direct touch` line. The switch is labeled `Virtual mouse`,
  and the line reads `Touch mode: Virtual mouse` while it is on. It shows the
  cursor dot on the video at the finger pointer, even before the host echo, and
  shows the `Left`, `Right` and `Middle` buttons on the rail. A finger move
  sends relative mouse moves (scale by a fixed factor, no absolute jump).
  Tap = left click. Two-finger tap = right click. One-finger drag after a
  short hold = left drag. Two-finger vertical drag = wheel. Use the existing
  MOUSE_MOVE, MOUSE_BUTTON and WHEEL messages. Keep Direct touch as default.
- D2. [done] Show mouse buttons: a switch that shows Left, Right and Middle buttons
  on the control rail while on. `Middle click` moves from the Input page to
  these buttons. Shown only when the switch is on (#193: no dead buttons).
- D3. [done] Virtual mouse: an arrow cursor drawn on the phone from the existing
  `T_CURSOR` echo packets (host already sends them; the app only counts
  them today). Needed most in Touchpad mode. In Virtual mouse mode the arrow
  shows at the finger pointer before the echo. Draw in the video overlay, no
  new wire message.
- D4. [done] Horizontal scroll: two-finger horizontal drag sends `WHEEL` with `dx`.
  The wire format already has `dx`; the Windows injector drops it today.
  Send `MOUSEEVENTF_HWHEEL` (`0x1000`) for `dx`, and `dy` as now. Small
  agent PR with an injector test. An old host ignores `dx` (no crash). The
  X11 test backend uses xdotool buttons 6 and 7 for `dx`.
- D5. [done] Scroll at any zoom: today two-finger drag pans when zoomed. Add
  three-finger vertical drag = wheel at any zoom. Two-finger drag stays =
  pan when zoomed, wheel at 100%. No wire change. Built: a third finger
  starts a vertical wheel at any zoom.
- D6. [done] Tablet touch mode: on a tablet screen the black bars take touches.
  Map the whole screen to the laptop (no edge clamp inside the bars), and
  keep zoom, pan and scroll gestures inside the bars. No wire change.
  Built: a `Tablet touch mode` switch in the Input page. While it is on, a
  touch in the black bars goes to the same touch handler, shifted by the
  video offset, so a bar touch maps to the nearest laptop edge and pinch,
  pan and scroll work anywhere on the screen.
- D7. [done] Dedicated right click: long press works, but a short hold is hard on
  some phones. Add a `Right click` button next to `Middle click` (same
  pattern, uses existing MOUSE_BUTTON). No wire change.
  Built with D2: the rail row has a `Right` button next to `Left` and
  `Middle`. It sends MOUSE_BUTTON at the last pointer position, in direct
  touch and touchpad mode, and hides with the switch or in view-only. No
  extra button was needed.
- D8. [done] Virtual mouse edge pan and screen pointer rules: the pad and the
  pointer are one draggable object (arrow at the pad's left corner with an 8 dp
  gap, 128 x 120 dp view, 96 x 120 dp pad). The top half of the pad has the left,
  right and wheel keys (a pressed key glows in the accent color), the lower half
  is the body. Drag the body or slide on the left key with gain 1; the pointer
  tip stays inside its area (left of the right strip minus 128 dp and 4 dp,
  above the bottom minus 120 dp and 4 dp) and the view pans under it until the
  laptop edge reaches the area edge, at 100% too, with black beyond.
  `SessionUi.padMoveWithEdgePan`, `padTipPosition` and `edgePanRepeat`; the
  rules are in `docs/SCREEN_AND_POINTER.md`. No wire change.

Tests: JVM tests in `SessionUiTest.kt` for the mode rules, relative move
scale, scroll steps and zoom mapping. Python test for `dx` injection.
Real phone check in `docs/TESTING.md` for each mode.

### E. External devices (#263, Phase 5, no wire change)
Video: Input page rows for Gamepad, Keyboard, Mouse and Microphone, each
with `None`.
- Read `InputDevice` list from Android; show the connected ones. Send key
  and mouse events from an external keyboard and mouse to the host. Gamepad
  mapping to keys. Microphone only after the audio work.
- In the Input page, leave the row out when the phone has no such device.
- Wireframe: Input page rows in one card: Gamepad, Keyboard, Mouse and
  Microphone. Each row: icon, name (14 sp), state word right (`None` dim, or
  the device name). Rows for missing devices stay out.
  Built: the Input page has a device card under the switches. It lists
  the connected Gamepad, Keyboard and Mouse from the Android
  `InputDevice` list, with the device name as the state word, and a
  Microphone row that shows `None` until the audio work. Rows for
  missing devices stay out and the card updates when a device is
  added or removed. An external keyboard sends keys and modifiers
  (letters, digits, punctuation, Enter, Esc, Tab, Bksp, arrows,
  F1-F24), and an external mouse sends hover moves, buttons and wheel
  through the existing MOUSE_MOVE, MOUSE_BUTTON and WHEEL messages.
  A gamepad maps to keys (A Enter, B Esc, X Space, Y Tab, L1/R1 Left
  and Right, Start Enter, DPAD arrows). Keys typed in the text field
  stay local. No wire change.

### F. Quick Launch and Terminal (#264, Phase 6, protocol change)
Video: `Quick Launch` with `+ Add`, and `Terminal` in Quick Actions.
- Design and security review first. Host keeps an allowlist. Nothing runs
  if it is not on the list. New messages behind a new capability flag,
  with tests and vectors. Read the allowlist in `HELLO_ACK` or a fetch
  message. Clear warning on the phone before first use.
- Open with a question to the maintainer. This is the riskiest item.
  Review: [QUICK_LAUNCH_DESIGN.md](QUICK_LAUNCH_DESIGN.md).
- Wireframe: `Quick Launch` card on the home screen with app tiles (48 dp
  icon, 12 sp label) and one `+ Add` tile. `Terminal` opens a full screen with a
  black background, mono 13 sp text, a key row above the keyboard and a
  warning note on first use.

### G. Mouse and scroll: status and gaps

Already built and tested (real phone, host wheel counter rose):
- Direct touch: tap, drag, long press right click, drag lock, middle click.
- Two-finger wheel scroll at 100%, pinch zoom, pan when zoomed.
- Host: SendInput mouse move, button and wheel; WHEEL has `dx` and `dy`.

Open gaps (all in D above):
- Touchpad (relative pointer) mode, D1.
- On-screen mouse buttons, D2.
- External mouse and keyboard on the phone, E (#263): built, real
  phone check open.

### Not in this plan
- Pro items (Custom, 4K, Match Local Display, Universal Screen), auto unlock
  host, anti-occlusion: no host support or a security review is needed first.
- Rotate button: the host has no screen rotation action.
- Mic/emoji swap in the keyboard: not needed for typing text.

### Checks for every step
Python tests, `scripts/check_testing_counts.py`, `scripts/check_doc_links.py`,
Android `./gradlew testDebugUnitTest assembleDebug`, and one real phone
check recorded in `docs/TESTING.md`. Update `CHANGELOG.md` for code changes.

## Right strip, virtual mouse, live keyboard and codec fallback

Source: user request with the Stardesk Remote Access picture. Do these in
order, one PR each. PR 0 is the arrow cursor work already in the tree.

### PR 0. Arrow cursor (done)
- 24 dp white arrow with a dark edge in the video overlay. Tip at the pointer.
- Files: `pointer_arrow.xml`, `activity_session.xml`, `SessionUi.kt`,
  `SessionActivity.kt`, `SessionUiTest.kt`, `docs/TESTING.md`, docs.
- Real phone check list in `docs/TESTING.md` (arrow size, tip position, look).
  Not checked on a real phone yet.

### PR 1. Permanent right strip and panel merge (done)
- One dark strip on the right edge, always visible in the session (hidden in
  PiP and mini window). Five controls, top to bottom: `Panel`, `Keyboard`,
  mouse circle (PR 3), `Show Desktop`, `Expand All Windows`.
- Each control: 24 dp icon, 12 sp label, 56 dp touch target. The strip takes
  touches only on the controls; the rest passes to the video.
- Delete the old rail buttons (Panel, Keys, Shortcuts, Desktop, Windows) and
  the `railMouseButtons` row.
- Move every remaining bottom-bar control into the panel pages: clipboard
  (paste, get clip) and Files, Power, Rotate code, View only and Auto-lock to
  Tools; modifiers (Ctrl, Alt, Shift, Win), F1-F24, media keys, Esc, Tab,
  Backspace and Enter to Shortcuts; zoom, full screen, quality, frame rate and
  resolution stay in Display. Merge Security into Tools.
- Remove `textInput`, `sendTextButton`, `keyRow`, `controlBar` and `actionRow`
  from the main screen. The panel tabs become Display, Input, Tools and
  Shortcuts.
- Delete the double-tap on the black strip handler and the `lastStripTap*`
  state. The top bar still hides and shows.
- `Show Desktop` sends the existing Win+D combo. `Expand All Windows` sends
  Win+Tab (Task View on the laptop) with the existing key messages. A phone
  side window list needs a new host message: separate later PR behind a new
  capability, only if Win+Tab is not enough.
- Files: `activity_session.xml`, `SessionActivity.kt`, `SessionUi.kt`,
  `strings.xml`, `dimens.xml`, new strip icons, `SessionUiTest.kt`.
- Real phone check: strip fits small landscape screens, video still full,
  every moved control works.

### PR 2. Live typing through the phone keyboard (small host fix) (done)
- Strip `Keyboard` opens the phone keyboard at once. A hidden `EditText`
  takes the input. No Send button. No on-screen key buttons.
- Send each committed character through `T_INPUT` `EV_TEXT`; send Backspace
  and Enter as keys. Do not send composing text until the phone commits it.
- Delete the Keyboard panel page, the PC keyboard grid, `kbTextInput`,
  `kbSendButton`, `textInput` and `sendTextButton`.
- Host `WinSendInput` `EV_TEXT` today types only keys in `build_vk_map()`.
  Add the Unicode path (`KEYEVENTF_UNICODE`) so symbols and non-Latin text
  also arrive. Python injector test. X11 already uses `xdotool type`.
- Files: `SessionActivity.kt`, `activity_session.xml`, `injector.py`,
  `test_injector.py`, `ANDROID_DESIGN.md`, `CHANGELOG.md`.
- Real phone check: live typing in Notepad, Backspace, Enter, symbols.

### PR 3. Virtual mouse circle and floating mouse (no wire change) (done)
- The circle button on the strip shows a white mouse icon in a dark circle.
  A tap turns Virtual mouse on and off. The Input page switch stays in sync.
- On: the circle grows into a floating mouse shape with three buttons (left,
  right and wheel/middle) and a body, with a scale and fade animation. It sits
  next to the arrow cursor and moves with it, kept inside the video rect.
- Gestures on the mouse: drag the body = relative move (same gain), tap the
  left or right zone = click, drag the wheel zone = wheel. Touches outside
  the mouse keep the current touchpad gestures.
- Off: the shape shrinks back to the circle, the arrow and mouse buttons go.
- Replace the `Left`, `Right` and `Middle` rail buttons with the mouse shape.
  Remove the `Show mouse buttons` switch.
- Pure rules in `SessionUi` (offset, clamp, hit test) with JVM tests.
- Files: new drawables, `activity_session.xml`, `SessionUi.kt`,
  `SessionActivity.kt`, `UiMotion.kt`, `SessionUiTest.kt`.
- Real phone check: animation, button zones, small screens.

### PR 4. HEVC auto fallback (wire change, new capability) (done)
- First step: better decoder check. List HEVC only when a hardware HEVC
  decoder exists (API 29+ `isHardwareAccelerated`) and it is not a blocked
  model. Pure helper + JVM test.
- Second step: runtime fallback behind a new capability `CAP_CODEC_SWITCH`
  (`0x20`). New messages `T_CODEC_REQ` (phone to host, codec id) and
  `T_CODEC_STATE` (host to phone, codec id, status). Host stops the encoder,
  switches with `_switch_codec`, wants a keyframe and replies. An old host
  ignores both messages; the phone falls back to H.264 only when the
  capability is set.
- Trigger in the phone: decoder create fails, a `MediaCodec` error, or no
  decoded HEVC frame 3 s after the first keyframe. Send `T_CODEC_REQ(H264)`
  once, rebuild the decoder on `T_CODEC_STATE`, and skip HEVC on the next
  connection to the same laptop.
- Files: `Protocol.kt`, `protocol.py`, `host.py`, `RemoteSession.kt`,
  `H264Decoder.kt`, `docs/PROTOCOL.md`, `gen_vectors.py`,
  `protocol_vectors.json`, `ProtocolVectorsTest.kt`, `test_host*.py`.
- Real phone check on a phone with weak HEVC support.

### Order and checks
1. Commit PR 0, then PR 1, PR 2, PR 3, PR 4 from fresh `main`.
2. Each PR: update `CHANGELOG.md`, `ANDROID_DESIGN.md`, and `TESTING.md`.
3. Run the checks in `Checks for every step` before each push.
