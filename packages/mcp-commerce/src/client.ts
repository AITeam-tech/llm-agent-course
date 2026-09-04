import { Client, InMemoryTransport, StreamableHTTPClientTransport } from '@modelcontextprotocol/client';
import { createCommerceMcpServer } from './server.js';
import { InMemoryAuditLog } from '../../tool-runtime/src/audit.js';

export async function connectHttpCommerceClient(url = 'http://127.0.0.1:4314/mcp') {
  const client = new Client(
    { name: 'commerce-client', version: '0.1.0' },
    { versionNegotiation: { mode: 'auto' } }
  );
  const transport = new StreamableHTTPClientTransport(new URL(url));
  await client.connect(transport);
  return { client, transport };
}

export async function connectInMemoryCommerceClient() {
  const auditLog = new InMemoryAuditLog();
  const server = createCommerceMcpServer({
    customerId: 'C1001',
    traceId: 'trace-mcp-memory',
    auditLog
  });
  const client = new Client(
    { name: 'commerce-client-test', version: '0.1.0' },
    { versionNegotiation: { mode: 'auto' } }
  );
  const [clientTransport, serverTransport] = InMemoryTransport.createLinkedPair();

  await Promise.all([server.connect(serverTransport), client.connect(clientTransport)]);

  return { client, server, auditLog };
}
