import { describe, expect, it } from 'vitest';
import { buildExperiment, buildRun, buildSets, checkPreset, checkValue } from './sim-api';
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
});

describe('experiment jobs', () => {
  it('builds CLI arguments only for valid requests', () => {
    const cmp = buildExperiment(catalog, { kind: 'compare', scenarios: ['S0'], runs: 5 });
    expect(cmp).toHaveProperty('error'); // needs two scenarios
    const cat2 = {
      ...catalog,
      scenarios: [...catalog.scenarios, { id: 'S9', variants: [{ label: 'S9', params: {} }] }],
    };
    const ok = buildExperiment(cat2, { kind: 'compare', scenarios: ['S0', 'S9'], runs: 5 });
    expect('args' in ok && ok.args).toEqual(['compare', '-s', 'S0', '-s', 'S9', '-n', '5']);
    const val = buildExperiment(cat2, { kind: 'validation', scenarios: ['S0'], runs: 10 });
    expect('args' in val && val.args).toEqual(['validate-delay', '-s', 'S0', '-n', '10']);
    const sens = buildExperiment(cat2, { kind: 'sensitivity', scenarios: [], runs: 5 });
    expect('args' in sens && sens.args).toEqual([
      'sensitivity',
      '--base',
      'S0',
      '--alt',
      'S9',
      '-n',
      '5',
    ]);
    expect(
      buildExperiment(cat2, { kind: 'compare', scenarios: ['S3', 'S0'], runs: 5 }),
    ).toHaveProperty('error');
    expect(
      buildExperiment(cat2, { kind: 'compare', scenarios: ['S0', 'S9'], runs: 99 }),
    ).toHaveProperty('error');
    expect(buildExperiment(cat2, { kind: 'rm -rf', scenarios: ['S0'], runs: 5 })).toHaveProperty(
      'error',
    );
  });
});

describe('experiment parameters and presets', () => {
  const cat2 = {
    ...catalog,
    scenarios: [...catalog.scenarios, { id: 'S9', variants: [{ label: 'S9', params: {} }] }],
  };

  it('forwards validated parameter changes of an experiment as --set', () => {
    const ok = buildExperiment(cat2, {
      kind: 'compare',
      scenarios: ['S0', 'S9'],
      runs: 5,
      set: { 'signal.red_duration_s': 25, 'demand.heavy_share': null, 'signal.enabled': false },
    });
    expect('args' in ok && ok.args).toEqual([
      'compare', '-s', 'S0', '-s', 'S9', '-n', '5',
      '--set', 'signal.red_duration_s=25',
      '--set', 'demand.heavy_share=null',
      '--set', 'signal.enabled=false',
    ]); // prettier-ignore
    const base = { kind: 'compare', scenarios: ['S0', 'S9'], runs: 5 };
    expect(buildExperiment(cat2, { ...base, set: { 'output.dir': 'x' } })).toHaveProperty('error');
    expect(
      buildExperiment(cat2, { ...base, set: { 'signal.red_duration_s': 999 } }),
    ).toHaveProperty('error');
    expect(buildExperiment(cat2, { ...base, set: ['a=1'] })).toHaveProperty('error');
    expect(buildSets(cat2, undefined)).toEqual([]);
    const sw = buildExperiment(cat2, { kind: 'sweep', scenarios: ['S0', 'S9'], runs: 5 });
    expect('args' in sw && sw.args).toEqual(['sweep', '-s', 'S0', '-s', 'S9', '-n', '5']);
    expect(buildExperiment(cat2, { kind: 'sweep', scenarios: [], runs: 5 })).toHaveProperty(
      'error',
    );
  });

  it('checks presets against the catalogue before saving', () => {
    const run = makePreset('Červená 25', {
      run: {
        scenario: 'S0',
        variant: 'S0',
        seed: 3,
        set: { 'signal.red_duration_s': 25, 'merge.strategy': 'zip' },
      },
    });
    const ok = checkPreset(cat2, run);
    if ('error' in ok) throw new Error(ok.error);
    // unchanged values (zip is the variant's own) are dropped
    expect(ok.target === 'run' && ok.run.set).toEqual({ 'signal.red_duration_s': 25 });
    expect(ok.id).toBe('cervena-25');
    expect(checkPreset(cat2, { ...run, run: { ...run.run, scenario: 'S7' } })).toHaveProperty(
      'error',
    );
    expect(
      checkPreset(cat2, { ...run, run: { ...run.run, set: { 'signal.red_duration_s': 1 } } }),
    ).toHaveProperty('error');
    const exp = makePreset('x', {
      experiment: { kind: 'compare', scenarios: ['S0', 'S3'], runs: 5, set: {} },
    });
    expect(checkPreset(cat2, exp)).toHaveProperty('error'); // S3 has several variants
    expect(checkPreset(cat2, { format: 'nope' })).toHaveProperty('error');
  });
});
