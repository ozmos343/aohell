// aohell shell: connect ritual, history, status voice, modem synth.
// sound is synthesized with webaudio and mapped to real throughput:
// handshake while waiting, hiss while bytes move, silence when done.
(function () {
  "use strict";
  var $ = function (id) { return document.getElementById(id); };
  var page = $("page"), status = $("status"), address = $("address");
  var state = {
    fork: null, era: "1999", history: [], hIndex: -1,
    connectedAt: null, timer: null, bps: null,
    muted: localStorage.getItem("aohell-muted") === "1",
    audio: null, master: null, hiss: null, hissGain: null, loading: false
  };
  $("mute").textContent = state.muted ? "sound: off" : "sound: on";

  // preview badge: middleware sets aohell-env-mode on canonical
  // responses; the shell shows the badge itself in preview mode.
  var envMode = (document.cookie || "").split(";")
    .map(function (part) { return part.trim(); })
    .filter(function (part) { return part.indexOf("aohell-env-mode=") === 0; })
    .map(function (part) { return part.slice("aohell-env-mode=".length); })[0];
  if (envMode === "preview") $("envbadge").hidden = false;

  function say(text) { status.textContent = text; }

  // connstate shortens on phone width so logo + badge + bps fit one
  // titlebar row without clipping ("53.9k bps", not the full sentence).
  function renderConnstate() {
    if (!state.bps) return;
    $("connstate").textContent = window.innerWidth <= 560
      ? (state.bps / 1000).toFixed(1) + "k bps"
      : "connected at " + state.bps.toLocaleString("en-US") + " bps";
  }
  addEventListener("resize", renderConnstate);

  // -- modem synth -----------------------------------------------------
  // levels are tuned for a phone speaker at moderate volume (oz's
  // iphone, dec 13: the original 0.03-0.05 tone gains were inaudible).
  // everything runs through one master gain + limiter so mute is a
  // single ramp and stacked tones can't clip or hurt.
  var MASTER_GAIN = 0.9;
  function audio() {
    if (!state.audio) {
      var AC = window.AudioContext || window.webkitAudioContext;
      if (!AC) return null;
      state.audio = new AC();
      state.master = state.audio.createGain();
      state.master.gain.value = state.muted ? 0 : MASTER_GAIN;
      var limiter = state.audio.createDynamicsCompressor();
      limiter.threshold.value = -12; limiter.knee.value = 0;
      limiter.ratio.value = 20;
      limiter.attack.value = 0.003; limiter.release.value = 0.25;
      state.master.connect(limiter);
      limiter.connect(state.audio.destination);
      var len = state.audio.sampleRate * 2;
      var buffer = state.audio.createBuffer(1, len, state.audio.sampleRate);
      var data = buffer.getChannelData(0);
      for (var i = 0; i < len; i++) data[i] = Math.random() * 2 - 1;
      var src = state.audio.createBufferSource();
      src.buffer = buffer; src.loop = true;
      var filter = state.audio.createBiquadFilter();
      filter.type = "bandpass"; filter.frequency.value = 1800; filter.Q.value = 0.6;
      state.hissGain = state.audio.createGain();
      state.hissGain.gain.value = 0;
      src.connect(filter); filter.connect(state.hissGain);
      state.hissGain.connect(state.master);
      src.start();
    }
    // ios parks the context in "suspended" before the first gesture
    // and "interrupted" after calls/backgrounding; resume from any
    // non-running state, not just suspended.
    if (state.audio.state !== "running") {
      var p = state.audio.resume();
      if (p && p.catch) p.catch(function () {});
    }
    return state.audio;
  }
  // unlock on the first touch/click/key anywhere, and re-resume when
  // the tab comes back — by submit time the context is already
  // running, so the handshake isn't scheduled against a frozen clock.
  ["pointerdown", "touchend", "click", "keydown"].forEach(function (ev) {
    addEventListener(ev, function () { audio(); }, { passive: true });
  });
  document.addEventListener("visibilitychange", function () {
    if (!document.hidden && state.audio) audio();
  });
  function tone(freq, at, dur, gain) {
    var ctx = audio(); if (!ctx || state.muted) return;
    var osc = ctx.createOscillator(), g = ctx.createGain();
    osc.frequency.value = freq; osc.type = "sine";
    g.gain.setValueAtTime(gain || 0.12, ctx.currentTime + at);
    g.gain.exponentialRampToValueAtTime(0.0001, ctx.currentTime + at + dur);
    osc.connect(g); g.connect(state.master);
    osc.start(ctx.currentTime + at); osc.stop(ctx.currentTime + at + dur + 0.05);
  }
  function handshake() {
    if (state.muted) return;
    tone(350, 0, 0.5, 0.10); tone(440, 0, 0.5, 0.10);      // dial tone
    [941, 1209, 1336, 1477].forEach(function (f, i) {        // dtmf-ish
      tone(f, 0.55 + i * 0.16, 0.12, 0.16);
    });
    tone(2100, 1.3, 0.6, 0.13);                              // answer tone
    tone(2250, 1.95, 0.35, 0.12); tone(1200, 2.3, 0.5, 0.12);
    setHiss(0.16, 1.4); setTimeout(function () { setHiss(0.04, 0.8); }, 1500);
  }
  function setHiss(level, ramp) {
    // no muted guard here: mute lives on the master gain, and the
    // old guard made setHiss(0) a no-op right after muting.
    if (!state.hissGain) return;
    var t = state.audio.currentTime;
    state.hissGain.gain.cancelScheduledValues(t);
    state.hissGain.gain.linearRampToValueAtTime(level, t + (ramp || 0.3));
  }
  function renegotiate() {  // era leak: connection re-syncs to another year
    if (state.muted) return;
    tone(2100, 0, 0.3, 0.13); tone(1200, 0.32, 0.4, 0.12);
    setHiss(0.13, 0.2); setTimeout(function () { setHiss(0.04, 0.6); }, 700);
  }

  // -- navigation ------------------------------------------------------
  function show(url, push) {
    $("welcome").hidden = true;
    page.hidden = false;
    state.loading = true;
    say("requesting " + url.replace(/^\/f\/[^/]+\/[^/]+/, "") + " ...");
    setHiss(0.055, 0.4);
    page.src = url;
    address.textContent = "aohell://" + url.replace(/^\/f\//, "");
    if (push !== false) {
      state.history = state.history.slice(0, state.hIndex + 1);
      state.history.push(url);
      state.hIndex = state.history.length - 1;
    }
  }
  function eraOf(url) {
    var m = url.match(/^\/f\/[^/]+\/([^/]+)\//);
    return m ? m[1] : state.era;
  }
  function applyEra(era, leaked) {
    if (era === state.era && !leaked) return;
    var from = state.era;
    state.era = era;
    document.body.className = "era-" + era;
    $("era").value = era;
    if (leaked) {
      renegotiate();
      say("connection renegotiated: " + from + " -> " + era +
          ". the past leaks. aohell apologizes for nothing.");
    }
  }

  $("connectbar").addEventListener("submit", function (ev) {
    ev.preventDefault();
    var target = $("target").value.trim();
    if (!target) return;
    audio(); handshake();
    state.bps = null;
    say("dialing aohell... negotiating with the void...");
    $("connstate").textContent = "connecting...";
    fetch("/_aohell/connect", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ target: target, era: $("era").value })
    }).then(function (r) { return r.json(); }).then(function (data) {
      if (data.error) {
        say(data.error); $("connstate").textContent = "no carrier";
        setHiss(0, 0.3); return;
      }
      state.fork = data.fork;
      state.connectedAt = Date.now();
      state.bps = 44000 + Math.floor(Math.random() * 12000);
      renderConnstate();
      say("welcome to aohell. you've got hallucination.");
      clearInterval(state.timer);
      state.timer = setInterval(function () {
        var s = Math.floor((Date.now() - state.connectedAt) / 1000);
        $("timer").textContent = Math.floor(s / 60) + ":" +
          ("0" + (s % 60)).slice(-2);
      }, 1000);
      postBaud();
      show(data.url);
    }).catch(function () {
      say("no carrier. please try your call again later.");
      $("connstate").textContent = "no carrier"; setHiss(0, 0.3);
    });
  });

  function postBaud() {
    if (!state.fork) return;
    fetch("/_aohell/baud", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ fork: state.fork, baud: Number($("baud").value) })
    }).catch(function () {});
  }
  $("baud").addEventListener("change", postBaud);
  $("era").addEventListener("change", function () {
    var era = $("era").value;
    document.body.className = "era-" + era;
    if (state.fork && state.hIndex >= 0) {
      var url = state.history[state.hIndex]
        .replace(/^(\/f\/[^/]+\/)[^/]+/, "$1" + era);
      state.era = era;
      say("time travel is a premium feature. this one is on us: " + era + ".");
      show(url);
    } else {
      state.era = era;
    }
  });
  $("back").addEventListener("click", function () {
    if (state.hIndex > 0) { state.hIndex--; show(state.history[state.hIndex], false); }
  });
  $("forward").addEventListener("click", function () {
    if (state.hIndex < state.history.length - 1) {
      state.hIndex++; show(state.history[state.hIndex], false);
    }
  });
  $("stop").addEventListener("click", function () {
    page.src = "about:blank"; state.loading = false; setHiss(0, 0.2);
    say("transfer stopped. the dream keeps the change.");
  });
  $("reload").addEventListener("click", function () {
    if (state.hIndex >= 0) show(state.history[state.hIndex], false);
  });
  $("mute").addEventListener("click", function () {
    state.muted = !state.muted;
    localStorage.setItem("aohell-muted", state.muted ? "1" : "0");
    $("mute").textContent = state.muted ? "sound: off" : "sound: on";
    if (!state.muted) audio();  // unmute is a gesture: unlock too
    if (state.master) {
      var t = state.audio.currentTime;
      state.master.gain.cancelScheduledValues(t);
      state.master.gain.linearRampToValueAtTime(
        state.muted ? 0 : MASTER_GAIN, t + 0.1);
    }
    if (state.muted) setHiss(0, 0.1);
  });

  addEventListener("message", function (ev) {
    var d = ev.data;
    if (!d || !d.aohell) return;
    if (d.kind === "ready" || d.kind === "loaded") {
      var era = eraOf(d.url);
      var leaked = era !== state.era && state.loading;
      applyEra(era, leaked);
      address.textContent = "aohell://" + d.url.replace(/^\/f\//, "")
        .replace(/[?&]_a=[^&]*/, "");
      if (state.history[state.hIndex] !== d.url && d.kind === "ready") {
        state.history = state.history.slice(0, state.hIndex + 1);
        state.history.push(d.url);
        state.hIndex = state.history.length - 1;
      }
      if (d.kind === "loaded") {
        state.loading = false;
        setHiss(0, 0.8);
        if (d.bytes) $("bytes").textContent =
          d.bytes.toLocaleString("en-US") + " bytes";
        say("done. " + (d.title || "untitled") +
            " — canonized. revisiting returns exactly this.");
      }
    } else if (d.kind === "navigating") {
      say("requesting " + d.href + " ...");
      setHiss(0.055, 0.4);
    }
  });

  // deep link: ?fork=<id>&era=<era>&path=/... resumes a shared fork
  var q = new URLSearchParams(location.search);
  if (q.get("fork")) {
    state.fork = q.get("fork");
    var era = q.get("era") || "1999";
    document.body.className = "era-" + era;
    $("era").value = era; state.era = era;
    show("/f/" + state.fork + "/" + era + (q.get("path") || "/"));
  }
})();
