"""Convert the original source files in data/raw/ into normalized data/usek.json + data/vstupy.json.

Every number is copied from data/raw/usek_data.json or data/raw/vstupni_data.json (which are
the machine-readable form of data/raw/podklady_I43.pdf). This script only renames keys to
English snake_case with units, and attaches provenance:

    stav     – "zmereno" | "odhad" | "navrh" | "doplnit" (as tagged in podklady_I43.pdf)
    overeno  – False for anything the sources flag as unverified (podklady §8 "Neověřené hodnoty")
    zdroj    – where the value comes from

Run:  uv run python scripts/convert_raw.py
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
RAW = ROOT / "data" / "raw"
OUT = ROOT / "data"

PODKLADY = "data/raw/podklady_I43.pdf"
SCHEMA_VERSION = 1


def load(name: str) -> dict[str, Any]:
    with (RAW / name).open(encoding="utf-8") as f:
        data: dict[str, Any] = json.load(f)
    return data


def prov(
    stav: str,
    zdroj: str,
    overeno: bool | None = None,
    neoverene: list[str] | None = None,
    poznamka: str | None = None,
) -> dict[str, Any]:
    """Provenance block. overeno defaults to True only for measured data without open items."""
    neoverene = neoverene or []
    if overeno is None:
        overeno = stav == "zmereno" and not neoverene
    out: dict[str, Any] = {"stav": stav, "overeno": overeno, "zdroj": zdroj}
    if neoverene:
        out["neoverene_polozky"] = neoverene
    if poznamka:
        out["poznamka"] = poznamka
    return out


# --------------------------------------------------------------------------- usek.json

# Which segment fields are unverified (podklady §1 footnote + §2 table "stav" of P2/P3/P4):
#  - limit 90 km/h outside towns is only implicit in OSM (CZ:rural) – maybe 70 km/h
#  - P2 (lane start), P3 (merge start), P4 (lane end) positions ±20 m / length "ověřit"
SEGMENT_UNVERIFIED: dict[str, list[str]] = {
    "U1": [],
    "U2": ["speed_limit_kmh", "s_end_m"],
    "U3": ["speed_limit_kmh", "s_start_m", "s_end_m"],
    "U4": ["speed_limit_kmh", "s_start_m", "s_end_m"],
    "U5": ["speed_limit_kmh", "s_start_m"],
    "U6": [],
    "U7": [],
}

POINT_KIND: dict[str, str] = {
    "P0": "model_start",
    "RADAR1": "speed_camera",
    "ZEBRA_LAZ": "crossing",
    "BUS_LAZ": "bus_stop",
    "P1": "city_limit",
    "P2": "lane_start",
    "RADAR2": "speed_camera",
    "HRANICE": "boundary",
    "P3": "merge_start",
    "P4": "lane_end",
    "P5": "city_limit",
    "PRECH_NESIG": "crossing",
    "ZEBRA_LIP": "crossing",
    "P6": "signalized_crossing",
    "P7": "junction",
    "BUS_LIP": "bus_stop",
    "P8": "model_end",
    "P9": "city_limit",
}


def convert_segment(u: dict[str, Any]) -> dict[str, Any]:
    pruhy = str(u["pruhy"])
    lane_drop = "→" in pruhy
    lanes = int(pruhy.split("→")[0])
    unverified = SEGMENT_UNVERIFIED[u["kod"]]
    return {
        "code": u["kod"],
        "name": u["nazev"],
        "s_start_m": u["s_zac"],
        "s_end_m": u["s_kon"],
        "length_m": u["delka_m"],
        "lanes": lanes,
        "lane_drop": lane_drop,
        "speed_limit_kmh": u["limit_kmh"],
        "z_start_m": u["z_zac"],
        "z_end_m": u["z_kon"],
        "grade_mean_pct": u["sklon_prum_pct"],
        "grade_max50_pct": u["sklon_max50_pct"],
        "grade_max100_pct": u["sklon_max100_pct"],
        "cells": {
            "7.5": {
                "start": u["bunky_7_5"]["zac"],
                "end": u["bunky_7_5"]["kon"],
                "vmax_car_exact": u["bunky_7_5"]["vmax_presne"],
                "vmax_car": u["bunky_7_5"]["vmax"],
            },
            "2.5": {
                "start": u["bunky_2_5"]["zac"],
                "end": u["bunky_2_5"]["kon"],
                "vmax_car_exact": u["bunky_2_5"]["vmax_presne"],
                "vmax_car": u["bunky_2_5"]["vmax"],
            },
        },
        "provenance": prov(
            "zmereno",
            f"OSM API 0.6 + DMR 5G ČÚZK; limit: {u['limit_zdroj']}",
            neoverene=unverified,
        ),
    }


def convert_point(p: dict[str, Any]) -> dict[str, Any]:
    stav_txt: str = p["stav"]
    open_item = "ověřit" in stav_txt
    return {
        "code": p["kod"],
        "kind": POINT_KIND[p["kod"]],
        "description": p["popis"],
        "s_m": p["s_m"],
        "lat": p["lat"],
        "lon": p["lon"],
        "z_m": p["z_m"],
        "in_model": p["kod"] != "P9",
        "provenance": prov(
            "zmereno",
            p["zdroj"],
            neoverene=["s_m"] if open_item else None,
            poznamka=stav_txt,
        ),
    }


def convert_climbs(stoupani: dict[str, Any]) -> list[dict[str, Any]]:
    out = []
    for key, c in stoupani.items():
        out.append(
            {
                "name": key,
                "s_start_m": float(c["s_zac"]),
                "s_end_m": float(c["s_kon"]),
                "length_m": float(c["delka_m"]),
                "z_start_m": c["z_zac"],
                "z_end_m": c["z_kon"],
                "rise_m": c["prevyseni_m"],
                "grade_mean_pct": c["prum_pct"],
                "grade_max20_pct": c["max20_pct"],
                "grade_max50_pct": c["max50_pct"],
                "grade_max100_pct": c["max100_pct"],
                "provenance": prov(
                    "zmereno",
                    "DMR 5G ČÚZK, body po 10 m na ose z OSM",
                    poznamka="max 20 m je citlivé na šum DMR",
                ),
            }
        )
    return out


def convert_cell_maps(maps: dict[str, Any]) -> dict[str, Any]:
    out = {}
    for key, m in maps.items():
        out[key.replace("_", ".")] = {
            "cell_length_m": m["delka_bunky_m"],
            "n_cells": m["pocet_bunek"],
            "vmax_car_cells_per_s": m["vmax_auto"],
            "lanes": m["pocet_pruhu"],
            "grade_pct": m["sklon_pct"],
            "point_cells": m["indexy_bodu"],
        }
    return out


def build_usek(raw: dict[str, Any]) -> dict[str, Any]:
    return {
        "schema_version": SCHEMA_VERSION,
        "description": raw["popis"],
        "data_state": raw["stav_dat"],
        "direction": "Lažany → Lipůvka (směr Brno)",
        "length_m": raw["delka_modelu_m"],
        "segments": [convert_segment(u) for u in raw["useky"]],
        "points": [convert_point(p) for p in raw["body"]],
        "climbs": convert_climbs(raw["stoupani"]),
        "cell_maps": {
            **convert_cell_maps(raw["mapa_bunek"]),
        },
        "cell_maps_provenance": prov(
            "odhad",
            f"{PODKLADY} §9 / usek_data.json → mapa_bunek; buňka = floor(s / délka buňky), "
            "vmax = round(limit / (buňka · 1 s))",
            overeno=False,
            poznamka="odvozeno z neověřeného limitu 90 km/h mimo obec",
        ),
        "sources": [
            "OpenStreetMap API 0.6 (© přispěvatelé OSM, ODbL), stav 13. 11. 2026",
            "ČÚZK DMR 5G a Ortofoto ČR (ags.cuzk.cz)",
            PODKLADY,
        ],
    }


# --------------------------------------------------------------------------- vstupy.json

CSD_FIELDS = [
    "SV",
    "O",
    "DOD",
    "LN",
    "SN",
    "SNP",
    "TN",
    "TNP",
    "NSN",
    "A",
    "M",
    "Z",
    "TV",
    "TNV",
    "ALFA",
    "BETA",
    "POMER_SM1",
    "POMER_SM2",
    "CYKLISTE",
    "ZU",
    "KU",
    "STANOVISTE",
    "DELKA_SU",
]


def convert_counts(scitani: dict[str, Any]) -> dict[str, Any]:
    csd2025 = {
        sec: {k: d[k] for k in CSD_FIELDS if k in d} for sec, d in scitani["CSD2025"].items()
    }
    csd2020 = {
        sec: {
            "SV": d["SV"],
            "O": d["O"],
            "TV": d["TV"],
            "M": d["M"],
            "ZU": d["zacatek"],
            "KU": d["konec"],
        }
        for sec, d in scitani["CSD2020"].items()
    }
    return {
        "modelled_section": scitani["usek_modelu"],
        "csd_2025": csd2025,
        "csd_2020": csd2020,
        "provenance": prov(
            "zmereno",
            "ŘSD CSD 2025 (geoportal.rsd.cz …/ScitaniDopravy/MapServer/3), CSD 2020",
            poznamka="RPDI oba směry. TV 2020 × 2025 nesrovnatelné (CSD 2025 vede DOD "
            "samostatně) – NEOVĚŘENO. POMER_SM = nedělní odpolední špička, ne ranní.",
        ),
    }


def convert_demand(i: dict[str, Any]) -> dict[str, Any]:
    hourly = []
    for hour, row in i["hodinove_voz_h"].items():
        h0, h1 = (int(x) for x in hour.split("-"))
        by_type = {k: v for k, v in row.items() if k != "celkem"}
        hourly.append(
            {
                "start": f"{h0:02d}:00",
                "end": f"{h1:02d}:00",
                "by_type_vph": by_type,
                "total_vph": row["celkem"],
            }
        )
    # OPRAVA JEDNOTEK: hodnoty v "ctvrthodiny_voz_h" jsou počty vozidel ZA 15 MINUT, ne voz/h –
    # čtyři čtvrthodiny dávají přesně hodinovou intenzitu (7–8 h: 148,6+154,7+157,9+158,3 =
    # 619,5 = hodinove_voz_h["7-8"]). Pole "vozidel_za_15min" je jejich čtvrtina (chyba
    # v podkladech) a nepoužívá se. Intenzita [voz/h] = 4 × hodnota za čtvrthodinu.
    quarters = []
    for row in i["ctvrthodiny_voz_h"]:
        per_15 = {
            k: v for k, v in row.items() if k not in ("od", "celkem_bez_bus", "vozidel_za_15min")
        }
        quarters.append(
            {
                "start": row["od"],
                "by_type_vph": {k: round(4 * v, 2) for k, v in per_15.items()},
                "total_vph": round(4 * row["celkem_bez_bus"], 2),
                "vehicles_per_15min": row["celkem_bez_bus"],
            }
        )
    return {
        "method": i["metodika"],
        "k_bpd": i["k_BPD"],
        "direction_share_to_brno": i["podil_smeru"],
        "hourly": hourly,
        "quarter_hourly": quarters,
        "checks_vph": {
            "tp189_i50_both_directions": i["kontrola"]["TP189_I50_oba_smery"],
            "tp189_i50_to_brno_60pct": i["kontrola"]["TP189_I50_smer_Brno_60pct"],
            "dp_londin_2022_to_brno_around_0730": i["kontrola"][
                "DP_Londin_2022_smer_Brno_cca_7_30"
            ],
            "assignment_original_estimate": i["kontrola"]["zadani_puvodni_odhad"],
        },
        "scenario_factors": {
            "s0_base": i["scenare"]["S0_zaklad"],
            "high_demand_i50": i["scenare"]["vysoka_poptavka_I50"],
            "s7_range_vph": i["scenare"]["S7_rozsah_voz_h"],
        },
        "note": i["poznamka"],
        "provenance": prov(
            "odhad",
            "CSD 2025 × TP 189 (podzimní profil, skupina E) × podíl směru",
            neoverene=["direction_share_to_brno", "quarter_hourly"],
            poznamka="podíl směru 0,60/0,50 je předpoklad; čtvrthodiny jsou interpolace "
            "(pozorovaný vrchol 6:45–7:45 je dřív než profil TP 189); sčítání = průjezd, "
            "ne poptávka. OPRAVA JEDNOTEK: zdrojové čtvrthodinové hodnoty jsou vozidla za "
            "15 min (součet 4 čtvrthodin = hodinová intenzita), zde přepočteno ×4 na voz/h; "
            "zdrojové pole vozidel_za_15min (= čtvrtina) se nepoužívá",
        ),
    }


def convert_mix(m: dict[str, Any]) -> dict[str, Any]:
    return {
        "daily_pct": {row["typ"]: row["podil_dennich_pct"] for row in m["denni_pct"]},
        "daily_includes": {row["typ"]: row["zahrnuje"] for row in m["denni_pct"]},
        "morning_7_8_pct": m["rano_7_8_pct"],
        "buses": m["autobusy"],
        "provenance_daily": prov("zmereno", "ŘSD CSD 2025, úsek 6-0370, bez autobusů"),
        "provenance_morning": prov(
            "odhad", "hodinové profily TP 189 po kategoriích, směr osobní 0,60 / nákladní 0,50"
        ),
    }


# Max speed of heavy vehicles and buses outside towns: zákon 361/2000 Sb. §18 (80 km/h).
LEGAL_MAX_KMH = {"lehke_nakladni": 80, "nakladni_solo": 80, "souprava": 80, "autobus": 80}


def convert_vehicle_types(t: dict[str, Any]) -> list[dict[str, Any]]:
    out = []
    for row in t["typy"]:
        out.append(
            {
                "type": row["typ"],
                "includes": row["zahrnuje"],
                "length_m": row["delka_m"],
                "length_cells": {"7.5": row["bunky_7_5"], "2.5": row["bunky_2_5"]},
                "max_speed_kmh": LEGAL_MAX_KMH.get(row["typ"]),
                "speed_note": row["v_poznamka"],
                "p_slowdown": row["p_brzdeni"],
                "share_daily_pct": row.get("podil_dennich_pct"),
                "provenance": prov(
                    "navrh",
                    t["stav"] + "; max rychlost: zákon 361/2000 Sb. §18; p: zadání (0,2 auta / "
                    "0,3 kamiony) – kalibrovat",
                ),
            }
        )
    return out


def convert_heavy(k: dict[str, Any]) -> dict[str, Any]:
    results = {}
    for key, r in k["vysledky"].items():
        results[key] = {
            "description": r["popis"],
            "v_end_lazany_kmh": r["v_konec_Lazan"],
            "v_lane_start_kmh": r["v_zacatek_pruhu"],
            "v_merge_kmh": r["v_spojeni"],
            "v_lane_end_kmh": r["v_konec_pruhu"],
            "v_min_climb_kmh": r["v_min_stoupani"],
            "v_mean_climbing_lane_kmh": r["v_prumer_stoupaci_pruh"],
            "vmax_climb_cells": {
                "7.5": r["vmax_bunky_7_5_stoupani"],
                "2.5": r["vmax_bunky_2_5_stoupani"],
            },
            "profile_s_m_v_kmh": r["profil_po_50m"],
        }
    lit = k["literatura_AASHTO_120kg_kW"]
    rec = k["doporuceni_model"]
    return {
        "method": k["stav"],
        "results": results,
        "aashto_120kg_kw": {
            "source": lit["zdroj"],
            "steady_speed_kmh_by_grade_pct": {
                key.replace(" %", "").strip(): v
                for key, v in lit["odecteno_z_grafu_ustalena_rychlost_kmh"].items()
            },
            "accuracy": lit["presnost"],
            "critical_length_criterion": lit["kriterium_kriticke_delky"],
        },
        "model_recommendation": {
            "loaded_semitrailer_kmh": rec["souprava_plne_nalozena_kmh"],
            "other_heavy_kmh": rec["ostatni_tezka_kmh"],
            "loaded_semitrailer_share": rec["podil_plne_nalozenych_souprav"],
            "note": rec["stav"],
            "provenance": prov(
                "navrh", "výpočet + AASHTO", overeno=False, poznamka=rec["podil_stav"]
            ),
        },
        "provenance": prov(
            "odhad",
            "výpočet výkonovým modelem, profil DMR 5G",
            poznamka="česká měření v lokalitě nejsou",
        ),
    }


def convert_buses(b: dict[str, Any]) -> dict[str, Any]:
    stops = [
        {
            "name": s["nazev"],
            "stop_id": s["stop_id"],
            "s_m": s["s_m"],
            "lat": s["lat"],
            "lon": s["lon"],
            "stop_type_note": s["typ"],
            "provenance": prov(
                "odhad", "GTFS IDS JMK + ortofoto ČÚZK", overeno=False, neoverene=["stop_type"]
            ),
        }
        for s in b["zastavky_v_useku"]
    ]
    arrivals = []
    for a in b["prijezdy"]:
        entry_unverified = a["vstup_s_m"] > 0  # 313 (s≈158) and 152 (s≈2431): derived from OSM
        arrivals.append(
            {
                "line": a["linka"],
                "destination": a["cil"],
                "route_kind": a["typ"],
                "entry_s_m": a["vstup_s_m"],
                "entry_description": a["vstup"],
                "entry_time": a["cas_vstupu"],
                "stops": [
                    {"s_m": z["s_m"], "name": z["nazev"], "departure": z["odjezd_JR"]}
                    for z in a["zastavky"]
                ],
                "trip_id": a["trip_id"],
                "provenance": prov(
                    "zmereno",
                    "GTFS IDS JMK; čas vstupu = odjezd − jízda 50 km/h (odhad)",
                    neoverene=["entry_time"] + (["entry_s_m"] if entry_unverified else []),
                ),
            }
        )
    counts = [
        {"start": start, "by_line": row}
        for start, row in b["pocty_po_15min_Lipuvka_smer_Brno"].items()
    ]
    dwell = b["doba_stani_s"]
    return {
        "lines": b["linky"],
        "stops": stops,
        "counts_per_15min_lipuvka": counts,
        "arrivals": arrivals,
        "dwell_time_s": {
            "min": dwell["hodnota"][0],
            "max": dwell["hodnota"][1],
            "provenance": prov("navrh", PODKLADY + " §5", overeno=False, poznamka=dwell["stav"]),
        },
        "note": b["poznamka"],
        "provenance": prov("zmereno", b["stav"]),
    }


def build_vstupy(raw: dict[str, Any]) -> dict[str, Any]:
    return {
        "schema_version": SCHEMA_VERSION,
        "description": raw["popis"],
        "length_m": raw["usek"]["delka_m"],
        "traffic_composition_csd": {
            "data": raw["slozeni_dopravy_CSD"]["data"],
            "provenance": prov("zmereno", raw["slozeni_dopravy_CSD"]["stav"]),
        },
        "demand": convert_demand(raw["intenzita"]),
        "vehicle_mix": convert_mix(raw["mix_vozidel"]),
        "vehicle_types": convert_vehicle_types(raw["typy_vozidel"]),
        "heavy_vehicles_on_grade": convert_heavy(raw["kamiony_stoupani"]),
        "buses": convert_buses(raw["autobusy"]),
        "sources": raw["zdroje"],
    }


_NUM_LIST = re.compile(r"\[\s*(-?[\d.]+(?:\s*,\s*-?[\d.]+)*)\s*\]")


def dumps(payload: dict[str, Any]) -> str:
    """Pretty JSON, but lists of plain numbers stay on one line (cell maps, profiles)."""
    text = json.dumps(payload, ensure_ascii=False, indent=2)
    return _NUM_LIST.sub(lambda m: "[" + ", ".join(re.split(r"\s*,\s*", m.group(1))) + "]", text)


def main() -> None:
    usek_raw = load("usek_data.json")
    vstupy_raw = load("vstupni_data.json")
    usek = build_usek(usek_raw)
    vstupy = build_vstupy(vstupy_raw)
    vstupy["traffic_counts"] = convert_counts(usek_raw["scitani"])
    for name, payload in (("usek.json", usek), ("vstupy.json", vstupy)):
        path = OUT / name
        text = dumps(payload)
        assert json.loads(text) == payload  # formatting must not change data
        path.write_text(text + "\n", encoding="utf-8")
        print(f"wrote {path.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
