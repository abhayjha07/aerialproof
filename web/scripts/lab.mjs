import { readFileSync, writeFileSync } from 'node:fs';
const read = (p) => JSON.parse(readFileSync('../docs/evaluation/' + p + '.json', 'utf8'));
const save = (name, data) => writeFileSync('src/data/' + name + '.json', JSON.stringify(data) + '\n');
const registry = {};
for (const v of ['v2', 'v3']) {
  const { sha256, bytes, temperature, threshold, warm } = read('model-' + v + '/selection');
  registry[v] = { sha256, bytes, temperature, threshold, ms: warm.median_ms };
}
save('registry', registry);
const old = read('model-v2/comparison').test,
  fresh = read('model-v3/results').test,
  india = read('india/results'),
  stress = read('india/diagnostics');
const runs = Object.entries(read('model-v3/experiments').runs)
  .sort()
  .map(([id, r]) => ({
    id,
    best: r.best,
    epochs: r.history.map((e) => ({
      epoch: e.epoch,
      train: e.train.log_loss,
      validation: e.validation.log_loss,
      f1: e.validation.macro_f1,
    })),
  }));
function pair({ raw, scaled }) {
  return { raw, scaled };
}
save('lab', {
  sites: india.visual.regions,
  runs,
  jpeg: [stress.visual.jpeg60, stress.survey.jpeg60],
  cohorts: [
    {
      name: 'Dutch towns',
      source: 'PDOK · BGT / 2024',
      groups: fresh.v3.scaled.interval.groups,
      models: { V3: pair(fresh.v3), V2: pair(fresh.v2) },
    },
    ...['visual', 'survey'].map((k, i) => ({
      name: i ? 'Bhopal' : 'India · OAM',
      source: i ? 'UAVPal · mapped areas / no grass labels' : 'OpenAerialMap · visual review',
      groups: india[k].interval.groups,
      models: { V3: pair(india[k]) },
    })),
    {
      name: 'Dutch archive',
      source: 'Retired V2 test · PDOK',
      groups: old.mobile.interval.groups,
      models: {
        V2: { raw: old.mobile, scaled: old.scaled },
        Historical: { raw: old.historical, scaled: old.historical },
      },
    },
  ],
});
