"""One-off download of the buildings along the I/43 section (OSM) for the 3D viewer.

Usage::

    uv run python scripts/fetch_buildings.py
        # writes data/raw/budovy_osm.json (raw, with provenance)
        # and viewer3d/public/map/buildings.json (compact, loaded by the viewer)

* Source: OpenStreetMap through the Overpass API – every ``building=*`` way / multipolygon and
  every ``landuse=residential`` area within ``BUFFER_M`` of the road axis
  (``data/raw/osa_i43.json``). In Czechia the OSM building footprints come mostly from the
  cadastre (ČÚZK RÚIAN imports), so the houses of Lažany and Lipůvka are real footprints.
  Google Maps data cannot be used: no open licence and its terms forbid extraction.
* Licence: © OpenStreetMap contributors, ODbL 1.0 – the viewer shows the attribution.
* Stored per building: footprint ring (lat, lon), ``building`` tag (kind), ``building:levels``
  and ``height`` when mapped, name; plus the stationing ``s_m`` and lateral offset ``lat_m``
  (right of the driving direction = +) of its centroid, in the same local projection as the
  viewer's ``RoadFrame`` (so the viewer can filter and label without projecting again).

No API keys, no personal data in the requests (generic User-Agent).
"""

from __future__ import annotations

import json
import math
import time
import urllib.error
import urllib.parse
import urllib.request
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
AXIS = ROOT / "data" / "raw" / "osa_i43.json"
OUT_RAW = ROOT / "data" / "raw" / "budovy_osm.json"
OUT_VIEWER = ROOT / "viewer3d" / "public" / "map" / "buildings.json"

OVERPASS = "https://overpass-api.de/api/interpreter"
MIRRORS = ("https://overpass.private.coffee/api/interpreter",)
USER_AGENT = "i43sim-data-prep/0.1"
BUFFER_M = 260
AXIS_POINTS = 60  # polyline vertices sent to Overpass (``around`` along a line)
EARTH_R = 6_371_008.8  # same radius as the viewer (road.ts)


def overpass(query: str) -> Any:
    """Run the query; busy servers (429 / 5xx) are retried, then a mirror is tried."""
    body = urllib.parse.urlencode({"data": query}).encode()
    last: Exception | None = None
    for url in (OVERPASS, *MIRRORS):
        for attempt in range(3):
            req = urllib.request.Request(url, data=body, headers={"User-Agent": USER_AGENT})
            try:
                with urllib.request.urlopen(req, timeout=180) as resp:
                    return json.loads(resp.read().decode("utf-8"))
            except urllib.error.HTTPError as exc:
                if exc.code not in (429, 502, 503, 504):
                    raise
                last = exc
                time.sleep(10 * (attempt + 1))
    raise RuntimeError(f"Overpass is not available: {last}")


class LocalFrame:
    """lat/lon → local metres (x = east, z = −north) from the axis start, as RoadFrame does."""

    def __init__(self, lat: list[float], lon: list[float], s: list[float]) -> None:
        self.lat0, self.lon0 = lat[0], lon[0]
        self.ky = math.radians(1) * EARTH_R
        self.kx = self.ky * math.cos(math.radians(self.lat0))
        self.pts = [self.xz(a, b) for a, b in zip(lat, lon, strict=True)]
        self.s = s

    def xz(self, lat: float, lon: float) -> tuple[float, float]:
        return (lon - self.lon0) * self.kx, -(lat - self.lat0) * self.ky

    def station(self, lat: float, lon: float) -> tuple[float, float]:
        """(s, lateral) of a point: nearest axis segment; lateral + = right of travel."""
        px, pz = self.xz(lat, lon)
        best = (math.inf, 0.0, 0.0)
        for i in range(len(self.pts) - 1):
            (ax, az), (bx, bz) = self.pts[i], self.pts[i + 1]
            dx, dz = bx - ax, bz - az
            ll = dx * dx + dz * dz or 1e-9
            t = max(0.0, min(1.0, ((px - ax) * dx + (pz - az) * dz) / ll))
            qx, qz = ax + t * dx, az + t * dz
            d = (px - qx) ** 2 + (pz - qz) ** 2
            if d < best[0]:
                n = math.sqrt(ll)
                # right vector = (−tz, tx) as in RoadFrame.position
                lateral = ((px - qx) * (-dz / n)) + ((pz - qz) * (dx / n))
                best = (d, self.s[i] + t * (self.s[i + 1] - self.s[i]), lateral)
        return best[1], best[2]


