// aohell shell: connect ritual, history, status voice, modem synth.
// sound is a recreated v.34/v.90 handshake in webaudio (oz dec 13:
// a static hiss "doesn't tell anything") — phased dial/ring/answer/
// negotiate/train/data sequence, then silence. during loads, short
// scrambled-data bursts fire when bytes actually move; idle is quiet.
(function () {
  "use strict";
  var $ = function (id) { return document.getElementById(id); };
  var page = $("page"), status = $("status"), address = $("address");
  var state = {
    fork: null, era: "1999", history: [], hIndex: -1,
    connectedAt: null, timer: null, bps: null,
    muted: localStorage.getItem("aohell-muted") === "1",
    audio: null, master: null, noiseBuf: null, sources: [],
    phaseTimers: [], dialing: false, retrainTimer: null, loading: false
  };
  $("mute").textContent = state.muted ? "sound: off" : "sound: on";

  // development badge: middleware sets aohell-env-mode on
  // canonical responses; shell shows "(under development)"
  // in preview mode (identifiers stay preview, oz dec 13 2026).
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
      state.noiseBuf = buffer;  // bursts draw from this; no hiss bed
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
  function track(src) {
    state.sources.push(src);
    src.onended = function () {
      var i = state.sources.indexOf(src);
      if (i >= 0) state.sources.splice(i, 1);
    };
    return src;
  }
  function stopModem() {
    state.phaseTimers.forEach(clearTimeout);
    state.phaseTimers = [];
    state.sources.slice().forEach(function (src) {
      try { src.stop(); } catch (e) { /* already ended */ }
    });
    state.sources = [];
    state.dialing = false;
  }
  // one sine tone; slideTo makes chirps and warbles. envelope is a
  // quick attack + exponential decay, like a real line tone gating.
  function tone(freq, at, dur, gain, slideTo) {
    var ctx = audio(); if (!ctx || state.muted) return;
    var t0 = ctx.currentTime + at;
    var osc = track(ctx.createOscillator()), g = ctx.createGain();
    osc.frequency.setValueAtTime(freq, t0);
    if (slideTo) osc.frequency.exponentialRampToValueAtTime(slideTo, t0 + dur);
    osc.type = "sine";
    g.gain.setValueAtTime(0.0001, t0);
    g.gain.exponentialRampToValueAtTime(gain || 0.12, t0 + 0.015);
    g.gain.setValueAtTime(gain || 0.12, t0 + Math.max(0.02, dur - 0.03));
    g.gain.exponentialRampToValueAtTime(0.0001, t0 + dur);
    osc.connect(g); g.connect(state.master);
    osc.start(t0); osc.stop(t0 + dur + 0.05);
  }
  function dual(f1, f2, at, dur, gain) {
    tone(f1, at, dur, gain); tone(f2, at, dur, gain);
  }
  // scrambled-data noise: bandpassed white noise whose filter sweeps
  // and whose amplitude wobbles — the sound of modems agreeing on a
  // constellation. bursts only; there is no hiss bed anymore.
  function noiseBurst(at, dur, level, fFrom, fTo) {
    var ctx = audio(); if (!ctx || state.muted || !state.noiseBuf) return;
    var t0 = ctx.currentTime + at;
    var src = track(ctx.createBufferSource());
    src.buffer = state.noiseBuf; src.loop = true;
    var filter = ctx.createBiquadFilter();
    filter.type = "bandpass"; filter.Q.value = 0.55;
    filter.frequency.setValueAtTime(fFrom, t0);
    filter.frequency.exponentialRampToValueAtTime(fTo, t0 + dur);
    var g = ctx.createGain();
    g.gain.setValueAtTime(0.0001, t0);
    g.gain.exponentialRampToValueAtTime(level, t0 + 0.03);
    var steps = Math.max(2, Math.floor(dur / 0.09));
    for (var i = 1; i < steps; i++) {
      g.gain.linearRampToValueAtTime(
        level * (0.55 + Math.random() * 0.45), t0 + (dur * i) / steps);
    }
    g.gain.exponentialRampToValueAtTime(0.0001, t0 + dur);
    src.connect(filter); filter.connect(g); g.connect(state.master);
    src.start(t0); src.stop(t0 + dur + 0.05);
  }
  // training warble: dual tones zig-zagging against each other while
  // the equalizer converges. also the era-leak renegotiation sound.
  function warble(at, dur) {
    var steps = Math.max(3, Math.round(dur / 0.14));
    for (var i = 0; i < steps; i++) {
      var t = at + (dur * i) / steps, d = dur / steps + 0.02;
      tone(i % 2 ? 2250 : 1200, t, d, 0.10, i % 2 ? 1200 : 2250);
      tone(i % 2 ? 1200 : 2250, t, d, 0.07, i % 2 ? 2250 : 1200);
    }
  }
  var DTMF = { "1": [697, 1209], "2": [697, 1336], "3": [697, 1477],
               "4": [770, 1209], "5": [770, 1336], "6": [770, 1477],
               "7": [852, 1209], "8": [852, 1336], "9": [852, 1477],
               "0": [941, 1336] };
  // the handshake, as a sequence with a story: dial tone, dtmf,
  // ringback, answer tone with phase reversals, v.8 chirps, line
  // probing, training warble, scrambled data, settle. ~7.9s total,
  // then quiet. status line narrates each phase in-fiction.
  function handshake() {
    if (state.muted) return;
    stopModem();
    state.dialing = true;
    var phases = [
      [0, "dial tone..."], [750, "dialing 555-0147..."],
      [1900, "ringing..."], [3050, "answer tone. carrier found."],
      [4100, "negotiating (v.8)..."], [4750, "probing the line..."],
      [5450, "training..."], [6300, "scrambling data..."],
      [7900, null]
    ];
    phases.forEach(function (ph) {
      state.phaseTimers.push(setTimeout(function () {
        if (!state.dialing) return;
        if (ph[1]) say(ph[1]);
        else {
          state.dialing = false;
          if (state.fork) say("connected. welcome to aohell. " +
                              "you've got hallucination.");
        }
      }, ph[0]));
    });
    dual(350, 440, 0, 0.65, 0.09);                       // dial tone
    "5550147".split("").forEach(function (d, i) {          // dtmf
      dual(DTMF[d][0], DTMF[d][1], 0.78 + i * 0.15, 0.09, 0.13);
    });
    dual(440, 480, 1.95, 1.0, 0.08);                      // ringback
    // answer tone 2100hz with phase reversals (gain sign flips)
    (function () {
      var ctx = audio(); if (!ctx) return;
      var t0 = ctx.currentTime + 3.1;
      var osc = track(ctx.createOscillator()), g = ctx.createGain();
      osc.frequency.setValueAtTime(2100, t0); osc.type = "sine";
      g.gain.setValueAtTime(0.11, t0);
      [0.45, 0.9].forEach(function (off, i) {
        g.gain.setValueAtTime(i % 2 ? 0.11 : -0.11, t0 + off);
      });
      g.gain.setValueAtTime(0.0001, t0 + 1.0);
      osc.connect(g); g.connect(state.master);
      osc.start(t0); osc.stop(t0 + 1.05);
    })();
    // v.8/v.8bis chirps: short dual-tone calls and responses
    [[1375, 2002], [980, 1180], [1375, 2002], [1650, 2100]]
      .forEach(function (pair, i) {
        dual(pair[0], pair[1], 4.2 + i * 0.16, 0.11, 0.09);
      });
    // line probing: single tones stepping across the band
    [150, 450, 900, 1350, 1800, 2250, 2700, 3150, 3600]
      .forEach(function (f, i) { tone(f, 4.85 + i * 0.07, 0.06, 0.07); });
    warble(5.55, 0.85);                                  // training
    noiseBurst(6.45, 0.55, 0.15, 900, 2400);              // scrambled
    noiseBurst(7.05, 0.4, 0.12, 2400, 1100);              // data
    warble(7.5, 0.3);                                     // settle
    noiseBurst(7.82, 0.12, 0.07, 1500, 1800);
  }
  // short data burst when bytes actually move; silence between.
  function dataBurst(bytes) {
    if (state.muted || state.dialing) return;
    var level = Math.min(0.13, 0.05 + (bytes || 0) / 60000);
    var dur = Math.min(0.4, 0.12 + (bytes || 0) / 40000);
    noiseBurst(0, dur, level, 900 + Math.random() * 600,
               1600 + Math.random() * 900);
  }
  function renegotiate() {  // era leak: connection re-syncs to another year
    if (state.muted) return;
    warble(0, 0.5);
    noiseBurst(0.55, 0.3, 0.11, 1100, 2200);
  }

  // -- navigation ------------------------------------------------------
  function show(url, push) {
    $("welcome").hidden = true;
    page.hidden = false;
    state.loading = true;
    say("requesting " + url.replace(/^\/f\/[^/]+\/[^/]+/, "") + " ...");
    // long generation: occasional retrain warble, not a hiss bed.
    clearInterval(state.retrainTimer);
    state.retrainTimer = setInterval(function () {
      if (!state.loading) { clearInterval(state.retrainTimer); return; }
      warble(0, 0.45);
      noiseBurst(0.5, 0.25, 0.09, 1000, 2000);
    }, 9000);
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
    audio(); handshake();  // narrates its own phases on the status line
    state.bps = null;
    $("connstate").textContent = "connecting...";
    fetch("/_aohell/connect", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ target: target, era: $("era").value })
    }).then(function (r) { return r.json(); }).then(function (data) {
      if (data.error) {
        stopModem();
        say(data.error); $("connstate").textContent = "no carrier";
        return;
      }
      state.fork = data.fork;
      state.connectedAt = Date.now();
      state.bps = 44000 + Math.floor(Math.random() * 12000);
      renderConnstate();
      if (!state.dialing) say("welcome to aohell. you've got hallucination.");
      clearInterval(state.timer);
      state.timer = setInterval(function () {
        var s = Math.floor((Date.now() - state.connectedAt) / 1000);
        $("timer").textContent = Math.floor(s / 60) + ":" +
          ("0" + (s % 60)).slice(-2);
      }, 1000);
      postBaud();
      show(data.url);
    }).catch(function () {
      stopModem();
      say("no carrier. please try your call again later.");
      $("connstate").textContent = "no carrier";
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
    page.src = "about:blank"; state.loading = false;
    clearInterval(state.retrainTimer);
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
        clearInterval(state.retrainTimer);
        dataBurst(6000);  // final burst, then silence
        if (d.bytes) $("bytes").textContent =
          d.bytes.toLocaleString("en-US") + " bytes";
        say("done. " + (d.title || "untitled") +
            " — canonized. revisiting returns exactly this.");
      }
    } else if (d.kind === "navigating") {
      say("requesting " + d.href + " ...");
      dataBurst(3000);
    } else if (d.kind === "progress") {
      dataBurst(d.delta || 0);  // bytes moved; burst, then silence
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
