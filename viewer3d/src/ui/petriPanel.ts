import type { PetriState } from '../playback/petri';
import { uiIcon } from './icons';

const NS = 'http://www.w3.org/2000/svg';

/** Rozmístění 1–4 teček (tokenů) uvnitř místa Petriho sítě (poloměr místa = 22). */
const DOT_LAYOUTS: Record<number, [number, number][]> = {
  1: [[0, 0]],
  2: [
    [-6, 0],
    [6, 0],
  ],
  3: [
    [0, -6],
    [-6.5, 5],
    [6.5, 5],
  ],
  4: [
    [-6, -6],
    [6, -6],
    [-6, 6],
    [6, 6],
  ],
};

function phaseBadge(s: PetriState): { text: string; kind: string } {
  if (!s.hasSignal) return { text: 'Podchod (bez semaforu)', kind: 'green' };
  if (s.aspect === 'red') return { text: `Červená (${Math.ceil(s.redRemainingS)} s)`, kind: 'red' };
  if (s.aspect === 'red_yellow')
    return { text: `Červená + žlutá (${Math.ceil(s.redRemainingS)} s)`, kind: 'red_yellow' };
  if (s.aspect === 'yellow') return { text: 'Žlutá (přepínání)', kind: 'yellow' };
  if (s.requested) {
    return s.cooldownRemainingS > 0
      ? { text: `Požadavek (odstup ${Math.ceil(s.cooldownRemainingS)} s)`, kind: 'yellow' }
      : { text: 'Požadavek aktivní', kind: 'yellow' };
  }
  return s.cooldownRemainingS > 0
    ? { text: `Zelená (odstup ${Math.ceil(s.cooldownRemainingS)} s)`, kind: 'green' }
    : { text: 'Zelená (klid)', kind: 'green' };
}

/**
 * Plovoucí panel se živou časovanou Petriho sítí chodeckého semaforu P6 (Lipůvka).
 * Výchozí stav je skrytý; po otevření vykresluje aktuální značkování M(t) a aktivní přechody.
 */
export class PetriPanel {
  private open = false;
  private mode: 'signal' | 'underpass' | null = null;
  private lastKey = '';
  private readonly badgeEl: HTMLElement;
  private readonly signalSvg: SVGSVGElement;
  private readonly underpassSvg: SVGSVGElement;
  private readonly markingEl: HTMLElement;
  private readonly metaEl: HTMLElement;
  private readonly places: Record<string, SVGGElement> = {};
  private readonly transitions: Record<string, SVGGElement> = {};
  private readonly subLabels: Record<string, SVGTextElement> = {};
  private readonly underpassCountEl: SVGTextElement;
  private readonly underpassT1: SVGGElement;
  private readonly underpassT4: SVGGElement;
  private readonly underpassP3: SVGGElement;
  onClose: () => void = () => {};
  onFocusP6: () => void = () => {};

