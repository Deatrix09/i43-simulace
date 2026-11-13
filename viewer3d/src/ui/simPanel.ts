import type GUI from 'lil-gui';
import type { Controller } from 'lil-gui';
import type { SimCatalog, SimParam, SimScenario, SimValue } from '../data/types';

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
    const wasOpen = !this.folder._closed;
    this.folder.destroy();
    this.folder = this.gui.addFolder('Simulace');
    // place it right below „Běh“ (lil-gui appends folders at the end)
    const anchor = this.gui.folders.find((x) => x._title === 'Přehrávání');
    if (anchor) this.gui.$children.insertBefore(this.folder.domElement, anchor.domElement);
    if (!wasOpen) this.folder.close();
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
    f.add(actions, 'run').name('▶ Spustit simulaci');
    this.statusCtrl = f.add(this.state, 'status').name('stav').disable();
    if (sc?.description) f.domElement.title = sc.description;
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
