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
* M. Rickert, K. Nagel, M. Schreckenberg, A. Latour: *Two lane traffic simulations using cellular automata*, Physica A 231 (1996) 534–550, arXiv:cond-mat/9512119 – pravidla přejíždění T1–T4, l = l_o = v + 1, l_o,back = v_max, p_change 1 / 0,5, asymetrická varianta „drž se vpravo“
* K. Nagel, D. E. Wolf, P. Wagner, P. Simon: *Two-lane traffic rules for cellular automata: A systematic approach*, Phys. Rev. E 58 (1998), arXiv:cond-mat/9712196 – bezpečnostní a podnětové kritérium, evropská asymetrická pravidla, pomalá vozidla (10 % kamionů)
* A. Schadschneider, M. Schreckenberg: *Cellular automaton models and traffic flow*, J. Phys. A 26 (1993) L679 – přesné řešení NaSch pro v_max = 1 (test okruhu)
* InTrans / Iowa State University: *Modeling Merging Behavior at Lane Drops*, Final Report, 2015, intrans.iastate.edu – early merge modelovaný jako zákaz vjezdu do končícího pruhu ¼ míle (402 m) před koncem (s. 29); ~11 % vozidel se ve skutečnosti zařazuje až u konce pruhu
* P. T. McCoy, G. Pesti: Dynamic late merge / early merge studie (shrnuto v InTrans 2015) – pozdní zařazení zvyšuje kapacitu ~20 % a zkracuje kolony, předčasné snižuje počet vynucených zařazení
* Zákon č. 361/2000 Sb., § 12 odst. 5 – zařazování při ukončení jízdního pruhu (střídavě, „zip“)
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
