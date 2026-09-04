import { connectHttpCommerceClient } from '../../../packages/mcp-commerce/src/client.js';

const { client } = await connectHttpCommerceClient();

const tools = await client.listTools();
const queryResult = await client.callTool({
  name: 'query_order',
  arguments: { orderedDate: '2026-08-25' }
});
const evaluateResult = await client.callTool({
  name: 'evaluate_unshipped_order',
  arguments: { orderId: 'O20260825001' }
});

console.log(
  JSON.stringify(
    {
      host: 'voice-customer-service',
      tools: tools.tools.map((tool) => tool.name),
      queryResult: queryResult.structuredContent,
      evaluateResult: evaluateResult.structuredContent
    },
    null,
    2
  )
);

await client.close();
