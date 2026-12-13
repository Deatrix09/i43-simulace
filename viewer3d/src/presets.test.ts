import { describe, expect, it } from 'vitest';
import { makePreset, parsePreset, presetCommand, presetId, presetSummary } from './presets';

describe('presets', () => {
  it('makes file-safe ids from Czech names', () => {
    expect(presetId('Červená 20 s')).toBe('cervena-20-s');
    expect(presetId('  ../../etc/passwd ')).toBe('etc-passwd');
    expect(presetId('***')).toBe('konfigurace');
    expect(presetId('x'.repeat(100))).toHaveLength(60);
  });

  it('round-trips a run preset through JSON', () => {
    const run = makePreset('Červená 20 s', {
      scenario: 'S0',
      variant: 'S0',
      seed: 7,
      set: { 'signal.red_duration_s': 20, 'demand.heavy_share': null },
    });
    expect(parsePreset(JSON.parse(JSON.stringify(run)))).toEqual(run);
    expect(presetCommand(run)).toBe(
      'uv run i43 export -s S0 --seed 7 --set signal.red_duration_s=20 --set demand.heavy_share=null',
    );
    expect(presetSummary(run)).toBe('S0, seed 7, 2 změny');
  });

  it('rejects foreign or malformed files', () => {
    const run = { scenario: 'S0', variant: 'S0', seed: 1, set: {} };
    const ok = makePreset('a', run);
    expect(typeof parsePreset(null)).toBe('string');
    expect(typeof parsePreset({ ...ok, format: 'x' })).toBe('string');
    expect(typeof parsePreset({ ...ok, version: 2 })).toBe('string');
    expect(typeof parsePreset({ ...ok, name: '' })).toBe('string');
    expect(typeof parsePreset({ ...ok, target: 'shell' })).toBe('string');
    expect(typeof parsePreset({ ...ok, run: { ...run, seed: -1 } })).toBe('string');
    expect(typeof parsePreset({ ...ok, run: { ...run, set: { 'a b': 1 } } })).toBe('string');
    expect(typeof parsePreset({ ...ok, run: { ...run, set: { a: [1] } } })).toBe('string');
    // an invalid id is replaced by one derived from the name, never used as a path
    const p = parsePreset({ ...ok, id: '../x' });
    expect(typeof p !== 'string' && p.id).toBe('a');
  });
});
