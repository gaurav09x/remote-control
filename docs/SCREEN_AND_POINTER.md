# Screen resolution and virtual mouse rules

This page is the single source for how StarDesk Remote Control maps the laptop
screen, the video, and the pointer. A coding AI must follow these rules when it
changes the session screen, the capture size, or the mouse code.

## 1. Screen sizes

- The host captures the shared monitor at a size `(width, height)`. The default
  is the native monitor size or the `--width` / `--height` options.
- The phone asks for a capture size with `T_CAPTURE_SIZE` and a
  `(width, height, caps)`. The phone offers three presets (Display page):
  `Native` = `(0, 0)`, `1080p` = `(1920, 1080)`, `720p` = `(1280, 720)`.
- The host accepts `(0, 0)` as the native size. Any other size must be even
  and inside `320..3840` x `180..2160`. The host replies with
  `T_CAPTURE_SIZE_RESULT` `(width, height, status)`. Status 0 = ok, 1 = not
  supported (old phone), 2 = bad size or capture failed.
- On status 0 the host scales the capture (`ScaledCapture`), rebuilds the
  encoder and the injector at the new size, and sends a keyframe. The injector
  must use the capture size, because input points are normalized to the capture
  rect, not to the video size on the phone.
- The phone reads the size from the video frames (`videoW`, `videoH`) and from
  `T_CAPTURE_SIZE_RESULT`. `SessionUi.resolutionPreset` picks the lit preset
  button: `1920x1080` = 1080p, `1280x720` = 720p, anything else = Native.
- An old phone without `CAP_CAPTURE_SIZE` sends no request and stays at the
  host default. Never require the flag.

## 2. Coordinate model

- All mouse input from the phone is normalized to `0..65535` on each axis,
  `(0, 0)` = left top, `(65535, 65535)` = right bottom.
- Direct touch: `SessionUi.screenNorm` maps the touch on `surfaceView` to
  `0..65535`. The surface is the video rect, so letterbox touches do not
  click. Tablet touch mode shifts bar touches by `(-videoLeft, -videoTop)`.
- Virtual mouse and the touchpad keep a pointer `(padX, padY)` in `0..65535`.
  Relative finger moves add to it with gain 1.5 (`SessionUi.touchpadMove`).
- The host maps the point with `screen_point`: `left + x * (width - 1) / 65535`
  and `top + y * (height - 1) / 65535`, where `width`, `height`, `left`, `top`
  are the capture size and origin. 65535 therefore lands on the last pixel, so
  a click on the right or the far bottom edge reaches the real screen edge.
  Windows (`WinSendInput`) then maps that pixel to the virtual desktop.
- A mouse button packet carries the same normalized point. Send the move
  before the button when the pointer changed.

## 3. Video fit, zoom, and pan

- `fitVideo` scales the video to fit the container (`baseFitW`, `baseFitH`),
  keeping the aspect ratio, and centres it. The rest is black bars.
- Zoom is `0.8..4.0` (`MIN_ZOOM`, `MAX_ZOOM`). The zoomed video size is
  `(baseFitW * zoom, baseFitH * zoom)`.
- `videoLeft = (cw - videoW * zoom) / 2 + panX`, same for top. Pan is clamped
  in `clampPan` to `±(videoSize - container) / 2` per axis, 0 when the video
  is not larger than the container. At 100% the pan is 0 on an axis without
  overflow; with overflow the user can pan to every part.
- Two-finger drag pans only when zoomed. Pinch zooms about the finger centre.

## 4. Pointer on the phone

- Virtual mouse mode (`touchpadMode`): the pad (`MouseShapeView`, `mouseShape`)
  and the pointer are one object. The view is `mouse_shape_total_w` wide
  (24 dp arrow + 8 dp gap + 96 dp pad) and `mouse_shape_h` (120 dp) high. Its
  top-left corner is the pointer tip (`SessionUi.padTipPosition`): the arrow is
  drawn at that corner and the pad sits to its right. That arrow is the virtual
  cursor, and it exists only in Virtual mouse mode.
- The pad has three keys in its top half: left, right, and the wheel strip in
  the middle (`SessionUi.mouseZone`, `MOUSE_BUTTON_TOP` 0.5,
  `MOUSE_WHEEL_HALF` 0.12). The lower half is the body for relative moves. A
  pressed key glows in the accent color.
- Drag the body (gain 1, so the tip stays under the finger) to move the
  pointer; tap a key for a click; drag the wheel strip for wheel steps, or tap
  it for a middle click. The touch deltas use raw screen coordinates.
- One finger on the video in touchpad mode moves the pointer with gain 1.5
  (`SessionUi.touchpadMove`) and the same edge-pan rule.
- Simple touch (direct touch) mode shows no cursor overlay. The laptop cursor
  is part of the video. The `T_CURSOR` echo is still unpacked for stats, but
  no pointer arrow is drawn.
- Every pointer position is clamped inside the pointer area (section 5).

## 5. Edge reaction for the right edge and the far bottom

