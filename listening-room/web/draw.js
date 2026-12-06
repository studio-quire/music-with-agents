// Drawing the field (the piece's notes on a pitch-by-time plane), its ruler, the marks over it, and
// the overview strip; and finding what's under a point. Time is in sixteenths (pos16), heights in rows (a MIDI
// pitch, or a drum lane's row below the pitched area).

export const HAND = [255, 79, 134], HAND_SOFT = [255, 154, 184]
export const OTHER = [255, 161, 51], OTHER_SOFT = [255, 192, 114]
export const ACCENT = [43, 138, 255]
const rgba = (c, a) => `rgba(${c[0] | 0},${c[1] | 0},${c[2] | 0},${a})`
const FONT = '"Geist", system-ui, sans-serif'

export function layout(S, W, H, dockTop) {
  const narrow = W < 860
  const rulerTop = narrow ? 60 : 62, rulerH = 34
  const fieldTop = rulerTop + rulerH + 10, fieldBottom = Math.max(fieldTop + 120, dockTop - 12)
  const sc = S.score
  const ppu = (fieldBottom - fieldTop) / (sc.top - sc.bottom)
  return {
    W, H, narrow, rulerTop, rulerH, fieldTop, fieldBottom, ppu,
    headX: Math.round(W * (narrow ? 0.28 : 0.3)),
    hs: Math.max(0.8, Math.min(2.2, ppu / 7.5)),
    X: p => (p - S.x0) * S.pps,
    P: x => S.x0 + x / S.pps,
    Y: u => fieldBottom - (u - sc.bottom) * ppu,
    U: y => sc.bottom + (fieldBottom - y) / ppu,
  }
}

// readable when paused (this is for studying), with what sounds now standing out by its light
const AHEAD = 0.62, PAST = 0.78
function lum(e, now) {
  if (e[0] > now) return AHEAD
  const end = e[0] + e[1]
  if (now < end) return 1
  return PAST + (1 - PAST) * Math.exp(-(now - end) / 6)
}

// first index whose start is >= p - back
function from(events, p) {
  let lo = 0, hi = events.length
  while (lo < hi) { const m = (lo + hi) >> 1; if (events[m][0] < p) lo = m + 1; else hi = m }
  return lo
}

