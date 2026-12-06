"""dcml_to_midi.py: a DCML corpus piece (ms3's notes and measures TSV tables, plus the .mscx for tempo marks) -> MIDI,
for midi_score.py. Written by a Claude Opus 5.5 agent (2026-11-19) for the classical genres. Checked against
independent typesettings: 97% of notes identical with Mutopia's August, 90% with its Clair de lune, 91% with ASAP's
Reflets dans l'eau (the rest are the transcriptions differing, as far as was seen).

Onsets are exact (Fractions -> ticks at TPB=10080, which divides by 2..10, 12, 14, 16, 32 ...).
Repeats/jumps are unfolded with the measures table's `next` column (k-th visit of an mc takes
the k-th entry, the last one after that). One track per staff (one channel each); grace notes
(duration 0) go to their own track per staff, a 64th long, at the main note's onset.
Irregular bars (pickups, split measures) get a time signature of their actual length so bar
lines stay where the score has them. Tempo marks (metronome values) and staff texts (tempo
words, espressivo, rit. ...) from the mscx go at the start of their measure, texts as markers.
No dynamics: velocity is a flat 80.

Usage: python -I dcml_to_midi.py notes.tsv measures.tsv score.mscx out.mid [--no-unfold]
then:  python -I ../midi/midi_score.py out.mid <out dir> --keys --markers
"""
import sys, re
from fractions import Fraction as F
import xml.etree.ElementTree as ET
import pandas as pd
import mido

TPB = 10080

def frac(s):
    if s is None or (isinstance(s, float) and s != s) or s == '':
        return None
    return F(str(s))

SMUFL = {'': 'whole', '': 'half', '': 'quarter', '': 'eighth', '': '16th',
         '': '.', '♮': 'natural', '♭': 'flat', '♯': 'sharp'}

def clean_text(s):
    for k, v in SMUFL.items():
        s = s.replace(k, f' {v} ')
    s = ''.join(c for c in s if ord(c) < 256)
    return re.sub(r'\s+', ' ', s).strip()

def tempo_marks(mscx):
    """{mc: [(bpm, text)]} from <Tempo> elements, mc counted per staff in document order."""
    root = ET.parse(mscx).getroot()
    score = root.find('Score')
    marks = {}
    for staff in score.findall('Staff'):
        mc = 0
        for meas in staff.findall('Measure'):
            mc += 1
            for t in meas.iter():
                if t.tag not in ('Tempo', 'StaffText'):
                    continue
                v = t.findtext('tempo') if t.tag == 'Tempo' else None
                txt_el = t.find('text')
                txt = ''
                if txt_el is not None:
                    txt = clean_text(''.join(txt_el.itertext()))
                bpm = float(v) * 60 if v is not None else None
                if bpm is None and not txt:
                    continue
                lst = marks.setdefault(mc, [])
                if (bpm, txt) not in lst:
                    lst.append((bpm, txt))
    names = []
    for part in score.findall('Part'):
        pname = part.findtext('trackName') or 'Part'
        for st in part.findall('Staff'):
            names.append(pname)
    return marks, names

def playthrough(meas, unfold):
    mcs = list(meas['mc'].astype(int))
    if not unfold:
        return mcs
    nxt = {}
    for _, r in meas.iterrows():
        v = r.get('next')
        if isinstance(v, str) and v.strip():
            nxt[int(r['mc'])] = [int(x) for x in v.split(',')]
        else:
            nxt[int(r['mc'])] = [int(r['mc']) + 1]
    seq, visits = [], {}
    mc = mcs[0]
    while mc != -1 and mc in nxt and len(seq) < 6 * len(mcs):
        seq.append(mc)
        k = visits.get(mc, 0)
        visits[mc] = k + 1
        opts = nxt[mc]
        mc = opts[min(k, len(opts) - 1)]
    return seq

def ticks(q):  # q in quarter notes (Fraction)
    return int(round(q * TPB))

def timesig_of(act_dur, nominal):
    num, den = (int(x) for x in nominal.split('/'))
    if act_dur == F(num, den):
        return num, den
    # express act_dur (whole notes) as n/d with d a power of two >= nominal den if possible
    d = den
    while d <= 64:
        n = act_dur * d
        if n.denominator == 1:
            return int(n), d
        d *= 2
    return num, den

