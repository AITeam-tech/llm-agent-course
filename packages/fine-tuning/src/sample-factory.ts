import sourceSamples from '../../../fixtures/fine-tuning/failure-samples.json' with { type: 'json' };
import type { BailianSftRecord, EvaluationRow, FineTuningSourceSample } from './types.js';

export const systemPrompt = '你是电商平台的智能语音客服。只能依据受控上下文和订单工具结果回复；先说查询结果，再给用户选择；不得承诺立即发货，不得编造物流，不得泄露内部字段。';

export function loadFineTuningSourceSamples(): FineTuningSourceSample[] {
  return sourceSamples as FineTuningSourceSample[];
}

export function buildPrompt(sample: FineTuningSourceSample): string {
  return [
    `用户原话：${sample.userText}`,
    `语音识别备注：${sample.asrNote}`,
    `订单工具结果：${sample.orderFact}`,
    `当前生效规则：${sample.policy}`,
    '请生成一段适合电话播报的客服回复，控制在120字以内。'
  ].join('\n');
}

export function toBailianSftRecord(sample: FineTuningSourceSample): BailianSftRecord {
  return {
    messages: [
      { role: 'system', content: systemPrompt },
      { role: 'user', content: buildPrompt(sample) },
      { role: 'assistant', content: sample.targetReply }
    ]
  };
}

export function toEvaluationRow(sample: FineTuningSourceSample): EvaluationRow {
  return {
    id: sample.id,
    prompt: `${systemPrompt}\n\n${buildPrompt(sample)}`,
    completion: sample.targetReply
  };
}

export function toCsv(rows: EvaluationRow[]): string {
  const header = ['id', 'Prompt', 'Completion'];
  const body = rows.map((row) => [row.id, row.prompt, row.completion]);
  return [header, ...body].map((cols) => cols.map(escapeCsv).join(',')).join('\n') + '\n';
}

function escapeCsv(value: string): string {
  return `"${value.replaceAll('"', '""')}"`;
}
