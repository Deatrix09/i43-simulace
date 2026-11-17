import type GUI from 'lil-gui';
import type { Controller } from 'lil-gui';
import type { SimCatalog, SimParam, SimScenario, SimValue } from '../data/types';
import {
  exportPreset,
  importPresetFiles,
  makePreset,
  type Preset,
  presetCommand,
  presetId,
  PresetStore,
  PRESETS_SHOWN,
  presetSummary,
} from '../presets';

/** Catalogue from the dev server, or null in the static build (no simulation possible). */
export async function fetchCatalog(): Promise<SimCatalog | null> {
  try {
    const res = await fetch('./api/scenarios');
    if (!res.ok) return null;
    const type = res.headers.get('Content-Type') ?? '';
    return type.includes('application/json') ? ((await res.json()) as SimCatalog) : null;
  } catch {
    return null;
  }
}

const optionLabel = (v: SimValue): string => (v === null ? 'z dat / profilu' : String(v));

/**
 * Panel „Simulace“: choose scenario, variant and seed, change parameters and run the
 * simulation through the dev server; the finished run is loaded into the viewer.
 * Sub-folder „Uložené konfigurace“: the current setting can be saved under a name
 * (config/presets/<id>.json), loaded again, exported / imported as JSON or deleted.
 */
export class SimPanel {
  private folder: GUI;
  private readonly state: Record<string, SimValue> & {
    scenario: string;
    variant: string;
    seed: number;
    status: string;
  };
  private readonly params: Record<string, SimValue> = {};
  private statusCtrl: Controller | null = null;
  private running = false;
  private paramsOpen = false;
  private presetsOpen = false;
  /** the folder starts folded (running a simulation is the less common task) */
  private open = false;
  private readonly store = new PresetStore();
  /** the newest PRESETS_SHOWN run presets (offered in the list) */
  private presets: Preset[] = [];
  private presetTotal = 0;
  private presetIds = new Set<string>();
  private readonly presetState = { pick: '', name: '' };

  constructor(
    private readonly gui: GUI,
    private readonly catalog: SimCatalog | null,
    private readonly onDone: (id: string) => Promise<void>,
    initialScenario = 'S0',
  ) {
    this.folder = gui.addFolder('Simulace');
    const first =
      catalog?.scenarios.find((s) => s.id === initialScenario && s.variants.length) ??
      catalog?.scenarios.find((s) => s.variants.length);
    this.state = {
      scenario: first?.id ?? '',
      variant: first?.variants[0]?.label ?? '',
      seed: first?.variants[0]?.seed ?? 43,
      status: catalog ? 'připraveno' : 'jen v režimu npm run dev',
    };
    this.loadVariantParams();
    this.build();
    if (catalog) void this.refreshPresets();
  }

  private scenario(): SimScenario | undefined {
    return this.catalog?.scenarios.find((s) => s.id === this.state.scenario);
  }

  private loadVariantParams(): void {
    const v = this.scenario()?.variants.find((x) => x.label === this.state.variant);
    if (!v) return;
    for (const p of this.catalog?.params ?? []) this.params[p.key] = v.params[p.key];
  }

  private changed(): number {
    const v = this.scenario()?.variants.find((x) => x.label === this.state.variant);
    if (!v) return 0;
    return Object.keys(this.params).filter((k) => this.params[k] !== v.params[k]).length;
  }

  /** (Re)build the folder – lil-gui cannot replace select options in place. */
  private build(): void {
    this.folder.destroy();
    this.folder = this.gui.addFolder('Simulace');
    // place it above „Export“ (lil-gui appends folders at the end)
    const anchor = this.gui.folders.find((x) => x._title === 'Export');
    if (anchor) this.gui.$children.insertBefore(this.folder.domElement, anchor.domElement);
    if (!this.open) this.folder.close();
    this.folder.onOpenClose((x) => {
      if (x === this.folder) this.open = !x._closed;
    });
    const f = this.folder;
    const cat = this.catalog;
    if (!cat) {
      f.add(this.state, 'status').name('spouštění simulace').disable();
      return;
    }
    const scenarios = Object.fromEntries(
      cat.scenarios.filter((s) => s.variants.length).map((s) => [`${s.id} – ${s.name}`, s.id]),
    );
    f.add(this.state, 'scenario', scenarios)
      .name('scénář')
      .onChange(() => {
        const sc = this.scenario();
        this.state.variant = sc?.variants[0]?.label ?? '';
        this.loadVariantParams();
        this.build();
      });
    const sc = this.scenario();
    if (sc && sc.variants.length > 1) {
      f.add(
        this.state,
        'variant',
        sc.variants.map((v) => v.label),
      )
        .name('varianta')
        .onChange(() => {
          this.loadVariantParams();
          this.build();
        });
    }
    f.add(this.state, 'seed', 0, 100000, 1).name('seed');
    const pf = f.addFolder('Parametry (výchozí = hodnoty varianty)');
    if (!this.paramsOpen) pf.close();
    pf.onOpenClose((x) => (this.paramsOpen = !x._closed));
    for (const p of cat.params) this.addParam(pf, p);
    const actions = {
      run: () => void this.run(),
      reset: () => {
        this.loadVariantParams();
        this.build();
      },
    };
    pf.add(actions, 'reset').name('↺ vrátit hodnoty varianty');
    this.buildPresets(f);
    f.add(actions, 'run').name('▶ Spustit simulaci');
    this.statusCtrl = f.add(this.state, 'status').name('stav').disable();
    if (sc?.description) f.domElement.title = sc.description;
  }

