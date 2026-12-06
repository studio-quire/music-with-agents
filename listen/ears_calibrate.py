"""How far ears.py can be trusted: both models scored on audio whose answer is known.

    python ears_calibrate.py embed  --sets DIR [--cache DIR]      run the models over every set (cached)
    python ears_calibrate.py report --sets DIR [--cache DIR] [--reference FILE]
                                    the numbers, printed; all of them to CACHE/calibration.json, and what ears.py
                                    prints beside an ask to data/ears_reference.json (or FILE)

The sets, each a folder under DIR (any that are missing are skipped):
  audioset/bg     clips of AudioSet's evaluation set (400 were used, four random row groups), with labels.json
                  {file: [labels]}: the background ears.py's z scores are measured against (`embed` writes it
                  to data/background-<model>.npy)
  audioset/test   more evaluation clips, labels.json the same (493 were used: of the twelve row groups richest in
                  the classes asked about, every clip of those or related classes and every third other one).
                  Held out from the tagger's training, labelled by people, real-world and noisy. They were read
                  from huggingface.co/datasets/agkphysics/AudioSet's eval parquet by whole row groups (the audio
                  sits in one dictionary page per 100 clips, so a single clip can't be fetched)
  real            real recordings with a known class, manifest.json [{"file", "class", ...}]; the classes used
                  are in REAL_TRUTH, REAL_INSTR and the animal sets below (goose, car_horn, trumpet, whistling...)
  sonatina        one tune on Sonatina's patches (ears_sets.py sonatina), manifest.json from it
  mixes           real calls laid into a mix at set levels (ears_sets.py mixes), manifest.json from it
The asks are a composer's own words, fixed before any scoring (ASKS below); nothing was tuned to a result. Change
ASKS, TAGGER and the truth tables to calibrate your own contrasts.

Claude Opus 5.5, 2026-11-20.
"""
import json
import math
import os
import sys

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import ears  # noqa: E402

CAL = CACHE = None          # set from --sets and --cache
MODELS = ["ast", "clap_music", "clap_general"]

ASKS = {
    "goose": ["a goose honking", "a trumpet", "a kazoo", "a car horn"],
    "whistle": ["a person whistling", "a flute"],
    "hum": ["people humming quietly", "a choir"],
    "fiddle": ["a folk fiddle played plainly", "a classical violin with vibrato"],
    "animal": ["an animal", "a musical instrument"],
}
# each ask's tagger classes (the tagger's answer to a contrast is the ask whose classes score highest)
TAGGER = {"a goose honking": ["Goose", "Honk"], "a trumpet": ["Trumpet"], "a car horn": ["Vehicle horn, car horn, honking"],
          "a kazoo": [], "a person whistling": ["Whistling"], "a flute": ["Flute"], "people humming quietly": ["Humming"],
          "a choir": ["Choir"], "a folk fiddle played plainly": ["Folk music", "Traditional music", "Bluegrass", "Country"],
          "a classical violin with vibrato": ["Classical music"], "an animal": ["Animal"], "a musical instrument": ["Musical instrument"]}
# AudioSet labels that make a clip a known answer to an ask (exclusive within each contrast)
AS_TRUTH = {"a goose honking": {"Goose", "Honk"}, "a trumpet": {"Trumpet"}, "a car horn": {"Vehicle horn, car horn, honking"},
            "a person whistling": {"Whistling"}, "a flute": {"Flute"}, "people humming quietly": {"Humming"},
            "a choir": {"Choir"}}
REAL_TRUTH = {"goose": "a goose honking", "trumpet": "a trumpet", "kazoo": "a kazoo", "car_horn": "a car horn",
              "whistling": "a person whistling", "flute": "a flute", "humming": "people humming quietly", "choir": "a choir",
              "fiddle_folk": "a folk fiddle played plainly", "violin_classical": "a classical violin with vibrato"}
SON_TRUTH = {"trumpet": "a trumpet", "flute": "a flute", "flute-plain": "a flute", "choir": "a choir",
             "violin-vibrato": "a classical violin with vibrato"}
RELATED = {"Animal", "Violin, fiddle", "Folk music", "Classical music", "Bird", "Fowl", "Duck"}
ANIMAL_YES = {"goose", "other_animal"}
ANIMAL_NO = {"trumpet", "car_horn", "kazoo", "flute", "clarinet", "violin_classical", "fiddle_folk", "choir",
             "other_not_animal", "female_singer", "male_singer"}
