"""modplay.py: play a module (as modlib reads it) through its order list the way a tracker does, without making
sound: which rows play when, and every note with where it starts and ends.

walk(m) -> dict(rows, notes, stats, length_rows, seconds)
  rows:  one per played row, in order: dict(order, pattern, row, inst (which playing of a pattern it belongs to: a
         new one at each order, after a jump or break, and at each pass of a pattern loop), sec, ticks, speed, tempo).
         A row's ticks include pattern delays (SEx, S6x).
  notes: dict(ch, g0, g1, note (played, after an instrument's keyboard map), written (the pattern's note), smp, ins,
         vol, arp (offsets an arpeggio cycles through, (0,) for none), bend (semitones a slide had moved the pitch by
         when the note started), glide (started by a tone portamento or by a slide that settled on a new pitch),
         retrig, offset (sample frames skipped by Oxx / 9xx), end (why it ended)).
         g0/g1 are positions in played rows: 12.5 is half way through the 13th row played.
  stats: counts of the effects that change what a score shows, and why the song ended.

Handled: speed and tempo (A, T and its slides), position jump and pattern break (B, C), pattern loops (SBx), pattern
delays (SEx, S6x), note delay and cut (SDx, SCx), key off / note off / note cut / fade notes, XM's Kxx, retrigger
(Q, E9x), arpeggio (J / 0xy, kept as the set of pitches it cycles), portamento up and down (fine and extra fine too)
and tone portamento as pitch, volume (set, slides, the volume column) to find where a note falls silent, an unlooped
sample's length and a volume envelope that falls to zero to find where a note runs out. Ignored: vibrato, tremolo,
panning, filters, envelope shapes otherwise, IT's new-note actions (a note is taken to end when the next starts on its
channel, as a held key would). The song ends at its end marker, at F00 in a MOD, or when it comes back to a row it has
played (outside a pattern loop), as a tracker's "play once" does.
"""
import bisect
import math
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import modlib  # noqa: E402
from modlib import OFF, CUT, FADE

NTSC_ST3 = 3579264.0


class Chan:
    def __init__(self):
        self.ins = -1        # last instrument number given (1-based, as in the pattern)
        self.smp = -1
        self.note = -1       # played note (after the keyboard map)
        self.open = None     # index into notes of the sounding note
        self.vol = 64
        self.bend = 0.0      # semitones the current pitch has been slid by
        self.bend_printed = 0.0
        self.sliding = False
        self.mem = {}
        self.loop_row = 0
        self.loop_left = None
        self.arp = (0,)
        self.offset_hi = 0


def sample_of(m, ins, note):
    """(played note, sample index) for an instrument number (1-based) and a note."""
    if m.instruments:
        if not 1 <= ins <= len(m.instruments) or not 0 <= note < 120:
            return note, -1
        return m.instruments[ins - 1].keymap[note]
    return note, ins - 1


def audible(m, s):
    if not 0 <= s < len(m.samples):
        return False
    sm = m.samples[s]
    return sm.adlib is not None or (sm.data is not None and len(sm.data) > 1 and float(abs(sm.data).max()) > 1e-3)


def _env_end_ticks(env):
    """Ticks after a note starts at which its volume envelope reaches zero for good, if it does while the key is
    held (no sustain or loop to hold it up), else None."""
    if not env or env.get("sustain") or env.get("loop"):
        return None
    pts = env["points"]
    if not pts or pts[-1][1] > 0:
        return None
    k = len(pts) - 1
    while k > 0 and pts[k - 1][1] == 0:
        k -= 1
    return pts[k][0]


