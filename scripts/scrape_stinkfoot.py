#!/usr/bin/env python3
"""Scrape the stinkfoot.se power list (via Wayback Machine) into raw pedal records.

Stinkfoot's convention: 9V DC center-negative unless a row says otherwise.
Output: data/raw_stinkfoot.json  [{brand, model, current_ma, voltage_v,
ac_or_dc, polarity, notes, source_url}]
"""

import json
import re
import sys
import time
import urllib.request
from html.parser import HTMLParser
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RAW_HTML_DIR = ROOT / "data" / "raw"
OUT_PATH = ROOT / "data" / "raw_stinkfoot.json"

# Most commonly used brands first; stinkfoot.se/archives/<id>
BRANDS = {
    "Boss": 867,
    "Electro-Harmonix": 856,
    "MXR": 4231,
    "Dunlop": 858,
    "Ibanez": 852,
    "TC Electronic": 1171,
    "Strymon": 2347,
    "Walrus Audio": 4314,
    "JHS": 4624,
    "EarthQuaker Devices": 3963,
    "Wampler": 4034,
    "Keeley": 2898,
    "Fulltone": 1178,
    "Line 6": 5768,
    "DigiTech": 863,
    "Way Huge": 2957,
    "ZVEX": 827,
    "Catalinbread": 2352,
    "Source Audio": 3893,
    "Chase Bliss": 4065,
    "Eventide": 4897,
    "Empress Effects": 2307,
    "Xotic": 3610,
    "DOD": 861,
    "Behringer": 5666,
    "Joyo": 2343,
    "Mooer": 1548,
    "Zoom": 829,
    "Origin Effects": 3771,
    "Maxon": 846,
    "Donner": 4138,
    "Death by Audio": 5914,
}

# "id_" returns the original page body without the Wayback toolbar markup
WAYBACK_URL = "https://web.archive.org/web/2026id_/https://stinkfoot.se/archives/{id}"
SOURCE_URL = "https://stinkfoot.se/archives/{id}"


class TableExtractor(HTMLParser):
    """Collect text content of every <td>/<th>, grouped into rows and tables."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.tables = []
        self._table = None
        self._row = None
        self._cell = None

    def handle_starttag(self, tag, attrs):
        if tag == "table":
            self._table = []
        elif tag == "tr" and self._table is not None:
            self._row = []
        elif tag in ("td", "th") and self._row is not None:
            self._cell = []

    def handle_endtag(self, tag):
        if tag == "table" and self._table is not None:
            self.tables.append(self._table)
            self._table = None
        elif tag == "tr" and self._row is not None:
            self._table.append(self._row)
            self._row = None
        elif tag in ("td", "th") and self._cell is not None:
            self._row.append(" ".join("".join(self._cell).split()))
            self._cell = None

    def handle_data(self, data):
        if self._cell is not None:
            self._cell.append(data)


def fetch(brand: str, page_id: int) -> str:
    cache = RAW_HTML_DIR / f"{page_id}.html"
    if cache.exists():
        return cache.read_text()
    url = WAYBACK_URL.format(id=page_id)
    req = urllib.request.Request(url, headers={"User-Agent": "pedalboard-power-db/0.1"})
    for attempt in range(6):
        try:
            with urllib.request.urlopen(req, timeout=60) as resp:
                html = resp.read().decode("utf-8", errors="replace")
            cache.write_text(html)
            time.sleep(2)  # be polite to the Wayback Machine
            return html
        except Exception as e:  # Wayback rate-limits with 503s; back off and retry
            wait = 5 * (attempt + 1)
            print(f"  {brand}: {e} — retrying in {wait}s", file=sys.stderr)
            time.sleep(wait)
    raise RuntimeError(f"failed to fetch {brand} ({url})")


CURRENT_RE = re.compile(r"(\d+(?:[.,]\d+)?)\s*m\s*[aA]")
VOLTAGE_RE = re.compile(r"(\d+(?:\.\d+)?)\s*v(?:olts?|dc|ac)?\b", re.IGNORECASE)


def parse_current_ma(text: str):
    """Return max mA mentioned (ranges like '40-60 mA' -> 60)."""
    values = [float(m.replace(",", ".")) for m in CURRENT_RE.findall(text)]
    return max(values) if values else None


def parse_row(brand: str, cells: list[str], source_url: str):
    model = cells[0].strip().strip("*").strip()
    rest = " | ".join(c for c in cells[1:] if c.strip())
    if not model or len(model) > 90:
        return None
    current_ma = parse_current_ma(rest)
    if current_ma is None:  # section header or annotation row
        return None

    low = rest.lower()
    voltage_v = 9.0
    ac_or_dc = "DC"
    polarity = "center-negative"
    notes = []

    # Ranges like "9-18vDC" mean the pedal accepts anything in that span:
    # plan for the minimum, note the headroom option.
    range_m = re.search(r"(\d+(?:\.\d+)?)\s*(?:-|–|—|to)\s*(\d+(?:\.\d+)?)\s*v", low)
    if range_m:
        lo, hi = float(range_m.group(1)), float(range_m.group(2))
        if 3 <= lo < hi <= 48:
            voltage_v = lo
            notes.append(f"Accepts {range_m.group(1)}–{range_m.group(2)}V DC; higher voltage gives more headroom.")
    else:
        # Voltage exceptions; ignore the figure that's part of "measured at 9v"-style text
        for v in VOLTAGE_RE.findall(rest):
            v = float(v)
            if v != 9.0 and 3 <= v <= 48:
                voltage_v = v
    if re.search(r"\d\s*v\s*ac\b|\bac\b", low) and "aca" not in low:
        if re.search(r"\d\s*v\s*dc\b", low):
            notes.append("Can also run on AC — see source for details.")
        else:
            ac_or_dc = "AC"
            polarity = "n/a"
    if "center positive" in low or "centre positive" in low or "positive tip" in low:
        polarity = "center-positive"
    if "aca" in low and brand == "Boss":
        notes.append(
            "Uses the old Boss ACA spec (~12V unregulated): on a regulated 9V "
            "isolated output it will sound weak — use a 12V output or daisy-chain "
            "with a PSA pedal."
        )
    if "9vdc only" in low.replace(" ", "") or "9v dc only" in low:
        notes.append("9V DC only — do not run at higher voltage.")
    if "battery" in low and "no battery" not in low:
        notes.append("Adapter note: " + rest)

    return {
        "brand": brand,
        "model": model,
        "current_ma": int(current_ma) if current_ma == int(current_ma) else current_ma,
        "voltage_v": int(voltage_v) if voltage_v == int(voltage_v) else voltage_v,
        "ac_or_dc": ac_or_dc,
        "polarity": polarity,
        "notes": " ".join(notes),
        "raw_spec": rest,
        "source_url": source_url,
    }


def main():
    RAW_HTML_DIR.mkdir(parents=True, exist_ok=True)
    records = []
    for i, (brand, page_id) in enumerate(BRANDS.items()):
        html = fetch(brand, page_id)
        parser = TableExtractor()
        parser.feed(html)
        source_url = SOURCE_URL.format(id=page_id)
        count = 0
        for table in parser.tables:
            for row in table:
                rec = parse_row(brand, row, source_url) if len(row) >= 2 else None
                if rec:
                    records.append(rec)
                    count += 1
        print(f"{brand}: {count} pedals")

    OUT_PATH.write_text(json.dumps(records, indent=2))
    print(f"\nTotal: {len(records)} pedals -> {OUT_PATH}")


if __name__ == "__main__":
    main()
