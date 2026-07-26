"use client";

import { LoaderCircleIcon, MessageSquarePlusIcon, RefreshCcwIcon } from "lucide-react";
import { startTransition, useTransition } from "react";

import type { ConversationListItem } from "@/lib/backend-types";
import { DRAFT_THREAD_ID, useActiveThread, useChatStore } from "@/lib/chat-store";
import { Button } from "@/components/ui/button";
import { cn } from "@/lib/utils";

const intentLabels: Record<string, string> = {
  knowledge_qa: "知识问答",
  rule_explanation: "规则解释",
  troubleshooting: "线上排障",
};

const formatTime = (value: string) =>
  new Intl.DateTimeFormat("zh-CN", {
    month: "numeric",
    day: "numeric",
    hour: "2-digit",
    minute: "2-digit",
  }).format(new Date(value));

type SidebarProps = {
  conversations: ConversationListItem[];
  conversationsStatus: "idle" | "loading" | "ready" | "error";
};

export function ConversationSidebar({
  conversations,
  conversationsStatus,
}: SidebarProps) {
  const activeThreadId = useChatStore((state) => state.activeThreadId);
  const refreshConversations = useChatStore((state) => state.refreshConversations);
  const selectThread = useChatStore((state) => state.selectThread);
  const startNewThread = useChatStore((state) => state.startNewThread);
  const activeThread = useActiveThread();
  const [isPending, startUiTransition] = useTransition();

  const runLocked = activeThread.status === "running";

  return (
    <aside className="flex w-full shrink-0 flex-col border-b border-black/10 bg-white/70 backdrop-blur-xl lg:min-h-screen lg:w-[320px] lg:border-r lg:border-b-0">
      <div className="border-b border-black/10 px-5 py-5">
        <div className="flex items-center justify-between">
          <div>
            <p className="font-mono text-[11px] uppercase tracking-[0.22em] text-teal-700">
              Tech Support Agent
            </p>
            <h1 className="mt-2 text-xl font-semibold text-slate-900">
              多会话工作台
            </h1>
          </div>
          <Button
            type="button"
            variant="ghost"
            size="icon"
            className="rounded-full"
            onClick={() => {
              startTransition(() => {
                void refreshConversations();
              });
            }}
            aria-label="刷新会话列表"
          >
            {conversationsStatus === "loading" ? (
              <LoaderCircleIcon className="size-4 animate-spin" />
            ) : (
              <RefreshCcwIcon className="size-4" />
            )}
          </Button>
        </div>
        <p className="mt-2 text-sm leading-6 text-slate-600">
          前端只依赖稳定 REST 和 SSE 协议，后端编排可以独立演进。
        </p>
        <Button
          type="button"
          className="mt-4 h-11 w-full justify-start rounded-2xl bg-slate-950 text-white hover:bg-slate-800"
          disabled={runLocked}
          onClick={() => startNewThread()}
        >
          <MessageSquarePlusIcon className="mr-2 size-4" />
          发起新对话
        </Button>
      </div>

      <div className="flex-1 overflow-y-auto px-3 py-3">
        <button
          type="button"
          disabled={runLocked}
          onClick={() => startNewThread()}
          className={cn(
            "mb-2 flex w-full flex-col rounded-2xl border px-4 py-3 text-left transition",
            activeThreadId === DRAFT_THREAD_ID
              ? "border-teal-700 bg-teal-50/80 shadow-[0_14px_30px_-20px_rgba(15,118,110,0.6)]"
              : "border-transparent bg-white/70 hover:border-black/10 hover:bg-white",
          )}
        >
          <span className="text-sm font-medium text-slate-900">当前草稿</span>
          <span className="mt-1 text-xs text-slate-500">
            适合直接开始知识问答、规则解释或排障提问
          </span>
        </button>

        <div className="space-y-2">
          {conversations.map((item) => (
            <ConversationItem
              key={item.thread_id}
              item={item}
              selected={item.thread_id === activeThreadId}
              disabled={runLocked}
              pending={isPending}
              onSelect={() => {
                startUiTransition(() => {
                  void selectThread(item.thread_id);
                });
              }}
            />
          ))}
        </div>

        {!conversations.length && conversationsStatus === "ready" ? (
          <div className="mt-8 rounded-3xl border border-dashed border-black/10 bg-white/60 px-4 py-6 text-sm leading-6 text-slate-500">
            还没有历史会话。先从右侧输入一个问题，系统会自动创建 `thread_id`
            并沉淀消息历史。
          </div>
        ) : null}
      </div>
    </aside>
  );
}

type ConversationItemProps = {
  item: ConversationListItem;
  selected: boolean;
  disabled: boolean;
  pending: boolean;
  onSelect: () => void;
};

function ConversationItem({
  item,
  selected,
  disabled,
  pending,
  onSelect,
}: ConversationItemProps) {
  return (
    <button
      type="button"
      disabled={disabled}
      onClick={onSelect}
      className={cn(
        "group flex w-full flex-col rounded-2xl border px-4 py-3 text-left transition",
        selected
          ? "border-slate-900 bg-slate-950 text-white shadow-[0_18px_36px_-20px_rgba(15,23,42,0.6)]"
          : "border-transparent bg-white/70 hover:border-black/10 hover:bg-white",
      )}
    >
      <div className="flex items-start justify-between gap-3">
        <span className="line-clamp-2 text-sm font-medium">
          {item.title}
        </span>
        {pending && selected ? (
          <LoaderCircleIcon className="mt-0.5 size-4 shrink-0 animate-spin" />
        ) : null}
      </div>
      <div className="mt-3 flex items-center justify-between gap-3">
        <span
          className={cn(
            "rounded-full px-2.5 py-1 text-[11px] font-medium",
            selected
              ? "bg-white/14 text-white"
              : "bg-slate-100 text-slate-600",
          )}
        >
          {intentLabels[item.latest_intent_type || ""] || "历史会话"}
        </span>
        <span
          className={cn(
            "text-[11px]",
            selected ? "text-white/70" : "text-slate-500",
          )}
        >
          {formatTime(item.last_activity_at)}
        </span>
      </div>
    </button>
  );
}
