export type ToolAuditEvent = {
  traceId: string;
  toolName: string;
  customerId: string;
  argumentsDigest: Record<string, unknown>;
  ok: boolean;
  errorCode?: string;
  elapsedMs: number;
};

export class InMemoryAuditLog {
  private readonly events: ToolAuditEvent[] = [];

  append(event: ToolAuditEvent): void {
    this.events.push(event);
  }

  list(): ToolAuditEvent[] {
    return [...this.events];
  }
}