def main(argv):
    unfold = '--no-unfold' not in argv
    argv = [a for a in argv if a != '--no-unfold']
    notes_p, meas_p, mscx_p, out_p = argv
    notes = pd.read_csv(notes_p, sep='\t', dtype=str)
    meas = pd.read_csv(meas_p, sep='\t', dtype=str)
    marks, part_names = tempo_marks(mscx_p)
    act = {int(r['mc']): F(r['act_dur']) for _, r in meas.iterrows()}
    tsig = {int(r['mc']): r['timesig'] for _, r in meas.iterrows()}
    seq = playthrough(meas, unfold)

    by_mc = {}
    for _, r in notes.iterrows():
        by_mc.setdefault(int(r['mc']), []).append(r)

    staves = sorted(set(int(s) for s in notes['staff']))
    ev = {s: [] for s in staves}       # (start_q, end_q, midi)
    grace = {s: [] for s in staves}
    meta = []                          # (q, kind, payload)
    open_ties = {}
    pos = F(0)
    last_ts = None
    for mc in seq:
        ts = timesig_of(act[mc], tsig[mc])
        if ts != last_ts:
            meta.append((pos, 'ts', ts)); last_ts = ts
        for bpm, txt in marks.get(mc, []):
            if bpm is not None:
                meta.append((pos, 'tempo', bpm))
            if txt:
                meta.append((pos, 'marker', txt))
        rows = sorted(by_mc.get(mc, []), key=lambda r: F(r['mc_onset']))
        for r in rows:
            on = pos + F(r['mc_onset']) * 4
            d = r['duration']
            dur = F(d) * 4 if isinstance(d, str) and d else F(0)
            st, p = int(r['staff']), int(r['midi'])
            tied = r.get('tied')
            tied = None if tied is None or tied != tied or tied == '' else int(float(tied))
            if dur == 0:
                grace[st].append([on, on + F(1, 16), p])
                continue
            key = (st, p)
            if tied in (0, -1) and key in open_ties:
                open_ties[key][1] = on + dur
                if tied == -1:
                    del open_ties[key]
                continue
            n = [on, on + dur, p]
            ev[st].append(n)
            if tied in (1, 0):
                open_ties[key] = n
        pos += act[mc] * 4

    mf = mido.MidiFile(type=1, ticks_per_beat=TPB)
    t0 = mido.MidiTrack(); mf.tracks.append(t0)
    t0.append(mido.MetaMessage('track_name', name='conductor', time=0))
    abs_meta = []
    have_tempo_at0 = any(q == 0 and k == 'tempo' for q, k, _ in meta)
    if not have_tempo_at0:
        abs_meta.append((0, 0, mido.MetaMessage('set_tempo', tempo=mido.bpm2tempo(100))))
    for q, k, v in meta:
        tk = ticks(q)
        if k == 'ts':
            abs_meta.append((tk, 0, mido.MetaMessage('time_signature', numerator=v[0], denominator=v[1])))
        elif k == 'tempo':
            abs_meta.append((tk, 1, mido.MetaMessage('set_tempo', tempo=mido.bpm2tempo(v))))
        else:
            abs_meta.append((tk, 2, mido.MetaMessage('marker', text=v[:120])))
    abs_meta.sort(key=lambda x: (x[0], x[1]))
    last = 0
    for tk, _, m in abs_meta:
        t0.append(m.copy(time=tk - last)); last = tk

    chans = [c for c in range(16) if c != 9]
    def add_track(name, notes_list, ch):
        tr = mido.MidiTrack(); mf.tracks.append(tr)
        tr.append(mido.MetaMessage('track_name', name=name, time=0))
        tr.append(mido.Message('program_change', program=0, channel=ch, time=0))
        # unisons between voices of one staff: same start -> one note (longest); a note starting
        # while the same pitch still sounds cuts the earlier one there
        merged, last_of = [], {}
        for s, e, p in sorted(notes_list):
            a, b = ticks(s), max(ticks(e), ticks(s) + 1)
            prev = last_of.get(p)
            if prev is not None and a < prev[1]:
                if a == prev[0]:
                    prev[1] = max(prev[1], b); continue
                prev[1] = a
            n = [a, b, p]; merged.append(n); last_of[p] = n
        es = []
        for a, b, p in merged:
            es.append((a, 1, p)); es.append((b, 0, p))
        es.sort(key=lambda x: (x[0], x[1]))
        last = 0
        for tk, kind, p in es:
            msg = mido.Message('note_on' if kind else 'note_off', note=p, velocity=80 if kind else 0, channel=ch, time=tk - last)
            tr.append(msg); last = tk
    for i, s in enumerate(staves):
        pname = part_names[s - 1] if s - 1 < len(part_names) else 'Staff'
        add_track(f"{pname} staff {s}", ev[s], chans[i % len(chans)])
    for i, s in enumerate(staves):
        if grace[s]:
            add_track(f"{part_names[s - 1] if s - 1 < len(part_names) else 'Staff'} staff {s} grace notes", grace[s], chans[i % len(chans)])
    mf.save(out_p)
    n = sum(len(v) for v in ev.values()); g = sum(len(v) for v in grace.values())
    print(f"{out_p.split('/')[-1]}: mcs {len(act)} played {len(seq)}, notes {n}, grace {g}, tempo marks {sum(len(v) for v in marks.values())}, staves {staves}")

if __name__ == '__main__':
    if len(sys.argv) < 5 or '-h' in sys.argv or '--help' in sys.argv:
        print(__doc__)
        sys.exit(0 if len(sys.argv) > 1 else 2)
    main(sys.argv[1:])