  // ---------------------------------------------------------------- saved configurations

  private buildPresets(f: GUI): void {
    const g = f.addFolder('Uložené konfigurace');
    if (!this.presetsOpen) g.close();
    g.onOpenClose((x) => (this.presetsOpen = !x._closed));
    const options: Record<string, string> = {
      [this.presets.length ? '— vyber —' : '(zatím žádné)']: '',
    };
    for (const p of this.presets) options[p.name] = p.id;
    if (!this.presets.some((p) => p.id === this.presetState.pick)) this.presetState.pick = '';
    const pick = g
      .add(this.presetState, 'pick', options)
      .name(
        this.presetTotal > PRESETS_SHOWN
          ? `načíst (${PRESETS_SHOWN} posl. z ${this.presetTotal})`
          : 'načíst',
      )
      .onChange((id: string) => {
        const p = this.presets.find((x) => x.id === id);
        if (p) this.applyPreset(p);
      });
    const sel = this.presets.find((p) => p.id === this.presetState.pick);
    if (sel) pick.domElement.title = `${presetSummary(sel)}\n${presetCommand(sel)}`;
    const actions = {
      reload: () => {
        const p = this.presets.find((x) => x.id === this.presetState.pick);
        if (p) this.applyPreset(p);
      },
      save: () => void this.savePreset(),
      exportJson: () => exportPreset(this.currentPreset(this.presetState.name || this.autoName())),
      importJson: () => void this.importPresets(),
      remove: () => void this.removePreset(),
      copy: () => {
        const cmd = presetCommand(this.currentPreset('x'));
        void navigator.clipboard
          ?.writeText(cmd)
          .then(() => this.setStatus('příkaz zkopírován'))
          .catch(() => alert(cmd));
      },
    };
    const again = g.add(actions, 'reload').name('↺ načíst vybranou znovu');
    if (!sel) again.disable();
    g.add(this.presetState, 'name').name('název');
    g.add(actions, 'save').name('💾 uložit aktuální nastavení');
    g.add(actions, 'exportJson').name('⤓ exportovat JSON');
    g.add(actions, 'importJson').name('⤒ importovat JSON…');
    g.add(actions, 'copy').name('⧉ kopírovat příkaz (CLI)');
    const del = g.add(actions, 'remove').name('🗑 smazat vybranou');
    if (!sel) del.disable();
  }

  private autoName(): string {
    const n = this.changed();
    return `${this.state.variant} seed ${Math.round(this.state.seed)}${n ? ` (${n} změn)` : ''}`;
  }

  /** Current panel setting as a preset (only parameters changed against the variant). */
  private currentPreset(name: string): Preset {
    const v = this.scenario()?.variants.find((x) => x.label === this.state.variant);
    const set: Record<string, SimValue> = {};
    for (const [k, val] of Object.entries(this.params)) if (v && v.params[k] !== val) set[k] = val;
    return makePreset(name, {
      run: {
        scenario: this.state.scenario,
        variant: this.state.variant,
        seed: Math.round(this.state.seed),
        set,
      },
    });
  }

  private applyPreset(p: Preset): void {
    if (p.target !== 'run') return;
    const sc = this.catalog?.scenarios.find((s) => s.id === p.run.scenario);
    const v = sc?.variants.find((x) => x.label === p.run.variant) ?? sc?.variants[0];
    if (!sc || !v) {
      alert(`Konfigurace „${p.name}“: scénář ${p.run.scenario} / ${p.run.variant} neexistuje.`);
      return;
    }
    this.state.scenario = sc.id;
    this.state.variant = v.label;
    this.state.seed = p.run.seed;
    this.loadVariantParams();
    const unknown: string[] = [];
    for (const [k, val] of Object.entries(p.run.set)) {
      if (k in this.params) this.params[k] = val;
      else unknown.push(k);
    }
    this.presetState.pick = p.id;
    this.presetState.name = p.name;
    this.build();
    this.setStatus(
      `načteno „${p.name}“${unknown.length ? ` (neznámé: ${unknown.join(', ')})` : ''} – ▶ Spustit`,
    );
  }

