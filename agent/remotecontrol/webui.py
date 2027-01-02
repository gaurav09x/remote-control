"""Page markup and script for the host window.

Tokens like ``{i:TouchIcon:15}`` become inline SVG icons at build time.
"""
from __future__ import annotations

BODY = """
<div class="app">
  <div class="tbar">
    <div class="name">{i:ComputerIcon:16} Remote Control <span class="cap" id="tbarState"></span></div>
    <div class="spacer"></div>
    <span class="cap" id="tbarHost"></span>
  </div>
  <div class="wbody">
    <aside class="side">
      <div class="brand">
        <div class="lap-ic" style="width:34px;height:34px;flex:0 0 34px">{i:ComputerIcon:18}</div>
        <div>
          <div class="nm">Remote Control</div>
          <div class="sub">Host · v<span id="ver"></span></div>
        </div>
      </div>
      <nav class="nav" role="tablist">
        <button type="button" class="navitem on" data-page="status">{i:ActivityIcon:18} Status</button>
        <button type="button" class="navitem" data-page="pairing">{i:QrCodeIcon:18} Pairing</button>
        <button type="button" class="navitem" data-page="session">{i:LinkIcon:18} Session</button>
        <button type="button" class="navitem" data-page="settings">{i:SettingsIcon:18} Settings</button>
      </nav>
      <div class="side-foot">
        <div class="hostrow"><span class="dot" id="sideDot"></span><span id="sideState">Host running</span></div>
        <div class="cap mt4">Port <span id="sidePort"></span> · <span id="sideBind"></span></div>
      </div>
    </aside>
    <div class="main">
      <!-- D1: Status -->
      <section data-screen="status" style="display:flex;flex-direction:column;flex:1;min-height:0">
        <div class="pagehead">
          <div class="grow">
            <div class="title" id="hostName">Host</div>
            <div class="cap mt4" id="statusSub">The host is ready. A connected phone can control this laptop.</div>
          </div>
          <span class="chip chip-soft" id="statusChip"><span class="dot dot-ok"></span><span id="statusChipText">Running</span></span>
        </div>
        <div class="content">
          <div class="dcard hide" id="problemCard">
            <div class="dhead">Needs attention</div>
            <div id="problemList" class="mt8"></div>
          </div>
          <div class="statgrid">
            <div class="stat"><div class="lab">{i:ActivityIcon:15}Frame rate</div><div class="num"><span id="fps">0</span></div></div>
            <div class="stat"><div class="lab">{i:Time04Icon:15}Encode</div><div class="num"><span id="encMs">0</span><span class="unit">ms</span></div></div>
            <div class="stat"><div class="lab">{i:ArrowUpIcon:15}Bitrate</div><div class="num"><span id="mbps">0</span><span class="unit">Mbps</span></div></div>
            <div class="stat"><div class="lab">{i:TouchIcon:15}Phones</div><div class="num"><span id="phones">0</span></div></div>
          </div>
          <div class="cols">
            <div class="col">
              <div class="dcard">
                <div class="row between">
                  <div class="dhead">Connected device</div>
                  <span class="chip chip-soft" id="devChip"><span class="dot" id="devDot"></span><span id="devChipText">No phone</span></span>
                </div>
                <div class="row mt12" style="gap:12px">
                  <div class="lap-ic">{i:TouchIcon:20}</div>
                  <div class="grow">
                    <div class="body" id="devName" style="font-weight:600">No phone connected</div>
                    <div class="cap" id="devSub">Open the phone app and pair with the code.</div>
                  </div>
                  <button type="button" class="dbtn dng hide" id="endSession">End session</button>
                </div>
              </div>
              <div class="dcard">
                <div class="dhead">Input in this session</div>
                <div class="statgrid mt12" style="grid-template-columns:repeat(3,minmax(0,1fr))">
                  <div class="stat"><div class="lab">{i:TouchIcon:15}Taps</div><div class="num"><span id="inTaps">0</span></div></div>
                  <div class="stat"><div class="lab">{i:MouseIcon:15}Mouse moves</div><div class="num"><span id="inMoves">0</span></div></div>
                  <div class="stat"><div class="lab">{i:KeyboardIcon:15}Keys</div><div class="num"><span id="inKeys">0</span></div></div>
                </div>
              </div>
            </div>
            <div class="col">
              <div class="dcard">
                <div class="dhead">Host</div>
                <div class="mt8">
                  <div class="kv"><span class="k">Name</span><span class="v" id="cfgName"></span></div>
                  <div class="kv"><span class="k">Port</span><span class="v mono" id="cfgPort"></span></div>
                  <div class="kv"><span class="k">Bind</span><span class="v mono" id="cfgBind"></span></div>
                  <div class="kv"><span class="k">Capture</span><span class="v" id="cfgCapture"></span></div>
                  <div class="kv"><span class="k">Encoder</span><span class="v" id="cfgEncoder"></span></div>
                  <div class="kv"><span class="k">Wake lock</span><span class="v" id="cfgAwake"></span></div>
                </div>
              </div>
              <div class="dcard">
                <div class="row between">
                  <div>
                    <div class="dhead">Session quality</div>
                    <div class="body mt8" id="qName" style="font-weight:600">Balanced</div>
                    <div class="cap" id="qSub"></div>
                  </div>
                  <span class="chip" id="qPaused">Live</span>
                </div>
              </div>
            </div>
          </div>
        </div>
      </section>
      <!-- D2: Pairing -->
      <section data-screen="pairing" style="display:none">
        <div class="pagehead">
          <div class="grow">
            <div class="title">Pairing</div>
            <div class="cap mt4">Scan this code with the phone, or type the code and host id by hand.</div>
          </div>
          <button type="button" class="dbtn pri" id="rotate">{i:RefreshIcon:16}Rotate code</button>
        </div>
        <div class="content">
          <div class="dcard pairgrid">
            <div class="qrwrap">
              <div class="qrbig" id="qr" role="img" aria-label="Pairing QR code"></div>
              <div class="cap">The QR code holds the address, code and host id.</div>
            </div>
            <div class="pairside">
              <div>
                <div class="dhead">Pairing code</div>
                <div class="codebig mt4" id="code"></div>
              </div>
              <div class="dcard tight" style="padding:12px 14px">
                <div class="row between">
                  <div class="grow">
                    <div class="dhead">Host id</div>
                    <div class="mono mt4" id="hostId" style="font-size:13px;user-select:text"></div>
                  </div>
                  <button type="button" class="dbtn icon" id="copyId" aria-label="Copy host id" title="Copy host id">{i:CopyIcon:16}</button>
                </div>
              </div>
              <div class="pairrows">
                <div class="kv"><span class="k">Address</span><span class="v mono" id="pAddr" style="font-size:12px"></span></div>
                <div class="kv"><span class="k">Port</span><span class="v mono" id="pPort" style="font-size:12px"></span></div>
                <div class="kv"><span class="k">Wake helper</span><span class="v mono" id="pHelper" style="font-size:12px"></span></div>
              </div>
              <div class="cap">The code stays the same until you rotate it. A connected phone keeps its session after a rotate, but a new phone needs the new code.</div>
            </div>
          </div>
        </div>
      </section>
      <!-- D3: Session -->
      <section data-screen="session" style="display:none">
        <div class="pagehead">
          <div class="grow">
            <div class="title">Session</div>
            <div class="cap mt4" id="sessSub">No phone is connected.</div>
          </div>
          <div class="dbtnrow">
            <button type="button" class="dbtn dng" id="endSession2">{i:PowerOffIcon:16}End session</button>
          </div>
        </div>
        <div class="content">
          <div class="cols">
            <div class="col">
              <div class="vprev">
                <span class="live"><span class="dot" id="sessDot"></span><span id="sessLive">Local view</span></span>
                <img class="frame hide" id="frame" alt="">
                <div class="blank" id="sessBlank">No phone is connected.<br>Pair a phone to start a session.</div>
              </div>
              <div class="dcard tight">
                <div class="dhead">Control bar on the phone</div>
                <div class="dbtnrow mt8">
                  <span class="chip chip-soft">Touch</span>
                  <span class="chip">Keyboard</span>
                  <span class="chip">Scroll</span>
                  <div class="spacer"></div>
                  <div class="cap">F1-F12 and media keys are on the phone bar.</div>
                </div>
              </div>
            </div>
            <div class="col">
              <!-- #138: receive progress row, shown only while a file arrives. -->
              <div class="dcard hide" id="xferCard">
                <div class="row between"><div class="dhead">File from phone</div><span class="chip chip-soft" id="xferPct">0%</span></div>
                <div class="mt8" id="xferName"></div>
                <div class="pbar"><div class="pbarfill" id="xferBar"></div></div>
                <div class="dbtnrow mt12">
                  <div class="cap grow" id="xferSize"></div>
                  <button type="button" class="dbtn dng" id="xferCancel">Cancel</button>
                </div>
              </div>
              <div class="dcard">
                <div class="dhead">Live stats</div>
                <div class="mt8">
                  <div class="kv"><span class="k">Frame rate</span><span class="v"><span id="sFps">0</span> fps</span></div>
                  <div class="kv"><span class="k">Encode</span><span class="v"><span id="sEnc">0</span> ms</span></div>
                  <div class="kv"><span class="k">Bitrate</span><span class="v"><span id="sMbps">0</span> Mbps</span></div>
                  <div class="kv"><span class="k">Frames sent</span><span class="v" id="sFrames">0</span></div>
                  <div class="kv"><span class="k">Data sent</span><span class="v"><span id="sData">0</span> MB</span></div>
                  <div class="kv"><span class="k">Path</span><span class="v" id="sPath">-</span></div>
                </div>
              </div>
              <div class="dcard">
                <div class="row between"><div class="dhead">Control</div><span class="chip" id="sessPaused">Active</span></div>
                <div class="dbtnrow mt12">
                  <button type="button" class="dbtn" id="pause">Pause control</button>
                </div>
                <div class="cap mt8">Pause stops frames and input until you resume. A phone can still pair.</div>
              </div>
            </div>
          </div>
        </div>
      </section>
      <!-- D5: Settings -->
      <section data-screen="settings" style="display:none">
        <div class="pagehead">
          <div class="grow">
            <div class="title">Settings</div>
            <div class="cap mt4">These values come from the running host. Change them with the host command line or the setup script.</div>
          </div>
          <span class="chip chip-soft">Read only</span>
        </div>
        <div class="content">
          <div class="cols">
            <div class="col">
              <div class="dcard">
                <div class="dhead">Host behaviour</div>
                <div class="mt8">
                  <div class="setrow"><div><div class="body" style="font-weight:600">Start at login</div><div class="cap" id="setLogin"> </div></div><span class="chip" id="setLoginChip"> </span></div>
                  <div class="setrow"><div><div class="body" style="font-weight:600">Keep laptop awake</div><div class="cap">Stop sleep while the host runs.</div></div><span class="chip" id="setAwakeChip"> </span></div>
                  <div class="setrow"><div><div class="body" style="font-weight:600">LAN beacon</div><div class="cap">Show this host in the local network list.</div></div><span class="chip" id="setBeaconChip"> </span></div>
                  <div class="setrow"><div><div class="body" style="font-weight:600">Ask before control</div><div class="cap">Not built yet: a new phone starts control at once.</div></div><span class="chip">Not available</span></div>
                </div>
              </div>
              <div class="notice" id="restartNote" style="display:none">The window closes now. Start the host again to see new host settings.</div>
            </div>
            <div class="col">
              <div class="dcard">
                <div class="dhead">Network</div>
                <div class="mt8">
                  <div class="setrow" style="padding:12px 0"><div><div class="body" style="font-weight:600">Port</div><div class="cap">UDP control port</div></div><div class="readonly mono" id="nPort"></div></div>
                  <div class="setrow" style="padding:12px 0"><div><div class="body" style="font-weight:600">Bind address</div><div class="cap">Where the host listens</div></div><div class="readonly mono" id="nBind"></div></div>
                  <div class="setrow" style="padding:12px 0"><div><div class="body" style="font-weight:600">Wake helper port</div><div class="cap">0 means off</div></div><div class="readonly mono" id="nHelper"></div></div>
                </div>
              </div>
              <div class="dcard">
                <div class="dhead">Video</div>
                <div class="mt8">
                  <div class="setrow" style="padding:12px 0"><div><div class="body" style="font-weight:600">Encoder</div><div class="cap">From --encoder and the live probe</div></div><div class="readonly" id="vEncoder"></div></div>
                  <div class="setrow" style="padding:12px 0"><div><div class="body" style="font-weight:600">Capture</div><div class="cap">From --capture</div></div><div class="readonly" id="vCapture"></div></div>
                  <div class="setrow" style="padding:12px 0"><div><div class="body" style="font-weight:600">Screen</div><div class="cap">From --width and --height</div></div><div class="readonly mono" id="vScreen"></div></div>
                  <div class="setrow" style="padding:12px 0"><div><div class="body" style="font-weight:600">Quality</div><div class="cap">The phone can choose Low, Balanced or Sharp</div></div><div class="readonly" id="vQuality"></div></div>
                </div>
              </div>
            </div>
          </div>
        </div>
      </section>
    </div>
  </div>
</div>
<div class="notice warn hide" id="approval" style="position:fixed;right:16px;bottom:64px;max-width:360px;z-index:10">
  <div id="approvalText" style="margin-bottom:8px"></div>
  <button id="approvePhone" type="button">Approve</button>
  <button id="denyPhone" type="button" style="margin-left:8px">Deny</button>
</div>
<div class="notice warn hide" id="stateError" style="position:fixed;left:232px;bottom:16px;max-width:420px;z-index:8">The host did not answer. The window tries again every second.</div>
<div class="notice warn hide" id="toast" style="position:fixed;right:16px;bottom:16px;max-width:340px;z-index:9"></div>
"""


