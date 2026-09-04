import { connectInMemoryCommerceClient } from '../../../packages/mcp-commerce/src/client.js';
import { runUnshippedSkillAgent } from '../../../packages/skill-runtime/src/unshipped-skill-agent.js';

export async function runLesson16Demo(userText = '我昨天买的耳机为什么还没发货？') {
  const { client, auditLog } = await connectInMemoryCommerceClient();
  const result = await runUnshippedSkillAgent(client, userText);
  await client.close();

  return {
    ...result,
    audit: auditLog.list()
  };
}

if (import.meta.url === `file://${process.argv[1]}`) {
  const result = await runLesson16Demo();
  console.log(JSON.stringify(result, null, 2));
}
