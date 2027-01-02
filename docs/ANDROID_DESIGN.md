# Android design guide

This guide gives the values for the phone app look. The desktop window and the
preview use the same values, so the app looks the same on both devices.

## Color tokens

All colors are in `android/app/src/main/res/values/colors.xml`. Do not type a
hex color in a layout or in code.

| Token | Value | Use |
| --- | --- | --- |
| `rc_bg` | `#0E1013` | Window and screen background |
| `rc_surface` | `#191C21` | Cards and input fields |
| `rc_surface_high` | `#242830` | Selected card, secondary button, chip |
| `rc_line` | `#2E333C` | Card, input and divider line |
| `rc_accent` | `#4C8DFF` | Main action, focus line, selected state |
| `rc_accent_soft` | `#1F3358` | Soft chip background |
| `rc_accent_ink` | `#CFE0FF` | Text on the soft chip |
| `rc_text` | `#F2F4F7` | Main text |
| `rc_dim` | `#9BA3AF` | Hint text and captions |
| `rc_ok` | `#3FB950` | Connected, done |
| `rc_warn` | `#D29922` | Wait, paused, weak link |
| `rc_danger` | `#F0555F` | Error, stop, delete. Bad input field border |
| `rc_on_accent` | `#FFFFFF` | Text on `rc_accent` |
| `rc_accent_press` | `#1F4C8DFF` | Ghost button press fill |
| `rc_accent_spot` | `#404C8DFF` | Spotlight light under the finger on a card |
| `rc_accent_shine` | `#9CC2FF` | Light band on the title shine |
| `rc_ripple` | `#33FFFFFF` | Press ripple on a button |
| `rc_glare` | `#4DFFFFFF` | Glare band on a button press |
| `rc_panel` | `#EB191C21` | Top bar and control panel over the video |
| `rc_overlay` | `#99000000` | Stats line background over the video |

Rules:

- Dark theme only. No gradients, no glow, no emoji.
- One accent color (`rc_accent`) for actions and focus.
- Never show a state with color alone. Always add a word, for example
  `Connected`, `Paused` or `Error`.

## Spacing and size

All values are in `android/app/src/main/res/values/dimens.xml` and follow a
4 dp grid.

- Spacing: 4, 8, 12, 16, 20, 24, 32, 40 dp.
- Card corner radius: 12 dp. Input corner radius: 10 dp.
- Line width: 1 dp. A focused input uses 1.5 dp accent line.
- Touch target: at least 48 dp high for every button and field.
- Icons: 16 dp in captions, 20 dp in rows and buttons.

## Text

- Title: 24 sp, bold. Screen and section header: 14 to 15 sp, bold.
- Body: 14 sp. Caption and chip: 12 sp.
- Pairing code and host id use a monospace font.
- All text comes from `res/values/strings.xml`. No hardcoded English text.

## Contrast

- Main text (`#F2F4F7`) on `rc_bg` or `rc_surface` is above 4.5:1.
- Dim text (`#9BA3AF`) is only for captions and hints, not for the only copy
  of important text.
- Text on `rc_accent` is white. Do not use `rc_dim` on `rc_accent`.

## Styles and drawables

Use the styles in `themes.xml` before you write new XML:

- `AppTheme`: dark-first window theme, set in `AndroidManifest.xml`.
- `HostDialog`: dark dialog theme.
- `Card`, `Caption`, `Input`, `Chip`, `ChipSoft`.
- `ButtonPrimary`, `ButtonSecondary`, `ButtonGhost`.
- `KeyButton`, `KeyButtonPrimary`: small keyboard and command buttons on the
  session screen.

Drawables: `bg_card`, `bg_card_selected`, `bg_input`, `bg_input_error`, `bg_chip`,
`bg_chip_soft`, `bg_btn_primary`, `bg_btn_secondary`, `bg_btn_ghost`, `bg_btn_key`,
`bg_panel_bottom`, `bg_topbar`, `bg_stats`, `ic_back`. `bg_input_error` is the
input background with a 1.5 dp `rc_danger` line.

## Motion

The phone app uses simple framework animations only: no WebView, no new
libraries. The helpers are in `UiMotion.kt`:

- **ShinyText** (`ShinyTextView`): a slow light band moves over the main title.
- **BlurText** (`UiMotion.blurIn`): a view fades and blurs in on first show.
- **AnimatedList** (`UiMotion.staggerIn`): views come in one after the other.
- **SpotlightCard** (`UiMotion.attachSpotlight`): a card shows a soft accent
  light under the finger.