# instruments for the "what is it" check: a CLAP label and the tagger's class for each
INSTR = {"a violin": "Violin, fiddle", "a string section": "String section", "a viola": None, "a cello": "Cello",
         "a plucked double bass": "Double bass", "a flute": "Flute", "a clarinet": "Clarinet", "an oboe": None,
         "a bassoon": None, "a trumpet": "Trumpet", "a french horn": "French horn", "a trombone": "Trombone",
         "a tuba": None, "a piano": "Piano", "a glockenspiel": "Glockenspiel", "a xylophone": "Marimba, xylophone",
         "a harp": "Harp", "a choir": "Choir", "a saxophone": "Saxophone", "a guitar": "Guitar",
         "a person whistling": "Whistling", "a kazoo": None, "a goose": "Goose", "a car horn": "Vehicle horn, car horn, honking",
         "people humming": "Humming", "a singer": "Singing"}
REAL_INSTR = {"trumpet": "a trumpet", "flute": "a flute", "clarinet": "a clarinet", "violin_classical": "a violin",
              "fiddle_folk": "a violin", "choir": "a choir", "whistling": "a person whistling", "kazoo": "a kazoo",
              "goose": "a goose", "car_horn": "a car horn", "humming": "people humming", "female_singer": "a singer",
              "male_singer": "a singer"}


# ---------------------------------------------------------------- the sets

def sets():
    """{set: [(path, meta)]}"""
    out = {}
    for name in ("bg", "test"):
        d = os.path.join(CAL, "audioset", name)
        if not os.path.exists(os.path.join(d, "labels.json")):
            continue
        lab = json.load(open(os.path.join(d, "labels.json"), encoding="utf-8"))
        out[f"audioset_{name}"] = [(os.path.join(d, f), {"labels": l, "recording": f}) for f, l in sorted(lab.items())]
    for name in ("real", "sonatina", "mixes"):
        mf = os.path.join(CAL, name, "manifest.json")
        try:
            out[name] = [(os.path.join(CAL, name, m["file"]), m) for m in json.load(open(mf, encoding="utf-8"))
                         if os.path.exists(os.path.join(CAL, name, m["file"]))]
        except (OSError, ValueError):  # not made yet, or being written
            pass
    return out


def chunks_of(path):
    """The file cut as ears.py cuts a stretch: 10 s windows, hop 5 s (one window if it fits)."""
    x, sr = ears.load(path)
    return [x[s:e] for s, e in ears.windows(len(x), sr, 10.0, 5.0)], sr


def embed():
    os.makedirs(CACHE, exist_ok=True)
    S = sets()
    for model in MODELS:
        if model == "ast":
            m = ears.Tagger(3)
        else:
            m = ears.Clap(model.split("_")[1], 3)
        for name in sorted(S, key=lambda n: n.startswith("audioset")):
            items = S[name]
            if name == "audioset_test":
                # CLAP only where a test clip answers one of the asks; the tagger also on clips of related
                # classes and every third other clip (negatives for its presence check)
                answers = set().union(*AS_TRUTH.values())
                if model != "ast":
                    items = [(p, meta) for p, meta in items if set(meta["labels"]) & answers]
                else:
                    items = [(p, meta) for k, (p, meta) in enumerate(items)
                             if set(meta["labels"]) & (answers | RELATED) or k % 3 == 0]
            path = os.path.join(CACHE, f"{name}-{model}.npz")
            have = dict(np.load(path)) if os.path.exists(path) else {}
            todo = [(p, meta) for p, meta in items if key(p) not in have]
            for i, (p, meta) in enumerate(todo):
                try:
                    ch, sr = chunks_of(p)
                except Exception as e:  # an unreadable download: skipped and said so
                    print("  skip", p, e, flush=True)
                    continue
                if model == "ast":
                    have[key(p)] = m.probs([ears.resample(c, sr, ears.AST_SR) for c in ch]).astype(np.float32)
                else:
                    have[key(p)] = m.audio([ears.resample(c, sr, ears.CLAP_SR) for c in ch]).astype(np.float32)
                if (i + 1) % 100 == 0:
                    np.savez(path, **have)
                    print(f"  {model} {name} {i + 1}/{len(todo)}", flush=True)
            np.savez(path, **have)
            print(model, name, len(have), flush=True)
        if model != "ast":
            bg = np.load(os.path.join(CACHE, f"audioset_bg-{model}.npz"))
            B = np.stack([v.mean(0) / np.linalg.norm(v.mean(0)) for v in bg.values()])
            np.save(os.path.join(ears.DATA, f"background-{m.name.split('/')[-1]}.npy"), B)
            print("background", B.shape, flush=True)
        del m


