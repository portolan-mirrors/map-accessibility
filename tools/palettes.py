"""The class breaks and colours shared by the overviews, renders, styles and docs.

Each palette in tools/surfaces.json names MAP's own GeoServer colour ramp
(``ramp``: value and colour stops, copied from MAP's SLD) and the class
``edges`` this mirror draws with. Classes are lower-inclusive: a value v is in
class i when ``edges[i-1] <= v < edges[i]``. Their colours come from MAP's
ramp:

* travel time: the ramp read, by linear interpolation between MAP's stops,
  at each class's upper edge; the last, open class takes MAP's top colour;
* friction: MAP's ramp runs linearly from yellow to purple over 0 to 0.08
  min/m, where almost every land pixel would be yellow, and the straight
  blend between the two is a muddy brown. The classes keep MAP's direction
  (fastest yellow, slowest purple) with the explicit ``colors`` of the palette:
  matplotlib's plasma colormap, reversed, one colour per class.

Friction is minutes per metre; a reader thinks in km/h. The speed of a
friction value f is 60 / (1000 f) km/h = 0.06 / f.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SURFACES = ROOT / "tools" / "surfaces.json"


def config() -> dict:
    return json.loads(SURFACES.read_text())


def hex_rgb(h: str) -> tuple[int, int, int]:
    h = h.lstrip("#")
    return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)


def rgb_hex(c) -> str:
    return "#%02x%02x%02x" % tuple(int(round(x)) for x in c)


def ramp_at(ramp: list, v: float) -> str:
    """MAP's ramp at v: linear interpolation between its stops, clamped."""
    if v <= ramp[0][0]:
        return ramp[0][1].lower()
    for (v0, c0), (v1, c1) in zip(ramp, ramp[1:]):
        if v <= v1:
            t = (v - v0) / (v1 - v0)
            a, b = hex_rgb(c0), hex_rgb(c1)
            return rgb_hex([x + (y - x) * t for x, y in zip(a, b)])
    return ramp[-1][1].lower()


def speed(f: float) -> float:
    """km/h of a friction value in min/m."""
    return 0.06 / f


def fmt_speed(kmh: float) -> str:
    return f"{kmh:.2g}" if kmh < 10 else f"{kmh:.0f}"


def fmt_minutes(m: float) -> str:
    if m < 60:
        return f"{m:g} min"
    if m < 1440:
        return f"{m / 60:g} h"
    return f"{m / 1440:g} d"


def classes(name: str) -> list[dict]:
    """Every class of a palette: lower and upper bound, colour, label."""
    p = config()["palettes"][name]
    edges = p["edges"]
    bounds = list(zip([0.0] + edges, edges + [p["top"]]))
    out = []
    for i, (lo, hi) in enumerate(bounds):
        last = i == len(bounds) - 1
        if name == "travel-time":
            color = p["ramp"][-1][1].lower() if last else ramp_at(p["ramp"], hi)
            if i == 0:
                label = f"under {fmt_minutes(hi)}"
            elif last:
                label = f"{fmt_minutes(lo)} or more"
            else:
                label = f"{fmt_minutes(lo)} to {fmt_minutes(hi)}"
        else:
            color = p["colors"][i].lower()
            if i == 0:
                label = f"faster than {fmt_speed(speed(hi))} km/h"
            elif last:
                label = f"slower than {fmt_speed(speed(lo))} km/h"
            else:
                label = f"{fmt_speed(speed(hi))} to {fmt_speed(speed(lo))} km/h"
        out.append({"min": lo, "max": hi, "color": color, "label": label})
    return out


def digest(name: str) -> str:
    """Changes whenever the classes or colours of a palette change."""
    blob = json.dumps(classes(name), sort_keys=True).encode()
    return hashlib.sha256(blob).hexdigest()[:16]


if __name__ == "__main__":
    for n in config()["palettes"]:
        print(n, digest(n))
        for c in classes(n):
            print(f"  {c['min']:>10g} {c['max']:>10g} {c['color']} {c['label']}")