let glow = null
export function drawField(ctx, S, L, now) {
  const { W, H, X, Y } = L
  const sc = S.score
  const p0 = S.x0, p1 = S.x0 + W / S.pps

  // the night
  const g = ctx.createLinearGradient(0, 0, 0, H)
  g.addColorStop(0, '#04060f'); g.addColorStop(0.55, '#0a0f22'); g.addColorStop(1, '#121a33')
  ctx.fillStyle = g
  ctx.fillRect(0, 0, W, H)

  // pitch guides: every C, faint, labelled at the left
  ctx.font = `500 10.5px ${FONT}`
  ctx.textBaseline = 'middle'
  for (let m = Math.ceil(sc.n.rows.lo / 12) * 12; m <= sc.n.rows.hi; m += 12) {
    const y = Math.round(Y(m)) + 0.5
    ctx.fillStyle = 'rgba(255,255,255,0.035)'
    ctx.fillRect(0, y, W, 1)
    ctx.fillStyle = 'rgba(200,210,235,0.32)'
    ctx.fillText('C' + (m / 12 - 1), 6, y - 7)
  }

  // bars and beats
  const bi0 = sc.barIndex(Math.max(0, p0)), bpx = sc.beat16 * S.pps
  for (let i = bi0; i < sc.bars.length; i++) {
    const [start, len] = sc.bars[i]
    if (start > p1) break
    const x = Math.round(X(start)) + 0.5
    ctx.fillStyle = 'rgba(255,255,255,0.07)'
    ctx.fillRect(x, L.fieldTop - 6, 1, L.fieldBottom - L.fieldTop + 6)
    if (bpx >= 14) {
      ctx.fillStyle = 'rgba(255,255,255,0.03)'
      for (let b = sc.beat16; b < len - 1e-6; b += sc.beat16) ctx.fillRect(Math.round(X(start + b)), L.fieldTop, 1, L.fieldBottom - L.fieldTop)
    }
  }
  for (const s of sc.sections) {
    if (s.start < p0 - 1 || s.start > p1) continue
    const x = Math.round(X(s.start)) + 0.5
    ctx.fillStyle = 'rgba(190,205,240,0.2)'
    ctx.fillRect(x, L.rulerTop, 1, L.fieldBottom - L.rulerTop)
  }

  // the picked passage, under the notes
  if (S.range) {
    const [a, b] = S.range
    const xa = X(a), xb = X(b)
    if (xb > 0 && xa < W) {
      const c = S.loopOn ? ACCENT : [200, 210, 235]
      ctx.fillStyle = rgba(c, 0.07)
      ctx.fillRect(xa, L.rulerTop, xb - xa, L.fieldBottom - L.rulerTop)
      ctx.fillStyle = rgba(c, 0.55)
      ctx.fillRect(Math.round(xa), L.rulerTop, 1.5, L.fieldBottom - L.rulerTop)
      ctx.fillRect(Math.round(xb) - 1.5, L.rulerTop, 1.5, L.fieldBottom - L.rulerTop)
    }
  }

  // drum lane names
  ctx.font = `500 10px ${FONT}`
  for (const t of sc.tracks) {
    if (t.kind !== 'drum' || S.hidden.has(t.name)) continue
    ctx.fillStyle = 'rgba(200,210,235,0.3)'
    ctx.fillText(t.label, 6, Y(t.u))
  }

  // notes
  const scale = Math.max(0.8, Math.min(2.2, S.pps / 10))
  if (!glow) glow = document.createElement('canvas')
  const gw = Math.ceil(W / 4), gh = Math.ceil(H / 4)
  if (glow.width !== gw || glow.height !== gh) { glow.width = gw; glow.height = gh }
  const gx = glow.getContext('2d')
  gx.setTransform(1, 0, 0, 1, 0, 0)
  gx.clearRect(0, 0, gw, gh)
  gx.setTransform(0.25, 0, 0, 0.25, 0, 0)
  const lit = []
  for (const t of sc.tracks) {
    if (t.kind !== 'pitched' || S.hidden.has(t.name)) continue
    const [r, gg, b] = t.colour
    const h = t.h * L.hs
    const ev = t.events
    for (let i = from(ev, p0 - t.maxDur - 1); i < ev.length; i++) {
      const e = ev[i]
      if (e[0] > p1) break
      if (e[0] + e[1] < p0) continue
      const k = (0.3 + 0.7 * t.level) * (0.6 + 0.4 * e[3]) * lum(e, now)
      const x = X(e[0]), w = Math.max(3, e[1] * S.pps - 1.5), y = Y(e[2])
      ctx.fillStyle = `rgb(${r * k | 0},${gg * k | 0},${b * k | 0})`
      ctx.beginPath()
      ctx.roundRect(x, y - h / 2, w, h, h / 2)
      ctx.fill()
      if (e[0] <= now && now < e[0] + e[1] + 1.5) lit.push([t, e, x, y, w, h])
    }
  }
  // drums as dots, effects as soft shapes
  for (const t of sc.tracks) {
    if (t.kind === 'pitched' || S.hidden.has(t.name)) continue
    const [r, gg, b] = t.colour
    const y = Y(t.u)
    const ev = t.events
    for (let i = from(ev, p0 - (t.kind === 'effect' ? t.maxDur : 1) - 1); i < ev.length; i++) {
      const e = ev[i]
      if (e[0] > p1) break
      const x = X(e[0])
      const since = now - e[0]
      if (t.kind === 'drum') {
        const hit = since >= 0 && since < 2.5
        const k = (0.4 + 0.6 * e[3]) * (since < 0 ? 0.55 : hit ? 1 : 0.75)
        const rad = Math.max(1.4, t.r * L.hs * 0.55 * Math.min(1.4, scale)) * (hit ? 1.5 : 1)
        ctx.fillStyle = `rgb(${r * k | 0},${gg * k | 0},${b * k | 0})`
        ctx.beginPath(); ctx.arc(x, y, rad, 0, 7); ctx.fill()
        if (hit) lit.push([t, e, x - rad, y, rad * 2, rad * 2])
      } else {
        const w = Math.max(6, e[1] * S.pps), hh = 5 * L.hs
        const k = since < 0 ? 0.35 : since < e[1] ? 0.8 : 0.45
        ctx.fillStyle = `rgba(${r},${gg},${b},${k * 0.6})`
        ctx.beginPath()
        if (t.inst === 'riser') { ctx.moveTo(x, y + hh / 2); ctx.lineTo(x + w, y - hh); ctx.lineTo(x + w, y + hh / 2) }
        else if (t.inst === 'impact') { ctx.arc(x, y, hh * 0.8, 0, 7) }
        else { ctx.moveTo(x, y); ctx.quadraticCurveTo(x + w / 2, y - hh * 1.4, x + w, y); ctx.quadraticCurveTo(x + w / 2, y + hh * 1.4, x, y) }
        ctx.fill()
      }
    }
  }
  // the glow of what's sounding: drawn small, blurred, added
  if (lit.length) {
    for (const [t, e, x, y, w, h] of lit) {
      const fresh = Math.max(0, 1 - (now - e[0]) / 3)
      const [r, gg, b] = t.colour
      gx.fillStyle = `rgba(${r},${gg},${b},${0.4 + 0.5 * fresh})`
      gx.beginPath(); gx.roundRect(x - 2, y - h / 2 - 2, w + 4, h + 4, h / 2 + 2); gx.fill()
    }
    ctx.save()
    ctx.globalCompositeOperation = 'lighter'
    ctx.filter = 'blur(3px)'
    ctx.drawImage(glow, 0, 0, W, H)
    ctx.filter = 'none'
    ctx.globalAlpha = 0.3
    ctx.drawImage(glow, 0, 0, W, H)
    ctx.restore()
  }

  drawRuler(ctx, S, L, now)
  drawMarks(ctx, S, L)

  // now
  const hx = X(now)
  if (hx > -4 && hx < W + 4) {
    const gr = ctx.createLinearGradient(hx - 10, 0, hx + 10, 0)
    gr.addColorStop(0, 'rgba(180,205,255,0)'); gr.addColorStop(0.5, 'rgba(180,205,255,0.16)'); gr.addColorStop(1, 'rgba(180,205,255,0)')
    ctx.fillStyle = gr
    ctx.fillRect(hx - 10, L.rulerTop, 20, L.fieldBottom - L.rulerTop)
    ctx.fillStyle = 'rgba(240,246,255,0.9)'
    ctx.fillRect(hx - 0.75, L.rulerTop, 1.5, L.fieldBottom - L.rulerTop)
    ctx.beginPath()
    ctx.moveTo(hx - 6, L.rulerTop); ctx.lineTo(hx + 6, L.rulerTop); ctx.lineTo(hx, L.rulerTop + 8); ctx.closePath()
    ctx.fill()
  }
}

