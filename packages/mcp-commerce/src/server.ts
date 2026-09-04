import { readFile } from 'node:fs/promises';
import { resolve } from 'node:path';
import { McpServer } from '@modelcontextprotocol/server';
import { z } from 'zod';
import { InMemoryAuditLog } from '../../tool-runtime/src/audit.js';
import {
  createServiceTicketInputSchema,
  evaluateUnshippedOrderInputSchema,
  executeOrderTool,
  queryOrderInputSchema
} from '../../tool-runtime/src/order-tools.js';

export type CommerceMcpContext = {
  customerId: string;
  traceId: string;
  auditLog: InMemoryAuditLog;
};

export function createCommerceMcpServer(context: CommerceMcpContext): McpServer {
  const server = new McpServer({
    name: 'ecommerce-voice-commerce',
    version: '0.1.0'
  });

  server.registerTool(
    'query_order',
    {
      title: '查询订单',
      description: '查询当前已核验客户的订单状态。用户询问订单是否发货、什么时候发货，或提供商品、下单日期、订单号中的线索时调用。',
      inputSchema: queryOrderInputSchema
    },
    async (args) => toMcpToolResult(await executeOrderTool('query_order', args, context))
  );

  server.registerTool(
    'evaluate_unshipped_order',
    {
      title: '判断未发货原因',
      description: '判断待发货订单的原因、预计发货时间、是否超时以及下一步建议。必须在定位到当前客户订单后调用。',
      inputSchema: evaluateUnshippedOrderInputSchema
    },
    async (args) => toMcpToolResult(await executeOrderTool('evaluate_unshipped_order', args, context))
  );

  server.registerTool(
    'create_service_ticket',
    {
      title: '创建客服工单',
      description: '为当前客户的订单创建催发货或退款咨询工单。这是写操作，Host 必须先取得用户明确确认。',
      inputSchema: createServiceTicketInputSchema
    },
    async (args) => toMcpToolResult(await executeOrderTool('create_service_ticket', args, context))
  );

  server.registerResource(
    'unshipped-order-sop',
    'policy://shipping/unshipped-order-sop',
    {
      title: '未发货处理 SOP',
      description: '电商语音客服处理未发货咨询时可按需读取的规则摘要。',
      mimeType: 'text/markdown'
    },
    async (uri) => ({
      contents: [
        {
          uri: uri.href,
          mimeType: 'text/markdown',
          text: await readFile(resolve('fixtures/shipping-rules.md'), 'utf8')
        }
      ]
    })
  );

  server.registerPrompt(
    'unshipped_order_voice_reply',
    {
      title: '未发货语音回复模板',
      description: '把订单事实组织成适合电话播报的短句。',
      argsSchema: z.object({
        productName: z.string(),
        statusText: z.string(),
        reason: z.string(),
        expectedShipAt: z.string().nullable()
      })
    },
    ({ productName, statusText, reason, expectedShipAt }) => ({
      messages: [
        {
          role: 'user' as const,
          content: {
            type: 'text' as const,
            text: [
              `请用 80 字以内回答用户。商品：${productName}。`,
              `当前状态：${statusText}。原因：${reason}。`,
              `预计发货时间：${expectedShipAt ?? '系统未返回'}。`,
              '先说事实，再给选择；不要承诺未查询到的信息。'
            ].join('')
          }
        }
      ]
    })
  );

  return server;
}

function toMcpToolResult(result: Awaited<ReturnType<typeof executeOrderTool>>) {
  return {
    isError: !result.ok,
    structuredContent: result,
    content: [
      {
        type: 'text' as const,
        text: JSON.stringify(result, null, 2)
      }
    ]
  };
}
