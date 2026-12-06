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
* Osa I/43 pro 3D přehrávač (`data/raw/osa_i43.json`, `scripts/fetch_axis.py`, staženo 13. 11. 2026):
  řetěz cest `ref=43` z OSM API 0.6 (`map?bbox`) od uzlu 464716696 (P0) k uzlu 3339688939 (P8),
  převzorkováno po 10 m, výšky z DMR 5G (ImageServer `identify`, ags.cuzk.cz/arcgis2). Kontrola:
  všech 17 bodů `usek.json` v modelu leží na ose do 0,1 m (odsun i staničení).
* Budovy pro 3D přehrávač (`data/raw/budovy_osm.json`, `viewer3d/public/map/buildings.json`,
  `scripts/fetch_buildings.py`, staženo 6. 12. 2026): OSM přes Overpass API, všechny
  `building=*` a `landuse=residential` do 260 m od osy (658 budov, 2 obytné zóny); půdorysy
  v ČR pocházejí převážně z importů RÚIAN (ČÚZK). © přispěvatelé OpenStreetMap, ODbL –
  přehrávač uvádí zdroj v pravém dolním rohu. Google Mapy nelze použít (data nejsou volná
  a podmínky zakazují jejich vytěžování).
* Směrnice Rady 96/53/ES (rozměry vozidel); zákon č. 361/2000 Sb., §18 (nejvyšší rychlosti)

## Literatura

* Transportation Research Board: Highway Capacity Manual, 6th ed. (2016), kap. 20 (TWSC), Exhibit 20-11 – základní kritické odstupy: levé odbočení z hlavní 4,1 s, levé odbočení z vedlejší 7,1 s (dvoupruhová hlavní komunikace); rychlost chůze 1,07–1,2 m/s.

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
* F. Londin: *Dopravní průzkumy a návrh opatření – Lipůvka*, DP VUT FAST 2022, theses.cz/id/i9iase/58612.pdf – červená na přechodu 17 s, zelená chodců 7 s, chodci se nakupí (s. 80–81); přechod je v ranní špičce úzké hrdlo, plovoucí vozidlo ≈ 10 min (s. 47–48); tab. 3 zdržení pondělí ráno SY→BO (s. 55, uloženo v `data/validation/`; **měření z doby covidu, časy byly menší než dnes a nejsou dnes ověřitelné – jen pro srovnání**, viz níže); vlastní fundamentální diagram max. ~1 300–1 400 voz/h, hustota kolony ~76 voz/km (s. 60–62); krátký záliv zastávky, druhý autobus zasahuje do vozovky, řidiči pouštějí vyjíždějící autobus (s. 27, 48); průměrné zdržení 3 min při 660 voz/h (s. 74, předpoklad autora pro výpočet ztrát)
* Patočka: DP VUT 2014 (křižovatka I/43 × II/379), hdl.handle.net/11012/30146
* F. Londin: *Dopravní řešení I/43 Lipůvka*, BP VUT FAST 2018 (uvedeno v zadání) – stav před semaforem (2019): zastávka v délce dvou stání, druhý autobus čeká a blokuje dopravu (s. 47)
* AASHTO Green Book, převzato v INDOT Design Manual, kap. 44 (metric, 2009): návrhový kamion 120 kg/kW
* Seznam Zprávy: *Obce trpí tisíci aut* (23 000 vozidel denně, kolony, přechod se semaforem od 2019, zpoždění autobusu 301)
* bikeclimbs: *Lipůvka hup (od Lažan)* (stoupání 1,3 km, 4 % průměr, 7,1 % maximum)
* Skripta a cvičení předmětu Modelování a simulace

## Vlastní měření

* Vlastní pozorování (11/2026): zastávky Lažany, rozcestí Újezd (na znamení), Lažany a Lipůvka jsou v zálivu; v Lipůvce malý záliv u křižovatky hned za semaforem, při více autobusech druhý zasahuje do vozovky; tlačítko na přechodu se nejvíc mačká 7:00–8:30 (zastávka, škola); kolona v pondělí (někdy v úterý) začíná v půlce Lažan, někdy už před nimi, a táhne se do Lipůvky – proměnlivé podle dne a týdne.

* Vlastní pozorování (11/2026, model v `docs/architektura.md`, oddíl 13): někteří řidiči se zprava „vřezávají“ už před zipem; kamiony i autobusy jezdí levým stoupacím pruhem a zařazují se až na konci; tlačítko se nejčastěji mačká 6:45–8:00 (děti do školy, nejvíc autobusů); z vedlejší silnice zprava u semaforu (II/379) přijíždějí auta a hlavně kamioňáci a autobusáci je pouštějí i na zelenou.
* Zadavatel (11/2026): časy zdržení z DP Londin 2022 (tab. 3, Google Maps) pocházejí z doby covidu, byly tehdy kvůli covidu menší než dnes a v současnosti je nelze ověřit. Projekt je bere **striktně jen jako srovnání s daty z reálného měření**, ne jako ověření ani kalibraci modelu.
* Zadavatel (11/2026, model v oddílu 14): naproti zastávce Lipůvka je parkoviště s odbočkou doleva asi 10 m před semaforem; u prvního přechodu v Lipůvce je místní komunikace vlevo (velmi málo aut odbočuje i vyjíždí, část řidičů je pouští); chodci přecházejí na obou přechodech, nejvíc 6:45–8:15; simulovat 6–10 h, podíl kamionů 13 %, poptávka ve špičce 6:45–8:15 ×1,8, nejnižší 9–10 h.
* Vlastní pozorování z 13. 11. 2026 (podklady §6): nejhorší provoz 6:30–8:30, Po/Út horší, zpoždění autobusu Lysice → Brno.
* K doměření: doba průjezdu od cedule Lažany k přechodu v Lipůvce, konec kolony při příjezdu,
  stisky tlačítka a délka červené, počty aut a kamionů za 5 minut.
