export type MockToolCall = {
  name: string;
  arguments: Record<string, unknown>;
};

export function planOrderToolCall(userText: string): MockToolCall {
  if (userText.includes('昨天') || userText.includes('还没发货')) {
    return {
      name: 'query_order',
      arguments: {
        orderedDate: '2026-08-25'
      }
    };
  }

  return {
    name: 'query_order',
    arguments: {}
  };
}

export function renderVoiceReply(order: {
  productName: string;
  statusText: string;
  expectedShipAt: string | null;
}): string {
  const expected = order.expectedShipAt ? order.expectedShipAt.slice(5, 16).replace('T', ' ') : '系统暂未返回预计时间';
  return `查到了，您这笔${order.productName}当前是${order.statusText}，预计 ${expected} 前发出。`;
}
