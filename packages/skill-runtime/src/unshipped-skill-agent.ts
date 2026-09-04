import type { Client } from '@modelcontextprotocol/client';
import type { QueryOrderResult, UnshippedEvaluation } from '../../order-domain/src/types.js';
import { loadUnshippedOrderSkill, shouldLoadUnshippedOrderSkill } from './skill-loader.js';

type SkillAgentResult = {
  loadedSkill: string | null;
  toolSequence: string[];
  reply: string;
};

type ToolEnvelope<T> = {
  ok: true;
  data: T;
};

function tail(orderId: string): string {
  return orderId.slice(-4);
}

function formatExpectedTime(expectedShipAt: string | null): string {
  if (!expectedShipAt) return '系统暂未返回预计时间';
  return expectedShipAt.slice(5, 16).replace('T', ' ');
}

export async function runUnshippedSkillAgent(client: Client, userText: string): Promise<SkillAgentResult> {
  const skill = await loadUnshippedOrderSkill();

  if (!shouldLoadUnshippedOrderSkill(userText, skill)) {
    return {
      loadedSkill: null,
      toolSequence: [],
      reply: '这个问题不属于催发货处理范围，我先帮您转到对应服务。'
    };
  }

  const query = await client.callTool({
    name: 'query_order',
    arguments: { orderedDate: '2026-08-25' }
  });
  const queryData = query.structuredContent as ToolEnvelope<QueryOrderResult>;
  const order = queryData.data.orders[0];

  if (!order) {
    return {
      loadedSkill: skill.name,
      toolSequence: ['query_order'],
      reply: '我暂时没有查到对应订单，请您再提供一下订单号。'
    };
  }

  const evaluation = await client.callTool({
    name: 'evaluate_unshipped_order',
    arguments: { orderId: order.orderId }
  });
  const evaluationData = evaluation.structuredContent as ToolEnvelope<UnshippedEvaluation>;

  const expected = formatExpectedTime(evaluationData.data.expectedShipAt);
  const reply = `查到了，尾号 ${tail(order.orderId)} 的${order.productName}还没发货，${evaluationData.data.reason}预计 ${expected} 前发出。您可以继续等，也可以申请退款咨询。`;

  return {
    loadedSkill: skill.name,
    toolSequence: ['query_order', 'evaluate_unshipped_order'],
    reply
  };
}
