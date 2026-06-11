#!/usr/bin/env python3
"""Enrich raw stinkfoot records into the pedal power database schema.

Input:  data/raw_stinkfoot.json
Output: data/pedals.json — list of:
{
  "brand": "BOSS", "model": "DD-8 Digital Delay",
  "aliases": [...], "category": "delay",
  "power": {voltage_v, current_ma, polarity, connector, ac_or_dc, isolated_recommended},
  "notes": "...", "source_url": "...", "last_verified": "YYYY-MM-DD"
}
"""

import datetime
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
IN_PATH = ROOT / "data" / "raw_stinkfoot.json"
OVERRIDES_PATH = ROOT / "data" / "overrides.json"
OUT_PATH = ROOT / "data" / "pedals.json"

# Ordered keyword -> category; first match on the model name wins
CATEGORY_KEYWORDS = [
    ("looper", "looper"), ("loop station", "looper"), ("jamman", "looper"),
    ("ditto", "looper"),
    ("tuner", "tuner"), ("polytune", "tuner"), ("pitchblack", "tuner"),
    ("delay", "delay"), ("echo", "delay"), ("memory man", "delay"),
    ("memory boy", "delay"), ("memory toy", "delay"),
    ("reverb", "reverb"), ("holy grail", "reverb"), ("hall of fame", "reverb"),
    ("oceans", "reverb"), ("afterneath", "reverb"), ("cathedral", "reverb"),
    ("tube screamer", "overdrive"), ("overdrive", "overdrive"),
    ("blues driver", "overdrive"), ("screamer", "overdrive"),
    ("distortion", "distortion"), ("metal", "distortion"), ("rat", "distortion"),
    ("fuzz", "fuzz"), ("muff", "fuzz"), ("octavia", "fuzz"),
    ("boost", "boost"), ("booster", "boost"),
    ("compressor", "compressor"), ("comp ", "compressor"), ("sustainer", "compressor"),
    ("chorus", "chorus"),
    ("phase", "phaser"), ("phaser", "phaser"),
    ("flanger", "flanger"), ("flange", "flanger"),
    ("tremolo", "tremolo"), ("trem ", "tremolo"),
    ("vibrato", "vibrato"), ("vibe", "vibrato"),
    ("wah", "wah"), ("crybaby", "wah"), ("cry baby", "wah"),
    ("equalizer", "eq"), ("band eq", "eq"), ("graphic eq", "eq"),
    ("whammy", "pitch"), ("pitch", "pitch"), ("octave", "pitch"),
    ("octaver", "pitch"), ("pog", "pitch"), ("harmonist", "pitch"),
    ("harmonizer", "pitch"), ("drop", "pitch"),
    ("volume", "volume"),
    ("noise suppressor", "noise-gate"), ("noise gate", "noise-gate"),
    ("decimator", "noise-gate"),
    ("preamp", "preamp"), ("di ", "preamp"), ("acoustic sim", "preamp"),
    ("synth", "synth"),
    ("drive", "overdrive"),
]

# Famous models whose names carry no effect keyword
CATEGORY_OVERRIDES = {
    ("Strymon", "timeline"): "delay", ("Strymon", "bigsky"): "reverb",
    ("Strymon", "big sky"): "reverb", ("Strymon", "el capistan"): "delay",
    ("Strymon", "dig"): "delay", ("Strymon", "volante"): "delay",
    ("Strymon", "brigadier"): "delay", ("Strymon", "blue sky"): "reverb",
    ("Strymon", "cloudburst"): "reverb", ("Strymon", "flint"): "reverb",
    ("Strymon", "mobius"): "modulation", ("Strymon", "lex"): "modulation",
    ("Strymon", "deco"): "modulation", ("Strymon", "sunset"): "overdrive",
    ("Strymon", "riverside"): "distortion", ("Strymon", "iridium"): "amp-sim",
    ("Strymon", "ob.1"): "compressor", ("Strymon", "compadre"): "compressor",
    ("Strymon", "orbit"): "flanger", ("Strymon", "ola"): "chorus",
    ("Electro-Harmonix", "soul food"): "overdrive",
    ("Electro-Harmonix", "crayon"): "overdrive",
    ("EarthQuaker Devices", "avalanche run"): "delay",
    ("EarthQuaker Devices", "dispatch master"): "delay",
    ("EarthQuaker Devices", "plumes"): "overdrive",
    ("JHS", "morning glory"): "overdrive", ("JHS", "archer"): "overdrive",
    ("JHS", "bonsai"): "overdrive", ("JHS", "3 series"): "other",
    ("Fulltone", "ocd"): "overdrive", ("Fulltone", "fulldrive"): "overdrive",
    ("Xotic", "ep booster"): "boost", ("Xotic", "sl drive"): "overdrive",
    ("Walrus Audio", "slo"): "reverb", ("Walrus Audio", "fathom"): "reverb",
    ("Walrus Audio", "arp-87"): "delay", ("Walrus Audio", "julia"): "chorus",
    ("Ibanez", "ts808"): "overdrive", ("Ibanez", "ts9"): "overdrive",
}

