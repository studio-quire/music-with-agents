"""vgm_port_check.py: how right is the octave estimate, measured on pieces that exist on two systems?

Some later ports replay a game's original sequences on another system with new samples (Super Famicom music ported
to the PlayStation or the DS, for instance). The same piece then goes through both routes: the original, its octaves
measured on the emulated chip (vgm_score.py on the SPC), and the port, its octaves from each sample's own pitch (the
only method PlayStation and DS rips have here). Where the two agree note for note at the same pitch, the port's
estimate got it right; where they agree only in pitch class, one of them has an octave wrong (the chip-checked one is
taken as right).

For each pair: the port is converted and pitched (no chip check), then compared with the reference MIDI on a sixteenth
grid counted from each file's first note, after the whole-sixteenth shift that matches most pitch classes (a port may
add or drop a note before the first). Prints, of the port's notes matching the reference in pitch class and place,
the share matching its octave too, and the same share for the port's notes as written (before any octave move).
Ports can voice a part in another octave on purpose, so the figure bounds the error loosely.
Run as: python -I vgm_port_check.py --pair <port rip> <reference song.mid> [--pair ...] [--vgmtrans path]"""
import os, sys, collections, tempfile, argparse
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import mido, vgm_score


def onsets(path):
    """-> set of (sixteenth from the first onset, pitch) for pitched notes."""
    mf = mido.MidiFile(path, clip=True)
    six = mf.ticks_per_beat / 4.0
    out = []
    for tr in mf.tracks:
        t = 0
        for m in tr:
            t += m.time
            if m.type == "note_on" and m.velocity > 0 and m.channel != 9:
                out.append((t, m.note))
    t0 = min(t for t, p in out)
    return {(int(round((t - t0) / six)), p) for t, p in out}


def compare(a, b, shift=None):
    """Share of a's notes found in b at the same place: exact pitch, and pitch class only. a's notes are first moved
    by the whole number of sixteenths that matches most pitch classes (or by shift, if given). -> (exact, pc, n, shift)"""
    bpc = collections.defaultdict(set)
    for q, p in b:
        bpc[q].add(p % 12)

    def pcs(d):
        return sum(1 for q, p in a if p % 12 in bpc[q + d])
    d = shift if shift is not None else max(range(-64, 65), key=pcs)
    ex = sum(1 for q, p in a if (q + d, p) in b)
    return ex, pcs(d), len(a), d


def port_midis(rip, tmp, vgmtrans=None, collection=None):
    """The port converted and pitched from its samples' own pitch -> (pitched MIDI, VGMTrans's MIDI as written)."""
    mid, sf2, driver, cname = vgm_score.convert(os.path.abspath(rip), tmp, collection, vgmtrans)
    dec, sf = vgm_score.decide(mid, sf2, None)
    pitched = os.path.join(tmp, "pitched.mid")
    vgm_score.rewrite(mid, sf, dec, pitched)
    return pitched, mid


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description="Compare a port's octave estimate with a chip-checked score of the same "
                                             "piece.")
    ap.add_argument("--pair", nargs=2, action="append", required=True, metavar=("PORT_RIP", "REFERENCE_MID"),
                    help="a port's rip and the reference score's MIDI (vgm_score.py's song.mid from the original)")
    ap.add_argument("--vgmtrans", help="path to vgmtrans-shell (default: $VGMTRANS_SHELL)")
    a = ap.parse_args()
    tot = collections.Counter()
    for rip, ref in a.pair:
        name = os.path.splitext(os.path.basename(rip))[0]
        with tempfile.TemporaryDirectory() as tmp:
            try:
                pitched, raw = port_midis(rip, tmp, a.vgmtrans)
            except RuntimeError as e:
                print("%-32s VGMTrans reads no sequence from the port: %s" % (name, str(e).splitlines()[0]))
                continue
            got, as_written = onsets(pitched), onsets(raw)
        b = onsets(ref)
        ex, pc, n, d = compare(got, b)
        rex, rpc, rn, _ = compare(as_written, b, d)
        tot.update(ex=ex, pc=pc, rex=rex)
        print("%-32s %4d notes, aligned %+d sixteenths: same pitch class at the same place as the reference %3.0f%%; of "
              "those, the same octave %3.0f%% (as written, before moving: %3.0f%%)" % (
                  name, n, d, 100.0 * pc / n, 100.0 * ex / max(1, pc), 100.0 * rex / max(1, rpc)), flush=True)
    if len(a.pair) > 1 and tot["pc"]:
        print("all: of %d notes matching the reference in pitch class and place, %.0f%% match its octave too (as "
              "written %.0f%%)" % (tot["pc"], 100.0 * tot["ex"] / tot["pc"], 100.0 * tot["rex"] / tot["pc"]))
