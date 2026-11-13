"""One-off download of the I/43 centre line (OSM) with heights (DMR 5G) for the 3D viewer.

Usage::

    uv run python scripts/fetch_axis.py            # writes data/raw/osa_i43.json

* Geometry: OSM API 0.6 ``map`` call for a bounding box around P0–P8; the ways tagged
  ``ref=43`` are chained into a path from the P0 node to the P8 node (oneway ways only in
  their own direction = our direction towards Brno).
* Stationing ``s_m``: cumulative haversine length from P0 along the OSM vertices, resampled
  every ``STEP_M`` metres (the OSM vertices themselves are kept too, so bends are not cut).
* Heights: ČÚZK DMR 5G ImageServer ``identify`` (multipoint, WGS 84) – no API key.
* Check: every point of ``data/usek.json`` inside the model must lie on the axis within
  ``TOLERANCE_M`` and its stationing must agree with ``usek.json`` within the same tolerance.

No API keys, no personal data in the requests (generic User-Agent).
"""

from __future__ import annotations

import heapq
import itertools
import json
import math
import sys
import urllib.parse
import urllib.request
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "data" / "raw" / "osa_i43.json"
USEK = ROOT / "data" / "usek.json"

OSM_MAP = "https://api.openstreetmap.org/api/0.6/map.json"
DMR5G = "https://ags.cuzk.cz/arcgis2/rest/services/dmr5g/ImageServer/identify"
USER_AGENT = "i43sim-data-prep/0.1"
BBOX = (16.548, 49.3355, 16.560, 49.3615)  # lon_min, lat_min, lon_max, lat_max
START_NODE = 464716696  # P0, usek.json provenance
END_NODE = 3339688939  # P8, usek.json provenance
STEP_M = 10.0
TOLERANCE_M = 5.0
EARTH_R = 6_371_008.8  # mean Earth radius [m]
DMR_BATCH = 100


def http_json(url: str, params: dict[str, str]) -> Any:
    query = urllib.parse.urlencode(params)
    req = urllib.request.Request(f"{url}?{query}", headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=120) as resp:
        return json.loads(resp.read().decode("utf-8"))


def haversine(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * EARTH_R * math.asin(math.sqrt(a))


def osm_path() -> tuple[list[int], list[tuple[float, float]], list[int]]:
    """Node ids and (lat, lon) of the I/43 path P0 → P8, plus the used way ids."""
    data = http_json(OSM_MAP, {"bbox": ",".join(str(v) for v in BBOX)})
    nodes = {e["id"]: (e["lat"], e["lon"]) for e in data["elements"] if e["type"] == "node"}
    graph: dict[int, list[tuple[int, float, int]]] = {}
    for e in data["elements"]:
        tags = e.get("tags", {})
        if e["type"] != "way" or "highway" not in tags:
            continue
        if "43" not in tags.get("ref", "").split(";"):
            continue
        oneway = tags.get("oneway") == "yes"
        for a, b in itertools.pairwise(e["nodes"]):
            d = haversine(*nodes[a], *nodes[b])
            graph.setdefault(a, []).append((b, d, e["id"]))
            if not oneway:
                graph.setdefault(b, []).append((a, d, e["id"]))
    # Dijkstra from P0 to P8
    dist = {START_NODE: 0.0}
    prev: dict[int, tuple[int, int]] = {}
    heap = [(0.0, START_NODE)]
    while heap:
        d, n = heapq.heappop(heap)
        if n == END_NODE:
            break
        if d > dist[n]:
            continue
        for m, w, way in graph.get(n, []):
            if d + w < dist.get(m, math.inf):
                dist[m] = d + w
                prev[m] = (n, way)
                heapq.heappush(heap, (d + w, m))
    if END_NODE not in prev:
        raise RuntimeError("P0 and P8 are not connected by ref=43 ways in the bbox")
    path, ways = [END_NODE], []
    while path[-1] != START_NODE:
        n, way = prev[path[-1]]
        path.append(n)
        if not ways or ways[-1] != way:
            ways.append(way)
    path.reverse()
    ways.reverse()
    return path, [nodes[n] for n in path], ways


def resample(coords: list[tuple[float, float]]) -> tuple[list[float], list[tuple[float, float]]]:
    """Stationing of the vertices and a resampled list (every STEP_M + all vertices)."""
    s_vert = [0.0]
    for (a, b), (c, d) in itertools.pairwise(coords):
        s_vert.append(s_vert[-1] + haversine(a, b, c, d))
    out_s: list[float] = []
    out_c: list[tuple[float, float]] = []
    for i in range(len(coords) - 1):
        s0, s1 = s_vert[i], s_vert[i + 1]
        (la0, lo0), (la1, lo1) = coords[i], coords[i + 1]
        out_s.append(s0)
        out_c.append((la0, lo0))
        k = math.floor(s0 / STEP_M) + 1
        while k * STEP_M < s1 - 0.5:
            if k * STEP_M > s0 + 0.5:
                f = (k * STEP_M - s0) / (s1 - s0)
                out_s.append(k * STEP_M)
                out_c.append((la0 + f * (la1 - la0), lo0 + f * (lo1 - lo0)))
            k += 1
    out_s.append(s_vert[-1])
    out_c.append(coords[-1])
    return out_s, out_c


def dmr_heights(coords: list[tuple[float, float]]) -> list[float]:
    heights: list[float] = []
    for i in range(0, len(coords), DMR_BATCH):
        part = coords[i : i + DMR_BATCH]
        geom = {"points": [[lon, lat] for lat, lon in part], "spatialReference": {"wkid": 4326}}
        res = http_json(
            DMR5G,
            {
                "geometry": json.dumps(geom),
                "geometryType": "esriGeometryMultipoint",
                "returnGeometry": "false",
                "returnCatalogItems": "false",
                "f": "json",
            },
        )
        values = [float(r["value"]) for r in res["results"]]
        if len(values) != len(part):
            raise RuntimeError("DMR 5G returned a different number of samples")
        heights.extend(values)
    return heights


def project(
    lat: float, lon: float, s: list[float], c: list[tuple[float, float]]
) -> tuple[float, float]:
    """(stationing, lateral distance) of a point projected onto the polyline (local plane)."""
    lat0 = math.radians(c[0][0])
    kx = math.radians(1) * EARTH_R * math.cos(lat0)
    ky = math.radians(1) * EARTH_R
    px, py = lon * kx, lat * ky
    best = (math.inf, 0.0)
    for i in range(len(c) - 1):
        ax, ay = c[i][1] * kx, c[i][0] * ky
        bx, by = c[i + 1][1] * kx, c[i + 1][0] * ky
        dx, dy = bx - ax, by - ay
        len2 = dx * dx + dy * dy
        f = 0.0 if len2 == 0 else max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / len2))
        d = math.hypot(ax + f * dx - px, ay + f * dy - py)
        if d < best[0]:
            best = (d, s[i] + f * (s[i + 1] - s[i]))
    return best[1], best[0]


