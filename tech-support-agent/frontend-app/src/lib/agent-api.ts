import type {
  ChatRequestPayload,
  CitationEvent,
  CompletedEvent,
  ConversationDetailResponse,
  ConversationListResponse,
  DeltaEvent,
  ReasoningSummaryEvent,
  SessionStartedEvent,
  ToolStatusEvent,
} from "@/lib/backend-types";

export const AGENT_API_BASE_URL = "/backend";

const buildUrl = (path: string) => `${AGENT_API_BASE_URL}${path}`;

const readErrorMessage = async (response: Response) => {
  try {
    const payload = (await response.json()) as { detail?: string };
    if (payload.detail) {
      return payload.detail;
    }
  } catch {
    return response.statusText || "request failed";
  }

  return response.statusText || "request failed";
};

async function apiGet<T>(path: string): Promise<T> {
  const response = await fetch(buildUrl(path), { cache: "no-store" });
  if (!response.ok) {
    throw new Error(await readErrorMessage(response));
  }

  return (await response.json()) as T;
}

export const listConversations = async () => {
  return apiGet<ConversationListResponse>("/api/v1/conversations");
};

export const getConversationDetail = async (threadId: string) => {
  return apiGet<ConversationDetailResponse>(
    `/api/v1/conversations/${encodeURIComponent(threadId)}`,
  );
};

type StreamHandlers = {
  onSessionStarted?: (event: SessionStartedEvent) => void;
  onReasoningSummary?: (event: ReasoningSummaryEvent) => void;
  onToolStatus?: (event: ToolStatusEvent) => void;
  onDelta?: (event: DeltaEvent) => void;
  onCitation?: (event: CitationEvent) => void;
  onCompleted?: (event: CompletedEvent) => void;
};

const emitStreamEvent = (
  eventName: string,
  payload: unknown,
  handlers: StreamHandlers,
) => {
  switch (eventName) {
    case "session_started":
      handlers.onSessionStarted?.(payload as SessionStartedEvent);
      return;
    case "reasoning_summary":
      handlers.onReasoningSummary?.(payload as ReasoningSummaryEvent);
      return;
    case "tool_status":
      handlers.onToolStatus?.(payload as ToolStatusEvent);
      return;
    case "delta":
      handlers.onDelta?.(payload as DeltaEvent);
      return;
    case "citation":
      handlers.onCitation?.(payload as CitationEvent);
      return;
    case "completed":
      handlers.onCompleted?.(payload as CompletedEvent);
      return;
    default:
      return;
  }
};

const processSseBlock = (block: string, handlers: StreamHandlers) => {
  const lines = block.split("\n");
  let eventName = "message";
  const dataLines: string[] = [];

  for (const line of lines) {
    if (line.startsWith("event:")) {
      eventName = line.slice(6).trim();
      continue;
    }
    if (line.startsWith("data:")) {
      dataLines.push(line.slice(5).trim());
    }
  }

  if (!dataLines.length) {
    return;
  }

  const payload = JSON.parse(dataLines.join("\n")) as unknown;
  emitStreamEvent(eventName, payload, handlers);
};

export async function streamChat(
  payload: ChatRequestPayload,
  handlers: StreamHandlers,
  signal?: AbortSignal,
) {
  const response = await fetch(buildUrl("/api/v1/chat"), {
    method: "POST",
    headers: {
      Accept: "text/event-stream",
      "Content-Type": "application/json",
    },
    body: JSON.stringify({
      ...payload,
      stream: true,
      display_options: {
        show_thinking: true,
        reasoning_display_mode: "summary",
        ...payload.display_options,
      },
    }),
    signal,
  });

  if (!response.ok) {
    throw new Error(await readErrorMessage(response));
  }

  if (!response.body) {
    throw new Error("stream response body is empty");
  }

  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";

  while (true) {
    const { done, value } = await reader.read();
    buffer += decoder.decode(value, { stream: !done });

    let dividerIndex = buffer.indexOf("\n\n");
    while (dividerIndex >= 0) {
      const block = buffer.slice(0, dividerIndex).trim();
      buffer = buffer.slice(dividerIndex + 2);
      if (block) {
        processSseBlock(block, handlers);
      }
      dividerIndex = buffer.indexOf("\n\n");
    }

    if (done) {
      const tail = buffer.trim();
      if (tail) {
        processSseBlock(tail, handlers);
      }
      return;
    }
  }
}