function drawRuler(ctx, S, L) {
  const { W, X } = L
  const sc = S.score
  const p0 = S.x0, p1 = S.x0 + W / S.pps
  const top = L.rulerTop
  ctx.fillStyle = 'rgba(255,255,255,0.045)'
  ctx.fillRect(0, top, W, L.rulerH)
  ctx.fillStyle = 'rgba(255,255,255,0.08)'
  ctx.fillRect(0, top + L.rulerH, W, 1)
  // sections on the upper line, bar numbers on the lower
  ctx.textBaseline = 'alphabetic'
  ctx.font = `600 12.5px ${FONT}`
  for (const s of sc.sections) {
    const xs = X(s.start), xe = Math.min(X(Math.min(s.end, sc.end16)), W)
    if (xe < 0 || xs > W) continue
    const x = Math.max(xs + 5, 6)
    const room = xe - x - 6
    if (room < 14) continue
    ctx.save()
    ctx.beginPath(); ctx.rect(x, top, room, 18); ctx.clip()
    ctx.fillStyle = 'rgba(225,232,250,0.9)'
    ctx.fillText(s.name, x, top + 13.5)
    ctx.restore()
  }
  const step = [1, 2, 4, 8, 16].find(k => 16 * k * S.pps >= 30) || 32
  ctx.font = `500 11px ${FONT}`
  ctx.fillStyle = 'rgba(200,210,235,0.62)'
  for (let i = sc.barIndex(Math.max(0, p0)); i < sc.bars.length; i++) {
    const start = sc.bars[i][0]
    if (start > p1) break
    const x = X(start)
    ctx.fillRect(Math.round(x), top + 20, 1, L.rulerH - 20)
    if (i % step === 0) ctx.fillText(String(i + 1), x + 4, top + 30)
  }
  if (S.range) {
    const [a, b] = S.range
    ctx.fillStyle = rgba(S.loopOn ? ACCENT : [200, 210, 235], 0.5)
    ctx.fillRect(X(a), top + L.rulerH - 4, X(b) - X(a), 4)
  }
}

