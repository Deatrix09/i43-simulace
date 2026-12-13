import * as THREE from 'three';

export interface LabelStyle {
  /** Výška spritu ve světových metrech. */
  height?: number;
  color?: string;
  background?: string;
  border?: string;
  font?: string;
}

/** Textový sprite vykreslený na plátno (vytvořen jednou při sestavení scény, nikdy každý snímek). */
export function textSprite(text: string, style: LabelStyle = {}): THREE.Sprite {
  const font = style.font ?? '600 44px system-ui, sans-serif';
  const pad = 14;
  const canvas = document.createElement('canvas');
  const ctx = canvas.getContext('2d')!;
  ctx.font = font;
  const lines = text.split('\n');
  const w = Math.ceil(Math.max(...lines.map((l) => ctx.measureText(l).width))) + pad * 2;
  const lh = 52;
  const h = lh * lines.length + pad * 2 - 8;
  canvas.width = w;
  canvas.height = h;
  ctx.font = font;
  if (style.background) {
    ctx.fillStyle = style.background;
    ctx.beginPath();
    ctx.roundRect(0, 0, w, h, 10);
    ctx.fill();
  }
  if (style.border) {
    ctx.strokeStyle = style.border;
    ctx.lineWidth = 4;
    ctx.beginPath();
    ctx.roundRect(2, 2, w - 4, h - 4, 9);
    ctx.stroke();
  }
  ctx.fillStyle = style.color ?? '#0b0b0b';
  ctx.textBaseline = 'top';
  lines.forEach((l, i) => ctx.fillText(l, pad, pad + i * lh));
  const tex = new THREE.CanvasTexture(canvas);
  tex.colorSpace = THREE.SRGBColorSpace;
  tex.anisotropy = 4;
  const mat = new THREE.SpriteMaterial({ map: tex, depthWrite: false });
  const sprite = new THREE.Sprite(mat);
  const height = style.height ?? 3;
  sprite.scale.set((height * w) / h, height, 1);
  sprite.center.set(0.5, 0);
  return sprite;
}
