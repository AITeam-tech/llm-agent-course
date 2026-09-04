import { readFile } from 'node:fs/promises';
import { resolve } from 'node:path';
import { describe, expect, it } from 'vitest';
import { buildDatasets } from './build-datasets.js';
import { evaluateReply, tunedReply } from './evaluator.js';
import { loadFineTuningSourceSamples, toBailianSftRecord } from './sample-factory.js';
import { runOfflineEvaluation } from './offline-evaluate.js';

describe('fine-tuning lesson assets', () => {
  it('builds Bailian-style ChatML records', () => {
    const sample = loadFineTuningSourceSamples()[0]!;
    const record = toBailianSftRecord(sample);

    expect(record.messages.map((message) => message.role)).toEqual(['system', 'user', 'assistant']);
    expect(record.messages[1]!.content).toContain('订单工具结果');
  });

  it('judges target replies by facts, policy and voice style', () => {
    const sample = loadFineTuningSourceSamples()[0]!;
    expect(evaluateReply(sample, tunedReply(sample))).toEqual({ pass: true, reasons: [] });
    expect(evaluateReply(sample, sample.badReply).pass).toBe(false);
  });

  it('writes local training and evaluation files', async () => {
    const result = await buildDatasets();
    const train = await readFile(resolve(result.outputDir, 'train.jsonl'), 'utf8');
    const evaluation = await readFile(resolve(result.outputDir, 'evaluation.csv'), 'utf8');

    expect(result).toMatchObject({ train: 4, validation: 1, evaluation: 1 });
    expect(train.trim().split('\n')).toHaveLength(4);
    expect(evaluation).toContain('"Prompt","Completion"');
  });

  it('produces an offline baseline comparison without claiming platform results', () => {
    const result = runOfflineEvaluation();
    expect(result.byModel).toContainEqual({ model: 'fine-tuned-mock', total: 6, passed: 6, passRate: 1 });
    expect(result.byModel.find((item) => item.model === 'baseline-mock')?.passed).toBeLessThan(6);
  });
});
