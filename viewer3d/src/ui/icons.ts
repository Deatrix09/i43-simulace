/**
 * Boční siluety typů vozidel (se stejnými proporcemi jako 3D modely), kreslené v měřítku:
 * 1 jednotka viewBox = 0,25 m, takže návěsová souprava je zřetelně delší než osobní auto.
 */

const W: Record<string, number> = {
  auto: 4.5,
  dodavka: 5.5,
  lehke_nakladni: 7.5,
  nakladni_solo: 10,
  souprava: 16.5,
  autobus: 12,
};

function wheel(x: number): string {
  return `<circle cx="${x}" cy="15" r="2.4" fill="#16181b"/><circle cx="${x}" cy="15" r="0.9" fill="#9aa0a6"/>`;
}

function body(name: string, L: number): string {
  const len = L * 4;
  switch (name) {
    case 'auto':
      return `<path d="M1 13 L1 9 L4 8.6 L6.5 5 L13 5 L15.6 8.4 L${len - 1} 9 L${len - 1} 13 Z" fill="currentColor"/>
        <path d="M7.3 5.8 L12.4 5.8 L14.4 8.3 L6 8.3 Z" fill="#1c2733" opacity=".85"/>${wheel(4.5)}${wheel(len - 4)}`;
    case 'dodavka':
      return `<path d="M1 13 L1 3 L${len - 5} 3 L${len - 2.2} 7.4 L${len - 1} 8 L${len - 1} 13 Z" fill="currentColor"/>
        <path d="M${len - 5} 3.9 L${len - 3} 3.9 L${len - 2.2} 7 L${len - 5} 7 Z" fill="#1c2733" opacity=".85"/>${wheel(4.5)}${wheel(len - 4.5)}`;
    case 'lehke_nakladni':
    case 'nakladni_solo': {
      const cab = name === 'lehke_nakladni' ? 8 : 9.6;
      return `<rect x="1" y="1" width="${len - cab - 2}" height="11" rx=".6" fill="currentColor" opacity=".82"/>
        <path d="M${len - cab} 13 L${len - cab} 3 L${len - 2} 3 L${len - 1} 6 L${len - 1} 13 Z" fill="currentColor"/>
        <rect x="${len - 4.5}" y="4" width="3" height="3.4" fill="#1c2733" opacity=".85"/>
        ${wheel(5)}${name === 'nakladni_solo' ? wheel(10) : ''}${wheel(len - 5)}`;
    }
    case 'souprava':
      return `<rect x="1" y="0" width="${len - 13}" height="11.5" rx=".6" fill="currentColor" opacity=".82"/>
        <rect x="${len - 13}" y="11" width="4" height="1.6" fill="#1c2733"/>
        <path d="M${len - 9.6} 13 L${len - 9.6} 2.4 L${len - 2} 2.4 L${len - 1} 5.5 L${len - 1} 13 Z" fill="currentColor"/>
        <rect x="${len - 4.6}" y="3.6" width="3" height="3.4" fill="#1c2733" opacity=".85"/>
        ${wheel(4)}${wheel(9)}${wheel(14)}${wheel(len - 15)}${wheel(len - 5)}`;
    case 'autobus':
      return `<rect x="1" y="1.5" width="${len - 2}" height="11.5" rx="1.4" fill="currentColor"/>
        <rect x="3" y="4" width="${len - 6}" height="4.4" rx=".6" fill="#1c2733" opacity=".85"/>
        ${wheel(9)}${wheel(len - 9)}`;
    default:
      return `<rect x="1" y="2" width="${len - 2}" height="11" fill="currentColor"/>`;
  }
}

/** Vložené SVG typu vozidla v barvě `color` (výška v CSS px; šířka odpovídá délce). */
export function vehicleIcon(name: string, color: string, height = 18): string {
  const L = W[name] ?? 5;
  const vbW = L * 4;
  const width = (height * vbW) / 18;
  return `<svg class="vicon" viewBox="0 0 ${vbW} 18" width="${width.toFixed(1)}" height="${height}" style="color:${color}" aria-hidden="true">${body(name, L)}</svg>`;
}