The rule follows the StarDesk reference (checked with two phone captures on
2027-01-02: zoom 100% and zoom about 1.63x). The pointer moves first and the
view pans under it. The pan limit is not the video edge: it is the pointer's
screen area.

- Pointer and pan: on each axis the pointer tip is drawn at
  `base + pan + cursor`, where `base = (view - content) / 2` and
  `cursor = n / 65535 * content` (`content` is the zoomed video size). The
  pointer `(padX, padY)` stays clamped to the laptop screen `0..65535`.
- Pointer area (`SessionUi.PointerArea`): the screen rect where the pointer tip
  may sit. The session sets it to the video container minus the right strip and
  minus the whole pad: left 0, top 0, right = strip left edge -
  `mouse_shape_total_w` - 4 dp, bottom = container height - `mouse_shape_h` -
  4 dp (`SessionActivity.edgePanArea`). On a 1920 x 1080 phone with the strip
  left edge at 1747 and density 396 (128 dp = 317 px, 120 dp = 297 px, 4 dp =
  10 px) the area is right 1410 and bottom 763. The default area (no views) is
  the whole view.
- Main function: `SessionUi.padMoveWithEdgePan(x, y, dxPx, dyPx, viewW, viewH,
  contentW, contentH, panX, panY, area, gain)`. It returns `PadMove(x, y, panX,
  panY)`.
- Step 1: `touchpadMove` adds the move with the gain and clamps to 0..65535.
- Step 2: on each axis, if `base + pan + cursor` is above `area.right` or below
  `area.left` (same on Y), set `pan = area edge - base - cursor`. There is no
  clamp to `(content - view) / 2`: the view also slides at 100% zoom.
- Step 3: the pointer stops at the laptop screen edge (65535 on the right and
  the bottom, 0 on the left and the top). The view stops with the video edge on
  the pointer area edge, so black shows to the right of the laptop edge and
  below the laptop bottom.
- Right edge: a move right pans the view left (`panX` decreases) until the
  pointer reaches 65535; the right edge of the laptop lands on the pointer area
  right edge. Far bottom: the same on Y (the Windows taskbar rises to the area
  bottom, with black below it). Bottom-right corner: both axes together.
- Reference numbers (phone 2400 x 1080, laptop 1920 x 1080, pointer area right
  1935, bottom 711): at fit the stop pan is (-225, -369) and the laptop edge
  lands at screen 1935 right and 711 bottom (465 px and 369 px of black). At
  zoom 1.63 (content 3130 x 1760) the stop pan is (-830, -709), well past the
  old content limit (-365, -340), and the laptop edge still lands at 1935 and
  711. The pan is the same at every zoom.
- Edge repeat (touchpad): while the finger stays inside an edge band
  (`touchSlop`) of the video view, `SessionUi.edgePanRepeat` moves the pointer
  `EDGE_PAN_STEP_PX = 8` px (gain 1) in that direction every
  `EDGE_PAN_REPEAT_MS = 50` ms with the same rule. It stops on finger up,
  cancel, a second finger, or disconnect.
- The floating mouse body drag and the left-key slide use the same rule (gain
  1). When Virtual mouse turns on, the pad snaps into the area.
- Pinch and two-finger pan still clamp the pan with `clampPan` to
  `+-(content - view) / 2`; a pinch after an edge pan brings the pan back inside
  that range. Two-finger drag still pans only when zoomed.
- The zoom label (reset) sets zoom 100% and pan 0.

## 6. StarDesk reference

First from the StarDesk APK analysis; confirmed by two phone captures of StarDesk on 2027-01-02 (zoom 100% and about 1.63x):

- `PointerMouseView` clamps the pointer to the screen and has
  `POINTER_EDGE_DRAG` / `TOUCH_MOUSE_EDGE_DRAG` modes for the edge.
- `onTranslateSurface` pans the video surface when the pointer reaches the
  edge at zoom; `MoveViewportEvent` carries the pan.
- Touch-mouse mode repeats a move every 50 ms while the finger holds the edge.

## 7. Tests

- `SessionUiTest.kt`: `padTipIsThePointerAndStaysInsideTheArea`,
  `padDragMovesTheTipOneToOneAndPansAtTheAreaEdge`,
  `mouseZoneSplitsButtonsWheelAndBody`, `edgePanPansRightAndBottomAtZoom`,
  `edgePanPansLeftAndTopAtZoom`, `edgePanStopsAtLaptopEdge`,
  `edgePanSlidesViewAtFitLikeReference`,
  `edgePanAtZoomGoesPastContentLimitLikeReference`,
  `edgePanDefaultAreaKeepsPointerOnScreen`, `edgePanRepeatStepsWithGainOne`,
  `resolutionPresetMatchesVideoSize`, `zoomButtonsDisableAtLimits`,
  `zoomResetNeedsZoomOrPan`.
- `agent/tests/test_monitor.py`: `test_capture_size_switch_and_native` covers
  1280x720, native `(0, 0)` and a bad size. `screen_point` has Python tests.
- `docs/TESTING.md` has the real phone checklist for the modes.
