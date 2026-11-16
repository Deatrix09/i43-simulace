import { downloadFile } from '../presets';

/** Downloads of a chart (SVG, PNG) and of its data (CSV for Czech Excel: `;` and decimal comma). */

const SURFACE = '#2d3034';

function svgOf(node: Element): SVGSVGElement | null {
  if (node instanceof SVGSVGElement) return node;
  return node.querySelector('svg');
}

/** Stand-alone SVG text: namespace, size, background and the page font as a fallback chain. */
function serialise(svg: SVGSVGElement): { text: string; width: number; height: number } {
  const clone = svg.cloneNode(true) as SVGSVGElement;
  const width = Number(svg.getAttribute('width')) || svg.clientWidth;
  const height = Number(svg.getAttribute('height')) || svg.clientHeight;
  clone.setAttribute('xmlns', 'http://www.w3.org/2000/svg');
  clone.setAttribute('width', String(width));
  clone.setAttribute('height', String(height));
  clone.style.background = SURFACE;
  // Plot's tooltips are interaction only
  clone.querySelectorAll('[aria-label="tip"]').forEach((n) => n.remove());
  const bg = document.createElementNS('http://www.w3.org/2000/svg', 'rect');
  bg.setAttribute('width', '100%');
  bg.setAttribute('height', '100%');
  bg.setAttribute('fill', SURFACE);
  clone.insertBefore(bg, clone.firstChild);
  return { text: new XMLSerializer().serializeToString(clone), width, height };
}

export function downloadSvg(node: Element, name: string): void {
  const svg = svgOf(node);
  if (!svg) return;
  downloadFile(`${name}.svg`, serialise(svg).text, 'image/svg+xml');
}

export async function downloadPng(node: Element, name: string, scale = 2): Promise<void> {
  const svg = svgOf(node);
  if (!svg) return;
  const { text, width, height } = serialise(svg);
  const img = new Image();
  const url = URL.createObjectURL(new Blob([text], { type: 'image/svg+xml' }));
  try {
    await new Promise<void>((ok, fail) => {
      img.onload = () => ok();
      img.onerror = () => fail(new Error('SVG nejde vykreslit'));
      img.src = url;
    });
    const canvas = document.createElement('canvas');
    canvas.width = Math.round(width * scale);
    canvas.height = Math.round(height * scale);
    const ctx = canvas.getContext('2d');
    if (!ctx) return;
    ctx.fillStyle = SURFACE;
    ctx.fillRect(0, 0, canvas.width, canvas.height);
    ctx.drawImage(img, 0, 0, canvas.width, canvas.height);
    const blob = await new Promise<Blob | null>((ok) => canvas.toBlob(ok, 'image/png'));
    if (blob) downloadFile(`${name}.png`, blob, 'image/png');
  } finally {
    URL.revokeObjectURL(url);
  }
}

const cell = (v: unknown): string => {
  if (typeof v === 'number')
    return Number.isFinite(v) ? String(Math.round(v * 1000) / 1000).replace('.', ',') : '';
  const s = v === null || v === undefined ? '' : String(v);
  return /[;"\n]/.test(s) ? `"${s.replace(/"/g, '""')}"` : s;
};

export function toCsv(head: string[], rows: unknown[][]): string {
  return [head, ...rows].map((r) => r.map(cell).join(';')).join('\r\n') + '\r\n';
}

export function downloadCsv(name: string, head: string[], rows: unknown[][]): void {
  // BOM so that Excel reads UTF-8 (diacritics)
  downloadFile(`${name}.csv`, '﻿' + toCsv(head, rows), 'text/csv;charset=utf-8');
}
