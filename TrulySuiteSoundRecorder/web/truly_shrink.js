// A recording made smaller in the browser (the user asked, 2026-12-02: the
// web version's "Download and shrink", done with the browser's own audio
// encoder so nothing extra is downloaded).
//
//   window.trulyCanShrinkAudio()            -> true where this works
//   window.trulyShrinkAudio(bytes, bitsPerSecond)
//       -> Promise<Uint8Array>: the sound as Opus in a WebM file, at about
//          bitsPerSecond.
//
// How: the browser decodes the recording (Web Audio's decodeAudioData, which
// reads whatever the browser itself recorded: AAC in MP4, Opus in WebM or
// Ogg), WebCodecs' AudioEncoder makes Opus of it, and the WebM file is
// written here (a small Matroska writer: header, one audio track, clusters
// of about five seconds, and an index so a player can jump about).
//
// The whole recording is held decoded in memory while this runs, at 16, 24
// or 48 thousand samples a second (the fewer the bits, the fewer samples),
// so a very long recording can be more than a browser tab will hold; the
// promise then rejects and nothing is saved.
(function () {
  'use strict';

  window.trulyCanShrinkAudio = function () {
    return typeof window.AudioEncoder === 'function' &&
      typeof window.AudioData === 'function' &&
      !!(window.OfflineAudioContext || window.webkitOfflineAudioContext);
  };

  // ------------------------------------------------------------- Matroska
  function concat(parts) {
    var total = 0, i;
    for (i = 0; i < parts.length; i++) total += parts[i].length;
    var out = new Uint8Array(total), at = 0;
    for (i = 0; i < parts.length; i++) { out.set(parts[i], at); at += parts[i].length; }
    return out;
  }

  // An element's size, in as few bytes as hold it.
  function sizeOf(n) {
    if (n < 0x7f) return [0x80 | n];
    if (n < 0x3fff) return [0x40 | (n >> 8), n & 0xff];
    if (n < 0x1fffff) return [0x20 | (n >> 16), (n >> 8) & 0xff, n & 0xff];
    if (n < 0x0fffffff) return [0x10 | (n >>> 24), (n >> 16) & 0xff, (n >> 8) & 0xff, n & 0xff];
    var hi = Math.floor(n / 4294967296), lo = n >>> 0;
    return [0x01, (hi >> 16) & 0xff, (hi >> 8) & 0xff, hi & 0xff,
      (lo >>> 24) & 0xff, (lo >>> 16) & 0xff, (lo >>> 8) & 0xff, lo & 0xff];
  }

  function el(id, payload) {
    var body = payload instanceof Uint8Array ? payload : concat(payload);
    return concat([new Uint8Array(id), new Uint8Array(sizeOf(body.length)), body]);
  }

  // A whole number, big-endian, in as few bytes as hold it (or exactly
  // [bytes] of them).
  function uint(n, bytes) {
    var out = [];
    var left = n;
    do { out.unshift(left % 256); left = Math.floor(left / 256); } while (left > 0);
    while (bytes && out.length < bytes) out.unshift(0);
    return new Uint8Array(out);
  }

  function float64(x) {
    var b = new ArrayBuffer(8);
    new DataView(b).setFloat64(0, x, false);
    return new Uint8Array(b);
  }

  function text(s) {
    var out = new Uint8Array(s.length);
    for (var i = 0; i < s.length; i++) out[i] = s.charCodeAt(i) & 0x7f;
    return out;
  }

  // The Opus track's "OpusHead", when the encoder gave none.
  function opusHead(channels, rate, preSkip) {
    var b = new Uint8Array(19), v = new DataView(b.buffer);
    b.set(text('OpusHead'), 0);
    b[8] = 1;
    b[9] = channels;
    v.setUint16(10, preSkip, true);
    v.setUint32(12, rate, true);
    v.setUint16(16, 0, true);
    b[18] = 0;
    return b;
  }

  // [frames]: {data: Uint8Array, ms: number}, in order. [lengthMs] is the
  // sound's length.
  function webm(frames, head, rate, channels, lengthMs) {
    var preSkip = head.length >= 12 ? new DataView(head.buffer, head.byteOffset).getUint16(10, true) : 0;
    var ebml = el([0x1A, 0x45, 0xDF, 0xA3], [
      el([0x42, 0x86], uint(1)), el([0x42, 0xF7], uint(1)),
      el([0x42, 0xF2], uint(4)), el([0x42, 0xF3], uint(8)),
      el([0x42, 0x82], text('webm')),
      el([0x42, 0x87], uint(4)), el([0x42, 0x85], uint(2))
    ]);
    var info = el([0x15, 0x49, 0xA9, 0x66], [
      el([0x2A, 0xD7, 0xB1], uint(1000000)),
      el([0x4D, 0x80], text('Truly Suite')),
      el([0x57, 0x41], text('Truly Suite')),
      el([0x44, 0x89], float64(lengthMs))
    ]);
    var tracks = el([0x16, 0x54, 0xAE, 0x6B], [
      el([0xAE], [
        el([0xD7], uint(1)),
        el([0x73, 0xC5], uint(1)),
        el([0x9C], uint(0)),
        el([0x86], text('A_OPUS')),
        el([0x56, 0xAA], uint(Math.round(preSkip / 48000 * 1e9))),
        el([0x56, 0xBB], uint(80000000)),
        el([0x83], uint(2)),
        el([0xE1], [el([0xB5], float64(rate)), el([0x9F], uint(channels))]),
        el([0x63, 0xA2], head)
      ])
    ]);

    // Clusters of about five seconds: a frame's time within its cluster
    // has to fit sixteen bits.
    var clusters = [], starts = [], blocks = null, clusterMs = 0;
    function close() {
      if (!blocks) return;
      clusters.push(el([0x1F, 0x43, 0xB6, 0x75], [el([0xE7], uint(clusterMs))].concat(blocks)));
      starts.push(clusterMs);
      blocks = null;
    }
    for (var i = 0; i < frames.length; i++) {
      var f = frames[i];
      if (!blocks || f.ms - clusterMs >= 5000) { close(); blocks = []; clusterMs = f.ms; }
      var rel = f.ms - clusterMs;
      var headBytes = new Uint8Array([0x81, (rel >> 8) & 0xff, rel & 0xff, 0x80]);
      blocks.push(el([0xA3], [headBytes, f.data]));
    }
    close();

    // The index at the end, found through the SeekHead at the start, whose
    // own length never changes (every place in it is eight bytes).
    function seekHead(infoAt, tracksAt, cuesAt) {
      function seek(id, at) {
        return el([0x4D, 0xBB], [el([0x53, 0xAB], new Uint8Array(id)), el([0x53, 0xAC], uint(at, 8))]);
      }
      return el([0x11, 0x4D, 0x9B, 0x74], [
        seek([0x15, 0x49, 0xA9, 0x66], infoAt),
        seek([0x16, 0x54, 0xAE, 0x6B], tracksAt),
        seek([0x1C, 0x53, 0xBB, 0x6B], cuesAt)
      ]);
    }
    var headLength = seekHead(0, 0, 0).length;
    var infoAt = headLength, tracksAt = infoAt + info.length;
    var at = tracksAt + tracks.length;
    var points = [];
    for (var c = 0; c < clusters.length; c++) {
      points.push(el([0xBB], [
        el([0xB3], uint(starts[c])),
        el([0xB7], [el([0xF7], uint(1)), el([0xF1], uint(at, 8))])
      ]));
      at += clusters[c].length;
    }
    var cues = el([0x1C, 0x53, 0xBB, 0x6B], points);
    var segment = el([0x18, 0x53, 0x80, 0x67],
      [seekHead(infoAt, tracksAt, at), info, tracks].concat(clusters, [cues]));
    return concat([ebml, segment]);
  }

  // --------------------------------------------------------------- shrink
  function pause() { return new Promise(function (r) { setTimeout(r, 0); }); }

  async function decode(buffer, rate) {
    var Ctx = window.OfflineAudioContext || window.webkitOfflineAudioContext;
    var ctx = new Ctx(1, 1, rate);
    // The promise form, and the older callback form (Safari).
    return await new Promise(function (resolve, reject) {
      var p = ctx.decodeAudioData(buffer, resolve, reject);
      if (p && typeof p.then === 'function') p.then(resolve, reject);
    });
  }

  window.trulyShrinkAudio = async function (bytes, bitsPerSecond) {
    if (!window.trulyCanShrinkAudio()) throw new Error('This browser cannot do it.');
    // The fewer the bits, the fewer samples a second are kept to spend
    // them on (Opus takes 16, 24 or 48 thousand).
    var rate = bitsPerSecond < 20000 ? 16000 : bitsPerSecond < 40000 ? 24000 : 48000;
    var source = bytes.buffer.slice(bytes.byteOffset, bytes.byteOffset + bytes.byteLength);
    var audio;
    try {
      audio = await decode(source.slice(0), rate);
    } catch (e) {
      // A browser that makes no context at that rate: at 48 thousand.
      rate = 48000;
      audio = await decode(source, rate);
    }
    var total = audio.length;
    var from = [];
    for (var ch = 0; ch < audio.numberOfChannels; ch++) from.push(audio.getChannelData(ch));
    // One channel below 96 kb/s, as the phone's version does.
    var channels = (bitsPerSecond < 96000 || from.length < 2) ? 1 : 2;

    var config = { codec: 'opus', sampleRate: rate, numberOfChannels: channels, bitrate: bitsPerSecond };
    // Longer frames at the lowest rates: less of the file is wrapping.
    if (bitsPerSecond < 40000) {
      var longer = Object.assign({}, config, { opus: { frameDuration: 60000 } });
      try {
        if ((await AudioEncoder.isConfigSupported(longer)).supported) config = longer;
      } catch (e) { /* the usual 20 ms frames then */ }
    }
    if (!(await AudioEncoder.isConfigSupported(config)).supported) {
      throw new Error('This browser cannot make Opus at that quality.');
    }

    var frames = [], head = null, failed = null;
    var encoder = new AudioEncoder({
      output: function (chunk, meta) {
        var data = new Uint8Array(chunk.byteLength);
        chunk.copyTo(data);
        frames.push({ data: data, ms: Math.max(0, Math.round(chunk.timestamp / 1000)) });
        var d = meta && meta.decoderConfig && meta.decoderConfig.description;
        if (d && !head) {
          head = d instanceof ArrayBuffer ? new Uint8Array(d.slice(0))
            : new Uint8Array(d.buffer.slice(d.byteOffset, d.byteOffset + d.byteLength));
        }
      },
      error: function (e) { failed = e; }
    });
    encoder.configure(config);

    // A second of sound at a time.
    for (var at = 0; at < total && !failed; at += rate) {
      var count = Math.min(rate, total - at);
      var data = new Float32Array(count * channels);
      if (channels === 1) {
        for (var c = 0; c < from.length; c++) {
          var part = from[c];
          for (var i = 0; i < count; i++) data[i] += part[at + i];
        }
        if (from.length > 1) for (var j = 0; j < count; j++) data[j] /= from.length;
      } else {
        data.set(from[0].subarray(at, at + count), 0);
        data.set(from[1].subarray(at, at + count), count);
      }
      var piece = new AudioData({
        format: 'f32-planar', sampleRate: rate, numberOfFrames: count,
        numberOfChannels: channels, timestamp: Math.round(at / rate * 1e6), data: data
      });
      encoder.encode(piece);
      piece.close();
      // The page stays alive, and the encoder is never fed faster than it
      // works.
      if (encoder.encodeQueueSize > 10) {
        while (encoder.encodeQueueSize > 2 && !failed) await pause();
      } else if ((at / rate) % 20 === 0) {
        await pause();
      }
    }
    if (!failed) await encoder.flush();
    try { encoder.close(); } catch (e) { /* closed by its error */ }
    if (failed) throw failed;
    if (!frames.length) throw new Error('Nothing came out of the encoder.');
    if (!head || head.length < 19) head = opusHead(channels, rate, 312);
    return webm(frames, head, rate, channels, total / rate * 1000);
  };
})();
