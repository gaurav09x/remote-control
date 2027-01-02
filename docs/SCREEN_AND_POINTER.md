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

- Virtual mouse mode (`touchpadMode`): the arrow sits at the finger pointer
  from `(padX, padY)` (`SessionUi.pointerPosition`) and maps it inside the
  zoomed video rect. The floating mouse (`MouseShapeView`) drags the pointer
  and has the left, right and wheel zones (`SessionUi.mouseShapePosition`,
  `SessionUi.mouseZone`).
- Direct touch mode: the arrow follows the `T_CURSOR` echo from the host.
- Every pointer position is clamped inside the visible video rect.

## 5. Edge reaction for the right edge and the far bottom

The rule follows StarDesk: the pointer moves first. When the pointer would
leave the visible video, the view pans just enough to keep it visible, and the
pointer stays on the video content. Pan never goes past its limit.

- Main function: `SessionUi.padMoveWithEdgePan(x, y, dxPx, dyPx, viewW, viewH,
  contentW, contentH, panX, panY, gain)`. It returns `PadMove(x, y, panX, panY)`.
- Step 1: `touchpadMove` adds the finger move with the gain to the pointer
  (`contentW`/`contentH` are the zoomed video size).
- Step 2: for each axis, `maxPan = max(0, (content - view) / 2)`. Convert the
  pointer to content pixels `cursor = n / 65535 * content`. The view left is
  `base + pan` with `base = (view - content) / 2`. Pan is clamped to the range
  that keeps `left + cursor` inside `0..view`, and to `±maxPan`.
- Step 3: clamp the pointer to the visible video. If the pan limit stopped the
  pan, the pointer clamps to the laptop screen edge instead (65535 on the right
  and the bottom, 0 on the left and the top).
- Right edge: a move right at zoom pans the view left (`panX` decreases) until
  the right screen edge is visible, then the pointer stops at 65535.
- Far bottom: the same on Y; a move down pans the view up (`panY` decreases).
- Bottom-right corner: both axes pan together. Left and top mirror the rule.
- At fit (content == view, or on the axis with no overflow) `maxPan` is 0, so
  the pointer only clamps to 0 or 65535 and the view does not move. Example:
  at 100% zoom, a click on the far bottom still sends `y = 65535` and reaches
  the laptop bottom edge.
- No overscroll and no bounce.
- Edge repeat (touchpad): while the finger stays inside an edge band
  (`touchSlop`) of the video view, `SessionUi.edgePanRepeat` moves the pointer
  `EDGE_PAN_STEP_PX = 8` px (gain 1) in that direction every
  `EDGE_PAN_REPEAT_MS = 50` ms with the same pan rule. The repeat stops on
  finger up, cancel, a second finger, or disconnect. The band must be inside
  the surface bounds, where touches reach the handler.
- The floating mouse body drag uses the same function. In direct touch the
  host pointer jumps to the touch point.

## 6. StarDesk reference

From the StarDesk APK analysis only; not checked at runtime:

- `PointerMouseView` clamps the pointer to the screen and has
  `POINTER_EDGE_DRAG` / `TOUCH_MOUSE_EDGE_DRAG` modes for the edge.
- `onTranslateSurface` pans the video surface when the pointer reaches the
  edge at zoom; `MoveViewportEvent` carries the pan.
- Touch-mouse mode repeats a move every 50 ms while the finger holds the edge.

## 7. Tests

- `SessionUiTest.kt`: `edgePanPansRightAndBottomAtZoom`,
  `edgePanPansLeftAndTopAtZoom`, `edgePanStopsAtPanLimit`,
  `edgePanAtFitHasNoPan`, `edgePanRepeatStepsWithGainOne`,
  `resolutionPresetMatchesVideoSize`.
- `agent/tests/test_monitor.py`: `test_capture_size_switch_and_native` covers
  1280x720, native `(0, 0)` and a bad size. `screen_point` has Python tests.
- `docs/TESTING.md` has the real phone checklist for the modes.