MODEL_CODE_RE = re.compile(r"^[A-Za-z]{1,5}-?\d+[A-Za-z]*$")


def categorize(brand: str, model: str) -> str:
    low = model.lower()
    for (b, frag), cat in CATEGORY_OVERRIDES.items():
        if b == brand and frag in low:
            return cat
    for kw, cat in CATEGORY_KEYWORDS:
        if kw in low + " ":
            return cat
    return "other"


def gen_aliases(brand: str, model: str) -> list[str]:
    aliases = set()
    b, m = brand.lower(), model.lower()
    # Multi-model rows ("DL-4, FM-4") -> alias every part
    parts = [p.strip() for p in re.split(r",| / ", m) if p.strip()]
    for part in [m] + parts:
        aliases.add(part)
        aliases.add(f"{b} {part}")
        nohyphen = part.replace("-", "")
        aliases.add(nohyphen)
        aliases.add(f"{b} {nohyphen}")
        # model code tokens like "dd-8", "ts9", "ce-2w"
        for tok in part.split():
            if MODEL_CODE_RE.match(tok):
                aliases.add(tok)
                aliases.add(tok.replace("-", ""))
                aliases.add(f"{b} {tok}")
                aliases.add(f"{b} {tok.replace('-', '')}")
    aliases.discard("")
    return sorted(aliases)


def connector_for(raw_spec: str) -> str:
    low = raw_spec.lower()
    if "2.5mm" in low or "2,5mm" in low:
        return "2.5mm barrel"
    if "3.5mm" in low or "mini plug" in low:
        return "3.5mm mini plug"
    return "2.1mm barrel"


DIGITAL_CATEGORIES = {"delay", "reverb", "pitch", "looper", "multi-effects", "synth", "amp-sim"}


def main():
    raw = json.loads(IN_PATH.read_text())
    today = datetime.date.today().isoformat()
    seen = set()
    out = []
    for r in raw:
        key = (r["brand"], r["model"].lower())
        if key in seen:
            continue
        seen.add(key)
        category = categorize(r["brand"], r["model"])
        isolated = bool(r["current_ma"] >= 100 or category in DIGITAL_CATEGORIES)
        notes = r["notes"]
        if r["polarity"] == "center-positive":
            notes = (notes + " " if notes else "") + \
                "CENTER-POSITIVE: a standard center-negative cable will not work and may cause damage — use a polarity-reversed cable."
        if r["ac_or_dc"] == "AC":
            notes = (notes + " " if notes else "") + \
                "Requires an AC supply output — most standard DC power bricks cannot power this."
        out.append({
            "brand": r["brand"],
            "model": r["model"],
            "aliases": gen_aliases(r["brand"], r["model"]),
            "category": category,
            "power": {
                "voltage_v": r["voltage_v"],
                "current_ma": r["current_ma"],
                "polarity": r["polarity"],
                "connector": connector_for(r["raw_spec"]),
                "ac_or_dc": r["ac_or_dc"],
                "isolated_recommended": isolated,
            },
            "notes": notes,
            "source_url": r["source_url"],
            "last_verified": today,
        })

    # Hand-verified corrections win over scraped data (matched on brand+model)
    if OVERRIDES_PATH.exists():
        overrides = {(o["brand"], o["model"].lower()): o for o in json.loads(OVERRIDES_PATH.read_text())}
        applied = 0
        for p in out:
            o = overrides.get((p["brand"], p["model"].lower()))
            if o:
                for k, v in o.items():
                    if k == "power":
                        p["power"].update(v)
                    elif k not in ("brand", "model"):
                        p[k] = v
                applied += 1
        print(f"applied {applied}/{len(overrides)} overrides")

    out.sort(key=lambda p: (p["brand"], p["model"]))
    OUT_PATH.write_text(json.dumps(out, indent=2))

    from collections import Counter
    cats = Counter(p["category"] for p in out)
    print(f"{len(out)} pedals -> {OUT_PATH}")
    print("categories:", dict(cats.most_common()))


if __name__ == "__main__":
    main()
