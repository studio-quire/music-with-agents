"""The shape of a piece at a glance: for each block of bars, which tracks play (with note counts),
how many drum hits, and how much of it repeats an earlier bar.

  python -I form_map.py <score.txt> [--block 8] [--top 6]

A bar that only doubles another track ('=name') counts as empty here, so doubled tracks are undercounted.
Written by Claude Fable 5.2 (2026-11-18).
"""
import re
import sys


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    import argparse
    ap = argparse.ArgumentParser(description="A piece's shape, block by block of bars.")
    ap.add_argument("score")
    ap.add_argument("--block", type=int, default=8, help="bars per row")
    ap.add_argument("--top", type=int, default=6, help="tracks shown per row")
    a = ap.parse_args()
    block, top = a.block, a.top
    lines = open(a.score, encoding="utf-8").read().splitlines()
    print(lines[0][:150])
    bars, bar = {}, None
    for line in lines:
        m = re.match(r"\[(-?\d+)\]", line)
        if m:
            bar = int(m[1])
            bars[bar] = {}
            continue
        if bar is None or ": " not in line:
            continue
        name, text = line.split(": ", 1)
        text = text.strip()
        ref = re.fullmatch(r"=(\d+)", text)
        if name == "drums":
            if ref:
                n = bars.get(int(ref[1]), {}).get("drums", (0, False))[0]
            elif re.match(r"\d", text):
                n = len(text.split()) // 2
            else:
                n = sum(1 for ch in re.sub(r"[a-z]+: ", "", text) if ch not in ". |") if "brk" not in text else \
                    sum(1 for ch in re.sub(r"\| brk:.*", "", re.sub(r"[a-z]+: ", "", text)) if ch not in ". |") + text.count("brk") - 1
            bars[bar]["drums"] = (n, bool(ref))
        else:
            if ref:
                n = bars.get(int(ref[1]), {}).get(name, (0, False))[0]
            else:
                n = len(text.split()) // 2
            bars[bar][name] = (n, bool(ref))
    if not bars:
        return
    first, last = min(bars), max(bars)
    for start in range(first - (first - 1) % block, last + 1, block):
        tot, rep, lines_n, rep_n, drums = {}, 0, 0, 0, 0
        for b in range(start, start + block):
            for name, (n, r) in bars.get(b, {}).items():
                if name == "drums":
                    drums += n
                    continue
                tot[name] = tot.get(name, 0) + n
                lines_n += 1
                rep_n += r
        names = sorted(tot.items(), key=lambda kv: -kv[1])[:top]
        share = f"{100 * rep_n // lines_n:3d}%" if lines_n else "   -"
        print(f"{start:4d}-{start + block - 1:<4d} drums {drums:4d}  repeats {share}  " +
              "  ".join(f"{k} {v}" for k, v in names if v))


if __name__ == "__main__":
    main()