// ---------------------------------------------------------------- marks

export function visibleMarks(S) {
  return S.marks.filter(m => m.by === 'listener' || S.showOthers)
}

const colourOf = m => m.by === 'listener' ? HAND : OTHER
const softOf = m => m.by === 'listener' ? HAND_SOFT : OTHER_SOFT

function inkBox(place) {
  let a = Infinity, b = -Infinity, lo = Infinity, hi = -Infinity
  for (const s of place.strokes) for (const [x, u] of s) { a = Math.min(a, x); b = Math.max(b, x); lo = Math.min(lo, u); hi = Math.max(hi, u) }
  return { a, b, lo, hi }
}

// where a place sits on screen: a point for labels and link ends
export function anchor(place, L) {
  if (place.type === 'moment') return { x: L.X(place.at), y: place.u != null ? L.Y(place.u) : L.rulerTop + L.rulerH - 6, pos: place.at }
  if (place.type === 'span') return { x: L.X((place.start + place.end) / 2), y: L.rulerTop + L.rulerH - 6, pos: (place.start + place.end) / 2 }
  const bx = inkBox(place)
  return { x: L.X((bx.a + bx.b) / 2), y: L.Y(bx.hi) - 8, pos: (bx.a + bx.b) / 2 }
}

export function placeStart(place) {
  if (place.type === 'moment') return place.at
  if (place.type === 'span') return place.start
  return inkBox(place).a
}

