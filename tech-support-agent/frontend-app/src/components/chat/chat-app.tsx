"use client";

import {
  AssistantRuntimeProvider,
  useExternalStoreRuntime,
  type ExternalStoreAdapter,
} from "@assistant-ui/react";
import {
  ActivityIcon,
  AlertTriangleIcon,
  ArrowUpIcon,
  BrainCircuitIcon,
  Link2Icon,
  LoaderCircleIcon,
} from "lucide-react";
import { useEffect, useMemo, useState, type FormEvent } from "react";

import { Thread } from "@/components/assistant-ui/thread";
import { ConversationSidebar } from "@/components/chat/conversation-sidebar";
import {
  type UserMessageInput,
  useActiveThread,
  useChatStore,
  useThreadSuggestions,
} from "@/lib/chat-store";

function useActiveThreadAdapter(): ExternalStoreAdapter {
  const activeThread = useActiveThread();
  const sendMessage = useChatStore((state) => state.sendMessage);
  const cancelActiveRun = useChatStore((state) => state.cancelActiveRun);
  const suggestions = useThreadSuggestions();

  return useMemo(
    () => ({
      isLoading: activeThread.status === "loading",
      isRunning: activeThread.status === "running",
      messages: activeThread.messages,
      suggestions,
      onNew: async (message) => {
        await sendMessage(message);
      },
      onCancel: async () => {
        await cancelActiveRun();
      },
    }),
    [
      activeThread.messages,
      activeThread.status,
      cancelActiveRun,
      sendMessage,
      suggestions,
    ],
  );
}

function ThreadPanel() {
  const adapter = useActiveThreadAdapter();
  const runtime = useExternalStoreRuntime(adapter);

  return (
    <AssistantRuntimeProvider runtime={runtime}>
      <Thread components={{ Composer: ThreadComposer }} />
    </AssistantRuntimeProvider>
  );
}

function ThreadComposer() {
  const activeThread = useActiveThread();
  return <ChatComposer key={activeThread.id} />;
}

function ChatComposer() {
  const [draft, setDraft] = useState("");
  const [rememberThisTurn, setRememberThisTurn] = useState(false);
  const activeThread = useActiveThread();
  const sendMessage = useChatStore((state) => state.sendMessage);
  const canSend = draft.trim().length > 0 && activeThread.status !== "running";

  const submit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const text = draft.trim();
    if (!text || activeThread.status === "running") {
      return;
    }

    setDraft("");
    setRememberThisTurn(false);
    const message: UserMessageInput = {
      createdAt: new Date(),
      content: [{ type: "text", text }],
      rememberThisTurn,
    };
    await sendMessage(message);
  };

  return (
    <form
      className="aui-composer-root relative flex w-full flex-col"
      onSubmit={submit}
    >
      <div className="border-border/60 focus-within:border-border dark:border-muted-foreground/15 dark:focus-within:border-muted-foreground/30 flex w-full flex-col gap-2 rounded-(--composer-radius) border bg-(--composer-bg) p-(--composer-padding) shadow-[0_4px_16px_-8px_rgba(0,0,0,0.08),0_1px_2px_rgba(0,0,0,0.04)] transition-[border-color,box-shadow] focus-within:shadow-[0_6px_24px_-8px_rgba(0,0,0,0.12),0_1px_2px_rgba(0,0,0,0.05)] dark:shadow-none">
        <textarea
          aria-label="消息输入框"
          className="aui-composer-input caret-primary placeholder:text-muted-foreground/80 max-h-32 min-h-10 w-full resize-none bg-transparent px-2.5 py-1 text-base outline-none"
          enterKeyHint="send"
          onChange={(event) => setDraft(event.target.value)}
          onKeyDown={(event) => {
            if (event.key === "Enter" && !event.shiftKey && canSend) {
              event.preventDefault();
              event.currentTarget.form?.requestSubmit();
            }
          }}
          placeholder="继续提问，或输入 ticketId / requestId / 时间范围"
          rows={1}
          value={draft}
        />
        <div className="relative flex items-center justify-between gap-3">
          <label className="flex cursor-pointer items-center gap-2 px-1 text-xs text-muted-foreground">
            <input
              checked={rememberThisTurn}
              className="size-3.5 accent-primary"
              disabled={activeThread.status === "running"}
              onChange={(event) => setRememberThisTurn(event.target.checked)}
              type="checkbox"
            />
            记住本轮
          </label>
          <button
            aria-label="发送消息"
            className="aui-composer-send inline-flex size-7 items-center justify-center rounded-full bg-primary text-primary-foreground disabled:pointer-events-none disabled:opacity-50"
            disabled={!canSend}
            title="发送消息"
            type="submit"
          >
            <ArrowUpIcon className="size-4" />
          </button>
        </div>
      </div>
    </form>
  );
}

