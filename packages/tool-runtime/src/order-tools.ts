import { z } from 'zod';
import { createServiceTicket, evaluateUnshippedOrder, queryOrders } from '../../order-domain/src/order-service.js';
import type { InMemoryAuditLog } from './audit.js';

export type ToolContext = {
  customerId: string;
  traceId: string;
  auditLog: InMemoryAuditLog;
};

export const queryOrderInputSchema = z
  .object({
    orderId: z.string().min(6).max(32).optional(),
    productKeyword: z.string().min(1).max(30).optional(),
    orderedDate: z.string().regex(/^\d{4}-\d{2}-\d{2}$/).optional()
  })
  .strict();

export const evaluateUnshippedOrderInputSchema = z
  .object({
    orderId: z.string().min(6).max(32)
  })
  .strict();

export const createServiceTicketInputSchema = z
  .object({
    orderId: z.string().min(6).max(32),
    type: z.enum(['expedite_shipment', 'refund_consultation']),
    confirmedByUser: z.literal(true),
    idempotencyKey: z.string().min(8).max(64)
  })
  .strict();

export const toolSpecs = [
  {
    name: 'query_order',
    description: '查询当前已核验客户的订单状态。用户询问订单是否发货、什么时候发货，或提供商品、下单日期、订单号中的线索时调用。',
    inputSchema: queryOrderInputSchema
  },
  {
    name: 'evaluate_unshipped_order',
    description: '判断待发货订单的原因、预计发货时间、是否超时以及下一步建议。必须在定位到当前客户订单后调用。',
    inputSchema: evaluateUnshippedOrderInputSchema
  },
  {
    name: 'create_service_ticket',
    description: '为当前客户的订单创建催发货或退款咨询工单。这是写操作，Host 必须先取得用户明确确认。',
    inputSchema: createServiceTicketInputSchema
  }
] as const;

export type ToolName = (typeof toolSpecs)[number]['name'];

export type ToolResult =
  | { ok: true; data: unknown }
  | { ok: false; errorCode: string; message: string };

function digestArguments(args: Record<string, unknown>): Record<string, unknown> {
  return Object.fromEntries(Object.entries(args).filter(([key]) => key !== 'confirmedByUser'));
}

export async function executeOrderTool(toolName: string, rawArguments: unknown, context: ToolContext): Promise<ToolResult> {
  const startedAt = Date.now();
  let ok = false;
  let errorCode: string | undefined;
  const raw = typeof rawArguments === 'object' && rawArguments !== null ? (rawArguments as Record<string, unknown>) : {};

  try {
    if (toolName === 'query_order') {
      const args = queryOrderInputSchema.parse(rawArguments);
      const data = queryOrders({ customerId: context.customerId, ...args });
      ok = true;
      return { ok, data };
    }

    if (toolName === 'evaluate_unshipped_order') {
      const args = evaluateUnshippedOrderInputSchema.parse(rawArguments);
      const data = evaluateUnshippedOrder(context.customerId, args.orderId);
      ok = true;
      return { ok, data };
    }

    if (toolName === 'create_service_ticket') {
      const args = createServiceTicketInputSchema.parse(rawArguments);
      const data = createServiceTicket({ customerId: context.customerId, ...args });
      ok = true;
      return { ok, data };
    }

    errorCode = 'UNKNOWN_TOOL';
    return { ok: false, errorCode, message: `未注册的工具：${toolName}` };
  } catch (error) {
    errorCode = error instanceof z.ZodError ? 'INVALID_ARGUMENTS' : 'BUSINESS_ERROR';
    return { ok: false, errorCode, message: error instanceof Error ? error.message : String(error) };
  } finally {
    context.auditLog.append({
      traceId: context.traceId,
      toolName,
      customerId: context.customerId,
      argumentsDigest: digestArguments(raw),
      ok,
      errorCode,
      elapsedMs: Date.now() - startedAt
    });
  }
}
