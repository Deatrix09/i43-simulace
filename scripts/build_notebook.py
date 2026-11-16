"""Generate notebooks/analyza_scenaru.ipynb (then run it to embed the charts).

uv run python scripts/build_notebook.py
uv run jupyter nbconvert --to notebook --execute --inplace notebooks/analyza_scenaru.ipynb
"""

from __future__ import annotations

from pathlib import Path

import nbformat as nbf

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "notebooks" / "analyza_scenaru.ipynb"

md = nbf.v4.new_markdown_cell
code = nbf.v4.new_code_cell

cells = [
    md(
        "# Analýza scénářů I/43 Lažany → Lipůvka\n\n"
        "Grafy uložených experimentů (`outputs/experiments/`). Notebook nic nepočítá znovu,"
        " jen čte výsledky:\n\n"
        "* **porovnání** semafor (S0) × podchod (S9): `uv run i43 compare -s S0 -s S9 -n 10`\n"
        "* **srovnání** průběhu rána s měřením (DP Londin 2022, doba covidu – jen srovnání): "
        "`uv run i43 validate-delay -s S0 -n 10`\n"
        "* **citlivost** závěru na předpoklady: `uv run i43 sensitivity -n 5`\n\n"
        "Po novém experimentu stačí notebook spustit znovu (*Run All*). Stejné grafy ukazuje"
        " i stránka Porovnání v přehrávači (`viewer3d/compare.html`). Metodika je popsaná"
        " v `docs/architektura.md`, oddíly 15–16."
    ),
    code(
        "%matplotlib inline\n"
        "%config InlineBackend.figure_formats = ['png']\n"
        "%config InlineBackend.rc = {'figure.dpi': 110}\n"
        "import pandas as pd\n"
        "from i43sim.store import EXPERIMENTS_DIR, list_experiments, load_experiment\n"
        "from i43sim.viz.experiments import (\n"
        "    headline_table, metrics_table, plot_paired, plot_profile, plot_spread,\n"
        "    plot_tornado, plot_validation,\n"
        ")\n\n"
        "pd.set_option('display.max_colwidth', 80)\n"
        "experimenty = pd.DataFrame(\n"
        "    [load_experiment(d)['meta'] for d in list_experiments()]\n"
        ")[['name', 'kind', 'title', 'runs_per_scenario', 'created_utc', 'commit']]\n"
        "experimenty"
    ),
    md(
        "## 1. Semafor × podchod\n\n"
        "Oba scénáře běží se **stejnými seedy**: stejné příjezdy aut, chodců i autobusů, liší"
        " se jen semafor a podchod. Rozdíl je proto párový a jeho 95% interval spolehlivosti"
        " je mnohem užší, než kdyby běhy byly nezávislé."
    ),
    code("cmp = load_experiment(EXPERIMENTS_DIR / 'compare_S0_S9')\nheadline_table(cmp)"),
    code("plot_paired(cmp)"),
    md(
        "### Průběh rána\n\n"
        "Zdržení auta podle toho, kdy přijede k Lažanům (doba průjezdu včetně čekání v koloně"
        " před nimi, minus jízda po volné silnici). Přerušovaná čára je měření Londin 2022"
        " (pondělí, Google Maps, doba covidu – časy byly menší než dnes a dnes nejsou"
        " ověřitelné, proto jen pro srovnání); jeho úsek je delší a počítá jinak."
    ),
    code("plot_profile(cmp, 'delay_s')"),
    code("plot_profile(cmp, 'congested_m')"),
    md("### Rozptyl jednotlivých běhů"),
    code("plot_spread(cmp, 'mean_travel_time_s')"),
    code("plot_spread(cmp, 'max_queue_length_m')"),
    md("### Všechny metriky (průměr [95% IS])"),
    code("metrics_table(cmp)"),
    md(
        "## 2. Srovnání průběhu rána s měřením (Londin 2022)\n\n"
        "> **Jen srovnání, ne ověření.** Data DP Londin 2022 jsou měření z doby covidu:"
        " časy zdržení byly tehdy kvůli covidu menší než dnes a v současnosti je nelze"
        " ověřit. Bereme je striktně jen jako srovnání s daty z reálného měření, ne jako"
        " ověření ani kalibraci modelu.\n\n"
        "Kladný rozdíl = model má větší zdržení než měření. Začátek kolony je podobný,"
        " vrchol a konec ne. Z rozdílu se nevyvozuje chyba modelu a podle těchto dat se model"
        " nekalibruje – poptávku ve špičce určí až aktuální sčítání aut."
    ),
    code(
        "val = load_experiment(EXPERIMENTS_DIR / 'validation_S0')\n"
        "plot_profile(val, 'delay_s', t1='09:30')"
    ),
    code("plot_validation(val)"),
    code("val['validation_stats'].T.rename(columns={0: 'hodnota'})"),
    md(
        "## 3. Citlivost: platí závěr i při jiných předpokladech?\n\n"
        "Každý neměřený předpoklad se nastaví nízko a vysoko (pro oba scénáře), ostatní"
        " zůstanou výchozí. Nejdelší pruhy ukazují, co je nejvíc potřeba změřit."
    ),
    code(
        "sens = load_experiment(EXPERIMENTS_DIR / 'sensitivity_S0_S9')\n"
        "plot_tornado(sens, 'mean_travel_time_s')"
    ),
    code("plot_tornado(sens, 'max_queue_length_m')"),
    code(
        "t = sens['sensitivity']\n"
        "t = t[t['metric'] == 'mean_travel_time_s'].copy()\n"
        "for c in ('base', 'alt', 'diff', 'diff_low', 'diff_high'):\n"
        "    t[c] = (t[c] / 60).round(1)  # minuty\n"
        "t[['label', 'level', 'base', 'alt', 'diff', 'diff_low', 'diff_high']].rename(columns={\n"
        "    'label': 'předpoklad', 'level': 'hodnota', 'base': 'S0 [min]', 'alt': 'S9 [min]',\n"
        "    'diff': 'rozdíl [min]', 'diff_low': 'IS dolní', 'diff_high': 'IS horní'})"
    ),
]

nb = nbf.v4.new_notebook(cells=cells)
nb.metadata["kernelspec"] = {"name": "python3", "display_name": "Python 3", "language": "python"}
nb.metadata["language_info"] = {"name": "python"}
OUT.write_text(nbf.writes(nb), encoding="utf-8")
print(OUT)