  private async refreshPresets(): Promise<void> {
    try {
      const all = await this.store.list('run');
      this.presets = all.slice(0, PRESETS_SHOWN);
      this.presetTotal = all.length;
      this.presetIds = new Set(all.map((p) => p.id));
    } catch {
      this.presets = [];
      this.presetTotal = 0;
    }
    this.build();
  }

  private async savePreset(): Promise<void> {
    const name = (this.presetState.name || this.autoName()).trim();
    if (
      this.presetIds.has(presetId(name)) &&
      !confirm(`Konfigurace „${name}“ už existuje. Přepsat?`)
    )
      return;
    try {
      const p = await this.store.save(this.currentPreset(name));
      this.presetState.pick = p.id;
      this.presetState.name = p.name;
      await this.refreshPresets();
      this.setStatus(`uloženo „${p.name}“ (${this.store.where})`);
    } catch (e) {
      alert(`Konfiguraci nejde uložit:\n${String(e)}`);
    }
  }

  private async importPresets(): Promise<void> {
    const { presets, errors } = await importPresetFiles();
    let last: Preset | null = null;
    let experiments = 0;
    for (const p of presets) {
      try {
        const saved = await this.store.save(p);
        if (saved.target === 'run') last = saved;
        else experiments++;
      } catch (e) {
        errors.push(`${p.name}: ${String(e)}`);
      }
    }
    await this.refreshPresets();
    if (last) this.applyPreset(last);
    const notes = [
      experiments ? `${experiments} konfigurace experimentu najdeš na stránce Porovnání.` : '',
      errors.length ? `Chyby:\n${errors.join('\n')}` : '',
    ].filter(Boolean);
    if (notes.length) alert(notes.join('\n\n'));
  }

  private async removePreset(): Promise<void> {
    const p = this.presets.find((x) => x.id === this.presetState.pick);
    if (!p || !confirm(`Smazat konfiguraci „${p.name}“?`)) return;
    try {
      await this.store.remove(p.id);
      this.presetState.pick = '';
      await this.refreshPresets();
      this.setStatus(`smazáno „${p.name}“`);
    } catch (e) {
      alert(`Smazat nejde:\n${String(e)}`);
    }
  }

  private addParam(f: GUI, p: SimParam): void {
    const label = p.label;
    let c: Controller;
    if (p.kind === 'bool') {
      c = f.add(this.params, p.key).name(label);
    } else if (p.kind === 'select') {
      const opts = Object.fromEntries((p.options ?? []).map((o) => [optionLabel(o), o]));
      c = f.add(this.params, p.key, opts).name(label);
    } else if (this.params[p.key] === null) {
      // nullable number that this variant does not use (e.g. constant demand outside S7)
      c = f.add({ v: 'nepoužito' }, 'v').name(label).disable();
    } else {
      c = f.add(this.params, p.key, p.min, p.max, p.step).name(label);
    }
    c.onChange(() => this.setStatus(`změněno parametrů: ${this.changed()}`));
  }

  private setStatus(text: string): void {
    this.state.status = text;
    this.statusCtrl?.updateDisplay();
  }

  private async run(): Promise<void> {
    if (this.running) return;
    this.running = true;
    const t0 = performance.now();
    const timer = setInterval(
      () => this.setStatus(`počítám… ${Math.round((performance.now() - t0) / 1000)} s`),
      500,
    );
    try {
      const res = await fetch('./api/run', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          scenario: this.state.scenario,
          variant: this.state.variant,
          seed: Math.round(this.state.seed),
          params: this.params,
        }),
      });
      const j = (await res.json()) as { ok?: boolean; id?: string; error?: string; log?: string };
      if (!res.ok || !j.ok || !j.id) {
        throw new Error(`${j.error ?? res.statusText}${j.log ? `\n\n${j.log}` : ''}`);
      }
      clearInterval(timer);
      this.setStatus(`načítám ${j.id}…`);
      await this.onDone(j.id);
      this.setStatus(`hotovo za ${Math.round((performance.now() - t0) / 1000)} s: ${j.id}`);
    } catch (e) {
      clearInterval(timer);
      this.setStatus('chyba – viz hlášení');
      alert(`Simulace se nepovedla:\n${String(e)}`);
    } finally {
      clearInterval(timer);
      this.running = false;
    }
  }
}
