// Drives the listening room in a headless Chromium browser (Edge or Chrome: muted, off-screen) against a scratch data
// folder, the way a listener meets it: plays a piece, makes each kind of mark, then reads them back with room.py.
// Also measures whether the decoded audio lines up with the render (sample 0 = sample 0) and saves screenshots.
//   node check.mjs OUTDIR NOTES AUDIO        (NOTES and AUDIO as room.py export takes them; BROWSER names the browser)
import { spawn, execFileSync } from 'node:child_process'
import fs from 'node:fs'
import net from 'node:net'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

const HERE = path.dirname(fileURLToPath(import.meta.url))
const [OUTARG, NOTES, AUDIO] = process.argv.slice(2)
if (!OUTARG || !NOTES || !AUDIO) { console.log('node check.mjs OUTDIR NOTES AUDIO'); process.exit(2) }
const OUT = path.resolve(OUTARG)
const PYTHON = process.env.PYTHON || (process.platform === 'win32' ? 'python' : 'python3')
const onPath = name => (process.env.PATH || '').split(path.delimiter).map(d => path.join(d, name)).find(p => fs.existsSync(p))
const BROWSER = process.env.BROWSER || [
  'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe', 'C:/Program Files/Google/Chrome/Application/chrome.exe',
  '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome', '/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge',
].find(p => fs.existsSync(p)) || ['google-chrome', 'chromium', 'chromium-browser', 'microsoft-edge'].map(onPath).find(Boolean)
if (!BROWSER) { console.log('no Chromium browser found: set BROWSER to one'); process.exit(2) }

const sleep = ms => new Promise(r => setTimeout(r, ms))
const freePort = () => new Promise((resolve, reject) => {
  const s = net.createServer().once('error', reject).listen(0, '127.0.0.1', () => { const { port } = s.address(); s.close(() => resolve(port)) })
})
async function waitJson(url, pick) {
  for (let i = 0; i < 75; i++) {
    try { const v = pick(await (await fetch(url)).json()); if (v) return v } catch {}
    await sleep(200)
  }
  throw new Error(`nothing answered at ${url}`)
}
// cdp(method, params) sends a DevTools Protocol command; cdp.on(fn) hears the page's events
function connect(url) {
  const ws = new WebSocket(url)
  let n = 0
  const waiting = new Map(), heard = []
  ws.onmessage = e => {
    const m = JSON.parse(e.data)
    if (m.id && waiting.has(m.id)) { waiting.get(m.id)(m.result || {}); waiting.delete(m.id) } else if (m.method) for (const fn of heard) fn(m)
  }
  return new Promise(resolve => {
    ws.onopen = () => {
      const cdp = (method, params = {}) => new Promise(r => { const id = ++n; waiting.set(id, r); ws.send(JSON.stringify({ id, method, params })) })
      cdp.on = fn => heard.push(fn)
      resolve(cdp)
    }
  })
}

// the piece exported once into a scratch data folder, then copied as v2, so switching versions can be tried
const DATA = path.join(OUT, 'data')
fs.rmSync(DATA, { recursive: true, force: true })
fs.mkdirSync(OUT, { recursive: true })
const env = { ...process.env, ROOM_DATA: DATA, PYTHONIOENCODING: 'utf-8' }
const py = (...args) => execFileSync(PYTHON, [path.join(HERE, 'room.py'), ...args], { env, encoding: 'utf8' })
console.log(py('export', NOTES, AUDIO).trim())
const PIECE = fs.readdirSync(path.join(DATA, 'versions'))[0]
{
  const from = path.join(DATA, 'versions', PIECE, 'v1'), to = path.join(DATA, 'versions', PIECE, 'v2')
  fs.cpSync(from, to, { recursive: true })
  for (const f of ['notes.json', 'meta.json']) {
    const j = JSON.parse(fs.readFileSync(path.join(to, f), 'utf8'))
    Object.assign(j, { version: 'v2', label: 'a copy for the check' })
    fs.writeFileSync(path.join(to, f), JSON.stringify(j))
  }
}
const MARKS = path.join(DATA, 'marks')
const marks = () => fs.existsSync(path.join(MARKS, PIECE)) ? fs.readdirSync(path.join(MARKS, PIECE)).map(f => JSON.parse(fs.readFileSync(path.join(MARKS, PIECE, f), 'utf8'))) : []
// the render as 16-bit PCM, for the alignment check
const WAV = path.join(OUT, 'render.wav')
execFileSync('ffmpeg', ['-y', '-v', 'error', '-i', AUDIO, '-c:a', 'pcm_s16le', WAV])

