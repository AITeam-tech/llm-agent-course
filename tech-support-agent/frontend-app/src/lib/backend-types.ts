export type IntentType =
  | "knowledge_qa"
  | "rule_explanation"
  | "troubleshooting";

export type SourceReference = {
  source_type: string;
  source_ref: string;
  title?: string | null;
  snippet?: string | null;
};

export type ConversationListItem = {
  thread_id: string;
  title: string;
  latest_intent_type?: IntentType | null;
  last_activity_at: string;
};

export type ConversationListResponse = {
  items: ConversationListItem[];
};

export type MessageItem = {
  role: "user" | "assistant";
  content: string;
  citations: SourceReference[];
  created_at: string;
};

export type ConversationDetailResponse = {
  thread_id: string;
  session_summary: string;
  messages: MessageItem[];
  trace_ids: string[];
  reasoning_available: boolean;
};

export type DisplayOptions = {
  show_thinking: boolean;
  reasoning_display_mode: "summary" | "provider_raw_when_supported";
};

export type ChatRequestPayload = {
  thread_id?: string;
  request_id: string;
  user_query: string;
  stream?: boolean;
  remember_this_turn?: boolean;
  display_options?: DisplayOptions;
};

export type SessionStartedEvent = {
  thread_id: string;
  request_id: string;
  trace_id: string;
  event_id: string;
};

export type ReasoningSummaryItem = {
  step?: string;
  text?: string;
};

export type ReasoningSummaryEvent = {
  display_mode: "summary" | "provider_raw";
  provider: "openai" | "deepseek";
  items: ReasoningSummaryItem[];
  event_id: string;
};

export type ToolStatusEvent = {
  tool_name: string;
  summary: string;
  args?: Record<string, unknown>;
  args_text?: string | null;
  result?: unknown;
  event_id: string;
};

export type DeltaEvent = {
  text: string;
  event_id: string;
};

export type CitationEvent = SourceReference & {
  event_id: string;
};

export type CompletedEvent = {
  thread_id: string;
  request_id: string;
  trace_id: string;
  intent_type: IntentType;
  status: "completed";
  event_id: string;
};
