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
* TP 81 *Navrhování světelných signalizačních zařízení pro řízení provozu na pozemních komunikacích*, III. vydání, MD ČR čj. 122/2015-120-TN/2, účinnost 15. 11. 2015 – metodika mezičasů (vyklizovací rychlost chodců 5 km/h)
* DIP Marek (J. Marek): *SSZ PS.02 Psáry, Jílovská – Luční, přechod*, dopravní řešení, 2017-11-01, video.psary.cz/sites/default/files/vz/6290/ps02psaryjilovskap1117.pdf – vzor přechodu na výzvu: trvale zelená pro vozidla, výzva ihned po min. délce hlavní fáze, min. délka F1 před F2 = 30 s (příl. 3.4), žlutá 3 s, červenožlutá 2 s (příl. 3.e), min. zelená 5 s (§ 9.4)
* Studie Oregon/Utah o tlačítkách pro chodce (TRB, JTLU 2021) – stisky jsou použitelná náhrada počtu chodců, ale čísla pro malou obec se školou nejsou; četnost stisků v Lipůvce je proto předpoklad (S8)
* F. Londin: *Dopravní průzkumy a návrh opatření – Lipůvka*, DP VUT FAST 2022, hdl.handle.net/11012/203649 – podle podkladů §6: semafor je v ranní špičce hlavní úzké hrdlo, zdržení plovoucím vozidlem ≈ 10 min, průměrné zdržení 3 min při 660 voz/h kolem 7:30 (validační cíl kroku 7; plný text je za ochranou proti botům, nepřečten)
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