function drawPlace(ctx, S, L, place, c, on, ghost) {
  const { X, Y, W } = L
  const a = on ? 1 : 0.85
  if (place.type === 'moment') {
    const x = X(place.at)
    if (x < -30 || x > W + 30) return
    ctx.fillStyle = rgba(c, on ? 0.6 : 0.32)
    ctx.fillRect(x - 0.5, L.rulerTop, 1, L.fieldBottom - L.rulerTop)
    ctx.fillStyle = rgba(c, a)
    ctx.beginPath(); ctx.arc(x, L.rulerTop + L.rulerH - 7, on ? 6 : 5, 0, 7); ctx.fill()
    if (place.u != null) {
      const y = Y(place.u)
      ctx.lineWidth = on ? 3 : 2.2
      ctx.strokeStyle = 'rgba(0,0,0,0.6)'
      ctx.beginPath(); ctx.arc(x, y, 9, 0, 7); ctx.stroke()
      ctx.strokeStyle = rgba(c, a)
      ctx.lineWidth = on ? 2.4 : 1.8
      if (ghost) ctx.setLineDash([3, 3])
      ctx.beginPath(); ctx.arc(x, y, 9, 0, 7); ctx.stroke()
      ctx.setLineDash([])
    }
  } else if (place.type === 'span') {
    const xa = X(place.start), xb = X(place.end)
    if (xb < 0 || xa > W) return
    ctx.fillStyle = rgba(c, on ? 0.1 : 0.05)
    ctx.fillRect(xa, L.fieldTop - 6, xb - xa, L.fieldBottom - L.fieldTop + 6)
    ctx.fillStyle = rgba(c, a)
    ctx.fillRect(xa, L.rulerTop + L.rulerH - 9, xb - xa, on ? 5 : 4)
    ctx.fillRect(xa, L.rulerTop + L.rulerH - 13, 1.5, 12)
    ctx.fillRect(xb - 1.5, L.rulerTop + L.rulerH - 13, 1.5, 12)
  } else {
    ctx.lineJoin = ctx.lineCap = 'round'
    for (const [w, col] of [[on ? 7 : 5.5, 'rgba(0,0,0,0.55)'], [on ? 3.2 : 2.4, rgba(c, a)]]) {
      ctx.lineWidth = w
      ctx.strokeStyle = col
      for (const s of place.strokes) {
        ctx.beginPath()
        s.forEach(([p, u], i) => i ? ctx.lineTo(X(p), Y(u)) : ctx.moveTo(X(p), Y(u)))
        if (s.length === 1) ctx.lineTo(X(s[0][0]) + 0.1, Y(s[0][1]))
        ctx.stroke()
      }
    }
  }
}

// something being made: a passage dragged along the ruler, a stroke being drawn
export function ghost(ctx, S, L, place) { drawPlace(ctx, S, L, place, HAND, true, true) }

function arc(ctx, A, B) {
  const mx = (A.x + B.x) / 2, lift = Math.min(140, Math.abs(B.x - A.x) * 0.28 + 30)
  const cy = Math.min(A.y, B.y) - lift
  return { mx, cy, path: () => { ctx.beginPath(); ctx.moveTo(A.x, A.y); ctx.quadraticCurveTo(mx, cy, B.x, B.y) } }
}

function arrowHead(ctx, B, from, c) {
  const ang = Math.atan2(B.y - from.y, B.x - from.x)
  ctx.fillStyle = rgba(c, 1)
  ctx.beginPath()
  ctx.moveTo(B.x, B.y)
  ctx.lineTo(B.x - 11 * Math.cos(ang - 0.42), B.y - 11 * Math.sin(ang - 0.42))
  ctx.lineTo(B.x - 11 * Math.cos(ang + 0.42), B.y - 11 * Math.sin(ang + 0.42))
  ctx.closePath(); ctx.fill()
}

