import { describe, expect, it } from 'vitest';
import { buildRun, checkPreset, checkValue } from './sim-api';
import { makePreset } from './src/presets';

const catalog = {
  params: [
    { key: 'signal.red_duration_s', label: 'červená', kind: 'number' as const, min: 5, max: 60 },
    { key: 'signal.enabled', label: 'semafor', kind: 'bool' as const },
    { key: 'merge.strategy', label: 'zip', kind: 'select' as const, options: ['zip', 'early'] },
    { key: 'demand.heavy_share', label: 'kamiony', kind: 'select' as const, options: [null, 0.1] },
  ],
  scenarios: [
    {
      id: 'S0',
      variants: [
        {
          label: 'S0',
          params: {
            'signal.red_duration_s': 17,
            'signal.enabled': true,
            'merge.strategy': 'zip',
            'demand.heavy_share': null,
          },
        },
      ],
    },
    {
      id: 'S3',
      variants: [
        { label: 'S3[merge.strategy=zip]', params: { 'merge.strategy': 'zip' } },
        { label: 'S3[merge.strategy=early]', params: { 'merge.strategy': 'early' } },
      ],
    },
  ],
};

describe('sim-api', () => {
  it('passes only changed, valid parameters as --set', () => {
    const plan = buildRun(catalog, {
      scenario: 'S0',
      variant: 'S0',
      seed: 7,
      params: {
        'signal.red_duration_s': 25,
        'signal.enabled': true,
        'merge.strategy': 'early',
        'demand.heavy_share': 0.1,
      },
    });
    if ('error' in plan) throw new Error(plan.error);
    expect(plan.sets).toEqual([
      'signal.red_duration_s=25',
      'merge.strategy=early',
      'demand.heavy_share=0.1',
    ]);
    expect(plan.id).toMatch(/^S0_seed7_[0-9a-f]{8}$/);
    expect(plan.args.slice(0, 7)).toEqual([
      'export',
      '--scenario',
      'S0',
      '--variant',
      'S0',
      '--seed',
      '7',
    ]);
    const same = buildRun(catalog, { scenario: 'S0', variant: 'S0', seed: 7, params: {} });
    expect('id' in same && same.id).toBe('S0_seed7');
    const v2 = buildRun(catalog, { scenario: 'S3', variant: 'S3[merge.strategy=early]', seed: 1 });
    expect('id' in v2 && v2.id).toBe('S3v2_seed1');
  });

  it('rejects unknown scenarios, keys and out-of-range values', () => {
    const base = { scenario: 'S0', variant: 'S0', seed: 1 };
    expect(buildRun(catalog, { ...base, scenario: 'S9' })).toHaveProperty('error');
    expect(buildRun(catalog, { ...base, variant: 'x' })).toHaveProperty('error');
    expect(buildRun(catalog, { ...base, seed: -1 })).toHaveProperty('error');
    expect(buildRun(catalog, { ...base, seed: 1.5 })).toHaveProperty('error');
    expect(buildRun(catalog, { ...base, params: { 'output.dir': '/tmp' } })).toHaveProperty(
      'error',
    );
    expect(buildRun(catalog, { ...base, params: { 'signal.red_duration_s': 999 } })).toHaveProperty(
      'error',
    );
    expect(buildRun(catalog, { ...base, params: { 'merge.strategy': 'x;rm' } })).toHaveProperty(
      'error',
    );
    expect(buildRun(catalog, null)).toHaveProperty('error');
    expect(checkValue(catalog.params[1], 'true')).not.toBeNull();
    expect(checkValue(catalog.params[3], null)).toBeNull();
  });

  it('checks run presets against the catalogue before saving', () => {
    const run = makePreset('Červená 25', {
      scenario: 'S0',
      variant: 'S0',
      seed: 3,
      set: { 'signal.red_duration_s': 25, 'merge.strategy': 'zip' },
    });
    const ok = checkPreset(catalog, run);
    if ('error' in ok) throw new Error(ok.error);
    // unchanged values (zip is the variant's own) are dropped
    expect(ok.run.set).toEqual({ 'signal.red_duration_s': 25 });
    expect(ok.id).toBe('cervena-25');
    expect(checkPreset(catalog, { ...run, run: { ...run.run, scenario: 'S7' } })).toHaveProperty(
      'error',
    );
    expect(
      checkPreset(catalog, { ...run, run: { ...run.run, set: { 'signal.red_duration_s': 1 } } }),
    ).toHaveProperty('error');
    expect(checkPreset(catalog, { format: 'nope' })).toHaveProperty('error');
  });
});
