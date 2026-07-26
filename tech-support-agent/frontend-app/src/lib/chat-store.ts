"use client";

import { create } from "zustand";
import { generateId, type AppendMessage, type ThreadMessage, type ThreadSuggestion } from "@assistant-ui/react";

import type {
  CitationEvent,
  CompletedEvent,
  ConversationListItem,
  IntentType,
  ReasoningSummaryEvent,
  SessionStartedEvent,
  ToolStatusEvent,
} from "@/lib/backend-types";
import { getConversationDetail, listConversations, streamChat } from "@/lib/agent-api";
import {
  addAssistantCitation,
  addAssistantReasoning,
  addAssistantToolStatus,
  appendAssistantText,
  convertConversationMessage,
  createAssistantPlaceholder,
  createUserMessage,
  extractTextFromMessage,
  failAssistantMessage,
  finalizeAssistantMessage,
} from "@/lib/thread-messages";

export const DRAFT_THREAD_ID = "__draft__";

const SUGGESTIONS: ThreadSuggestion[] = [
  { prompt: "日志查询为什么必须带时间范围？" },
  { prompt: "为什么 工单 TK1001 没有任务分派？" },
  { prompt: "排查 工单 TK1002 任务失败原因" },
];

type ThreadStatus = "idle" | "loading" | "running" | "error";

type ActiveRun = {
  assistantMessageId: string;
  requestId: string;
  abortController: AbortController;
  traceId?: string;
};

export type ThreadRecord = {
  id: string;
  title: string;
  messages: ThreadMessage[];
  traceIds: string[];
  sessionSummary: string;
  latestIntentType?: IntentType | null;
  hydrated: boolean;
  status: ThreadStatus;
  lastError?: string;
  activeRun?: ActiveRun;
  latestTraceId?: string;
};

export type UserMessageInput = Pick<AppendMessage, "content" | "createdAt"> & {
  rememberThisTurn?: boolean;
};

type ChatStoreState = {
  activeThreadId: string;
  conversations: ConversationListItem[];
  conversationsStatus: "idle" | "loading" | "ready" | "error";
  threads: Record<string, ThreadRecord>;
  refreshConversations: () => Promise<void>;
  selectThread: (threadId: string) => Promise<void>;
  startNewThread: () => void;
  sendMessage: (message: UserMessageInput) => Promise<void>;
  cancelActiveRun: () => Promise<void>;
};

const createDraftThread = (): ThreadRecord => ({
  id: DRAFT_THREAD_ID,
  title: "新对话",
  messages: [],
  traceIds: [],
  sessionSummary: "从知识问答、规则解释或线上排障开始。",
  hydrated: true,
  status: "idle",
});

const normalizeTitle = (query: string) => query.trim().slice(0, 24) || "新对话";

const createRequestId = () =>
  `req-${globalThis.crypto?.randomUUID?.() || generateId()}`;

const updateThread = (
  threads: Record<string, ThreadRecord>,
  threadId: string,
  updater: (thread: ThreadRecord) => ThreadRecord,
) => ({
  ...threads,
  [threadId]: updater(threads[threadId] || createDraftThread()),
});