// the link's line on screen, and the pills at the edge when an end is off it (kept for hit-testing)
function drawLink(ctx, S, L, m, c, on) {
  const A = anchor(m.ends[0], L), B = anchor(m.ends[1], L)
  const inA = A.x >= -10 && A.x <= L.W + 10, inB = B.x >= -10 && B.x <= L.W + 10
  const hits = []
  ctx.lineCap = 'round'
  if (inA && inB) {
    const { mx, cy, path } = arc(ctx, A, B)
    for (const [w, col] of [[on ? 6 : 5, 'rgba(0,0,0,0.5)'], [on ? 2.6 : 2, rgba(c, 0.95)]]) {
      ctx.lineWidth = w; ctx.strokeStyle = col; ctx.setLineDash([7, 5]); path(); ctx.stroke()
    }
    ctx.setLineDash([])
    // tangent at the end of a quadratic: from the control point
    arrowHead(ctx, B, { x: mx, y: cy }, c)
    hits.push({ type: 'arc', A, B, mx, cy })
    return { hits, label: { x: mx, y: (A.y + B.y) / 2 * 0.5 + cy * 0.5 } }
  }
  if (!inA && !inB) return { hits, label: null }
  // one end here, the other off to one side: the line runs off the edge to a pill naming where it goes
  const here = inA ? A : B, there = inA ? B : A
  const edge = there.x < 0 ? 10 : L.W - 10
  const y = Math.max(L.fieldTop + 16, Math.min(here.y, L.fieldBottom - 16) - 50)
  const sc = S.score
  const w = sc.where(there.pos)
  const text = inA ? `to bar ${w.bar} →` : `from bar ${w.bar}`
  ctx.font = `650 12px ${FONT}`
  const tw = ctx.measureText(text).width + 22
  const px = there.x < 0 ? edge : edge - tw
  ctx.lineWidth = 2; ctx.strokeStyle = rgba(c, 0.9); ctx.setLineDash([7, 5])
  ctx.beginPath(); ctx.moveTo(here.x, here.y); ctx.quadraticCurveTo((here.x + px + tw / 2) / 2, y - 30, there.x < 0 ? px + tw : px, y)
  ctx.stroke(); ctx.setLineDash([])
  if (!inA) arrowHead(ctx, here, { x: (here.x + px) / 2, y: y - 30 }, c)
  ctx.fillStyle = 'rgba(8,10,22,0.86)'
  ctx.beginPath(); ctx.roundRect(px, y - 13, tw, 26, 13); ctx.fill()
  ctx.strokeStyle = rgba(c, 0.8); ctx.lineWidth = 1; ctx.stroke()
  ctx.fillStyle = rgba(softOfC(c), 1); ctx.textBaseline = 'middle'
  ctx.fillText(text, px + 11, y + 0.5)
  hits.push({ type: 'pill', x: px, y: y - 13, w: tw, h: 26, go: there.pos })
  return { hits, label: { x: here.x + (there.x < 0 ? -20 : 20), y: y - 40 } }
}
const softOfC = c => c === HAND ? HAND_SOFT : OTHER_SOFT

let placed = []
function label(ctx, L, x, y, text, c, on) {
  if (!text) return null
  ctx.font = `${on ? 650 : 550} 12.5px ${FONT}`
  const max = on ? 60 : 38
  let t = text.replace(/\s+/g, ' ').trim()
  if (t.length > max) t = t.slice(0, max - 1).trimEnd() + '…'
  const w = ctx.measureText(t).width + 20, h = 24
  let lx = Math.max(6, Math.min(L.W - w - 6, x)), ly = Math.max(L.fieldTop, Math.min(L.fieldBottom - h, y))
  for (let k = 0; k < 6 && placed.some(r => lx < r.x + r.w && lx + w > r.x && ly < r.y + r.h && ly + h > r.y); k++) ly += h + 3
  const r = { x: lx, y: ly, w, h }
  placed.push(r)
  ctx.fillStyle = 'rgba(8,10,22,0.8)'
  ctx.beginPath(); ctx.roundRect(lx, ly, w, h, 12); ctx.fill()
  ctx.strokeStyle = rgba(c, on ? 0.9 : 0.45); ctx.lineWidth = 1; ctx.stroke()
  ctx.fillStyle = rgba(softOfC(c), 1)
  ctx.textBaseline = 'middle'
  ctx.fillText(t, lx + 10, ly + h / 2 + 0.5)
  return r
}

