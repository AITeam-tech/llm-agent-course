import { describe, expect, it } from 'vitest';
import { evaluateUnshippedOrder, queryOrders } from './order-service.js';

describe('order-domain', () => {
  it('filters orders by trusted customer id before other clues', () => {
    const result = queryOrders({
      customerId: 'C1001',
      orderId: 'O20260823003'
    });

    expect(result.total).toBe(0);
  });

  it('returns only the minimal fields needed by the voice agent', () => {
    const result = queryOrders({
      customerId: 'C1001',
      productKeyword: '耳机'
    });

    expect(result.orders[0]).toMatchObject({
      orderId: 'O20260825001',
      productName: '降噪蓝牙耳机',
      statusText: '已付款，待发货'
    });
    expect(result.orders[0]).not.toHaveProperty('settlementPrice');
    expect(result.orders[0]).not.toHaveProperty('riskTag');
  });

  it('evaluates presale unshipped orders without making unsupported promises', () => {
    const result = evaluateUnshippedOrder('C1001', 'O20260825001');

    expect(result.reason).toContain('预售');
    expect(result.suggestedAction).toBe('explain_and_wait');
    expect(result.canRefundBeforeShip).toBe(true);
  });
});