def key(p):
    return os.path.relpath(p, CAL).replace("\\", "/").replace("/", "|")


# ---------------------------------------------------------------- scoring

def wilson(k, n, z=1.96):
    if n == 0:
        return (float("nan"), float("nan"))
    p = k / n
    d = 1 + z * z / n
    c = (p + z * z / (2 * n)) / d
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return (c - h, c + h)


def auc(pos, neg):
    pos, neg = np.asarray(pos), np.asarray(neg)
    if not len(pos) or not len(neg):
        return float("nan")
    return float(((pos[:, None] > neg[None, :]).mean() + 0.5 * (pos[:, None] == neg[None, :]).mean()))


class Scorer:
    def __init__(self):
        self.S = sets()
        self.c = {}
        for name in self.S:
            for model in MODELS:
                p = os.path.join(CACHE, f"{name}-{model}.npz")
                if os.path.exists(p):
                    self.c[(name, model)] = dict(np.load(p))
        import transformers  # noqa: F401  (labels from the tagger's config, without loading it)
        from transformers import AutoConfig
        cfg = AutoConfig.from_pretrained(ears.snapshot(ears.AST_MODEL))
        self.labels = [cfg.id2label[i] for i in range(len(cfg.id2label))]
        self.claps = {}

    def clap(self, model):
        if model not in self.claps:
            self.claps[model] = ears.Clap(model.split("_")[1], 3)
        return self.claps[model]

    def get(self, name, model, path):
        return self.c.get((name, model), {}).get(key(path))

    def ask_scores(self, model, emb, asks):
        """(raw, z) per ask for one clip's window embeddings, as ears.ask_scores computes them."""
        cl = self.clap(model)
        T = cl.text(asks)
        bg = np.load(os.path.join(ears.DATA, f"background-{cl.name.split('/')[-1]}.npy"))
        sims = emb @ T.T
        b = bg @ T.T
        return sims.mean(0), ((sims - b.mean(0)) / (b.std(0) + 1e-6)).mean(0)

    def tag_scores(self, P, asks):
        m = P.mean(0)
        return np.array([max([m[self.labels.index(c)] for c in TAGGER[a]], default=-1.0) for a in asks])

    def items(self, contrast):
        """[(set, path, true ask, recording)] answering one contrast."""
        asks = ASKS[contrast]
        out = []
        for name in ("audioset_test",):          # not the background clips: z is measured against them
            for p, meta in self.S.get(name, []):
                hits = [a for a in asks if a in AS_TRUTH and AS_TRUTH[a] & set(meta["labels"])]
                if len(hits) == 1:
                    out.append((name, p, hits[0], "audioset"))
        for p, meta in self.S.get("real", []):
            a = REAL_TRUTH.get(meta["class"])
            if a in asks:
                out.append(("real", p, a, meta.get("recording", p)))
        for p, meta in self.S.get("sonatina", []):
            a = SON_TRUTH.get(meta["class"])
            if a in asks:
                out.append(("sonatina", p, a, "sonatina"))
        return out

    def contrast(self, contrast):
        asks = ASKS[contrast]
        rows = []
        for name, p, truth, rec in self.items(contrast):
            r = {"set": name, "file": os.path.basename(p), "truth": truth, "recording": rec}
            for model in ("clap_music", "clap_general"):
                e = self.get(name, model, p)
                if e is None:
                    continue
                raw, z = self.ask_scores(model, e, asks)
                r[model] = {"raw": raw.tolist(), "z": z.tolist()}
            P = self.get(name, "ast", p)
            if P is not None:
                r["ast"] = self.tag_scores(P, asks).tolist()
            rows.append(r)
        return asks, rows