- **GlareHover** (`UiMotion.attachGlare`): a short light band sweeps over a
  button on press.
- **CountUp** (`UiMotion.countUp`): a number moves from the old value to the
  new value.

Rules:

- The Session screen has only CountUp for the zoom number. No other motion
  there, so the video stays smooth.
- All motion stops when the phone has animations turned off
  (`ValueAnimator.areAnimatorsEnabled()` is false).
- Do not add a looping canvas animation. It takes CPU from the video work.
- Keep motion short: 300 to 500 ms, except the title shine (2600 ms loop).

## Main screen layout

`activity_main.xml` puts the common fields first, from top to bottom:

- Title and one short line.
- A status row: the `Not on Wi-Fi` chip (only off Wi-Fi) and the
  `N saved` chip (only when laptops are saved).
- One card for each saved laptop (`item_laptop.xml`). Tap a card to load that
  laptop.
- The main fields: laptop address, then port and pairing code in one row.
- The `Show advanced fields` button. The advanced fields start folded.
- A hint line, the `Connect` button, then `Scan QR code` and `Saved laptops`.
- `Find laptop` and `Wake laptop`, the status line and `About`.

The advanced fields are: host id, laptop name, Tailscale address, relay
address and room (one row), MAC address and helper port (one row), and the
LAN wake-up packet check box in a card. The fold keeps the main screen short
on a small phone. A field error reds the field border (`bg_input_error`), shows
the message under the field, and puts the field in view. The plain `bg_input`
comes back when the user changes the text or the form is sent again.

## Session screen layout

The session screen is landscape. The video fills the screen. Two panels sit
over it and hide with the controls after a few seconds:

- Top bar (`sessionTopBar`): the laptop name and a pill with the link state
  (`Connecting...`, `Connected`, `Reconnecting`, `Not connected`). The pill
  always shows a word, not only a color. The top bar background (`bg_topbar`) is 80% opaque
  (`rc_panel_glass`, `#CC191C21`), so the video shows through a little.
- Stats line (`statsText`): right side under the top bar, monospace, on a dark
  overlay. Touches pass through it.

The virtual mouse pad (`mouseShape`) and the pointer are one object in
Virtual mouse mode. The view is `mouse_shape_total_w` wide (24 dp arrow + 8 dp
gap + 96 dp pad) and `mouse_shape_h` (120 dp) high; its top-left corner is the
pointer tip (`SessionUi.padTipPosition`). The arrow is drawn at that corner,
the pad to its right. That arrow is the virtual cursor, and it exists only in
Virtual mouse mode. Simple touch (Direct touch) mode shows no cursor overlay:
the laptop cursor is part of the video, and the `T_CURSOR` echo packets are
only counted for stats. The pad and the arrow hide when the session is not
connected.

The right strip (`sideStrip`, `bg_strip`, 80% opaque `rc_panel_glass`) sits at
the end edge and is always visible in the session (PR 1). It hides in PiP and in the mini window. It has
five controls top to bottom: `Panel`, `Keys`, `Mouse`, `Desktop` (Win+D) and
`Windows` (Win+Tab, Task View). Each control is a 56 dp touch target with a
24 dp icon and a 12 sp label (`StripButton`, `StripIcon`, `StripLabel`).
Touches outside the controls pass to the video. A double tap on the black
strip does nothing now.

`Panel` opens the panel sheet (`panelSheet`, `bg_panel_sheet`) over a dim
layer. Tap the dim layer, `Close` or system back to close it. `Keys` on the
strip opens the panel on the Shortcuts page. The sheet has four tabs and
pages:

