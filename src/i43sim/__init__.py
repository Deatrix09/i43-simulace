"""i43sim – Nagel–Schreckenberg + SimPy microsimulation of I/43 Lažany → Lipůvka.

Layers (bottom-up, each testable on its own):

    units      – the only place with unit conversions
    schemas    – pydantic schemas of data/usek.json and data/vstupy.json
    config     – YAML configs (default + scenarios S0–S7), loading of data files
    road       – segments and per-cell maps (speed limit, lanes, grade)
    vehicles   – vehicle types and the fleet (structure-of-arrays state)
    ca         – cellular automaton rules (NaSch, lanes/merge, grade)
    events     – SimPy processes (arrivals, buses, pedestrian signal)
    engine     – SimPy environment stepping the CA every time step
    metrics    – travel time, queue length, throughput, stops
    experiments– replications, confidence intervals
    ring       – layer 2 verification on a closed ring (fundamental diagram)
    export     – trajectory files for analysis and the 3D viewer
    viz        – space-time diagram, fundamental diagram, 2D animation
"""

__version__ = "0.1.0"
