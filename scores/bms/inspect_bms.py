"""inspect_bms.py <package folder or chart file>: report what a BMS package's keysounds and chart look like (how
its files are named, how many carry a pitch in the name), to judge before converting whether it will read well.
Run as: python -I inspect_bms.py <path>"""
import os, sys, collections
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import bmslib as B

sys.stdout.reconfigure(encoding="utf-8")


def pick_chart(p):
    if os.path.isfile(p):
        return p
    best, bn = None, -1
    for root, _, files in os.walk(p):
        for f in files:
            if f.lower().endswith((".bms", ".bme", ".bml", ".pms")):
                fp = os.path.join(root, f)
                try:
                    n = len(B.parse_chart(fp)["objects"])
                except Exception:
                    continue
                if n > bn:
                    best, bn = fp, n
    return best


def main(p):
    chart = pick_chart(p)
    folder = os.path.dirname(chart)
    ch = B.parse_chart(chart)
    h = ch["header"]
    print("chart:", chart)
    print("title:", h.get("TITLE"), "| artist:", h.get("ARTIST"), "| genre:", h.get("GENRE"), "| BPM:", h.get("BPM"))
    wav = ch["wav"]
    print("#WAV definitions:", len(wav))
    names = [wav[k] for k in sorted(wav)]
    step = max(1, len(names) // 25)
    print("25 spread examples:", [names[i] for i in range(0, len(names), step)][:25])

    starts, tempos, stops, last = B.build_timing(ch)
    f = B.make_beat_to_sec(tempos, stops)
    song_len = f(starts[last + 1])

    # sound-carrying objects
    kinds = collections.Counter()
    use = collections.Counter()  # def id -> object count
    times = collections.defaultdict(list)  # def id -> start seconds
    for meas, c, frac, v in ch["objects"]:
        k = B.classify_channel(c)
        if k not in ("bgm", "play", "ln", "invisible"):
            continue
        if v == ch["lnobj"] and k == "play":
            continue
        kinds[k] += 1
        use[v] += 1
        beat = starts[meas] + frac * 4.0 * ch["measure_len"].get(meas, 1.0)
        times[v].append(f(beat))
    total_obj = sum(use.values())
    print("objects by channel kind:", dict(kinds), "| total sound objects:", total_obj)

    dec = {k: B.decode_name(n) for k, n in wav.items()}
    sc_defs = collections.Counter(d["scheme"] or "none" for d in dec.values())
    sc_objs = collections.Counter()
    for k, n in use.items():
        if k in dec:
            sc_objs[dec[k]["scheme"] or "none"] += n
    print("naming scheme by definitions:", dict(sc_defs))
    print("naming scheme by objects:   ", {k: f"{v} ({100.0*v/total_obj:.0f}%)" for k, v in sc_objs.items()})
    ex = collections.defaultdict(list)
    for k in sorted(wav):
        s = dec[k]["scheme"] or "none"
        if len(ex[s]) < 6 and s != "none":
            ex[s].append(wav[k])
    for s, l in ex.items():
        print("  examples", s, l)

    # groups
    gd, go = collections.Counter(), collections.Counter()
    for k, d in dec.items():
        gd[d["group"]] += 1
        go[d["group"]] += use.get(k, 0)
    print("groups (defs / objects):")
    for g, n in gd.most_common(30):
        tag = " [drum-ish]" if B.DRUM_RE.search(g) else ""
        print(f"  {g}: {n} / {go[g]}{tag}")

    # durations
    dur = {}
    missing = 0
    for k, n in wav.items():
        if k not in use:
            continue
        path = B.resolve_audio(folder, n)
        if path is None:
            missing += 1
            continue
        dur[k] = B.audio_duration(path)
    print("referenced keysounds with no audio file found:", missing, "| song length (s): %.1f" % song_len)
    buckets = [("<1s", 0, 1), ("1-4s", 1, 4), ("4-10s", 4, 10), (">10s", 10, 1e9)]
    for label, a, b in buckets:
        ks = [k for k, d in dur.items() if d is not None and a <= d < b]
        print(f"  {label}: {len(ks)} keysounds, {sum(use[k] for k in ks)} objects")
    longs = [(k, d) for k, d in dur.items() if d is not None and d >= 10]
    iv = []
    for k, d in sorted(longs, key=lambda x: -x[1]):
        print(f"  long: {wav[k]} {d:.1f}s used {use[k]}x group={dec[k]['group']}")
        for t in times[k]:
            iv.append((t, t + d))
    iv.sort()
    cov, cur = 0.0, None
    for a, b in iv:
        b = min(b, song_len)
        if cur is None or a > cur[1]:
            if cur:
                cov += cur[1] - cur[0]
            cur = [a, b]
        else:
            cur[1] = max(cur[1], b)
    if cur:
        cov += cur[1] - cur[0]
    print(f"  time covered by >10 s sounds: {cov:.1f} s of {song_len:.1f} s ({100*cov/max(song_len,1):.0f}%)")
    # keysounds per second bucket for pitched ones: median durations
    pd = sorted(d for k, d in dur.items() if d is not None and dec[k]["scheme"] == "mid2bms")
    if pd:
        print(f"  mid2bms keysound duration median {pd[len(pd)//2]:.2f}s, max {pd[-1]:.1f}s")


if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser(description="What a BMS package's keysound names and chart look like.")
    ap.add_argument("path", help="package folder or chart file")
    main(ap.parse_args().path)
