import { mkdir, writeFile } from 'node:fs/promises';
import { resolve } from 'node:path';
import {
  loadFineTuningSourceSamples,
  toBailianSftRecord,
  toCsv,
  toEvaluationRow
} from './sample-factory.js';

const outputDir = resolve('data/fine-tuning-bailian/generated');

export async function buildDatasets() {
  const samples = loadFineTuningSourceSamples();
  const train = samples.slice(0, 4);
  const validation = samples.slice(4, 5);
  const evaluation = samples.slice(5);

  await mkdir(outputDir, { recursive: true });

  await writeFile(
    resolve(outputDir, 'train.jsonl'),
    train.map((sample) => JSON.stringify(toBailianSftRecord(sample))).join('\n') + '\n',
    'utf8'
  );
  await writeFile(
    resolve(outputDir, 'validation.jsonl'),
    validation.map((sample) => JSON.stringify(toBailianSftRecord(sample))).join('\n') + '\n',
    'utf8'
  );
  await writeFile(resolve(outputDir, 'evaluation.csv'), toCsv(evaluation.map(toEvaluationRow)), 'utf8');
  await writeFile(
    resolve(outputDir, 'manifest.json'),
    JSON.stringify(
      {
        generatedAt: new Date().toISOString(),
        source: 'fixtures/fine-tuning/failure-samples.json',
        usage: 'Synthetic course data for Bailian SFT practice. Do not treat it as real customer data.',
        files: {
          train: 'train.jsonl',
          validation: 'validation.jsonl',
          evaluation: 'evaluation.csv'
        }
      },
      null,
      2
    ) + '\n',
    'utf8'
  );

  return { outputDir, train: train.length, validation: validation.length, evaluation: evaluation.length };
}

if (import.meta.url === `file://${process.argv[1]}`) {
  const result = await buildDatasets();
  console.log(JSON.stringify(result, null, 2));
}