  constructor(private readonly el: HTMLElement) {
    el.hidden = true;
    el.innerHTML = `
      <header class="petri-head">
        <div class="petri-title">
          <h3>Petriho síť · Semafor P6 (Lipůvka)</h3>
          <span class="petri-badge" data-p="badge">–</span>
        </div>
        <div class="petri-actions">
          <button type="button" class="petri-btn" data-p="focus" title="Přiblížit kameru na semafor P6">${uiIcon('mapPin', 13)}<span>P6</span></button>
          <button type="button" class="petri-close" data-p="close" aria-label="Zavřít Petriho síť">${uiIcon('x', 15)}</button>
        </div>
      </header>
      <div class="petri-stage">
        <svg class="petri-svg" data-p="svg-signal" viewBox="0 0 620 286" role="img" aria-label="Petriho síť semaforu P6">
          <defs>
            <marker id="pn-arrow" viewBox="0 0 10 10" refX="8.5" refY="5" markerWidth="6.5" markerHeight="6.5" orient="auto-start-reverse">
              <path d="M0,1.5 L9,5 L0,8.5 Z" fill="#9ea4ad" />
            </marker>
            <marker id="pn-arrow-dash" viewBox="0 0 10 10" refX="8.5" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse">
              <path d="M0,1.5 L9,5 L0,8.5 Z" fill="#6f9bd8" />
            </marker>
          </defs>

          <!-- Orientované hrany (100 % planární bez křížení) -->
          <g class="pn-arcs">
            <!-- T1 -> P3 -->
            <line x1="53" y1="54" x2="124" y2="54" marker-end="url(#pn-arrow)" />
            <!-- P3 -> T4 (horní přímá hrana: chodci přecházejí) -->
            <line x1="170" y1="54" x2="495" y2="54" marker-end="url(#pn-arrow)" />
            <!-- P3 -> T2 (čtecí hrana: stisk vyžaduje čekajícího chodce) -->
            <line class="pn-read" x1="166" y1="68" x2="217" y2="109" marker-end="url(#pn-arrow-dash)" />
            <!-- P1 -> T2 (spotřebuje token Zelená) -->
            <line x1="167" y1="148" x2="217" y2="123" marker-end="url(#pn-arrow)" />
            <!-- T2 -> P4 (vznikne požadavek) -->
            <line x1="233" y1="118" x2="284" y2="118" marker-end="url(#pn-arrow)" />
            <!-- P4 -> T3 (synchronizace: požadavek) -->
            <line x1="329" y1="125" x2="395" y2="149" marker-end="url(#pn-arrow)" />
            <!-- P2 -> T3 (synchronizace: ochranný odstup splněn) -->
            <line x1="329" y1="191" x2="395" y2="160" marker-end="url(#pn-arrow)" />
            <!-- T3 -> P5 (spuštění červené) -->
            <line x1="411" y1="154" x2="480" y2="154" marker-end="url(#pn-arrow)" />
            <!-- P5 -> T4 (čtecí hrana: červená povoluje přechod chodců) -->
            <line class="pn-read" x1="504" y1="132" x2="504" y2="75" marker-end="url(#pn-arrow-dash)" />
            <!-- P5 -> T5 (časovaný přechod: konec červené) -->
            <path d="M 504 176 Q 504 248 413 248" marker-end="url(#pn-arrow)" />
            <!-- T5 -> P2 (obnoví odstup po 30 s) -->
            <path d="M 397 240 Q 354 234 325 213" marker-end="url(#pn-arrow)" />
            <!-- T5 -> P1 (vrátí semafor do Zelené) -->
            <path d="M 397 252 L 148 252 L 148 184" marker-end="url(#pn-arrow)" />
          </g>

          <!-- Popisky u hran -->
          <text class="pn-arc-lbl" x="330" y="45" text-anchor="middle">přecházení při červené</text>
          <text class="pn-arc-lbl" x="512" y="106" text-anchor="start">povolení</text>
          <text class="pn-arc-lbl" x="366" y="220" text-anchor="middle" data-sub="gap-arc">po 30 s</text>
          <text class="pn-arc-lbl" x="268" y="266" text-anchor="middle">návrat zelené pro auta</text>

          <!-- Přechody T1–T5 -->
          <g class="pn-trans" data-t="t1" transform="translate(46,54)">
            <rect x="-7" y="-19" width="14" height="38" rx="2" />
            <text class="pn-id" x="0" y="-25" text-anchor="middle">T1</text>
            <text class="pn-lbl" x="0" y="33" text-anchor="middle">Příchod</text>
          </g>
          <g class="pn-trans" data-t="t2" transform="translate(226,118)">
            <rect x="-7" y="-19" width="14" height="38" rx="2" />
            <text class="pn-id" x="0" y="-25" text-anchor="middle">T2</text>
            <text class="pn-lbl" x="0" y="33" text-anchor="middle">Stisk</text>
          </g>
          <g class="pn-trans" data-t="t3" transform="translate(404,154)">
            <rect x="-7" y="-19" width="14" height="38" rx="2" />
            <text class="pn-id" x="0" y="-25" text-anchor="middle">T3</text>
            <text class="pn-lbl" x="0" y="33" text-anchor="middle">Červená</text>
          </g>
          <g class="pn-trans" data-t="t4" transform="translate(504,54)">
            <rect x="-7" y="-19" width="14" height="38" rx="2" />
            <text class="pn-id" x="0" y="-25" text-anchor="middle">T4</text>
            <text class="pn-lbl" x="42" y="4" text-anchor="middle">Přechod</text>
            <text class="pn-sub" x="42" y="17" text-anchor="middle" data-sub="crossing"></text>
          </g>
          <g class="pn-trans" data-t="t5" transform="translate(404,248)">
            <rect x="-7" y="-19" width="14" height="38" rx="2" />
            <text class="pn-id" x="0" y="-25" text-anchor="middle">T5</text>
            <text class="pn-lbl" x="48" y="4" text-anchor="start" data-sub="t5-lbl">Konec (17 s)</text>
          </g>

          <!-- Místa P1–P5 -->
          <g class="pn-place" data-p="p3" transform="translate(148,54)">
            <circle r="22" />
            <g class="pn-tokens"></g>
            <text class="pn-id" x="0" y="-28" text-anchor="middle">P3 · Čekající chodci</text>
          </g>
          <g class="pn-place pn-green" data-p="p1" transform="translate(148,160)">
            <circle r="22" />
            <g class="pn-tokens"></g>
            <text class="pn-id" x="-28" y="-3" text-anchor="end">P1 · Zelená</text>
            <text class="pn-sub" x="-28" y="10" text-anchor="end">(auta jedou)</text>
          </g>
          <g class="pn-place pn-amber" data-p="p4" transform="translate(308,118)">
            <circle r="22" />
            <g class="pn-tokens"></g>
            <text class="pn-id" x="0" y="-28" text-anchor="middle">P4 · Požadavek</text>
          </g>
          <g class="pn-place pn-blue" data-p="p2" transform="translate(308,198)">
            <circle r="22" />
            <g class="pn-tokens"></g>
            <text class="pn-id" x="-28" y="-2" text-anchor="end">P2 · Odstup</text>
            <text class="pn-sub" x="-28" y="11" text-anchor="end" data-sub="p2-sub">připraven</text>
          </g>
          <g class="pn-place pn-red" data-p="p5" transform="translate(504,154)">
            <circle r="22" />
            <g class="pn-tokens"></g>
            <text class="pn-id" x="30" y="-3" text-anchor="start">P5 · Červená</text>
            <text class="pn-sub" x="30" y="10" text-anchor="start" data-sub="p5-sub">blokuje I/43</text>
          </g>
        </svg>

        <!-- Zjednodušená varianta pro scénář s podchodem (S9) -->
        <svg class="petri-svg" data-p="svg-underpass" viewBox="0 0 600 132" hidden role="img" aria-label="Podchod P6 bez semaforu">
          <defs>
            <marker id="pn-arrow-u" viewBox="0 0 10 10" refX="8.5" refY="5" markerWidth="6.5" markerHeight="6.5" orient="auto-start-reverse">
              <path d="M0,1.5 L9,5 L0,8.5 Z" fill="#9ea4ad" />
            </marker>
          </defs>
          <g class="pn-arcs">
            <line x1="87" y1="62" x2="254" y2="62" marker-end="url(#pn-arrow-u)" />
            <line x1="300" y1="62" x2="466" y2="62" marker-end="url(#pn-arrow-u)" />
          </g>
          <g class="pn-trans" data-u="t1" transform="translate(80,62)">
            <rect x="-7" y="-19" width="14" height="38" rx="2" />
            <text class="pn-id" x="0" y="-26" text-anchor="middle">T1 · Příchod</text>
          </g>
          <g class="pn-place pn-green" data-u="p3" transform="translate(278,62)">
            <circle r="22" />
            <g class="pn-tokens"></g>
            <text class="pn-id" x="0" y="-28" text-anchor="middle">P3 · Chodci u podchodu P6</text>
            <text class="pn-sub" x="0" y="38" text-anchor="middle">bez čekání na semafor</text>
          </g>
          <g class="pn-trans" data-u="t4" transform="translate(475,62)">
            <rect x="-7" y="-19" width="14" height="38" rx="2" />
            <text class="pn-id" x="0" y="-26" text-anchor="middle">T4 · Podchod</text>
            <text class="pn-sub" x="0" y="34" text-anchor="middle" data-u="count">0 osob</text>
          </g>
          <text class="pn-arc-lbl" x="300" y="122" text-anchor="middle">
            Větev semaforu (P1, P2, P4, P5) je odstraněna – provoz na I/43 jede bez přerušení.
          </text>
        </svg>
      </div>
      <footer class="petri-foot">
        <code class="petri-marking" data-p="marking">M(t) = (–)</code>
        <span class="petri-meta" data-p="meta">–</span>
      </footer>`;

    this.badgeEl = el.querySelector<HTMLElement>('[data-p="badge"]')!;
    this.signalSvg = el.querySelector<SVGSVGElement>('[data-p="svg-signal"]')!;
    this.underpassSvg = el.querySelector<SVGSVGElement>('[data-p="svg-underpass"]')!;
    this.markingEl = el.querySelector<HTMLElement>('[data-p="marking"]')!;
    this.metaEl = el.querySelector<HTMLElement>('[data-p="meta"]')!;

    for (const id of ['p1', 'p2', 'p3', 'p4', 'p5']) {
      this.places[id] = this.signalSvg.querySelector<SVGGElement>(`[data-p="${id}"]`)!;
    }
    for (const id of ['t1', 't2', 't3', 't4', 't5']) {
      this.transitions[id] = this.signalSvg.querySelector<SVGGElement>(`[data-t="${id}"]`)!;
    }
    for (const id of ['gap-arc', 'crossing', 't5-lbl', 'p2-sub', 'p5-sub']) {
      this.subLabels[id] = this.signalSvg.querySelector<SVGTextElement>(`[data-sub="${id}"]`)!;
    }
    this.underpassT1 = this.underpassSvg.querySelector<SVGGElement>('[data-u="t1"]')!;
    this.underpassP3 = this.underpassSvg.querySelector<SVGGElement>('[data-u="p3"]')!;
    this.underpassT4 = this.underpassSvg.querySelector<SVGGElement>('[data-u="t4"]')!;
    this.underpassCountEl = this.underpassSvg.querySelector<SVGTextElement>('[data-u="count"]')!;

    el.querySelector<HTMLButtonElement>('[data-p="close"]')!.onclick = () => {
      this.setVisible(false);
      this.onClose();
    };
    el.querySelector<HTMLButtonElement>('[data-p="focus"]')!.onclick = () => this.onFocusP6();
  }