let hitList = []
function drawMarks(ctx, S, L) {
  placed = []
  hitList = []
  const marks = visibleMarks(S)
  // the selected one last, on top
  const order = [...marks.filter(m => m.id !== S.sel), ...marks.filter(m => m.id === S.sel)]
  const labels = []
  for (const m of order) {
    if (m.kind === 'piece') continue
    const c = colourOf(m), on = m.id === S.sel || S.flash.has(m.id)
    if (m.kind === 'link') {
      for (const e of m.ends) drawPlace(ctx, S, L, e, c, on)
      const { hits, label: at } = drawLink(ctx, S, L, m, c, on)
      for (const h of hits) hitList.push({ m, ...h })
      for (const e of m.ends) hitList.push({ m, type: 'place', place: e })
      if (at) labels.push([m, at.x, at.y, c, on])
    } else {
      drawPlace(ctx, S, L, m.place, c, on)
      hitList.push({ m, type: 'place', place: m.place })
      const A = anchor(m.place, L)
      if (A.x > -40 && A.x < L.W + 40) {
        const y = m.place.type === 'ink' ? A.y - 22 : m.place.type === 'span' ? L.fieldTop + 4 : (m.place.u != null ? A.y - 34 : L.fieldTop + 4)
        const x = m.place.type === 'span' ? L.X(m.place.start) + 6 : A.x + (m.place.type === 'moment' ? 8 : -20)
        labels.push([m, x, y, c, on])
      }
    }
  }
  // what's picked but not yet a mark, and a link waiting for its other end
  if (S.pending) drawPlace(ctx, S, L, S.pending, HAND, true, true)
  if (S.link && S.link.from) drawPlace(ctx, S, L, S.link.from, HAND, true, true)
  for (const [m, x, y, c, on] of labels) {
    const r = label(ctx, L, x, y, m.text, c, on)
    if (r) hitList.push({ m, type: 'rect', ...r })
  }
}

function distToPolyline(px, py, pts) {
  let best = Infinity
  for (let i = 0; i < pts.length; i++) {
    const [ax, ay] = pts[i], [bx, by] = pts[Math.min(i + 1, pts.length - 1)]
    const dx = bx - ax, dy = by - ay, l = dx * dx + dy * dy
    const t = l ? Math.max(0, Math.min(1, ((px - ax) * dx + (py - ay) * dy) / l)) : 0
    best = Math.min(best, Math.hypot(px - ax - t * dx, py - ay - t * dy))
  }
  return best
}

// what's under (x, y): { m, go? } or null. Spans are picked by their bar in the ruler, so the field under them
// stays free for drawing and pointing.
export function hitTest(S, L, x, y, inRuler) {
  for (let i = hitList.length - 1; i >= 0; i--) {
    const h = hitList[i]
    if (h.type === 'rect' || h.type === 'pill') {
      if (x >= h.x && x <= h.x + h.w && y >= h.y && y <= h.y + h.h) return { m: h.m, go: h.go }
    } else if (h.type === 'arc') {
      const pts = []
      for (let k = 0; k <= 24; k++) {
        const t = k / 24, a = (1 - t) * (1 - t), b = 2 * t * (1 - t), c = t * t
        pts.push([a * h.A.x + b * h.mx + c * h.B.x, a * h.A.y + b * h.cy + c * h.B.y])
      }
      if (distToPolyline(x, y, pts) < 9) return { m: h.m }
    } else {
      const p = h.place
      if (p.type === 'moment') {
        const px = L.X(p.at)
        if (Math.abs(x - px) < 10 && inRuler) return { m: h.m }
        if (p.u != null && Math.hypot(x - px, y - L.Y(p.u)) < 13) return { m: h.m }
      } else if (p.type === 'span') {
        if (inRuler && x >= L.X(p.start) - 4 && x <= L.X(p.end) + 4 && y > L.rulerTop + L.rulerH - 16) return { m: h.m }
      } else {
        for (const s of p.strokes) if (distToPolyline(x, y, s.map(([q, u]) => [L.X(q), L.Y(u)])) < 10) return { m: h.m }
      }
    }
  }
  return null
}

// the note under (x, y), for the tooltip and for naming what a tap pointed at
export function noteAt(S, L, x, y, slack = 6) {
  const p = L.P(x)
  let best = null, bd = Infinity
  for (const t of S.score.tracks) {
    if (S.hidden.has(t.name)) continue
    const ev = t.events
    for (let i = from(ev, p - t.maxDur - 2); i < ev.length; i++) {
      const e = ev[i]
      if (e[0] > p + 2 / S.pps * 4) break
      const u = t.kind === 'pitched' ? e[2] : t.u
      const x0 = L.X(e[0]), x1 = Math.max(x0 + 6, L.X(e[0] + e[1]))
      if (t.kind !== 'pitched' && Math.abs(x - x0) > 6) continue
      if (t.kind === 'pitched' && (x < x0 - 3 || x > x1 + 3)) continue
      const d = Math.abs(L.Y(u) - y)
      if (d < bd && d <= slack + t.h * L.hs / 2) { bd = d; best = { t, e } }
    }
  }
  return best
}

