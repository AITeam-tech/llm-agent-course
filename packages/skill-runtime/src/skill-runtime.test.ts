import { describe, expect, it } from 'vitest';
import { loadUnshippedOrderSkill, shouldLoadUnshippedOrderSkill } from './skill-loader.js';

describe('skill runtime', () => {
  it('loads the unshipped order skill and matches trigger phrases', async () => {
    const skill = await loadUnshippedOrderSkill();

    expect(skill.requiredTools).toContain('query_order');
    expect(shouldLoadUnshippedOrderSkill('我昨天买的耳机还没发货', skill)).toBe(true);
    expect(shouldLoadUnshippedOrderSkill('优惠券为什么不能用', skill)).toBe(false);
  });
});