  get visible(): boolean {
    return this.open;
  }

  setVisible(show: boolean): void {
    this.open = show;
    this.el.hidden = !show;
    if (show) this.lastKey = '';
  }

  toggle(): boolean {
    this.setVisible(!this.open);
    return this.open;
  }

  /** Překreslí tokeny v jednom místě (1–4 tečky nebo číselný počet při ≥ 5). */
  private renderTokens(group: SVGGElement, count: number): void {
    group.classList.toggle('active', count > 0);
    const prev = Number(group.dataset.n ?? -1);
    if (prev === count) return;
    group.dataset.n = String(count);
    const host = group.querySelector('.pn-tokens')!;
    host.replaceChildren();
    if (count <= 0) return;
    const dots = DOT_LAYOUTS[count];
    if (dots) {
      for (const [dx, dy] of dots) {
        const c = document.createElementNS(NS, 'circle');
        c.setAttribute('class', 'pn-dot');
        c.setAttribute('cx', String(dx));
        c.setAttribute('cy', String(dy));
        c.setAttribute('r', count === 1 ? '6' : '4.4');
        host.append(c);
      }
    } else {
      const txt = document.createElementNS(NS, 'text');
      txt.setAttribute('class', 'pn-num');
      txt.setAttribute('x', '0');
      txt.setAttribute('y', '5');
      txt.setAttribute('text-anchor', 'middle');
      txt.textContent = String(count);
      host.append(txt);
    }
  }

