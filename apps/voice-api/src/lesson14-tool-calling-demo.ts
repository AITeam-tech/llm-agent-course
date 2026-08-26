import { InMemoryAuditLog } from '../../../packages/tool-runtime/src/audit.js';
import { executeOrderTool } from '../../../packages/tool-runtime/src/order-tools.js';
import { planOrderToolCall, renderVoiceReply } from '../../../packages/tool-runtime/src/mock-llm.js';
import type { QueryOrderResult } from '../../../packages/order-domain/src/types.js';

export async function runLesson14Demo(userText = '为什么我昨天买的耳机还没发货？') {
  const auditLog = new InMemoryAuditLog();
  const toolCall = planOrderToolCall(userText);
  const toolResult = await executeOrderTool(toolCall.name, toolCall.arguments, {
    customerId: 'C1001',
    traceId: 'trace-lesson14-001',
    auditLog
  });

  if (!toolResult.ok) {
    return {
      toolCall,
      toolResult,
      reply: '我这边查询订单时遇到问题，稍后帮您转人工继续处理。',
      audit: auditLog.list()
    };
  }

  const data = toolResult.data as QueryOrderResult;
  const firstOrder = data.orders[0];
  const reply = firstOrder ? renderVoiceReply(firstOrder) : '我没有查到对应订单，请您再提供一下订单号。';

  return {
    toolCall,
    toolResult,
    reply,
    audit: auditLog.list()
  };
}

if (import.meta.url === `file://${process.argv[1]}`) {
  const result = await runLesson14Demo();
  console.log(JSON.stringify(result, null, 2));
}