def main() -> int:
    node_ids, coords, ways = osm_path()
    s, c = resample(coords)
    z = dmr_heights(c)
    usek = json.loads(USEK.read_text(encoding="utf-8"))
    checks = []
    ok = True
    for p in usek["points"]:
        if not p["in_model"]:
            continue
        sp, off = project(p["lat"], p["lon"], s, c)
        ds = sp - p["s_m"]
        good = off <= TOLERANCE_M and abs(ds) <= TOLERANCE_M
        ok &= good
        checks.append(
            {
                "code": p["code"],
                "s_usek_m": p["s_m"],
                "s_axis_m": round(sp, 1),
                "ds_m": round(ds, 2),
                "offset_m": round(off, 2),
                "ok": good,
            }
        )
        print(
            f"{p['code']:<12} s={p['s_m']:7.1f}  ds={ds:+6.2f} m  offset={off:5.2f} m  "
            f"{'OK' if good else 'FAIL'}"
        )
    doc = {
        "description": "Osa I/43 P0 (Lažany, IS12a) → P8 (vyústění II/379) ve směru na Brno: "
        "staničení s [m], WGS 84 a výška terénu na ose [m n. m., Bpv].",
        "provenance": {
            "stav": "zmereno",
            "overeno": ok,
            "zdroj": "OSM API 0.6 (© přispěvatelé OpenStreetMap, ODbL) – cesty ref=43; "
            "ČÚZK DMR 5G ImageServer identify (ags.cuzk.cz)",
            "stazeno_utc": datetime.now(UTC).strftime("%Y-%m-%dT%H:%MZ"),
            "metoda": f"řetěz uzlů OSM od uzlu {START_NODE} (P0) k {END_NODE} (P8), staničení "
            f"= kumulativní haversine (R = {EARTH_R} m), převzorkování po {STEP_M:g} m + "
            "všechny vrcholy OSM; výška = DMR 5G v bodě osy",
            "osm_ways": ways,
            "osm_nodes": len(node_ids),
            "kontrola": f"body usek.json na ose do {TOLERANCE_M:g} m (odsun i staničení)",
        },
        "length_m": round(s[-1], 2),
        "s_m": [round(v, 2) for v in s],
        "lat": [round(v, 7) for v in (p[0] for p in c)],
        "lon": [round(v, 7) for v in (p[1] for p in c)],
        "z_m": [round(v, 2) for v in z],
        "check_points": checks,
    }
    OUT.write_text(json.dumps(doc, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(f"{len(s)} bodů, délka {s[-1]:.1f} m → {OUT.relative_to(ROOT)}; kontrola: {ok}")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
