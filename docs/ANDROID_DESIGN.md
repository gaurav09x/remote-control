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
  always shows a word, not only a color.
- Stats line (`statsText`): right side under the top bar, monospace, on a dark
  overlay. Touches pass through it.

The virtual mouse pointer (`pointerCursor`) is a 24 dp arrow cursor, white
with a dark edge, in the video overlay (#262, D3). In Virtual mouse mode the
arrow tip sits at the finger pointer at once. In Direct touch mode it follows
the `T_CURSOR` echo packets. Both stay inside the video rect, also when the
video is zoomed or panned. It hides when the session is not connected, or in
Direct touch mode when the host says not visible.

The bottom panel (`controls`, `bg_panel_bottom`) has two rows:

- The key row (`keyRow`): Ctrl, Alt, Shift, Win, F1..F24, media keys and
  Copy info. Keys are `item_key.xml` buttons with the `KeyButton` style. A
  sticky modifier that is on uses the accent fill and its content description
  says `on` or `off`. The key row stays visible; the rail `Keys` button opens the Keyboard page.
- The command area (`controlBar`): first the text field and `Send`, then a
  scrollable row with paste, Esc, Tab, Enter, Bksp, zoom out, zoom percent,
  zoom in and quality.

The right rail (`sideRail`) sits at the end edge and shows with the controls.
It has `Panel`, `Keys`, `Shortcuts`, `Desktop` (Win+D) and `Windows` (Alt+Tab).
When `Show mouse buttons` is on in the Input page, or `Virtual mouse` is on,
a row of `Left`, `Right` and `Middle` buttons sits above the rail. It hides
when both are off or the session is view-only (#193).

`Panel` opens the panel sheet (`panelSheet`, `bg_panel_sheet`) over a dim
layer. Tap the dim layer, `Close` or system back to close it. The sheet has
four tabs and pages:

- **Display:** `Screens`, quality presets (Low, Medium, High), frame rate choices (20, 30, 60 fps), `Full screen: On/Off` and `Scale` (-, percent, +). A picked preset or frame rate marks the matching buttons with the accent fill.
- **Input:** the `Virtual mouse` switch (the video's `Cursor Mode`), a short gesture hint, the `Show mouse buttons` switch and the device card (#263): a row for each connected Gamepad, Keyboard and Mouse (icon, 14 sp name, state word right with the device name) and a Microphone row with dim `None`. Rows for missing devices stay out.
- **Security:** `Priv:on` or `Priv:off`, a short note, `Mute host` (sends the media mute key) and `Lock on leave: On/Off` (asks the laptop to lock when the session ends).
- **Tools:** `Get clip`, `Rotate code`, `Power` and `Report`.
- **Shortcuts:** full-width `KeyButton` rows for Copy, Paste, Cut, Select all, Undo, Save, Start, Show desktop, Switch windows, Lock screen, Close window, Screen snip and Escape.
- **Keyboard:** three tabs. `Text` sends typed text, `Shortcuts` shows the same shortcut rows, and `PC keyboard` shows letter, digit and punctuation keys plus Esc, Tab, Bksp, Enter and Space. Tapping the dim layer closes the sheet.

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
