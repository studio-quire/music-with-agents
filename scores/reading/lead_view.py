"""A score cut down for reading tunes: the header, then per bar only the chosen tracks, plus one
line saying whether the drums play and what the lowest pitched note is (a guess at the bass).
Uncertain notes ('?') are dropped unless --keep-uncertain.

  python -I lead_view.py <score.txt> track[,track...] [--keep-uncertain] [--bars 1-40]
  python -I lead_view.py <score.txt>            lists the tracks with their note counts

Written by Claude Fable 5.2 (2026-11-18).
"""
import re
import sys

NOTE = {"c": 0, "d": 2, "e": 4, "f": 5, "g": 7, "a": 9, "b": 11}
NAMES = ["c", "c#", "d", "d#", "e", "f", "f#", "g", "g#", "a", "a#", "b"]


def midi(name):
    m = re.fullmatch(r"([a-g])(#?)(-?\d)", name)
    return 12 * (int(m[3]) + 1) + NOTE[m[1]] + (m[2] == "#") if m else None


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    import argparse
    ap = argparse.ArgumentParser(description="A score cut down to chosen tracks, for reading tunes.")
    ap.add_argument("score")
    ap.add_argument("tracks", nargs="?", help="comma-separated track names (none: list the tracks)")
    ap.add_argument("--keep-uncertain", action="store_true", help="keep notes marked '?'")
    ap.add_argument("--bars", help="a range of bars, e.g. 1-40")
    a = ap.parse_args()
    keep = a.keep_uncertain
    lo, hi = map(int, a.bars.split("-")) if a.bars else (-10 ** 6, 10 ** 6)
    lines = open(a.score, encoding="utf-8").read().splitlines()
    head = [l for l in lines if l.startswith("#")]
    if not a.tracks:
        print("\n".join(head[:3]))
        return
    want = [t.strip().lower() for t in a.tracks.split(",")]
    print(head[0])
    print("# lead view: " + ", ".join(want) + "; per bar '~' = drums playing, low = lowest sure pitched note in any track")
    bar, body, drums, low = None, [], False, None

    def flush():
        if bar is None or not (lo <= bar <= hi):
            return
        if body or drums or low is not None:
            tag = ("~" if drums else "") + (f" low {NAMES[low % 12]}{low // 12 - 1}" if low is not None else "")
            print(f"[{bar}]{tag}")
            for b in body:
                print(b)

    for line in lines:
        m = re.match(r"\[(-?\d+)\](.*)", line)
        if m:
            flush()
            bar, body, drums, low = int(m[1]), [], False, None
            if m[2].strip():
                body.append("  " + m[2].strip())
            continue
        if bar is None or ": " not in line:
            continue
        name, text = line.split(": ", 1)
        if name == "drums":
            drums = True
            continue
        if not re.fullmatch(r"=\d+", text.strip()):
            toks = text.split()
            for tok in toks[1::2]:
                for x in tok.split("/")[0].split("+"):
                    if not x.endswith("?"):
                        v = midi(x)
                        if v is not None and (low is None or v < low):
                            low = v
        if name.lower() in want:
            if not keep and not text.startswith("="):    # '=N' and '=name' (a doubled track) stay as they are
                toks, out = text.split(), []
                for pos, tok in zip(toks[0::2], toks[1::2]):
                    pitches, _, length = tok.partition("/")
                    sure = [x for x in pitches.split("+") if not x.endswith("?")]
                    if sure:
                        out.append(f"{pos} {'+'.join(sure)}" + (f"/{length}" if length else ""))
                text = " ".join(out)
            if text:
                body.append(f"{name}: {text}")
    flush()


if __name__ == "__main__":
    main()