def summarise(asks, rows, method, field=None):
    """Accuracy of the top choice, overall and per true ask; pairwise (true vs each other ask) accuracy and
    margins (in the method's units) for the margin table."""
    per = {a: [0, 0] for a in asks}
    pairs = []
    for r in rows:
        if method not in r:
            continue
        s = np.array(r[method][field] if field else r[method], dtype=float)
        ti = asks.index(r["truth"])
        usable = [i for i in range(len(asks)) if not (method == "ast" and not TAGGER[asks[i]])]
        if ti not in usable:
            continue
        best = max(usable, key=lambda i: s[i])
        per[r["truth"]][0] += best == ti
        per[r["truth"]][1] += 1
        for j in usable:
            if j != ti:
                pairs.append((r["truth"], asks[j], float(s[ti] - s[j])))
    k = sum(v[0] for v in per.values())
    n = sum(v[1] for v in per.values())
    return {"top1": (k, n), "per": {a: tuple(v) for a, v in per.items() if v[1]}, "pairs": pairs}


def fmt(kn):
    k, n = kn
    if not n:
        return "  -  "
    lo, hi = wilson(k, n)
    return f"{k}/{n} {k / n:4.0%} ({lo:.0%}-{hi:.0%})"


def report(reference=None):
    sys.stdout.reconfigure(encoding="utf-8")
    sc = Scorer()
    result = {}
    margins = {"clap_music": [], "clap_general": []}
    print("== Contrasts, the composer's own asks: share where the true description ranks first (95% interval)")
    for contrast in ("goose", "whistle", "hum", "fiddle"):
        asks, rows = sc.contrast(contrast)
        result[contrast] = {"asks": asks, "rows": rows}
        print(f"\n-- {contrast}: {' / '.join(asks)}   ({len(rows)} clips)")
        for subset in ("all", "real", "audioset", "sonatina"):
            rs = [r for r in rows if subset == "all" or r["set"].startswith(subset)]
            if not rs:
                continue
            line = [f"  {subset:9}"]
            for method, field in (("clap_music", "z"), ("clap_music", "raw"), ("clap_general", "z"), ("ast", None)):
                s = summarise(asks, rs, method, field)
                line.append(f"{method}{'/' + field if field else ''}: {fmt(s['top1'])}")
            print("  ".join(line))
        for method, field in (("clap_music", "z"), ("clap_music", "raw"), ("clap_general", "z"), ("clap_general", "raw"), ("ast", None)):
            s = summarise(asks, rows, method, field)
            print(f"    {method + ('/' + field if field else ''):17} per true ask: " + "; ".join(f"{a} {fmt(v)}" for a, v in s["per"].items()))
            if method.startswith("clap") and field == "z":
                margins[method] += s["pairs"]
                d = np.array([p[2] for p in s["pairs"]])
                big = [(t, (np.abs(d) >= t)) for t in (1.0, 1.5)]
                print(" " * 22 + "when the margin over a rival is at least " + "; ".join(
                    f"{t:g} z: right {int((d[m] > 0).sum())}/{int(m.sum())}" for t, m in big))
        if len(asks) == 2:
            # the two asks' difference, as a score of its own: how well it parts the two kinds of clip
            for method in ("clap_music", "clap_general"):
                for field in ("z", "raw"):
                    da = [r[method][field][0] - r[method][field][1] for r in rows if method in r and r["truth"] == asks[0]]
                    db = [r[method][field][0] - r[method][field][1] for r in rows if method in r and r["truth"] == asks[1]]
                    if da and db:
                        print(f"    {method}/{field} difference (first ask minus second): AUC {auc(da, db):.2f};"
                              f" {asks[0]} median {np.median(da):+.2f} (IQR {np.percentile(da, 25):+.2f} to {np.percentile(da, 75):+.2f}),"
                              f" {asks[1]} median {np.median(db):+.2f} (IQR {np.percentile(db, 25):+.2f} to {np.percentile(db, 75):+.2f})")
                        result.setdefault("diff", {})[f"{contrast}/{method}/{field}"] = {
                            "auc": auc(da, db), "a": [float(np.median(da)), float(np.percentile(da, 25)), float(np.percentile(da, 75))],
                            "b": [float(np.median(db)), float(np.percentile(db, 25)), float(np.percentile(db, 75))]}
        # one ask across clips: does its score rise when its answer is there? (AUC against the rivals' clips,
        # and the gap in means in units of the clips' spread: what a difference between two renders is worth)
        for method in ("clap_music", "clap_general", "ast"):
            cells = []
            for i, t in enumerate(asks):
                if method == "ast" and not TAGGER[t]:
                    continue
                get = (lambda r: r[method]["z"][i]) if method != "ast" else (lambda r: r["ast"][i])
                pos = [get(r) for r in rows if method in r and r["truth"] == t]
                neg = [get(r) for r in rows if method in r and r["truth"] != t]
                if pos and neg and method != "ast":
                    q = lambda v: [float(np.median(v)), float(np.percentile(v, 25)), float(np.percentile(v, 75))]
                    result.setdefault("asks", {}).setdefault(method, {})[t] = {
                        "contrast": contrast, "own": q(pos), "rivals": q(neg), "auc": auc(pos, neg), "n": [len(pos), len(neg)]}
                if pos and neg:
                    sd = np.sqrt((np.var(pos) + np.var(neg)) / 2) + 1e-9
                    cells.append(f"{t}: AUC {auc(pos, neg):.2f}, gap {(np.mean(pos) - np.mean(neg)) / sd:.1f} sd"
                                 + (f" ({np.mean(pos) - np.mean(neg):.2f} z, sd {sd:.2f})" if method != "ast" else ""))
            print(f"    {method:13} same ask across clips: " + "; ".join(cells))
        # each true class's mean z for every ask: where the model's pull goes
        for method in ("clap_music",):
            print(f"    mean z ({method}) by true ask, columns {asks}:")
            for a in asks:
                zs = [r[method]["z"] for r in rows if r["truth"] == a and method in r]
                if zs:
                    print(f"      {a:34} " + "  ".join(f"{v:+.2f}" for v in np.mean(zs, 0)))

    # fiddle: era kept apart from style (old recordings on both sides)
    asks, rows = result["fiddle"]["asks"], result["fiddle"]["rows"]
    print("\n== The fiddle contrast by era (real recordings): clap_music/z top-1")
    by = {}
    for p, m in sc.S.get("real", []):
        if m["class"] in ("fiddle_folk", "violin_classical"):
            era = str(m.get("era", ""))
            yr = int(era[:4]) if era[:4].isdigit() else None
            by[os.path.basename(p)] = "old" if yr and yr < 1960 else ("modern" if yr else "unknown")
    for era in ("old", "modern", "unknown"):
        rs = [r for r in rows if r["set"] == "real" and by.get(r["file"]) == era]
        if rs:
            for method in ("clap_music", "clap_general"):
                s = summarise(asks, rs, method, "z")
                print(f"  {era:8} {method}: {fmt(s['top1'])}  " + "; ".join(f"{a} {fmt(v)}" for a, v in s["per"].items()))
            s = summarise(asks, rs, "ast", None)
            print(f"  {era:8} ast: {fmt(s['top1'])}  " + "; ".join(f"{a} {fmt(v)}" for a, v in s["per"].items()))

    print("\n== Margin of the true ask over a rival (pairwise, all contrasts pooled): share right by margin")
    result["margins"] = {}
    for method, pairs in margins.items():
        d = np.array([p[2] for p in pairs])
        if not len(d):
            continue
        edges = [0, 0.25, 0.5, 1.0, 1.5, 2.5, 99]
        line = []
        tab = []
        for lo, hi in zip(edges[:-1], edges[1:]):
            inb = (np.abs(d) >= lo) & (np.abs(d) < hi)
            n = int(inb.sum())
            k = int((d[inb] > 0).sum())
            tab.append((lo, hi, k, n))
            line.append(f"|m| {lo:g}-{hi:g}: {k}/{n} {k / n if n else float('nan'):.0%}")
        result["margins"][method] = tab
        print(f"  {method}: " + ";  ".join(line))

    print("\n== Animal or not: the tagger's Animal class, and CLAP 'an animal' minus 'a musical instrument' (z)")
    pos, neg, cpos, cneg = [], [], [], []
    for p, m in sc.S.get("real", []):
        cls = m["class"]
        if cls not in ANIMAL_YES | ANIMAL_NO:
            continue
        P = sc.get("real", "ast", p)
        e = sc.get("real", "clap_music", p)
        if P is not None:
            (pos if cls in ANIMAL_YES else neg).append(P.mean(0)[sc.labels.index("Animal")])
        if e is not None:
            raw, z = sc.ask_scores("clap_music", e, ASKS["animal"])
            (cpos if cls in ANIMAL_YES else cneg).append(z[0] - z[1])
    for p, m in sc.S.get("sonatina", []):
        P = sc.get("sonatina", "ast", p)
        e = sc.get("sonatina", "clap_music", p)
        if P is not None:
            neg.append(P.mean(0)[sc.labels.index("Animal")])
        if e is not None:
            cneg.append(np.subtract(*sc.ask_scores("clap_music", e, ASKS["animal"])[1]))
    for nm, a_, b_ in (("tagger Animal", pos, neg), ("clap z diff", cpos, cneg)):
        a_, b_ = np.array(a_), np.array(b_)
        if len(a_) and len(b_):
            thr = 0.5 if nm.startswith("tagger") else 0.0
            print(f"  {nm}: AUC {auc(a_, b_):.3f}; animals {len(a_)} (median {np.median(a_):.2f}, over {thr}: {(a_ > thr).mean():.0%}),"
                  f" not {len(b_)} (median {np.median(b_):.2f}, over {thr}: {(b_ > thr).mean():.0%})")
    result["animal"] = {"tagger": [list(map(float, pos)), list(map(float, neg))], "clap": [list(map(float, cpos)), list(map(float, cneg))]}

    print("\n== What is it: the top instrument among 26 (Sonatina's patches, and real recordings)")
    labels = list(INSTR)
    for setname, truth_of in (("sonatina", lambda m: m["label"]), ("real", lambda m: REAL_INSTR.get(m["class"]))):
        for method in ("clap_music", "clap_general", "ast"):
            k = n = k3 = 0
            wrong = []
            for p, m in sc.S.get(setname, []):
                t = truth_of(m)
                if t is None:
                    continue
                if method == "ast":
                    P = sc.get(setname, method, p)
                    if P is None or INSTR.get(t) is None:
                        continue
                    pool = [l for l in labels if INSTR[l]]
                    s = np.array([P.mean(0)[sc.labels.index(INSTR[l])] for l in pool])
                else:
                    e = sc.get(setname, method, p)
                    if e is None:
                        continue
                    pool = labels
                    s = sc.ask_scores(method, e, pool)[1]
                order = [pool[i] for i in np.argsort(-s)]
                n += 1
                k += order[0] == t
                k3 += t in order[:3]
                if order[0] != t and setname == "sonatina":
                    wrong.append(f"{m['class']}->{order[0][2:] if order[0].startswith('a ') else order[0]}")
            if n:
                print(f"  {setname:8} {method:13} top-1 {fmt((k, n))}, top-3 {k3}/{n}" + (f"   wrong: {', '.join(wrong)}" if wrong else ""))

    print("\n== The tagger on the real recordings: its own class for each, and what it names first")
    REAL_TAG = {"goose": ["Goose", "Honk"], "car_horn": ["Vehicle horn, car horn, honking"], "trumpet": ["Trumpet"],
                "flute": ["Flute"], "clarinet": ["Clarinet"], "fiddle_folk": ["Violin, fiddle"],
                "violin_classical": ["Violin, fiddle"], "whistling": ["Whistling"], "humming": ["Humming"],
                "choir": ["Choir"], "kazoo": [], "female_singer": ["Female singing"], "male_singer": ["Male singing"],
                "other_animal": ["Animal"], "other_not_animal": []}
    from collections import Counter, defaultdict
    groups = defaultdict(list)
    for p, m in sc.S.get("real", []):
        P = sc.get("real", "ast", p)
        if P is not None:
            groups[m["class"]].append(P.mean(0))
    result["tagger_real"] = {}
    for cls, Ps in sorted(groups.items()):
        Ps = np.array(Ps)
        firsts = Counter(next(sc.labels[i] for i in np.argsort(-v) if sc.labels[i] not in ears.GENERIC | {"Music"}) for v in Ps)
        own = REAL_TAG.get(cls, [])
        s = Ps[:, [sc.labels.index(c) for c in own]].max(1) if own else None
        line = f"  {cls:17} n={len(Ps):2d}"
        if s is not None:
            line += f"  {'/'.join(own)[:24]:24} median {np.median(s):.2f}, >0.2 {(s > 0.2).mean():4.0%}, >0.05 {(s > 0.05).mean():4.0%}"
            result["tagger_real"][cls] = {"median": float(np.median(s)), "over20": float((s > 0.2).mean()), "over05": float((s > 0.05).mean())}
        print(line + "   first: " + ", ".join(f"{k} {v}" for k, v in firsts.most_common(4)))

    print("\n== The tagger on AudioSet's held-out clips (bg and test): presence of each class, AUC and hits at 0.5 / 0.2")
    allP, allL = [], []
    for name in ("audioset_bg", "audioset_test"):
        for p, m in sc.S.get(name, []):
            P = sc.get(name, "ast", p)
            if P is not None:
                allP.append(P.mean(0))
                allL.append(set(m["labels"]))
    allP = np.array(allP)
    result["tagger_audioset"] = {}
    for cls in () if not len(allP) else ("Goose", "Honk", "Animal", "Trumpet", "Vehicle horn, car horn, honking", "Whistling", "Flute", "Humming",
                "Choir", "Violin, fiddle", "Folk music", "Classical music", "Music"):
        i = sc.labels.index(cls)
        y = np.array([cls in l for l in allL])
        if y.sum() == 0:
            continue
        a_ = auc(allP[y, i], allP[~y, i])
        hit5, fa5 = (allP[y, i] > 0.5).mean(), (allP[~y, i] > 0.5).mean()
        hit2, fa2 = (allP[y, i] > 0.2).mean(), (allP[~y, i] > 0.2).mean()
        result["tagger_audioset"][cls] = {"n": int(y.sum()), "auc": a_, "hit50": hit5, "false50": fa5, "hit20": hit2, "false20": fa2}
        print(f"  {cls:32} n={int(y.sum()):3d}  AUC {a_:.3f}   >0.5: {hit5:4.0%} of them, {fa5:5.1%} of others"
              f"   >0.2: {hit2:4.0%}, {fa2:5.1%}")

    if "mixes" in sc.S:
        # written for geese laid into a band (the contrast measured); other calls want their own asks and classes here
        print("\n== Real calls laid into a mix (the bed alone has none)")
        res = {}
        for p, m in sc.S["mixes"]:
            P = sc.get("mixes", "ast", p)
            e = sc.get("mixes", "clap_music", p)
            if P is None or e is None:
                continue
            g = max(P.mean(0)[sc.labels.index("Goose")], P.mean(0)[sc.labels.index("Honk")])
            raw, z = sc.ask_scores("clap_music", e, ASKS["goose"])
            zg = sc.ask_scores("clap_general", sc.get("mixes", "clap_general", p), ASKS["goose"])[1]
            za = sc.ask_scores("clap_music", e, ASKS["animal"])[1]
            k = "bed" if m["class"] == "none" else f"{m.get('rel_db', m.get('rel_to_built_honk_db')):+d} dB"
            res.setdefault(k, []).append((g, int(np.argmax(z)) == 0, z[0], zg[0], za[0] - za[1]))
        for k, v in sorted(res.items()):
            g = np.array([x[0] for x in v])
            print(f"  {k:8} n={len(v):2d}  tagger Goose/Honk median {np.median(g):.2f}, over 0.2: {(g > 0.2).mean():4.0%};"
                  f"  CLAP ranks 'a goose honking' first: {np.mean([x[1] for x in v]):4.0%}; its z median music {np.median([x[2] for x in v]):+.2f},"
                  f" general {np.median([x[3] for x in v]):+.2f}; animal-minus-instrument median {np.median([x[4] for x in v]):+.2f}")
        result["mixes"] = {k: [[float(x) for x in t] for t in v] for k, v in res.items()}

    with open(os.path.join(CACHE, "calibration.json"), "w", encoding="utf-8") as f:
        json.dump(result, f, indent=0, default=float)
    # what ears.py prints beside an ask: small, kept in the repo
    ref = {"made": "listen/ears_calibrate.py report", "asks": result.get("asks", {}), "diff": result.get("diff", {})}
    with open(reference or ears.REFERENCE, "w", encoding="utf-8") as f:
        json.dump(ref, f, indent=1, default=float)


def main():
    global CAL, CACHE
    import argparse
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("cmd", choices=["embed", "report"])
    ap.add_argument("--sets", required=True, help="the folder holding the known-answer sets")
    ap.add_argument("--cache", help="where the models' outputs are kept (default SETS/cache)")
    ap.add_argument("--reference", help="report: where to write the reference ears.py reads (default data/)")
    a = ap.parse_args()
    CAL = os.path.abspath(a.sets)
    CACHE = os.path.abspath(a.cache or os.path.join(CAL, "cache"))
    if a.cmd == "embed":
        embed()
    else:
        report(a.reference)


if __name__ == "__main__":
    main()
