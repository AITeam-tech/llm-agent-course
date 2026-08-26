import { createServer } from 'node:http';
import { localhostHostValidation, localhostOriginValidation, NodeStreamableHTTPServerTransport } from '@modelcontextprotocol/node';
import { InMemoryAuditLog } from '../../../packages/tool-runtime/src/audit.js';
import { createCommerceMcpServer } from '../../../packages/mcp-commerce/src/server.js';

const port = Number(process.env.VOICE_API_PORT ?? 4314);
const auditLog = new InMemoryAuditLog();
const server = createCommerceMcpServer({
  customerId: 'C1001',
  traceId: 'trace-mcp-http',
  auditLog
});

const validateHost = localhostHostValidation();
const validateOrigin = localhostOriginValidation();

createServer(async (req, res) => {
  if (!validateHost(req, res) || !validateOrigin(req, res)) return;

  if (req.url !== '/mcp') {
    res.writeHead(404, { 'content-type': 'application/json' });
    res.end(JSON.stringify({ error: 'Not found' }));
    return;
  }

  const transport = new NodeStreamableHTTPServerTransport({ sessionIdGenerator: undefined });
  await server.connect(transport);
  await transport.handleRequest(req, res);
}).listen(port, '127.0.0.1', () => {
  console.log(`MCP server listening on http://127.0.0.1:${port}/mcp`);
});
