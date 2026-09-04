import { loadFineTuningSourceSamples } from './sample-factory.js';
import { baselineReply, evaluateReply, tunedReply } from './evaluator.js';

export function runOfflineEvaluation() {
  const samples = loadFineTuningSourceSamples();
  const rows = samples.flatMap((sample) => [
    {
      sampleId: sample.id,
      model: 'baseline-mock',
      reply: baselineReply(sample),
      judgement: evaluateReply(sample, baselineReply(sample))
    },
    {
      sampleId: sample.id,
      model: 'fine-tuned-mock',
      reply: tunedReply(sample),
      judgement: evaluateReply(sample, tunedReply(sample))
    }
  ]);

  const byModel = Object.entries(
    rows.reduce<Record<string, { total: number; passed: number }>>((acc, row) => {
      const stat = acc[row.model] ?? { total: 0, passed: 0 };
      stat.total += 1;
      if (row.judgement.pass) stat.passed += 1;
      acc[row.model] = stat;
      return acc;
    }, {})
  ).map(([model, stat]) => ({
    model,
    total: stat.total,
    passed: stat.passed,
    passRate: Number((stat.passed / stat.total).toFixed(2))
  }));

  return { byModel, rows };
}

if (import.meta.url === `file://${process.argv[1]}`) {
  console.log(JSON.stringify(runOfflineEvaluation(), null, 2));
}
