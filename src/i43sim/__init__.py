"""i43sim – mikrosimulace Nagel–Schreckenberg + SimPy úseku I/43 Lažany → Lipůvka.

Ploché uspořádání modulů:
    units       – převody fyzikálních ↔ modelových jednotek
    schemas     – Pydantic schémata pro data/usek.json a data/vstupy.json
    config      – konfigurace YAML (výchozí + scénáře S0–S12)
    road        – úseky komunikace a mapy po buňkách (rychlostní limit, pruhy, sklon)
    vehicles    – typy vozidel, vzorkování skladby a NumPy pole flotily
    ca          – pravidla celulárního automatu (NaSch, dva pruhy/zip, omezení ve stoupání)
    events      – procesy SimPy (příjezdy, chodecký semafor, autobusy, přechody, napojení)
    metrics     – jízdní doba, kolony, propustnost, zastavení a řazení na zip
    engine      – SimulationEngine propojující události SimPy a kroky CA
    export      – výstupy běhu (Parquet/NPZ/JSON) a binární export pro viewer3d
    experiments – replikace, intervaly spolehlivosti, sweep, citlivost, validace
    report      – ukládání experimentů a tvorba JSON pro viewer3d/compare.html
    catalog     – upravitelné parametry scénářů a přepisy --set
    cli         – rozhraní Typer CLI (`i43`)
"""

__version__ = "0.1.0"