def rings(el: dict[str, Any]) -> list[list[list[float]]]:
    """Outer rings of a way or multipolygon relation, without the closing duplicate."""
    if el["type"] == "way":
        geoms = [el.get("geometry", [])]
    else:
        geoms = [m.get("geometry", []) for m in el.get("members", []) if m.get("role") == "outer"]
    out = []
    for g in geoms:
        ring = [[round(p["lat"], 7), round(p["lon"], 7)] for p in g]
        if len(ring) > 1 and ring[0] == ring[-1]:
            ring = ring[:-1]
        if len(ring) >= 3:
            out.append(ring)
    return out


def number(tags: dict[str, str], key: str) -> float | None:
    raw = tags.get(key, "").replace(",", ".").split(";")[0].strip().removesuffix("m").strip()
    try:
        return float(raw)
    except ValueError:
        return None


def main() -> None:
    axis = json.loads(AXIS.read_text(encoding="utf-8"))
    lat, lon, s = axis["lat"], axis["lon"], axis["s_m"]
    step = max(1, len(lat) // AXIS_POINTS)
    idx = [*range(0, len(lat), step), len(lat) - 1]
    line = ",".join(f"{lat[i]:.6f},{lon[i]:.6f}" for i in idx)
    around = f"(around:{BUFFER_M},{line})"
    query = (
        f'[out:json][timeout:120];(way["building"]{around};relation["building"]{around};'
        f'way["landuse"="residential"]{around};relation["landuse"="residential"]{around};);'
        "out tags geom;"
    )
    data = overpass(query)
    frame = LocalFrame(lat, lon, s)
    buildings: list[dict[str, Any]] = []
    areas: list[dict[str, Any]] = []
    for el in data["elements"]:
        tags = el.get("tags", {})
        for k, ring in enumerate(rings(el)):
            c_lat = sum(p[0] for p in ring) / len(ring)
            c_lon = sum(p[1] for p in ring) / len(ring)
            s_c, lat_c = frame.station(c_lat, c_lon)
            item = {
                "id": f"{el['type'][0]}{el['id']}" + (f"-{k}" if k else ""),
                "name": tags.get("name", ""),
                "s_m": round(s_c, 1),
                "lat_m": round(lat_c, 1),
                "ring": ring,
            }
            if "building" in tags:
                item |= {
                    "kind": tags["building"],
                    "levels": number(tags, "building:levels"),
                    "height": number(tags, "height"),
                }
                buildings.append(item)
            else:
                areas.append({**item, "kind": tags.get("landuse", "")})
    buildings.sort(key=lambda b: (b["s_m"], b["lat_m"]))
    provenance = {
        "zdroj": "OpenStreetMap (Overpass API), © přispěvatelé OpenStreetMap, licence ODbL 1.0",
        "dotaz": query,
        "stazeno_utc": datetime.now(UTC).isoformat(timespec="seconds"),
        "pruh_m": BUFFER_M,
        "pozn": "Půdorysy budov v ČR v OSM pocházejí převážně z importů RÚIAN (ČÚZK).",
    }
    OUT_RAW.write_text(
        json.dumps({"provenance": provenance, "buildings": buildings, "areas": areas},
                   ensure_ascii=False, indent=1) + "\n",
        encoding="utf-8",
    )  # fmt: skip
    OUT_VIEWER.parent.mkdir(parents=True, exist_ok=True)
    compact = {
        "format": "i43-buildings",
        "version": 1,
        "attribution": "© přispěvatelé OpenStreetMap (ODbL)",
        "downloaded_utc": provenance["stazeno_utc"],
        "buildings": buildings,
        "areas": areas,
    }
    OUT_VIEWER.write_text(
        json.dumps(compact, ensure_ascii=False, separators=(",", ":")) + "\n", encoding="utf-8"
    )
    kinds = Counter(b["kind"] for b in buildings)
    print(f"{len(buildings)} budov, {len(areas)} obytných zón → {OUT_RAW.name}, {OUT_VIEWER}")
    print("druhy:", ", ".join(f"{k} {n}" for k, n in kinds.most_common(8)))


if __name__ == "__main__":
    main()
