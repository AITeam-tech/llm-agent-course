import { describe, expect, it } from 'vitest';
import { runLesson14Demo } from './lesson14-tool-calling-demo.js';

describe('lesson14 demo', () => {
  it('turns a user shipping question into a controlled order query', async () => {
    const result = await runLesson14Demo();

    expect(result.toolCall).toEqual({
      name: 'query_order',
      arguments: { orderedDate: '2026-08-25' }
    });
    expect(result.reply).toContain('降噪蓝牙耳机');
    expect(result.audit[0]).toMatchObject({
      toolName: 'query_order',
      customerId: 'C1001',
      ok: true
    });
  });
});
