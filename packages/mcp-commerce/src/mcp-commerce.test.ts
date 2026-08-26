import { describe, expect, it } from 'vitest';
import { connectInMemoryCommerceClient } from './client.js';

describe('commerce MCP server', () => {
  it('exposes order tools through MCP discovery and calls query_order', async () => {
    const { client, auditLog } = await connectInMemoryCommerceClient();
    const tools = await client.listTools();

    expect(tools.tools.map((tool) => tool.name)).toContain('query_order');

    const result = await client.callTool({
      name: 'query_order',
      arguments: { orderedDate: '2026-08-25' }
    });

    expect(result.isError).toBe(false);
    expect(result.structuredContent).toMatchObject({
      ok: true,
      data: { total: 1 }
    });
    expect(auditLog.list()[0]).toMatchObject({ toolName: 'query_order', ok: true });

    await client.close();
  });

  it('exposes resource and prompt as reusable business context', async () => {
    const { client } = await connectInMemoryCommerceClient();

    const resources = await client.listResources();
    expect(resources.resources.map((resource) => resource.uri)).toContain('policy://shipping/unshipped-order-sop');

    const resource = await client.readResource({ uri: 'policy://shipping/unshipped-order-sop' });
    expect(resource.contents[0]).toMatchObject({ mimeType: 'text/markdown' });

    const prompt = await client.getPrompt({
      name: 'unshipped_order_voice_reply',
      arguments: {
        productName: '降噪蓝牙耳机',
        statusText: '已付款，待发货',
        reason: '预售商品调货中',
        expectedShipAt: '2026-08-28T18:00:00+08:00'
      }
    });

    expect(JSON.stringify(prompt.messages)).toContain('80 字以内');
    await client.close();
  });
});