def walk(m, max_rows=40000):
    fmt = m.fmt
    clock = modlib.AMIGA_PAL if fmt == "mod" else NTSC_ST3
    lin = m.linear and fmt in ("xm", "it")
    speed, tempo = m.speed, m.tempo
    chans = [Chan() for _ in range(m.channels)]
    rows, notes = [], []
    stats = dict(arp_rows=0, slide_rows=0, glides=0, settled_slides=0, retrigs=0, delays=0, cuts=0, loops=0, jumps=0,
                 breaks=0, pattern_delays=0, speed_changes=0, tempo_changes=0, silenced=0, silent_notes=0,
                 sample_ends=0, envelope_ends=0, offsets=0, missing_sample=0, end="end of order list")
    visited = set()
    order_i, row = 0, 0
    sec = 0.0
    inst = -1
    new_inst = True
    g = 0

    def close(ch, at, why):
        c = chans[ch]
        if c.open is not None:
            n = notes[c.open]
            n["g1"] = max(at, n["g0"] + 0.05)
            n["end"] = why
            c.open = None

    def start(ch, at, note, smp, ins, **kw):
        c = chans[ch]
        close(ch, at, "next note")
        n = dict(ch=ch, g0=at, g1=None, note=note, written=kw.pop("written", note), smp=smp, ins=ins, vol=c.vol,
                 peak=c.vol, arp=c.arp, bend=round(c.bend, 3), glide=False, retrig=False, offset=0, end="", sec=None)
        n.update(kw)
        notes.append(n)
        c.open = len(notes) - 1
        c.bend_printed = c.bend
        return n

    def bend_by(c, units, kind):
        """A portamento step: kind 'n' plain (units already multiplied by the ticks it ran), 'f' fine, 'x' extra fine."""
        if c.note < 0 or not units:
            return
        sign = 1 if units > 0 else -1
        u = abs(units)
        if lin:
            c.bend += sign * (u / 64.0 if kind == "x" else u / 16.0)
        else:
            sm = m.samples[c.smp] if 0 <= c.smp < len(m.samples) else None
            rate = (sm.c5speed if sm else 8363.0) * 2 ** ((c.note - 60 + c.bend) / 12.0)
            per = clock / max(rate, 1.0)
            per2 = max(10.0, per - sign * (u / 4.0 if kind == "x" else u))
            c.bend += 12 * math.log2(per / per2)
        c.bend = max(-96.0, min(96.0, c.bend))

    while True:
        if order_i >= len(m.orders) or m.orders[order_i] == 255:
            break
        pat = m.orders[order_i]
        if pat == 254 or pat >= len(m.patterns) or row >= len(m.patterns[pat]):
            order_i += 1
            row = 0
            new_inst = True
            continue
        key = (order_i, row)
        if key in visited and not any(c.loop_left for c in chans):
            stats["end"] = "came back to order %d row %d" % key
            break
        visited.add(key)
        if len(rows) >= max_rows:
            stats["end"] = "stopped after %d rows" % max_rows
            break
        if new_inst:
            inst += 1
            new_inst = False
        cells = m.patterns[pat][row]

        # ---- row-wide effects: speed, tempo, flow
        jump = brk = None
        pdelay = fine_pdelay = 0
        loop_to = None
        stop = False
        tempo_slide = 0
        for chn, cell in enumerate(cells):
            if chn in m.channel_off:
                continue
            cmd, prm = cell[4], cell[5]
            if cmd == "A" and prm > 0:
                stats["speed_changes"] += prm != speed
                speed = prm
            elif cmd == "T":
                if prm >= 0x20:
                    stats["tempo_changes"] += prm != tempo
                    tempo = prm
                else:
                    tempo_slide = prm
            elif cmd == "B":
                jump = prm
            elif cmd == "C":
                brk = prm
            elif cmd == "S" and prm >> 4 == 0xE and not pdelay:
                pdelay = prm & 15
            elif cmd == "S" and prm >> 4 == 6:
                fine_pdelay += prm & 15
            elif cmd == ".":
                stop = True
        ticks = speed * (1 + pdelay) + fine_pdelay
        tick_sec = 2.5 / tempo
        stats["pattern_delays"] += bool(pdelay)
        rows.append(dict(order=order_i, pattern=pat, row=row, inst=inst, sec=round(sec, 6), ticks=ticks, speed=speed,
                         tempo=tempo))

        # ---- channels
        for chn, cell in enumerate(cells):
            if chn in m.channel_off:
                continue
            c = chans[chn]
            note, ins, vc, vv, cmd, prm = cell
            sub = prm >> 4 if cmd == "S" else -1
            # parameter memory: 00 repeats the last value, where the format keeps one
            mkey = "D" if cmd in ("K", "L") else cmd
            if mkey in ("D", "E", "F", "G", "J", "O", "Q", "<", ">") and not (fmt == "mod" and mkey in ("J", "D", "<", ">")):
                if prm == 0:
                    prm = c.mem.get(mkey, 0)
                else:
                    c.mem[mkey] = prm
            if cmd == "S" and sub == 0xA:
                c.offset_hi = prm & 15
            delay = 0
            if cmd == "S" and sub == 0xD and prm & 15:
                delay = prm & 15
                if delay >= speed:
                    continue                  # a delay past the row's end: the note never plays
                stats["delays"] += 1
            at = g + delay / ticks
            tone = cmd in ("G", "L") or vc == "g"

            if ins > 0:                       # an instrument number resets the volume to its sample's
                c.ins = ins
                _, s = sample_of(m, ins, note if 0 <= note < 120 else 60)
                if 0 <= s < len(m.samples):
                    c.vol = m.samples[s].volume
            if vc == "v":
                c.vol = vv
            if cmd == "c":
                c.vol = prm

            # ---- the note
            if note in (OFF, CUT, FADE):
                close(chn, at, {OFF: "note off", CUT: "note cut", FADE: "note fade"}[note])
            elif 0 <= note < 120:
                use = ins if ins > 0 else c.ins
                n2, s = sample_of(m, use, note)
                if not audible(m, s):
                    stats["missing_sample"] += 1
                    close(chn, at, "empty sample")
                    c.note, c.smp, c.open = n2, s, None
                elif tone and c.open is not None:
                    stats["glides"] += 1
                    c.note, c.smp, c.bend = n2, s, 0.0
                    start(chn, g, n2, s, use, glide=True, written=note)
                else:
                    c.note, c.smp, c.bend = n2, s, 0.0
                    off = 0
                    if cmd == "O":
                        off = (c.offset_hi << 16) + prm * 256
                        stats["offsets"] += 1
                    start(chn, at, n2, s, use, offset=off, written=note)

            # ---- arpeggio: a change in the set it cycles starts a new note
            arp = (0,)
            if cmd == "J" and prm:
                arp = tuple(sorted({0, prm >> 4, prm & 15}))
                stats["arp_rows"] += 1
            if arp != c.arp:
                c.arp = arp
                if c.open is not None:
                    cur = notes[c.open]
                    if cur["g0"] < g:
                        start(chn, g, cur["note"], cur["smp"], cur["ins"], glide=cur["glide"], written=cur["written"])
                    else:
                        cur["arp"] = arp

            # ---- portamento as pitch: a slide that settles on a new semitone starts a new note there
            slid = False
            if cmd in ("E", "F") and prm > 0:
                sg = 1 if cmd == "F" else -1
                if prm >= 0xF0:
                    bend_by(c, sg * (prm & 15), "f")
                elif prm >= 0xE0:
                    bend_by(c, sg * (prm & 15), "x")
                else:
                    bend_by(c, sg * prm * (ticks - 1), "n")
                slid = True
            elif cmd in ("<", ">") and prm > 0:
                bend_by(c, (1 if cmd == ">" else -1) * prm * (ticks - 1), "n")
                slid = True
            if vc in ("e", "f") and vv > 0:
                bend_by(c, (1 if vc == "f" else -1) * vv * (ticks - 1), "n")
                slid = True
            if slid:
                stats["slide_rows"] += 1
                c.sliding = True
            elif c.sliding:
                c.sliding = False
                if c.open is not None and notes[c.open]["g0"] < g and abs(round(c.bend) - round(c.bend_printed)) >= 1:
                    cur = notes[c.open]
                    stats["settled_slides"] += 1
                    start(chn, g, cur["note"], cur["smp"], cur["ins"], glide=True, written=cur["written"])

            # ---- volume: slides, then a note that has fallen silent ends
            vol_before = c.vol
            if cmd in ("D", "K", "L") and prm > 0:
                x, y = prm >> 4, prm & 15
                if y == 0xF and x:
                    c.vol = min(64, c.vol + x)
                elif x == 0xF and y:
                    c.vol = max(0, c.vol - y)
                elif x:
                    c.vol = min(64, c.vol + x * (ticks - 1))
                else:
                    c.vol = max(0, c.vol - y * (ticks - 1))
            if vc == "d" and vv > 0:
                c.vol = max(0, c.vol - vv * (ticks - 1))
            elif vc == "u" and vv > 0:
                c.vol = min(64, c.vol + vv * (ticks - 1))
            elif vc == "D":
                c.vol = max(0, c.vol - vv)
            elif vc == "U":
                c.vol = min(64, c.vol + vv)
            if c.open is not None:
                cur = notes[c.open]
                cur["peak"] = max(cur["peak"], c.vol)
                if c.vol == 0 and cur["peak"] > 0:
                    stats["silenced"] += 1
                    close(chn, g if vol_before == 0 else g + 1, "volume 0")

            # ---- retrigger, cut, key off at a tick
            if cmd == "Q" and prm & 15 and c.open is not None:
                y = prm & 15
                for k in range(y, ticks, y):
                    cur = notes[c.open]
                    stats["retrigs"] += 1
                    start(chn, g + k / ticks, cur["note"], cur["smp"], cur["ins"], retrig=True, written=cur["written"])
            if cmd == "S" and sub == 0xC and c.open is not None:
                k = prm & 15
                if fmt == "it" and k == 0:
                    k = 1
                if (k or fmt in ("mod", "xm")) and k < ticks:
                    stats["cuts"] += 1
                    close(chn, g + k / ticks, "cut")
            if cmd == "!" and c.open is not None and prm < ticks:
                close(chn, g + prm / ticks, "key off")
            if cmd == "S" and sub == 0xB:
                if prm & 15 == 0:
                    c.loop_row = row
                else:
                    if c.loop_left is None:
                        c.loop_left = prm & 15
                    if c.loop_left > 0:
                        c.loop_left -= 1
                        loop_to = c.loop_row
                        stats["loops"] += 1
                    else:
                        c.loop_left = None
        sec += ticks * tick_sec
        if tempo_slide:
            step = (tempo_slide & 15) * (speed - 1)
            tempo = max(32, min(255, tempo + (step if tempo_slide >> 4 else -step)))
        g += 1
        if stop:
            stats["end"] = "F00 (stop)"
            break

        # ---- where next
        if loop_to is not None:
            for r in range(loop_to, row + 1):
                visited.discard((order_i, r))
            row = loop_to
            new_inst = True
            continue
        if jump is not None or brk is not None:
            stats["jumps"] += jump is not None
            stats["breaks"] += brk is not None
            order_i = jump if jump is not None else order_i + 1
            row = brk or 0
            new_inst = True
            for c in chans:
                c.loop_row = 0
            continue
        row += 1
        if row >= len(m.patterns[pat]):
            order_i += 1
            row = 0
            new_inst = True
            for c in chans:
                c.loop_row = 0
    for chn in range(len(chans)):
        close(chn, g, "song end")

    # ---- where a note runs out by itself: an unlooped sample's end, a volume envelope's fall to zero
    starts = [r["sec"] for r in rows]
    lens = [r["ticks"] * 2.5 / r["tempo"] for r in rows]
    kept = []
    for n in notes:
        if n["peak"] <= 0:
            stats["silent_notes"] += 1
            continue
        s0 = g_to_sec(n["g0"], starts, lens)
        n["sec"] = round(s0, 4)
        sm = m.samples[n["smp"]]
        nat = None
        if sm.data is not None and not sm.loop:
            rate = sm.c5speed * 2 ** ((n["note"] - 60 + n["bend"]) / 12.0)
            nat = max(0, len(sm.data) - n["offset"]) / max(rate, 1.0)
            why = "sample ended"
        if m.instruments and 1 <= n["ins"] <= len(m.instruments):
            et = _env_end_ticks(m.instruments[n["ins"] - 1].env)
            i = min(int(n["g0"]), len(rows) - 1)
            if et is not None:
                es = et * 2.5 / rows[i]["tempo"]
                if nat is None or es < nat:
                    nat, why = es, "envelope fell to 0"
        if nat is not None:
            g_nat = sec_to_g(s0 + nat, starts, lens)
            if g_nat < n["g1"]:
                n["g1"] = max(g_nat, n["g0"] + 0.05)
                n["end"] = why
                stats["sample_ends" if why == "sample ended" else "envelope_ends"] += 1
        kept.append(n)
    return dict(rows=rows, notes=kept, stats=stats, length_rows=g, seconds=round(sec, 2))


