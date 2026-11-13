/** PNG snapshots and WebM recording of the WebGL canvas. */

export function download(blob: Blob, name: string): void {
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url;
  a.download = name;
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 2000);
}

/** Render, then read the canvas in the same task (works without preserveDrawingBuffer). */
export function snapshot(canvas: HTMLCanvasElement, render: () => void): Promise<Blob> {
  render();
  return new Promise((resolve, reject) =>
    canvas.toBlob((b) => (b ? resolve(b) : reject(new Error('toBlob selhal'))), 'image/png'),
  );
}

export async function blobToBase64(blob: Blob): Promise<string> {
  const buf = new Uint8Array(await blob.arrayBuffer());
  let s = '';
  for (let i = 0; i < buf.length; i += 0x8000) {
    s += String.fromCharCode(...buf.subarray(i, i + 0x8000));
  }
  return btoa(s);
}

export function webmMimeType(): string {
  for (const t of ['video/webm;codecs=vp9', 'video/webm;codecs=vp8', 'video/webm']) {
    if (typeof MediaRecorder !== 'undefined' && MediaRecorder.isTypeSupported(t)) return t;
  }
  throw new Error('Prohlížeč neumí nahrávat WebM (MediaRecorder).');
}

export class WebmRecorder {
  private rec: MediaRecorder | null = null;
  private chunks: Blob[] = [];

  get recording(): boolean {
    return this.rec !== null && this.rec.state === 'recording';
  }

  start(canvas: HTMLCanvasElement, fps = 60, bitsPerSecond = 8_000_000): void {
    if (this.recording) return;
    const stream = canvas.captureStream(fps);
    this.chunks = [];
    this.rec = new MediaRecorder(stream, {
      mimeType: webmMimeType(),
      videoBitsPerSecond: bitsPerSecond,
    });
    this.rec.ondataavailable = (e) => {
      if (e.data.size > 0) this.chunks.push(e.data);
    };
    this.rec.start(250);
  }

  stop(): Promise<Blob> {
    const rec = this.rec;
    if (!rec) return Promise.reject(new Error('nenahrává se'));
    return new Promise((resolve) => {
      rec.onstop = () => {
        this.rec = null;
        resolve(new Blob(this.chunks, { type: 'video/webm' }));
      };
      rec.stop();
    });
  }
}
