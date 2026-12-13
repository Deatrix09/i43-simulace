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
