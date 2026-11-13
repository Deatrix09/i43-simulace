# Zdroje

Původní podklady jsou uložené v `data/raw/`:

| Soubor | Obsah |
|---|---|
| `zadani.pdf` | podrobné zadání projektu (model, parametry, scénáře S0–S7, postup) |
| `podklady_I43.pdf` | změřené podklady o úseku, stav k 13. 11. 2026 |
| `usek_data.json` | strojově čitelné úseky, body, stoupání, sčítání a mapy buněk |
| `vstupni_data.json` | intenzity, mix vozidel, typy vozidel, kamiony ve stoupání, autobusy |

`data/usek.json` a `data/vstupy.json` z nich vznikají skriptem `scripts/convert_raw.py`.

## Data

* ŘSD – Celostátní sčítání dopravy 2025, mapová služba: geoportal.rsd.cz/arcgis/rest/services/ScitaniDopravy/MapServer/3
* ŘSD – CSD 2020 a vysvětlivky kategorií: scitani.rsd.cz/CSD_2020
* TP 189 Stanovení intenzit dopravy na pozemních komunikacích, II. vydání, MD ČR 2012 (přílohy 2.1–2.6, 4.6)
* IDS JMK – GTFS KORDIS JMK: kordis-jmk.cz/gtfs/gtfs.zip (CC BY 4.0), staženo 13. 11. 2026
* OpenStreetMap, API 0.6 (© přispěvatelé OSM, ODbL)
* ČÚZK – DMR 5G a Ortofoto ČR: ags.cuzk.cz
* Směrnice Rady 96/53/ES (rozměry vozidel); zákon č. 361/2000 Sb., §18 (nejvyšší rychlosti)

## Literatura

* K. Nagel, M. Schreckenberg: *A cellular automaton model for freeway traffic*, J. Phys. I France 2 (1992), původní model
* F. Londin: *Dopravní průzkumy a návrh opatření – Lipůvka*, DP VUT FAST 2022, hdl.handle.net/11012/203649
* Patočka: DP VUT 2014 (křižovatka I/43 × II/379), hdl.handle.net/11012/30146
* VUT: *Dopravní řešení I/43 Lipůvka*, bakalářská práce, 2018 (uvedeno v zadání)
* AASHTO Green Book, převzato v INDOT Design Manual, kap. 44 (metric, 2009): návrhový kamion 120 kg/kW
* Seznam Zprávy: *Obce trpí tisíci aut* (23 000 vozidel denně, kolony, přechod se semaforem od 2019, zpoždění autobusu 301)
* bikeclimbs: *Lipůvka hup (od Lažan)* (stoupání 1,3 km, 4 % průměr, 7,1 % maximum)
* Skripta a cvičení předmětu Modelování a simulace

## Vlastní měření

* Vlastní pozorování z 13. 11. 2026 (podklady §6): nejhorší provoz 6:30–8:30, Po/Út horší, zpoždění autobusu Lysice → Brno.
* K doměření: doba průjezdu od cedule Lažany k přechodu v Lipůvce, konec kolony při příjezdu,
  stisky tlačítka a délka červené, počty aut a kamionů za 5 minut.