// ---------------------------------------------------------------- the whole piece, small

export function drawOverview(ctx, S, W, H, now) {
  const sc = S.score
  const end = sc.end16
  const X = p => p / end * W
  ctx.clearRect(0, 0, W, H)
  sc.sections.forEach((s, i) => {
    const xa = X(s.start), xb = X(Math.min(s.end, end))
    ctx.fillStyle = i % 2 ? 'rgba(255,255,255,0.03)' : 'rgba(255,255,255,0.065)'
    ctx.fillRect(xa, 0, xb - xa, H)
    ctx.fillStyle = 'rgba(255,255,255,0.14)'
    ctx.fillRect(Math.round(xa), 0, 1, H)
  })
  // loudness
  const env = sc.n.envelope, step = sc.toPos(env.step)
  ctx.fillStyle = 'rgba(190,205,240,0.2)'
  ctx.beginPath(); ctx.moveTo(0, H)
  env.values.forEach((v, i) => ctx.lineTo(X(i * step), H - 2 - v * (H - 10)))
  ctx.lineTo(X(env.values.length * step), H); ctx.closePath(); ctx.fill()
  ctx.font = `600 11px ${FONT}`
  ctx.textBaseline = 'middle'
  sc.sections.forEach(s => {
    const xa = X(s.start) + 6, room = X(Math.min(s.end, end)) - xa - 4
    if (room < 30) return
    ctx.save(); ctx.beginPath(); ctx.rect(xa, 0, room, H); ctx.clip()
    ctx.fillStyle = 'rgba(225,232,250,0.72)'
    ctx.fillText(s.name, xa, H / 2 + 0.5)
    ctx.restore()
  })
  if (S.range) {
    ctx.fillStyle = rgba(S.loopOn ? ACCENT : [200, 210, 235], 0.32)
    ctx.fillRect(X(S.range[0]), 0, Math.max(2, X(S.range[1]) - X(S.range[0])), H)
  }
  // what the field shows now
  const va = X(S.x0), vb = X(S.x0 + S.viewW / S.pps)
  ctx.fillStyle = 'rgba(255,255,255,0.08)'
  ctx.fillRect(va, 0, vb - va, H)
  ctx.strokeStyle = 'rgba(255,255,255,0.32)'; ctx.lineWidth = 1
  ctx.strokeRect(Math.round(va) + 0.5, 0.5, Math.round(vb - va) - 1, H - 1)
  for (const m of visibleMarks(S)) {
    if (m.kind === 'piece') continue
    const c = colourOf(m), on = m.id === S.sel
    const ps = m.kind === 'link' ? m.ends : [m.place]
    for (const p of ps) {
      if (p.type === 'span') { ctx.fillStyle = rgba(c, on ? 0.9 : 0.6); ctx.fillRect(X(p.start), 0, Math.max(2, X(p.end) - X(p.start)), 3) }
      else { const x = X(placeStart(p)); ctx.fillStyle = rgba(c, on ? 1 : 0.8); ctx.fillRect(Math.round(x) - 1, 0, 2, on ? 10 : 7) }
    }
    if (m.kind === 'link') {
      const a = X(placeStart(m.ends[0])), b = X(placeStart(m.ends[1]))
      ctx.strokeStyle = rgba(c, on ? 0.95 : 0.6); ctx.lineWidth = on ? 1.8 : 1.2
      ctx.beginPath(); ctx.moveTo(a, 2); ctx.quadraticCurveTo((a + b) / 2, H * 0.95, b, 2); ctx.stroke()
    }
  }
  const hx = X(now)
  ctx.fillStyle = 'rgba(245,248,255,0.95)'
  ctx.fillRect(Math.round(hx) - 1, 0, 2, H)
}
