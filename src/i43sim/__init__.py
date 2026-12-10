"""i43sim – Nagel–Schreckenberg + SimPy microsimulation of I/43 Lažany → Lipůvka.

Flat module layout:
    units       – physical ↔ model unit conversions
    schemas     – pydantic schemas for data/usek.json and data/vstupy.json
    config      – YAML configuration (default + scenarios S0–S12)
    road        – road segments and per-cell maps (speed limit, lanes, grade)
    vehicles    – vehicle types, mix sampling and NumPy fleet arrays
    ca          – cellular automaton rules (NaSch, two lanes/zip, grade cap)
    events      – SimPy processes (arrivals, pedestrian signal, buses, crossings, accesses)
    metrics     – travel time, queues, throughput, stops and zip order
    engine      – SimulationEngine connecting SimPy events and CA ticks
    export      – run output (Parquet/NPZ/JSON) and binary export for viewer3d
    experiments – replications, confidence intervals, sweep, sensitivity, validation
    report      – experiment storage and JSON builder for viewer3d/compare.html
    catalog     – editable scenario parameters and saved presets
    plots       – space-time, fundamental diagram and ring experiment
    cli         – Typer CLI (`i43`)
"""

__version__ = "0.1.0"
