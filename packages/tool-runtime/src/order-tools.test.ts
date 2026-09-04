import { describe, expect, it } from 'vitest';
import { InMemoryAuditLog } from './audit.js';
import { executeOrderTool } from './order-tools.js';

describe('order tool runtime', () => {
  it('rejects model-generated customerId and records an audit event', async () => {
    const auditLog = new InMemoryAuditLog();
    const result = await executeOrderTool(
      'query_order',
      { customerId: 'C2002', orderId: 'O20260823003' },
      { customerId: 'C1001', traceId: 'trace-test', auditLog }
    );

    expect(result.ok).toBe(false);
    expect(result).toMatchObject({ errorCode: 'INVALID_ARGUMENTS' });
    expect(auditLog.list()[0]).toMatchObject({
      traceId: 'trace-test',
      toolName: 'query_order',
      customerId: 'C1001',
      ok: false
    });
  });

  it('requires explicit confirmation before creating a ticket', async () => {
    const auditLog = new InMemoryAuditLog();
    const result = await executeOrderTool(
      'create_service_ticket',
      { orderId: 'O20260825001', type: 'expedite_shipment', idempotencyKey: 'abc123456' },
      { customerId: 'C1001', traceId: 'trace-ticket', auditLog }
    );

    expect(result.ok).toBe(false);
    expect(result).toMatchObject({ errorCode: 'INVALID_ARGUMENTS' });
  });
});
