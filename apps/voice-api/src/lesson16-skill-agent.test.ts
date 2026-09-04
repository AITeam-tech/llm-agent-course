import { describe, expect, it } from 'vitest';
import { runLesson16Demo } from './lesson16-skill-agent.js';

describe('lesson16 demo', () => {
  it('loads the skill and follows the required tool sequence', async () => {
    const result = await runLesson16Demo();

    expect(result.loadedSkill).toBe('unshipped-order-sop');
    expect(result.toolSequence).toEqual(['query_order', 'evaluate_unshipped_order']);
    expect(result.reply).toContain('尾号 5001');
    expect(result.audit.map((event) => event.toolName)).toEqual(['query_order', 'evaluate_unshipped_order']);
  });
});