SCRIPT = r"""(function () {
  var page = 'status', busy = false, toastTimer = null, lastCode = null, lastQr = '';
  var lastApproval = '';
  function $(id) { return document.getElementById(id); }
  function set(id, v) { var e = $(id); if (e && e.textContent !== String(v)) e.textContent = String(v); }
  function show(id, on) { var e = $(id); if (e) e.classList.toggle('hide', !on); }
  function fmtSize(n) {
    if (n >= 1073741824) return (n / 1073741824).toFixed(1) + ' GB';
    if (n >= 1048576) return (n / 1048576).toFixed(1) + ' MB';
    if (n >= 1024) return (n / 1024).toFixed(1) + ' KB';
    return n + ' B';
  }
  function esc(t) { return String(t).replace(/[&<>]/g, function (c) { return c === '&' ? '&amp;' : c === '<' ? '&lt;' : '&gt;'; }); }
  function toast(msg) {
    var t = $('toast'); if (!t) return;
    t.textContent = msg; t.classList.remove('hide');
    clearTimeout(toastTimer);
    toastTimer = setTimeout(function () { t.classList.add('hide'); }, 4000);
  }

  function go(name) {
    page = name;
    document.querySelectorAll('[data-screen]').forEach(function (s) {
      var on = s.getAttribute('data-screen') === name;
      s.style.display = on ? 'flex' : 'none';
      s.style.flexDirection = 'column';
      s.style.flex = '1';
      s.style.minHeight = '0';
      // BlurText on page open; no motion on the Session screen.
      s.classList.remove('screen-in');
      if (on && name !== 'session') { void s.offsetWidth; s.classList.add('screen-in'); }
    });
    document.querySelectorAll('.navitem').forEach(function (b) {
      b.classList.toggle('on', b.getAttribute('data-page') === name);
    });
  }

  function renderQR(rows) {
    var qr = $('qr'); if (!qr) return;
    var n = rows.length;
    if (!n) { qr.style.display = 'none'; return; }
    qr.style.display = 'grid';
    qr.style.gridTemplateColumns = 'repeat(' + n + ', 1fr)';
    qr.style.gridTemplateRows = 'repeat(' + n + ', 1fr)';
    var out = '', y, x;
    for (y = 0; y < n; y++) for (x = 0; x < n; x++)
      out += '<i class="' + (rows[y].charAt(x) === '1' ? 'b' : '') + '"></i>';
    qr.innerHTML = out;
  }
  // CountUp for the status numbers. Off when reduce motion is on or the page is hidden.
  var reduceMotion = window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches;
  var numNow = {};
  function countNum(id, to, dec) {
    var e = $(id); if (!e) return;
    var now = Number(to);
    var old = numNow[id];
    if (old === undefined || reduceMotion || page !== 'status' || old === now || Math.abs(now - old) > Math.max(5, Math.abs(now) * 0.5)) {
      numNow[id] = now; set(id, now.toFixed(dec)); return;
    }
    numNow[id] = now;
    var start = performance.now(), from = old;
    function step(t) {
      var p = Math.min(1, (t - start) / 320);
      e.textContent = (from + (now - from) * (1 - Math.pow(1 - p, 3))).toFixed(dec);
      if (p < 1) requestAnimationFrame(step);
    }
    requestAnimationFrame(step);
  }
  function render(s) {
    if (!s) return;
    var c = s.config, p = s.pairing;
    document.title = 'Remote Control - ' + s.hostName;
    set('ver', s.version);
    set('hostName', s.hostName);
    var names = { status: 'Status', pairing: 'Pairing', session: 'Session', settings: 'Settings' };
    var probs = s.problems || [];
    var box = $('problemList');
    if (box) {
      box.innerHTML = '';
      probs.forEach(function (it) {
        var row = document.createElement('div');
        row.className = 'prob';
        var b = document.createElement('div');
        b.className = 'body'; b.style.fontWeight = '600';
        b.textContent = (names[it.screen] || 'Status') + ': ' + it.title;
        var c = document.createElement('div');
        c.className = 'cap'; c.textContent = it.text;
        row.appendChild(b); row.appendChild(c); box.appendChild(row);
      });
      show('problemCard', probs.length > 0);
    }
    set('sidePort', c.port);
    set('sideBind', c.bind === '0.0.0.0' ? 'LAN' : c.bind);
    var paused = s.state === 'paused', stopped = s.state === 'stopped';
    set('tbarState', paused ? 'Paused' : stopped ? 'Stopped' : 'Running');
    set('tbarHost', 'Host on ' + s.hostName);
    $('sideDot').className = 'dot ' + (stopped ? 'dot-danger' : paused ? 'dot-warn' : 'dot-ok');
    set('sideState', paused ? 'Control paused' : stopped ? 'Host stopped' : 'Host running');
    set('statusChipText', paused ? 'Paused' : stopped ? 'Stopped' : 'Running');
    $('statusChip').className = 'chip ' + (paused ? 'chip-warn' : stopped ? '' : 'chip-soft');
    $('statusChip').firstElementChild.className = 'dot ' + (stopped ? 'dot-danger' : paused ? 'dot-warn' : 'dot-ok');
    set('statusSub', s.clients ? 'A phone is connected and can control this laptop.'
      : paused ? 'Control is paused. Resume control to let the phone send input.'
      : 'The host is ready. A connected phone can control this laptop.');
    countNum('fps', s.fps, s.fps >= 10 ? 0 : 1);
    countNum('encMs', s.encodeMs, 1);
    countNum('mbps', s.mbps, 1);
    countNum('phones', s.clients, 0);

    if (s.clients) {
      $('devChip').className = 'chip chip-soft';
      $('devDot').className = 'dot dot-ok';
      set('devChipText', s.path === 'relay' ? 'In session · relay' : 'In session');
      set('devName', 'Phone connected');
      set('devSub', (s.path === 'relay' ? 'Control over the relay' : 'Direct control') +
        ' · encode ' + s.encodeMs.toFixed(1) + ' ms');
    } else {
      $('devChip').className = 'chip';
      $('devDot').className = 'dot dot-mute';
      set('devChipText', 'No phone');
      set('devName', 'No phone connected');
      set('devSub', 'Open the phone app and pair with the code.');
    }
    show('endSession', s.clients > 0);
    countNum('inTaps', s.inputs.taps, 0);
    countNum('inMoves', s.inputs.moves, 0);
    countNum('inKeys', s.inputs.keys, 0);

    set('cfgName', s.hostName);
    set('cfgPort', c.port);
    set('cfgBind', c.bind);
    set('cfgCapture', c.capture);
    set('cfgEncoder', c.encoder);
    set('cfgAwake', c.keepAwake == null ? 'Unknown' : (c.keepAwake ? 'On' : 'Off'));
    set('qName', s.quality + (paused ? ' · paused' : ''));
    set('qSub', s.screen + ' · ' + c.fps + ' fps · ' + s.mbps.toFixed(1) + ' Mbps');
    set('qPaused', paused ? 'Paused' : 'Live');
    $('qPaused').className = 'chip' + (paused ? ' chip-warn' : '');

    var qrKey = p.qr.join('');
    if (p.code !== lastCode || qrKey !== lastQr) {
      lastCode = p.code; lastQr = qrKey;
      var codeEl = $('code');
      set('code', p.code);
      if (codeEl) codeEl.classList.toggle('long', p.code.replace(/\s+/g, '').length > 10);
      set('hostId', p.hostId);
      set('pAddr', p.address);
      set('pPort', p.port);
      set('pHelper', p.helperPort ? String(p.helperPort) : 'Off');
      renderQR(p.qr);
    }

    set('sessSub', s.clients ? 'A phone is connected to ' + s.hostName + ' right now.' : 'No phone is connected.');
    $('sessDot').className = 'dot ' + (s.clients ? 'dot-ok' : 'dot-mute');
    set('sessLive', s.screen ? 'Screen ' + s.screen : 'Local view');
    $('sessBlank').innerHTML = s.clients
      ? 'Screen ' + esc(s.screen) + ' is streaming to the phone.<br>This window shows stats, not the video.'
      : 'No phone is connected.<br>Pair a phone to start a session.';
    show('endSession2', s.clients > 0);
    set('pause', paused ? 'Resume control' : 'Pause control');
    set('sessPaused', paused ? 'Paused' : 'Active');
    $('sessPaused').className = 'chip' + (paused ? ' chip-warn' : '');
    set('sFps', s.fps.toFixed(1));
    set('sEnc', s.encodeMs.toFixed(1));
    set('sMbps', s.mbps.toFixed(1));
    set('sFrames', s.frames);
    set('sData', s.sentMb.toFixed(1));
    set('sPath', s.clients ? (s.path || '-') : '-');
    var tr = s.transfer;
    show('xferCard', !!tr);
    if (tr) {
      set('xferName', tr.name);
      set('xferPct', tr.percent + '%');
      var xbar = $('xferBar'); if (xbar) xbar.style.width = tr.percent + '%';
      set('xferSize', fmtSize(tr.received) + ' of ' + fmtSize(tr.size));
    }

    set('setLogin', 'Managed by scripts/setup_windows.ps1.');
    set('setLoginChip', c.startAtLogin == null ? 'Unknown' : (c.startAtLogin ? 'On' : 'Off'));
    set('setAwakeChip', c.keepAwake == null ? 'Unknown' : (c.keepAwake ? 'On' : 'Off'));
    set('setBeaconChip', c.lanBeacon ? 'On' : 'Off');
    set('nPort', c.port);
    set('nBind', c.bind);
    set('nHelper', p.helperPort);
    set('vEncoder', c.encoder);
    set('vCapture', c.capture);
    set('vScreen', s.screen);
    set('vQuality', s.quality + ' · ' + c.fps + ' fps · ' + s.mbps.toFixed(1) + ' Mbps');
    var ap = s.approval;
    var apKey = ap ? ap.phone_id : '';
    show('approval', !!ap);
    if (ap) {
      set('approvalText', 'New phone wants to connect. Approve it? (' +
        Math.ceil(ap.seconds_left) + ' s left)');
    }
    if (apKey && apKey !== lastApproval) toast('New phone wants to connect. Approve it?');
    lastApproval = apKey;
    if (s.update) toast(s.update);
  }
  function poll() {
    if (busy || !window.pywebview || !window.pywebview.api) return;
    busy = true;
    window.pywebview.api.state().then(function (s) {
      busy = false;
      if (s && s.error) { show('stateError', true); return; }
      show('stateError', false);
      try { render(s); } catch (e) { toast('Window update error: ' + e.message); }
    }).catch(function () { busy = false; show('stateError', true); });
  }

  function call(name) {
    if (!window.pywebview || !window.pywebview.api || !window.pywebview.api[name]) return;
    Promise.resolve(window.pywebview.api[name]()).then(function (r) {
      if (r && r.message) toast(r.message);
      poll();
    }).catch(function (e) { toast('Action failed: ' + (e && e.message ? e.message : e)); });
  }

  function bind() {
    document.querySelectorAll('.navitem').forEach(function (b) {
      b.addEventListener('click', function () { go(b.getAttribute('data-page')); });
    });
    $('rotate').addEventListener('click', function () { call('rotate_code'); });
    $('copyId').addEventListener('click', function () { call('copy_host_id'); });
    $('endSession').addEventListener('click', function () { call('end_session'); });
    $('approvePhone').addEventListener('click', function () { call('approve_phone'); });
    $('denyPhone').addEventListener('click', function () { call('deny_phone'); });
    $('endSession2').addEventListener('click', function () { call('end_session'); });
    $('pause').addEventListener('click', function () { call('toggle_pause'); });
    $('xferCancel').addEventListener('click', function () { call('cancel_transfer'); });
    document.addEventListener('keydown', function (ev) { if (ev.key === 'F5') { ev.preventDefault(); poll(); } });
    // SpotlightCard: the card light follows the pointer.
    var mainEl = document.querySelector('.main');
    if (mainEl) mainEl.addEventListener('pointermove', function (ev) {
      var card = ev.target && ev.target.closest ? ev.target.closest('.dcard, .stat') : null;
      if (!card) return;
      var r = card.getBoundingClientRect();
      card.style.setProperty('--mx', (ev.clientX - r.left) + 'px');
      card.style.setProperty('--my', (ev.clientY - r.top) + 'px');
    });
    go(page);
    window.addEventListener('pywebviewready', poll);
    setInterval(poll, 1000);
    poll();
  }
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', bind);
  else bind();
  window.rcGo = go;
})();
"""