export const useChatStore = create<ChatStoreState>((set, get) => ({
  activeThreadId: DRAFT_THREAD_ID,
  conversations: [],
  conversationsStatus: "idle",
  threads: {
    [DRAFT_THREAD_ID]: createDraftThread(),
  },
  refreshConversations: async () => {
    set({ conversationsStatus: "loading" });
    try {
      const response = await listConversations();
      set((state) => {
        const threads = { ...state.threads };
        for (const item of response.items) {
          const existing = threads[item.thread_id];
          if (existing) {
            threads[item.thread_id] = {
              ...existing,
              title: item.title,
              latestIntentType: item.latest_intent_type,
            };
          }
        }

        return {
          conversations: response.items,
          conversationsStatus: "ready",
          threads,
        };
      });
    } catch {
      set({ conversationsStatus: "error" });
    }
  },
  selectThread: async (threadId) => {
    if (threadId === DRAFT_THREAD_ID) {
      set({ activeThreadId: DRAFT_THREAD_ID });
      return;
    }

    const current = get().threads[threadId];
    if (current?.status === "running") {
      set({ activeThreadId: threadId });
      return;
    }

    set((state) => ({
      activeThreadId: threadId,
      threads: updateThread(state.threads, threadId, (thread) => ({
        ...thread,
        id: threadId,
        title:
          thread.title ||
          state.conversations.find((item) => item.thread_id === threadId)?.title ||
          "会话",
        status: thread.hydrated ? thread.status : "loading",
      })),
    }));

    if (current?.hydrated) {
      return;
    }

    try {
      const detail = await getConversationDetail(threadId);
      set((state) => ({
        threads: updateThread(state.threads, threadId, (thread) => ({
          ...thread,
          id: threadId,
          title:
            state.conversations.find((item) => item.thread_id === threadId)?.title ||
            thread.title ||
            "会话",
          messages: detail.messages.map(convertConversationMessage),
          traceIds: detail.trace_ids,
          sessionSummary: detail.session_summary,
          hydrated: true,
          status: "idle",
          lastError: undefined,
        })),
      }));
    } catch (error) {
      set((state) => ({
        threads: updateThread(state.threads, threadId, (thread) => ({
          ...thread,
          id: threadId,
          hydrated: false,
          status: "error",
          lastError:
            error instanceof Error ? error.message : "会话加载失败，请稍后重试。",
        })),
      }));
    }
  },
  startNewThread: () => {
    set((state) => ({
      activeThreadId: DRAFT_THREAD_ID,
      threads: {
        ...state.threads,
        [DRAFT_THREAD_ID]: createDraftThread(),
      },
    }));
  },
  sendMessage: async (message) => {
    const prompt = extractTextFromMessage(message);
    if (!prompt) {
      return;
    }

    const state = get();
    const currentThreadId = state.activeThreadId;
    const requestId = createRequestId();
    const assistantMessageId = generateId();
    const userMessage = createUserMessage(prompt, message.createdAt);
    const assistantPlaceholder = createAssistantPlaceholder(assistantMessageId);
    const abortController = new AbortController();
    const seedTitle = normalizeTitle(prompt);
    let liveThreadId = currentThreadId;
    let completedEvent: CompletedEvent | null = null;

    set((draft) => ({
      threads: updateThread(draft.threads, currentThreadId, (thread) => ({
        ...thread,
        id: currentThreadId,
        title:
          thread.title === "新对话" || !thread.title ? seedTitle : thread.title,
        messages: [...thread.messages, userMessage, assistantPlaceholder],
        hydrated: true,
        status: "running",
        lastError: undefined,
        activeRun: {
          assistantMessageId,
          requestId,
          abortController,
        },
      })),
    }));

    const updateLiveThread = (
      updater: (thread: ThreadRecord) => ThreadRecord,
      nextThreadId?: string,
    ) => {
      set((draft) => {
        const sourceId = liveThreadId;
        const targetId = nextThreadId || sourceId;
        const sourceThread = draft.threads[sourceId] || createDraftThread();
        const targetThread =
          sourceId === targetId
            ? updater(sourceThread)
            : updater({
                ...sourceThread,
                id: targetId,
              });
        const threads = { ...draft.threads };

        if (sourceId !== targetId) {
          delete threads[sourceId];
        }
        threads[targetId] = targetThread;

        return {
          activeThreadId:
            draft.activeThreadId === sourceId ? targetId : draft.activeThreadId,
          threads,
        };
      });

      if (nextThreadId) {
        liveThreadId = nextThreadId;
      }
    };

    const onSessionStarted = (event: SessionStartedEvent) => {
      updateLiveThread(
        (thread) => ({
          ...thread,
          id: event.thread_id,
          latestTraceId: event.trace_id,
          activeRun: thread.activeRun
            ? {
                ...thread.activeRun,
                traceId: event.trace_id,
              }
            : undefined,
        }),
        event.thread_id,
      );
    };

    const onReasoningSummary = (event: ReasoningSummaryEvent) => {
      updateLiveThread((thread) => ({
        ...thread,
        messages: addAssistantReasoning(
          thread.messages,
          assistantMessageId,
          event,
        ),
      }));
    };

    const onToolStatus = (event: ToolStatusEvent) => {
      updateLiveThread((thread) => ({
        ...thread,
        messages: addAssistantToolStatus(
          thread.messages,
          assistantMessageId,
          event,
        ),
      }));
    };

    const onDelta = (event: { text: string }) => {
      updateLiveThread((thread) => ({
        ...thread,
        messages: appendAssistantText(
          thread.messages,
          assistantMessageId,
          event.text,
        ),
      }));
    };

    const onCitation = (event: CitationEvent) => {
      updateLiveThread((thread) => ({
        ...thread,
        messages: addAssistantCitation(
          thread.messages,
          assistantMessageId,
          event,
        ),
      }));
    };

    const onCompleted = (event: CompletedEvent) => {
      completedEvent = event;
      updateLiveThread((thread) => ({
        ...thread,
        latestTraceId: event.trace_id,
        latestIntentType: event.intent_type,
        traceIds: [event.trace_id, ...thread.traceIds.filter((id) => id !== event.trace_id)],
        status: "idle",
        activeRun: undefined,
        messages: finalizeAssistantMessage(
          thread.messages,
          assistantMessageId,
        ),
      }));
    };

    try {
      await streamChat(
        {
          thread_id:
            currentThreadId === DRAFT_THREAD_ID ? undefined : currentThreadId,
          request_id: requestId,
          user_query: prompt,
          remember_this_turn: message.rememberThisTurn === true,
        },
        {
          onSessionStarted,
          onReasoningSummary,
          onToolStatus,
          onDelta,
          onCitation,
          onCompleted,
        },
        abortController.signal,
      );
    } catch (error) {
      const cancelled =
        error instanceof DOMException && error.name === "AbortError";

      updateLiveThread((thread) => ({
        ...thread,
        status: cancelled ? "idle" : "error",
        activeRun: undefined,
        lastError: cancelled
          ? undefined
          : error instanceof Error
            ? error.message
            : "请求失败，请稍后重试。",
        messages: failAssistantMessage(
          thread.messages,
          assistantMessageId,
          cancelled ? "本次生成已取消。" : "请求失败，请稍后重试。",
          cancelled ? "cancelled" : "error",
        ),
      }));
    } finally {
      if (completedEvent) {
        void get().refreshConversations();
      }
    }
  },
  cancelActiveRun: async () => {
    const state = get();
    const thread = state.threads[state.activeThreadId];
    thread?.activeRun?.abortController.abort();
  },
}));

export const useActiveThread = () =>
  useChatStore((state) => state.threads[state.activeThreadId] || createDraftThread());

export const useThreadSuggestions = () =>
  useActiveThread().messages.length === 0 ? SUGGESTIONS : [];
