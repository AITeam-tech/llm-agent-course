import {
  generateId,
  type MessageStatus,
  type SourceMessagePart,
  type SourceProviderMetadata,
  type ThreadAssistantMessage,
  type ThreadAssistantMessagePart,
  type ThreadMessage,
  type ToolCallMessagePart,
} from "@assistant-ui/react";

import type {
  CitationEvent,
  MessageItem,
  ReasoningSummaryEvent,
  SourceReference,
  ToolStatusEvent,
} from "@/lib/backend-types";

const createUserMetadata = () => ({
  custom: {},
});

const createAssistantMetadata = () => ({
  unstable_state: {},
  unstable_annotations: [],
  unstable_data: [],
  steps: [],
  custom: {},
});

const updateAssistantMessage = (
  messages: readonly ThreadMessage[],
  messageId: string,
  updater: (message: ThreadAssistantMessage) => ThreadAssistantMessage,
): ThreadMessage[] =>
  Array.from(messages, (message) => {
    if (message.id !== messageId || message.role !== "assistant") {
      return message;
    }

    return updater(message);
  });

const formatToolArgsText = (
  args: Record<string, unknown> | undefined,
  argsText: string | null | undefined,
) => {
  if (argsText) {
    return argsText;
  }
  if (!args || Object.keys(args).length === 0) {
    return undefined;
  }
  return JSON.stringify(args, null, 2);
};

const citationMetadata = (
  citation: SourceReference,
): SourceProviderMetadata | undefined => {
  if (!citation.snippet && !citation.source_ref) {
    return undefined;
  }

  return {
    "tech-support-agent": {
      snippet: citation.snippet || "",
      sourceRef: citation.source_ref,
      sourceType: citation.source_type,
    },
  };
};

export const createUserMessage = (
  text: string,
  createdAt = new Date(),
): ThreadMessage => ({
  id: generateId(),
  role: "user",
  createdAt,
  content: [{ type: "text", text }],
  attachments: [],
  metadata: createUserMetadata(),
});

export const createAssistantPlaceholder = (
  messageId: string,
  createdAt = new Date(),
): ThreadMessage => ({
  id: messageId,
  role: "assistant",
  createdAt,
  content: [],
  status: { type: "running" },
  metadata: createAssistantMetadata(),
});

export const convertConversationMessage = (
  message: MessageItem,
): ThreadMessage => {
  const citations = message.citations.map((citation) =>
    citationToSourcePart(citation),
  );

  if (message.role === "user") {
    return {
      id: generateId(),
      role: "user",
      createdAt: new Date(message.created_at),
      content: [{ type: "text", text: message.content }],
      attachments: [],
      metadata: createUserMetadata(),
    };
  }

  return {
    id: generateId(),
    role: "assistant",
    createdAt: new Date(message.created_at),
    content: [{ type: "text", text: message.content }, ...citations],
    status: { type: "complete", reason: "stop" },
    metadata: createAssistantMetadata(),
  };
};

export const extractTextFromMessage = (message: {
  content: readonly { type: string; text?: string }[];
}) =>
  message.content
    .filter((part) => part.type === "text" && typeof part.text === "string")
    .map((part) => part.text)
    .join("\n")
    .trim();

export const appendAssistantText = (
  messages: readonly ThreadMessage[],
  messageId: string,
  chunk: string,
): ThreadMessage[] =>
  updateAssistantMessage(messages, messageId, (message) => {
    const parts: ThreadAssistantMessagePart[] = [...message.content];
    const lastPart = parts.at(-1);

    if (lastPart?.type === "text") {
      parts[parts.length - 1] = {
        ...lastPart,
        text: `${lastPart.text}${chunk}`,
      };
    } else {
      parts.push({ type: "text", text: chunk });
    }

    return {
      ...message,
      content: parts,
    };
  });

export const addAssistantReasoning = (
  messages: readonly ThreadMessage[],
  messageId: string,
  event: ReasoningSummaryEvent,
): ThreadMessage[] => {
  const text = event.items
    .map((item) => [item.step, item.text].filter(Boolean).join(" - "))
    .filter(Boolean)
    .join("\n");

  if (!text) {
    return [...messages];
  }

  return updateAssistantMessage(messages, messageId, (message) => {
    const otherParts: ThreadAssistantMessagePart[] = message.content.filter(
      (part) => part.type !== "reasoning",
    );
    return {
      ...message,
      content: [{ type: "reasoning", text }, ...otherParts],
    };
  });
};

export const addAssistantToolStatus = (
  messages: readonly ThreadMessage[],
  messageId: string,
  event: ToolStatusEvent,
): ThreadMessage[] =>
  updateAssistantMessage(messages, messageId, (message) => {
    const args = event.args && Object.keys(event.args).length > 0 ? event.args : undefined;
    const normalizedArgs = (args ?? {}) as ToolCallMessagePart["args"];
    const argsText = formatToolArgsText(args, event.args_text);
    const toolPart: ToolCallMessagePart = {
      type: "tool-call",
      toolCallId: `tool-${generateId()}`,
      toolName: event.tool_name,
      args: normalizedArgs,
      argsText: argsText ?? "",
      result: event.result ?? event.summary,
      parentId: undefined,
    };

    return {
      ...message,
      content: [...message.content, toolPart],
    };
  });

export const addAssistantCitation = (
  messages: readonly ThreadMessage[],
  messageId: string,
  citation: CitationEvent,
): ThreadMessage[] =>
  updateAssistantMessage(messages, messageId, (message) => ({
    ...message,
    content: [...message.content, citationToSourcePart(citation)],
  }));

export const finalizeAssistantMessage = (
  messages: readonly ThreadMessage[],
  messageId: string,
  status: MessageStatus = { type: "complete", reason: "stop" },
): ThreadMessage[] =>
  updateAssistantMessage(messages, messageId, (message) => ({
    ...message,
    status,
  }));

export const failAssistantMessage = (
  messages: readonly ThreadMessage[],
  messageId: string,
  errorText: string,
  reason: "cancelled" | "error",
): ThreadMessage[] =>
  updateAssistantMessage(messages, messageId, (message) => {
    const hasText = message.content.some((part) => part.type === "text");
    const parts: ThreadAssistantMessagePart[] = hasText
      ? [...message.content]
      : [...message.content, { type: "text", text: errorText }];

    return {
      ...message,
      content: parts,
      status: {
        type: "incomplete",
        reason,
      },
    };
  });

const citationToSourcePart = (
  citation: SourceReference,
): SourceMessagePart => ({
  type: "source",
  sourceType: "document",
  id: generateId(),
  title: citation.title || citation.source_ref,
  mediaType: citation.source_type,
  filename: citation.snippet || citation.source_ref,
  providerMetadata: citationMetadata(citation),
});
