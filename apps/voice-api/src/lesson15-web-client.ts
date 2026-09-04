import { connectHttpCommerceClient } from '../../../packages/mcp-commerce/src/client.js';

const { client } = await connectHttpCommerceClient();

const tools = await client.listTools();
const result = await client.callTool({
  name: 'query_order',
  arguments: { productKeyword: '耳机' }
});

console.log(
  JSON.stringify(
    {
      host: 'web-customer-service',
      tools: tools.tools.map((tool) => tool.name),
      result: result.structuredContent
    },
    null,
    2
  )
);

await client.close();