/** Jednotná vektorová sada UI ikon (Lucide styl, 24×24, stroke 2 px) bez emoji. */
const UI_PATHS = {
  play: '<polygon points="6 4 20 12 6 20 6 4"/>',
  pause: '<rect x="6" y="4" width="4" height="16"/><rect x="14" y="4" width="4" height="16"/>',
  camera:
    '<path d="M14.5 4h-5L7 7H4a2 2 0 0 0-2 2v9a2 2 0 0 0 2 2h16a2 2 0 0 0 2-2V9a2 2 0 0 0-2-2h-3l-2.5-3z"/><circle cx="12" cy="13" r="3"/>',
  record: '<circle cx="12" cy="12" r="9"/><circle cx="12" cy="12" r="3.5" fill="currentColor"/>',
  stop: '<rect x="5" y="5" width="14" height="14" rx="2"/>',
  network:
    '<circle cx="5" cy="12" r="2.5"/><circle cx="19" cy="6" r="2.5"/><circle cx="19" cy="18" r="2.5"/><line x1="7.3" y1="11" x2="16.7" y2="7"/><line x1="7.3" y1="13" x2="16.7" y2="17"/>',
  barChart:
    '<line x1="18" y1="20" x2="18" y2="10"/><line x1="12" y1="20" x2="12" y2="4"/><line x1="6" y1="20" x2="6" y2="14"/>',
  mapPin:
    '<path d="M20 10c0 6-8 12-8 12s-8-6-8-12a8 8 0 0 1 16 0Z"/><circle cx="12" cy="10" r="3"/>',
  x: '<line x1="18" y1="6" x2="6" y2="18"/><line x1="6" y1="6" x2="18" y2="18"/>',
  rotateCcw: '<path d="M3 12a9 9 0 1 0 3-6.7L3 8"/><path d="M3 3v5h5"/>',
  save: '<path d="M19 21H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h11l5 5v11a2 2 0 0 1-2 2z"/><polyline points="17 21 17 13 7 13 7 21"/><polyline points="7 3 7 8 15 8"/>',
  download:
    '<path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"/><polyline points="7 10 12 15 17 10"/><line x1="12" y1="15" x2="12" y2="3"/>',
  upload:
    '<path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"/><polyline points="17 8 12 3 7 8"/><line x1="12" y1="3" x2="12" y2="15"/>',
  copy: '<rect x="9" y="9" width="13" height="13" rx="2"/><path d="M5 15H4a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h9a2 2 0 0 1 2 2v1"/>',
  trash:
    '<polyline points="3 6 5 6 21 6"/><path d="M19 6l-1 14a2 2 0 0 1-2 2H8a2 2 0 0 1-2-2L5 6"/><path d="M10 11v6"/><path d="M14 11v6"/><path d="M9 6V4a1 1 0 0 1 1-1h4a1 1 0 0 1 1 1v2"/>',
} as const;

export type UiIconName = keyof typeof UI_PATHS;

/** Vrátí čistou vektorovou SVG ikonu s jednotnou tloušťkou čáry. */
export function uiIcon(name: UiIconName, size = 14): string {
  return `<svg class="ui-icon" viewBox="0 0 24 24" width="${size}" height="${size}" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${UI_PATHS[name]}</svg>`;
}

/** Nastaví tlačítku v lil-gui čistou SVG ikonu a textový popisek. */
export function setGuiButton(
  ctrl: { domElement: HTMLElement; name(n: string): unknown },
  icon: UiIconName,
  label: string,
): void {
  ctrl.name(label);
  const el = ctrl.domElement.querySelector<HTMLElement>('.name');
  if (el) el.innerHTML = `${uiIcon(icon, 14)}<span>${label}</span>`;
}
