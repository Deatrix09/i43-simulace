"""i43sim – mikrosimulace Nagel–Schreckenberg + SimPy úseku I/43 Lažany → Lipůvka.

Jádro simulace:
    units       – převody fyzikálních ↔ modelových jednotek
    road        – úseky komunikace a mapy po buňkách (rychlostní limit, pruhy, sklon)
    vehicles    – typy vozidel, vzorkování skladby a NumPy pole flotily
    ca          – pravidla celulárního automatu (NaSch, dva pruhy/zip, omezení ve stoupání)
    events      – procesy SimPy (příjezdy, chodecký semafor, autobusy, přechody, napojení)
    subsystems  – řídicí subsystémy (chodci, autobusy/zálivy, vedlejší napojení)
    metrics     – jízdní doba, kolony, propustnost, zastavení a řazení na zip
    engine      – SimulationEngine propojující události SimPy, subsystémy a kroky CA

Podpůrné moduly (``i43sim.support``):
    schemas     – Pydantic schémata pro data/usek.json a data/vstupy.json
    config      – konfigurace YAML (výchozí + scénáře S0–S12)
    catalog     – upravitelné parametry scénářů a přepisy --set
    export      – výstupy běhu (Parquet/NPZ/JSON) a binární export pro viewer3d
    experiments – replikace, intervaly spolehlivosti, sweep, citlivost, validace
    report      – ukládání experimentů a tvorba JSON pro viewer3d/compare.html
    cli         – rozhraní Typer CLI (`i43`)
"""

__version__ = "0.1.0"