- **Display:** `Screens`, quality presets (Low, Medium, High), frame rate choices (20, 30, 60 fps), `Full screen: On/Off` and `Scale` (-, percent, +). A picked preset or frame rate marks the matching buttons with the accent fill. The zoom percent (`panelZoomText`) is here.
- **Input:** the `Virtual mouse` switch (the video's `Cursor Mode`), a short gesture hint and the device card (#263): a row for each connected Gamepad, Keyboard and Mouse (icon, 14 sp name, state word right with the device name) and a Microphone row with dim `None`. Rows for missing devices stay out.
- **Tools:** merged Security and Tools page (PR 1): `Paste`, `Get clip`, `Files`, `Power`, `Rotate code`, `Report`, the `Priv:on/off`, `Mute host` and `Lock on leave: On/Off` buttons, and the `Panel: View only` button. `Priv`, view only and auto-lock have a short note.
- **Shortcuts:** full-width `KeyButton` rows for Copy, Paste, Cut, Select all, Undo, Save, Start, Show desktop, Switch windows, Lock screen, Close window, Screen snip and Escape. Under them is the key list (`panelKeysList`) with a row of keys per group: Keys (Esc, Tab, Bksp, Enter, Space), Modifiers (Ctrl, Alt, Shift, Win), F1-F12, F13-F24, Media and Copy info. Keys are `item_key.xml` buttons with the `KeyButton` style; a key group row holds up to four keys. A sticky modifier that is on uses the accent fill and its content description says `on` or `off`.

The bottom panel (`controls`), the old rail (`sideRail`), the rail mouse
buttons row and the Keyboard page are gone (PR 1). Clipboard, Files, Power,
Rotate code, view only and auto-lock moved to Tools; the key row, Esc, Tab,
Backspace and Enter moved to Shortcuts. The mouse circle on the strip is a
placeholder until PR 3.

**Floating mouse (PR 3).** The mouse circle on the right strip (`bg_mouse_circle`, 32 dp) is the Virtual mouse switch. A tap turns Virtual mouse on and off and the Input `Virtual mouse` switch stays in sync. When it is on, the `MouseShapeView` (`mouseShape`) grows in with a scale and fade animation. The pad has the old mouse look: left and right keys on the left and right of the top half, a wheel strip between them in the centre, and the lower half is the body. The pad is 96 x 120 dp, so a finger does not always hit a key. A pressed key glows in the accent color (`rc_accent`). The top-left corner of the view is the pointer tip, and the arrow sits in the 24 dp at the view's left corner with an 8 dp gap to the pad, like the StarDesk reference. Drag the body (gain 1) or press the left key and slide, for a relative move; the pointer tip stays under the finger (`SessionActivity` body drag, `SessionUi.touchpadMove`). Touches use raw screen coordinates, so the pad does not jump under the finger. Tap the left or right key for a left or right click. Tap the wheel strip for a middle click, or drag it for smooth wheel steps (`SessionUi.wheelSteps`); a drag that sends a wheel step sends no click (`SessionUi.mouseWheelClick`). The pointer tip stays inside the pointer area: left 0, top 0, right = strip left edge - 128 dp - 4 dp, bottom = container height - 120 dp - 4 dp (`SessionActivity.edgePanArea`). A move past the area edge pans the view by the extra distance (`SessionUi.padMoveWithEdgePan`) until the laptop edge (65535) reaches the area edge, with black beyond it. There is no other pan limit, so the same rule works at 100% and above; see `docs/SCREEN_AND_POINTER.md` section 5. When Virtual mouse turns on, the pad snaps into the area. Off: the shape shrinks back to the circle and the arrow hides. The position and hit-test rules live in `SessionUi.padMoveWithEdgePan`, `SessionUi.padTipPosition`, `SessionUi.mouseZone` and `SessionUi.mouseWheelClick`. The `Show mouse buttons` switch is gone.

**Live typing (PR 2).** The strip `Keyboard` button opens the phone keyboard
at once. A hidden `TypingEditText` (`typingField`, 1 dp, no text) takes the
input. There is no Send button and no on-screen key grid. The field sends
only committed text as `T_INPUT` `EV_TEXT`; composing text (candidate word,
pinyin, accent) waits for the keyboard to commit it. Backspace sends
`KEY_BACKSPACE` as a key (one per removed unit, up to 16), Enter sends
`KEY_RETURN`, and a second tap or Back closes the keyboard. A new touch on the
video area or the black bars also closes it (#184, `SessionUi.hideTypingOnTouch`),
so the keyboard never covers a live touch. The field stays focusable. Opening
the panel or PiP also closes it. On the host, `WinSendInput` now sends `EV_TEXT` with
`KEYEVENTF_UNICODE`, one UTF-16 unit per key down and up, so symbols and
non-Latin text arrive. Control characters are skipped: they come as `EV_KEY`.
X11 still uses `xdotool type`.

The drag lock marker sits at the top center. The zoom percent is the only
moving element on this screen (CountUp). The panel opens and closes without
animation so the video stays smooth.

## QR scan screen

`activity_qr_scan.xml` puts the camera preview under a dark top bar:

- Top bar: `ic_back` button (`cd_qr_back`) and the title `Scan QR code`,
  then the status line (`qrStatus`). Normal text is dim. A problem message
  (camera or permission) is danger red, and the message gives the cause.
- Center: `QrFrameView`, 230 dp square, with four white corner brackets and
  a slow accent scan line. The line stops when the phone has animations off.
- Bottom: a short footer note, then a row of two `ButtonSecondary` buttons
  that take equal width: the Torch button (`qrTorch`) and the `Cancel`
  button. The Torch button reads `Torch on`. It is disabled until the
  camera preview is ready. When the flash is on, the text reads `Torch off`.
  A phone with no flash shows `No flash`, and the button stays disabled.
  The torch goes off when the user leaves the screen and when a scan
  succeeds.

A QR code that is not a pairing code is a normal message: the scan goes on.

## App icon

The launcher icon is adaptive (`res/mipmap-anydpi-v26/ic_launcher.xml` and
`ic_launcher_round.xml`):

- Background: `rc_accent`.
- Foreground: one white screen shape with a pointer cut out
  (`res/drawable/ic_launcher_foreground.xml`). It stays in the center safe
  zone.
- Monochrome layer: the same foreground, for themed icons.

No other color and no text. `AndroidManifest.xml` sets `android:icon` and
`android:roundIcon`.

## Dialogs

Every `AlertDialog` on the main and session screens uses the `HostDialog`
theme, which sets the surface color, the accent color and the text colors.
The About dialog adds `dlg_about.xml`: version (bold), license note (dim)
and project link (accent, tappable).

## Empty states

- Saved laptops: when the list is empty, the main screen shows one `Card`
  with the text `No saved laptops yet. Connect once to save one.` and hides
  the `N saved` chip. No empty space is left above the form.
- Status lines always say what to do next, for example a scan hint or a
  retry message. A state never uses color alone.

## System bars and insets (#175)

All three screens draw edge to edge with `EdgeToEdge.enable()`. System bar and
cutout size is added to the view's own padding, never used in place of it:
the rules are `WindowUi.pad()` and `WindowUi.overlayInsets()`. The main
scroll content, the QR top and bottom bars, and the session controls take the
insets. The video stays full screen. In the small window (PiP) the controls
take no insets. Back in a session closes the open sheet first, then moves a
live session to the small window, else ends the session.

## Link quality indicator (#200)

The session top bar has a `linkQuality` chip. `RemoteSession.linkSummary()` calls
`summarizeConnection()` (#49), so there is one threshold function only.
`LinkStats.linkQualityMark()` maps the score to a word and a shape: `● Good`,
`◐ Fair`, `○ Poor`. The color matches (`rc_ok`, `rc_warn`, `rc_danger`), but the
word and the shape carry the level on their own (#199). The chip updates in
`onStats`, at the same rate as `statsText`, and hides with the top bar.

## Disabled actions (#193)

`SessionActivity.updateActionStates()` sets `isEnabled` and dims each control
that cannot work in the current state (alpha 0.4 on its base alpha). The off
state also puts the reason in the content description, e.g. `Paste clipboard
text to laptop (connect first)` or `Zoom out (at minimum zoom)`. The rules that
need no Android view are in `SessionUi`: `zoomOutEnabled()`, `zoomInEnabled()`
and `zoomResetEnabled()`.

- Connection needed: Paste, Get clip, Rotate code, Power, Share screen, Mute
  host, Files, Report, the Quality and FPS presets and the resolution buttons.
- Zoom out is off at 80% (`SessionUi.MIN_ZOOM`), Zoom in is off at 400%
  (`SessionUi.MAX_ZOOM`), and the zoom label (reset) is off at 100% with no pan.
- The state is set after layout, on connect, on a connection error, on
  reconnect, and after a zoom or pan change. Rotation rebuilds the view, so the
  first set after layout covers it.
- Send with an empty text box: this app has no Send button. Keys go to the
  laptop as you type in `typingField`.

## Codec fallback (PR 4)

- HELLO lists H.265 only when the phone has a hardware HEVC decoder (API 29+,
  `isHardwareAccelerated`) or any HEVC decoder on older APIs, and the model is
  not in `HEVC_BLOCKED_MODELS`.
- On a decoder create failure, a MediaCodec error, or no decoded HEVC frame 3 s
  after the first keyframe, the phone sends `CODEC_REQ(H264)` once when the
  session has `CAP_CODEC_SWITCH` (`0x20`).
- On `CODEC_STATE` status 0 the phone rebuilds its decoder and asks for a
  keyframe. The switch to H.264 is saved per laptop (`skip_hevc_<key>` in the
  `pairing` prefs), so the next session lists H.264 only.
- No new screen or color. The fallback is silent; the stream keeps playing.