export function ChatApp() {
  const refreshConversations = useChatStore((state) => state.refreshConversations);
  const conversations = useChatStore((state) => state.conversations);
  const conversationsStatus = useChatStore((state) => state.conversationsStatus);
  const activeThread = useActiveThread();

  useEffect(() => {
    void refreshConversations();
  }, [refreshConversations]);

  return (
    <div className="min-h-screen bg-[radial-gradient(circle_at_top_left,_rgba(13,148,136,0.16),_transparent_28%),linear-gradient(135deg,_#f7f4ec_0%,_#eef6f5_48%,_#f5efe1_100%)] text-slate-900">
      <div className="mx-auto flex min-h-screen max-w-[1680px] flex-col lg:flex-row">
        <ConversationSidebar
          conversations={conversations}
          conversationsStatus={conversationsStatus}
        />

        <main className="flex min-h-0 flex-1 flex-col">
          <header className="border-b border-black/10 bg-white/60 px-4 py-4 backdrop-blur-xl sm:px-6 lg:px-8">
            <div className="flex flex-col gap-4 lg:flex-row lg:items-start lg:justify-between">
              <div>
                <p className="font-mono text-[11px] uppercase tracking-[0.22em] text-teal-700">
                  Runtime Boundary
                </p>
                <h2 className="mt-2 text-2xl font-semibold tracking-tight">
                  {activeThread.title}
                </h2>
                <p className="mt-2 max-w-3xl text-sm leading-6 text-slate-600">
                  {activeThread.sessionSummary}
                </p>
              </div>

              <div className="grid gap-3 sm:grid-cols-3">
                <MetaCard
                  icon={<ActivityIcon className="size-4" />}
                  label="会话状态"
                  value={statusLabel(activeThread.status)}
                />
                <MetaCard
                  icon={<BrainCircuitIcon className="size-4" />}
                  label="Thinking / Tool"
                  value={
                    activeThread.status === "running"
                      ? "流式展示中"
                      : "当前线程可用"
                  }
                />
                <MetaCard
                  icon={<Link2Icon className="size-4" />}
                  label="Trace"
                  value={activeThread.latestTraceId || activeThread.traceIds[0] || "等待生成"}
                  mono
                />
              </div>
            </div>

            {activeThread.lastError ? (
              <div className="mt-4 flex items-start gap-3 rounded-2xl border border-amber-200 bg-amber-50 px-4 py-3 text-sm text-amber-900">
                <AlertTriangleIcon className="mt-0.5 size-4 shrink-0" />
                <span>{activeThread.lastError}</span>
              </div>
            ) : null}
          </header>

          <section className="flex min-h-0 flex-1 flex-col px-0 py-0 lg:px-3 lg:py-3">
            <div className="flex min-h-0 flex-1 flex-col overflow-hidden rounded-none border-black/10 bg-white/70 shadow-[0_30px_80px_-44px_rgba(15,23,42,0.35)] backdrop-blur-xl lg:rounded-[28px] lg:border">
              {activeThread.status === "loading" ? (
                <div className="flex flex-1 items-center justify-center gap-3 text-sm text-slate-500">
                  <LoaderCircleIcon className="size-4 animate-spin" />
                  正在加载会话历史...
                </div>
              ) : (
                <ThreadPanel />
              )}
            </div>
          </section>
        </main>
      </div>
    </div>
  );
}

type MetaCardProps = {
  icon: React.ReactNode;
  label: string;
  value: string;
  mono?: boolean;
};

function MetaCard({ icon, label, value, mono = false }: MetaCardProps) {
  return (
    <div className="rounded-2xl border border-black/10 bg-white/70 px-4 py-3">
      <div className="flex items-center gap-2 text-[11px] font-medium uppercase tracking-[0.18em] text-slate-500">
        {icon}
        {label}
      </div>
      <div
        className={`mt-2 text-sm text-slate-900 ${mono ? "font-mono break-all" : ""}`}
      >
        {value}
      </div>
    </div>
  );
}

function statusLabel(status: string) {
  switch (status) {
    case "running":
      return "处理中";
    case "loading":
      return "加载中";
    case "error":
      return "需关注";
    default:
      return "待命";
  }
}
