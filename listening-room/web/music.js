// A version's grid (bars, beats, sections) and the player. Positions are in sixteenths from the start (pos16), at one
// tempo; the audio has no offset, so seconds = pos16 * 60 / bpm / 4.

export class Score {
  constructor(n) {
    this.n = n
    this.bpm = n.bpm
    this.bars = n.bars
    this.beat16 = n.grid.beat16 || 16 / (n.grid.beats || 4)
    this.sub = n.grid.sub || 4
    this.sections = n.sections.map(([start, name], i, all) => ({ start, name, end: i + 1 < all.length ? all[i + 1][0] : Infinity }))
    this.end16 = this.toPos(n.duration)
    this.tracks = n.tracks
    for (const t of this.tracks) t.maxDur = t.events.reduce((m, e) => Math.max(m, e[1]), 0)
    const r = n.rows
    this.top = r.hi + 1
    this.bottom = r.bottom
  }
  toSec(p) { return p * 60 / this.bpm / 4 }
  toPos(s) { return s * this.bpm * 4 / 60 }
  barIndex(p) {
    const b = this.bars
    let lo = 0, hi = b.length - 1
    while (lo < hi) { const mid = (lo + hi + 1) >> 1; if (b[mid][0] <= p + 1e-6) lo = mid; else hi = mid - 1 }
    return lo
  }
  // { bar (from 1), beat (from 1), frac (0-1 into the beat) }
  where(p) {
    const i = this.barIndex(p)
    const into = Math.max(0, p - this.bars[i][0])
    let beat = Math.floor(into / this.beat16 + 1e-6)
    let frac = (into - beat * this.beat16) / this.beat16
    if (frac > 0.996) { beat++; frac = 0 }
    return { bar: i + 1, beat: beat + 1, frac }
  }
  section(p) {
    let s = this.sections[0]
    for (const x of this.sections) if (x.start <= p + 1e-6) s = x
    return s
  }
  beatsIn(i) { return Math.round(this.bars[i][1] / this.beat16) }
  // the nearest beat line to p
  snapBeat(p) {
    const i = this.barIndex(p)
    const [start, len] = this.bars[i]
    const k = Math.round((p - start) / this.beat16)
    return Math.min(start + len, start + k * this.beat16)
  }
  // words for places, as the app shows them
  at(p) { const w = this.where(p); return `bar ${w.bar}, beat ${w.beat}` }
  // a passage, its last beat included: "bars 21–24", "bar 61, beats 1–2", "bar 3 beat 4 – bar 5 beat 1"
  span(a, b) {
    const ia = this.barIndex(a), ib = this.barIndex(b - 1e-3)
    const onA = Math.abs(this.bars[ia][0] - a) < 1e-3, onB = Math.abs(this.bars[ib][0] + this.bars[ib][1] - b) < 1e-3
    if (onA && onB) return ia === ib ? `bar ${ia + 1}` : `bars ${ia + 1}–${ib + 1}`
    const wa = this.where(a), wb = this.where(b - 1e-3)
    if (wa.bar === wb.bar) return wa.beat === wb.beat ? `bar ${wa.bar}, beat ${wa.beat}` : `bar ${wa.bar}, beats ${wa.beat}–${wb.beat}`
    return `bar ${wa.bar} beat ${wa.beat} – bar ${wb.bar} beat ${wb.beat}`
  }
}

const NAMES = ['C', 'C♯', 'D', 'D♯', 'E', 'F', 'F♯', 'G', 'G♯', 'A', 'A♯', 'B']
export const noteName = m => { m = Math.round(m); return NAMES[((m % 12) + 12) % 12] + (Math.floor(m / 12) - 1) }

// One AudioBuffer playing through a fresh source node per start. heard() is the position reaching the ears now
// (the output's own latency taken off, Bluetooth included where the browser knows it), which is what the picture and
// the marks follow.
export class Player {
  constructor() {
    this.ctx = new (window.AudioContext || window.webkitAudioContext)({ latencyHint: 'interactive' })
    this.buf = null
    this.src = null
    this.playing = false
    this.offset = 0        // seconds into the buffer at startedAt
    this.startedAt = 0     // context time the current source started
    this.loop = null       // [a, b] seconds
    this.onend = null
    this.cache = new Map()
  }
  async load(url) {
    if (this.cache.has(url)) { const b = this.cache.get(url); this.cache.delete(url); this.cache.set(url, b); return b }
    const data = await (await fetch(url)).arrayBuffer()
    const buf = await this.ctx.decodeAudioData(data)
    this.cache.set(url, buf)
    // about 45 MB each, decoded: two is enough to switch back and forth between versions
    while (this.cache.size > 2) this.cache.delete(this.cache.keys().next().value)
    return buf
  }
  use(buf, at = 0) {
    const was = this.playing
    this.stop()
    this.buf = buf
    this.offset = Math.min(at, buf.duration)
    if (was) this.play()
  }
  get duration() { return this.buf ? this.buf.duration : 0 }
  wrap(t) {
    if (this.loop && this.playing) {
      const [a, b] = this.loop
      if (t >= b) t = a + ((t - a) % (b - a))
    }
    return Math.min(t, this.duration)
  }
  // where the source is reading now
  now() { return this.playing ? this.wrap(this.offset + this.ctx.currentTime - this.startedAt) : this.offset }
  heard() {
    if (!this.playing) return this.offset
    let ct = null
    if (this.ctx.getOutputTimestamp) {
      const ts = this.ctx.getOutputTimestamp()
      if (ts.contextTime > 0 && ts.performanceTime > 0) ct = ts.contextTime + (performance.now() - ts.performanceTime) / 1000
    }
    if (ct == null) ct = this.ctx.currentTime - (this.ctx.outputLatency || 0) - (this.ctx.baseLatency || 0)
    return this.wrap(Math.max(this.offset, this.offset + ct - this.startedAt))
  }
  play(from) {
    if (!this.buf) return
    if (from != null) this.offset = from
    if (this.offset >= this.duration - 0.05) this.offset = 0
    if (this.loop && (this.offset < this.loop[0] || this.offset >= this.loop[1])) this.offset = this.loop[0]
    this.stop(true)
    this.ctx.resume()
    const s = this.ctx.createBufferSource()
    s.buffer = this.buf
    s.connect(this.ctx.destination)
    if (this.loop) { s.loop = true; s.loopStart = this.loop[0]; s.loopEnd = this.loop[1] }
    s.onended = () => { if (this.src === s) { this.src = null; this.playing = false; this.offset = this.duration; this.onend && this.onend() } }
    this.startedAt = this.ctx.currentTime
    s.start(0, this.offset)
    this.src = s
    this.playing = true
  }
  stop(keep) {
    if (this.src) {
      if (!keep) this.offset = this.now()
      const s = this.src
      this.src = null
      try { s.stop() } catch {}
      s.disconnect()
    }
    this.playing = false
  }
  pause() { if (this.playing) { this.offset = this.heard(); this.stop(true) } }
  seek(t) {
    t = Math.max(0, Math.min(t, this.duration))
    if (this.playing) { this.offset = t; this.play() } else this.offset = t
  }
  setLoop(range) {
    const same = (range && this.loop && range[0] === this.loop[0] && range[1] === this.loop[1]) || (!range && !this.loop)
    if (same) return
    const t = this.now()
    this.loop = range
    if (this.playing) {
      // carry on from where it is if that's inside the new loop, else from the loop's start
      this.offset = range && (t < range[0] || t >= range[1]) ? range[0] : t
      this.play()
    }
  }
}