// another author's mark, written before the page opens: hidden until asked for
console.log(py('mark', PIECE, '--by', 'composer', '--span', '2-3', 'The strings come in under the tune here: do they land?').split('\n')[0])

const PORT = await freePort(), DBG = await freePort()
const server = spawn(PYTHON, [path.join(HERE, 'server.py'), '--port', String(PORT)], { env, stdio: 'ignore' })
const browser = spawn(BROWSER, ['--headless=new', `--user-data-dir=${path.join(OUT, 'profile')}`,
  `--remote-debugging-port=${DBG}`, '--hide-scrollbars', '--mute-audio', '--autoplay-policy=no-user-gesture-required', 'about:blank'], { stdio: 'ignore' })
if (process.platform === 'win32') {
  try { execFileSync('powershell', ['-NoProfile', '-Command', `Get-Process -Id ${browser.pid},${server.pid} | % { $_.PriorityClass = 'BelowNormal' }`], { stdio: 'ignore' }) } catch {}
}

const results = []
const check = (name, ok, detail = '') => { results.push([ok, name, detail]); console.log(`${ok ? 'ok  ' : 'FAIL'} ${name}${detail ? ': ' + detail : ''}`) }
const errors = []
try {
  await waitJson(`http://127.0.0.1:${PORT}/api/library`, j => j.pieces)
  const ws = await waitJson(`http://127.0.0.1:${DBG}/json`, l => l.find(t => t.type === 'page')?.webSocketDebuggerUrl)
  const cdp = await connect(ws)
  await cdp('Runtime.enable')
  cdp.on(m => {
    if (m.method === 'Runtime.exceptionThrown') errors.push(m.params.exceptionDetails.exception?.description || m.params.exceptionDetails.text)
    if (m.method === 'Runtime.consoleAPICalled' && m.params.type === 'error') errors.push(m.params.args.map(a => a.value || a.description).join(' '))
  })
  const ev = async e => {
    const r = await cdp('Runtime.evaluate', { expression: e, awaitPromise: true, returnByValue: true })
    if (r.exceptionDetails) throw new Error(r.exceptionDetails.exception?.description || r.exceptionDetails.text)
    return r.result?.value
  }
  const size = (w, h, dpr = 1) => cdp('Emulation.setDeviceMetricsOverride', { width: w, height: h, deviceScaleFactor: dpr, mobile: w < 800 })
  const shot = async name => {
    await sleep(250)
    const { data } = await cdp('Page.captureScreenshot', { format: 'png' })
    fs.writeFileSync(path.join(OUT, name + '.png'), Buffer.from(data, 'base64'))
    console.log('     shot', path.join(OUT, name + '.png'))
  }
  const mouse = (type, x, y, buttons = 1) => cdp('Input.dispatchMouseEvent', { type, x, y, button: type === 'mouseMoved' && !buttons ? 'none' : 'left', buttons, clickCount: type === 'mouseMoved' ? 0 : 1 })
  const click = async (x, y) => { await mouse('mouseMoved', x, y, 0); await mouse('mousePressed', x, y); await mouse('mouseReleased', x, y, 0); await sleep(120) }
  const clickEl = async sel => { const r = await ev(`(() => { const b = document.querySelector('${sel}').getBoundingClientRect(); return [b.x + b.width / 2, b.y + b.height / 2] })()`); await click(...r) }
  const drag = async pts => {
    await mouse('mouseMoved', ...pts[0], 0)
    await mouse('mousePressed', ...pts[0])
    for (const p of pts.slice(1)) { await mouse('mouseMoved', ...p); await sleep(8) }
    await mouse('mouseReleased', ...pts.at(-1), 0)
    await sleep(150)
  }
  const type = async text => {
    for (const ch of text) {
      await cdp('Input.dispatchKeyEvent', { type: 'keyDown', key: ch, text: ch, unmodifiedText: ch })
      await cdp('Input.dispatchKeyEvent', { type: 'keyUp', key: ch })
    }
  }
  const key = async (k, code = k) => {
    const vk = { Enter: 13, Escape: 27, ' ': 32 }[k]
    await cdp('Input.dispatchKeyEvent', { type: 'rawKeyDown', key: k, code, windowsVirtualKeyCode: vk, ...(k === 'Enter' ? { text: '\r' } : {}) })
    await cdp('Input.dispatchKeyEvent', { type: 'keyUp', key: k, code, windowsVirtualKeyCode: vk })
    await sleep(150)
  }
  const waitFor = async (expr, ms = 15000) => { const end = Date.now() + ms; while (Date.now() < end) { if (await ev(expr)) return true; await sleep(60) } return false }
  const count = () => marks().filter(m => m.by === 'listener').length

  await size(1600, 900)
  await cdp('Page.navigate', { url: `http://127.0.0.1:${PORT}/#${PIECE}` })
  check('page loads the piece and decodes its audio', await waitFor('window.__listen && window.__listen.player.buf && window.__listen.S.score'))

  // ---- sync: the decoded audio against the wav
  const wav = fs.readFileSync(WAV)
  let off = 12, fmt = null, data = null
  while (off < wav.length) {
    const id = wav.toString('ascii', off, off + 4), len = wav.readUInt32LE(off + 4)
    if (id === 'fmt ') fmt = { ch: wav.readUInt16LE(off + 10), sr: wav.readUInt32LE(off + 12), bits: wav.readUInt16LE(off + 22) }
    if (id === 'data') data = { at: off + 8, len }
    off += 8 + len + (len & 1)
  }
  const wavS = i => wav.readInt16LE(data.at + i * fmt.ch * 2) / 32768
  const nW = data.len / fmt.ch / 2
  const PROBE = Math.min(30, Math.floor(nW / fmt.sr / 2))   // seconds in: 30, or halfway through a shorter piece
  let onsetW = 0
  while (onsetW < nW && Math.abs(wavS(onsetW)) < 0.01) onsetW++
  const probe = await ev(`(() => { const b = window.__listen.player.buf, d = b.getChannelData(0); let i = 0; while (i < d.length && Math.abs(d[i]) < 0.01) i++;
    const at = Math.round(${PROBE} * b.sampleRate); return { sr: b.sampleRate, len: b.length, onset: i, win: Array.from(d.subarray(at, at + 2048)) } })()`)
  check('decoded audio runs at the wav\'s rate', probe.sr === fmt.sr, `${probe.sr} Hz decoded, ${fmt.sr} Hz wav, ${probe.len} vs ${nW} samples`)
  // best lag of the decoded window against the wav, within +-1000 samples
  const at = PROBE * fmt.sr
  let best = 0, bestC = -Infinity
  for (let lag = -1000; lag <= 1000; lag++) {
    let c = 0
    for (let k = 0; k < 2048; k += 2) c += probe.win[k] * wavS(at + k + lag)
    if (c > bestC) { bestC = c; best = lag }
  }
  check('decoded audio lines up with the wav', Math.abs(best) <= 2 && Math.abs(probe.onset - onsetW) <= 48,
    `lag at ${PROBE} s: ${best} samples; first sound at sample ${probe.onset} decoded vs ${onsetW} in the wav`)

  check('another author\'s mark is hidden at first', await ev(`!document.getElementById('others').hidden && document.getElementById('others').getAttribute('aria-pressed') === 'false'`))
  await shot('desk-start')

  // ---- playing
  await clickEl('#play')
  const t0 = Date.now(), p0 = await ev('window.__listen.now16()')
  await sleep(2000)
  const p1 = await ev('window.__listen.now16()'), t1 = Date.now()
  const bpm = await ev('window.__listen.S.score.bpm')
  const expect = (t1 - t0) / 1000 * bpm * 4 / 60
  check('the music plays and the picture follows it', Math.abs((p1 - p0) - expect) < 2.5, `${(p1 - p0).toFixed(1)} sixteenths in ${t1 - t0} ms, ${expect.toFixed(1)} expected`)
  const lat = await ev(`(() => { const c = window.__listen.player.ctx; return { base: c.baseLatency, out: c.outputLatency, heardLag: window.__listen.player.now() - window.__listen.player.heard() } })()`)
  console.log(`     latency: base ${lat.base}, output ${lat.out}; the picture runs ${(lat.heardLag * 1000).toFixed(0)} ms behind the read position`)
  await shot('desk-playing')

  // ---- marks while it plays: typed words, Enter for "this bit", a drawing with words
  await type('lovely lift')
  check('typing while it plays opens the words where it began', await ev(`document.activeElement.id === 'words' && document.getElementById('words').value === 'lovely lift'`))
  await key('Enter')
  await waitFor(`window.__listen.S.marks.some(m => m.text === 'lovely lift')`, 3000)
  const typed = marks().find(m => m.text === 'lovely lift')
  check('typed words become a moment mark, saved to disk', typed && typed.kind === 'moment' && typed.place.live, typed ? JSON.stringify(typed.place) : 'none')
  check('the music kept playing', await ev('window.__listen.player.playing'))
  await sleep(600)
  await key('Enter')
  await sleep(300)
  check('Enter outside the words marks this moment', count() === 2)

  const L = await ev(`(() => { const L = window.__listen.L; return { headX: L.headX, fieldTop: L.fieldTop, fieldBottom: L.fieldBottom, rulerTop: L.rulerTop, rulerH: L.rulerH } })()`)
  const cx = L.headX - 60, cy = (L.fieldTop + L.fieldBottom) / 2 - 40
  const circle = Array.from({ length: 40 }, (_, i) => [cx + 70 * Math.cos(i / 39 * 6.4), cy + 45 * Math.sin(i / 39 * 6.4)])
  const before = await ev('window.__listen.S.x0')
  await drag(circle)
  await waitFor(`window.__listen.S.marks.some(m => m.kind === 'ink')`, 3000)
  const after = await ev('window.__listen.S.x0')
  check('drawing while it plays holds the notes still', Math.abs(after - before) < 3, `the view moved ${(after - before).toFixed(2)} sixteenths during the drawing`)
  await type('this swell')
  await key('Enter')
  await sleep(300)
  const ink = marks().find(m => m.kind === 'ink')
  check('a drawing becomes a mark, with words added after', ink && ink.text === 'this swell', ink ? `${ink.place.strokes[0].length} points` : 'none')
  await shot('desk-marks-playing')
  await clickEl('#play')

  // ---- paused: point at a note, pick a passage, link two places
  await sleep(300)
  const note = await ev(`(() => { const { S, L } = window.__listen
    for (const t of S.score.tracks.filter(t => t.kind === 'pitched')) {
      const e = t.events.find(e => L.X(e[0]) > 300 && L.X(e[0]) < L.W - 300 && L.X(e[0] + e[1]) - L.X(e[0]) > 8)
      if (e) return [L.X(e[0]) + 3, L.Y(e[2]), e[2], t.label]
    } })()`)
  if (note) {
    await click(note[0], note[1])
    const tgt = await ev(`document.getElementById('target-text').textContent`)
    check('a click on a note points at it', tgt.includes(note[3]), tgt)
    await type('this note')
    await key('Enter')
    await sleep(300)
    const pin = marks().find(m => m.text === 'this note')
    check('words on the pointed note keep its pitch', pin && pin.place.u === note[2], pin ? JSON.stringify(pin.place) : 'none')
  }
  const ry = L.rulerTop + L.rulerH - 8
  await drag([[500, ry], [600, ry], [760, ry], [900, ry]])
  const range = await ev('window.__listen.S.range')
  check('a drag along the bar numbers picks a passage that loops', range && (await ev('!!window.__listen.player.loop')), JSON.stringify(range))
  await type('the bass here feels thin')
  await key('Enter')
  await sleep(300)
  check('words on the passage', marks().some(m => m.kind === 'span' && m.text === 'the bass here feels thin'))
  await clickEl('#range-x')

  // link: from the drawing to a place far later, reached through the overview
  const inkAt = await ev(`(() => { const { S, L } = window.__listen; const m = S.marks.find(m => m.kind === 'ink'); const p = m.place.strokes[0][5]; return [L.X(p[0]), L.Y(p[1])] })()`)
  await click(...inkAt)
  check('a click on a drawing selects it', await ev(`window.__listen.S.sel === window.__listen.S.marks.find(m => m.kind === 'ink').id`))
  await clickEl('#act-link')
  check('Link waits for the other end', await ev('!!(window.__listen.S.link && window.__listen.S.link.from)'))
  const ovr = await ev(`(() => { const r = document.getElementById('overview').getBoundingClientRect(); return [r.x + r.width * 0.8, r.y + r.height / 2] })()`)
  await click(...ovr)
  await sleep(200)
  await drag([[700, ry], [780, ry], [860, ry]])
  const link = marks().find(m => m.kind === 'link')
  check('the link is made across the piece', link && link.ends[0].type === 'ink' && link.ends[1].type === 'span', link ? `${link.ends[0].type} -> ${link.ends[1].type}` : 'none')
  check('the bare drawing it came from is now part of the link', !marks().some(m => m.kind === 'ink' && !m.text) )
  await type('same figure, but here it works')
  await key('Enter')
  await sleep(300)
  check('words on the link', marks().some(m => m.kind === 'link' && m.text === 'same figure, but here it works'))
  await shot('desk-link-far-end')

  // the whole piece, and the list
  await clickEl('#show-list')
  await clickEl('#whole')
  await type('warmer than the last one; the ending is abrupt')
  await clickEl('#panel-title')
  await sleep(900)
  check('words about the whole piece', marks().some(m => m.kind === 'piece' && m.text.startsWith('warmer')))
  await clickEl('#others')
  await sleep(200)
  check('the other author\'s marks show when asked', await ev(`document.querySelectorAll('.row.other').length === 1`))
  await shot('desk-list')
  await clickEl('#others')
  await clickEl('#panel-x')
  // back to where the marks are, for a picture of them
  await ev(`(() => { const { S, L } = window.__listen; const m = S.marks.find(m => m.kind === 'link'); S.x0 = m.ends[0].strokes[0][0][0] - L.W * 0.4 / S.pps; S.dirty = true })()`)
  await shot('desk-marks')

  // ---- an older version, opened while playing: the same bar, still playing, its own marks
  await clickEl('#play')
  await sleep(700)
  const barBefore = await ev('window.__listen.S.score.where(window.__listen.now16()).bar')
  await clickEl('#pick')
  await sleep(300)
  const item = await ev(`(() => { const b = [...document.querySelectorAll('#menu button')].find(b => b.textContent.startsWith('Version 1')); const r = b.getBoundingClientRect(); return [r.x + 20, r.y + r.height / 2] })()`)
  await click(...item)
  check('the older version opens', await waitFor(`window.__listen.S.version === 'v1'`))
  const barAfter = await ev('window.__listen.S.score.where(window.__listen.now16()).bar')
  check('it carries on from the same bar, still playing', Math.abs(barAfter - barBefore) <= 1 && await ev('window.__listen.player.playing'), `bar ${barBefore} -> ${barAfter}`)
  check('marks stay with the version they were made on', await ev(`window.__listen.S.marks.filter(m => m.by === 'listener').length === 0`))
  await shot('desk-older-version')
  await clickEl('#play')

  // ---- phone
  await size(412, 915, 2)
  await cdp('Emulation.setTouchEmulationEnabled', { enabled: true, maxTouchPoints: 5 })
  await sleep(400)
  await shot('phone')
  // a finger draws; two fingers stretch time
  const touch = (type, pts) => cdp('Input.dispatchTouchEvent', { type, touchPoints: pts.map(([x, y], id) => ({ x, y, id })) })
  const inkBefore = marks().filter(m => m.kind === 'ink').length
  const P = await ev(`(() => { const L = window.__listen.L; return [L.W / 2, (L.fieldTop + L.fieldBottom) / 2] })()`)
  await touch('touchStart', [P])
  for (let i = 1; i <= 12; i++) { await touch('touchMove', [[P[0] - 60 + i * 10, P[1] + Math.sin(i / 2) * 30]]); await sleep(10) }
  await touch('touchEnd', [])
  await waitFor(`window.__listen.S.marks.filter(m => m.kind === 'ink').length > ${inkBefore}`, 3000)
  check('a finger draws on the phone', marks().filter(m => m.kind === 'ink').length === inkBefore + 1)
  const ppsBefore = await ev('window.__listen.S.pps')
  await touch('touchStart', [[P[0] - 40, P[1]], [P[0] + 40, P[1]]])
  for (let i = 1; i <= 8; i++) { await touch('touchMove', [[P[0] - 40 - i * 10, P[1]], [P[0] + 40 + i * 10, P[1]]]); await sleep(10) }
  await touch('touchEnd', [])
  const ppsAfter = await ev('window.__listen.S.pps')
  check('two fingers stretch time', ppsAfter > ppsBefore * 1.6 && marks().filter(m => m.kind === 'ink').length === inkBefore + 1, `${ppsBefore.toFixed(1)} -> ${ppsAfter.toFixed(1)} px a sixteenth, no ink left behind`)
  await clickEl('#show-list')
  await shot('phone-list')
  await clickEl('#panel-x')
  await clickEl('#show-tracks')
  await shot('phone-instruments')

  check('no errors in the page', !errors.length, errors.slice(0, 3).join(' | '))
  await cdp('Browser.close').catch(() => {})
} catch (e) {
  check('the check ran to the end', false, e.stack)
} finally {
  browser.kill()
  server.kill()
}

console.log('\n---- room.py read', PIECE)
console.log(py('read', PIECE))
const failed = results.filter(r => !r[0]).length
console.log(failed ? `${failed} FAILED` : 'all passed')
process.exit(failed ? 1 : 0)