  /** Aktualizuje diagram podle stavu Petriho sítě v aktuálním čase simulace. */
  update(s: PetriState): void {
    if (!this.open) return;
    const mode = s.hasSignal ? 'signal' : 'underpass';
    if (this.mode !== mode) {
      this.mode = mode;
      this.signalSvg.toggleAttribute('hidden', !s.hasSignal);
      this.underpassSvg.toggleAttribute('hidden', s.hasSignal);
    }

    const qStr = Number.isFinite(s.queueP6M) ? `${Math.round(s.queueP6M)} m` : '–';
    const key = [
      mode,
      s.aspect,
      s.requested ? 1 : 0,
      s.tokens.p1,
      s.tokens.p2,
      s.tokens.p3,
      s.tokens.p4,
      s.tokens.p5,
      s.firing.t1 ? 1 : 0,
      s.firing.t2 ? 1 : 0,
      s.firing.t3 ? 1 : 0,
      s.firing.t4 ? 1 : 0,
      s.firing.t5 ? 1 : 0,
      s.crossingNow,
      Math.ceil(s.redRemainingS),
      Math.ceil(s.cooldownRemainingS),
      s.redCount,
      s.pressCount,
      qStr,
    ].join('|');
    if (key === this.lastKey) return;
    this.lastKey = key;

    const badge = phaseBadge(s);
    this.badgeEl.textContent = badge.text;
    this.badgeEl.dataset.state = badge.kind;

    if (!s.hasSignal) {
      this.underpassT1.classList.toggle('firing', s.firing.t1);
      this.underpassT4.classList.toggle('firing', s.firing.t4);
      this.renderTokens(this.underpassP3, s.crossingNow);
      this.underpassCountEl.textContent = `${s.crossingNow} v podchodu`;
      this.markingEl.textContent = `Podchod P6 · v podchodu ${s.crossingNow} osob`;
      this.metaEl.textContent = `kolona před P6: ${qStr}`;
      return;
    }

    this.renderTokens(this.places.p1, s.tokens.p1);
    this.renderTokens(this.places.p2, s.tokens.p2);
    this.renderTokens(this.places.p3, s.tokens.p3);
    this.renderTokens(this.places.p4, s.tokens.p4);
    this.renderTokens(this.places.p5, s.tokens.p5);

    this.transitions.t1.classList.toggle('firing', s.firing.t1);
    this.transitions.t2.classList.toggle('firing', s.firing.t2);
    this.transitions.t3.classList.toggle('firing', s.firing.t3);
    this.transitions.t4.classList.toggle('firing', s.firing.t4);
    this.transitions.t5.classList.toggle('firing', s.firing.t5);

    this.subLabels['gap-arc'].textContent = `po ${s.minGreenGapS} s`;
    this.subLabels['t5-lbl'].textContent = `Konec (${s.redDurationS} s)`;
    this.subLabels.crossing.textContent = s.crossingNow > 0 ? `${s.crossingNow} jde` : '';
    this.subLabels['p2-sub'].textContent =
      s.cooldownRemainingS > 0
        ? `zbývá ${Math.ceil(s.cooldownRemainingS)} s`
        : s.tokens.p2 > 0
          ? 'splněn'
          : 'probíhá červená';
    this.subLabels['p5-sub'].textContent =
      s.redRemainingS > 0 ? `zbývá ${Math.ceil(s.redRemainingS)} s` : 'neaktivní';

    const { p1, p2, p3, p4, p5 } = s.tokens;
    this.markingEl.textContent = `M(t) = (${p1}, ${p2}, ${p3}, ${p4}, ${p5})`;
    this.metaEl.textContent = `stisky: ${s.pressCount} · červených: ${s.redCount} · kolona P6: ${qStr}`;
  }
}