def g_to_sec(g, starts, lens):
    if not starts:
        return 0.0
    i = max(0, min(int(g), len(starts) - 1))
    return starts[i] + (g - i) * lens[i]


def sec_to_g(s, starts, lens):
    i = max(0, bisect.bisect_right(starts, s) - 1)
    return i + max(0.0, (s - starts[i]) / max(lens[i], 1e-9))


def cli(argv=None):
    import argparse
    ap = argparse.ArgumentParser(description="Play modules through their order lists as a tracker would (no sound) "
                                             "and print how long each runs, how many notes it plays, the effects "
                                             "met and why the song ended.")
    ap.add_argument("modules", nargs="+", help="MOD, S3M, XM or IT files")
    ap.add_argument("--rows", action="store_true", help="also print every played row (order, pattern, row, seconds)")
    a = ap.parse_args(argv)
    for p in a.modules:
        mm = modlib.read(p)
        r = walk(mm)
        print(p, "rows", r["length_rows"], "sec", r["seconds"], "notes", len(r["notes"]),
              {k: v for k, v in r["stats"].items() if v})
        if a.rows:
            for x in r["rows"]:
                print("  order %(order)3d pattern %(pattern)3d row %(row)3d  %(sec)9.3f s  speed %(speed)d tempo "
                      "%(tempo)d" % x)


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    cli()
