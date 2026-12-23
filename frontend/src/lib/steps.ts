import type { Message } from '../api/types';

/** How the reader shows everything that is not part of the conversation proper. */
export type StepMode = 'collapsed' | 'hidden' | 'expanded';

/** A single message, or consecutive steps that are shown as one line. */
export type StreamItem =
  | { type: 'message'; message: Message }
  | { type: 'steps'; messages: Message[] };

// Blocks that Codex and Claude Code send in the user's name. An answer to a question of the
// assistant (`send_user_message_question_reply`) is not one of them.
const INJECTED_BLOCK = new RegExp(
  '^\\s*(?:' +
    '<(environment_context|heartbeat|external_codex_apps_\\w+|recommended_plugins' +
    '|in-app-browser-context|external_browser_tabs|turn_aborted|task-notification' +
    '|system-reminder)(?:\\s[^<>]*)?>[^]*?</\\1>' +
    '|# AGENTS\\.md[^\\n]*\\s*<INSTRUCTIONS>[^]*?</INSTRUCTIONS>)',
);
const INJECTED_START = /^\s*(?:Side conversation boundary\.|This session is being continued from a previous)/;

/** What is left of a text after the blocks at its start. */
function withoutBlocks(text: string): string {
  let rest = text;
  for (let match = INJECTED_BLOCK.exec(rest); match; match = INJECTED_BLOCK.exec(rest)) {
    rest = rest.slice(match[0].length);
  }
  return rest.trim();
}

/** Whether the application wrote the whole message, although it is in the user's name. */
export const isInjected = ({ role, kind, content }: Message): boolean =>
  role === 'user' &&
  kind === 'text' &&
  content.trim() !== '' &&
  (INJECTED_START.test(content) || withoutBlocks(content) === '');

/** The user's own words, without what Antigravity and the browser of Codex wrap around them. */
export function spokenText({ role, kind, content }: Message): string {
  if (role !== 'user' || kind !== 'text') return content;
  const request =
    /^\s*<USER_REQUEST>([^]*?)<\/USER_REQUEST>\s*(?:$|<(?:ADDITIONAL_METADATA|USER_SETTINGS_CHANGE)>)/.exec(
      content,
    ) ?? /^## My request[^\n]*:\s*([^]*)$/.exec(withoutBlocks(content));
  return request?.[1].trim() || content;
}

/** Thinking, tools and system prompts, in contrast to what the user and the assistant say. */
export const isStep = (message: Message) =>
  message.kind !== 'text' || message.role === 'system' || message.role === 'tool' || isInjected(message);

/** `targetId` is a message to be shown in any case, for example a search hit. */
export function toItems(messages: Message[], mode: StepMode, targetId?: number): StreamItem[] {
  const items: StreamItem[] = [];
  for (const message of messages) {
    const last = items.at(-1);
    if (mode === 'expanded' || !isStep(message)) items.push({ type: 'message', message });
    else if (last?.type === 'steps') last.messages.push(message);
    else items.push({ type: 'steps', messages: [message] });
  }
  return mode === 'hidden'
    ? items.filter((item) => item.type === 'message' || contains(item, targetId))
    : items;
}

export const contains = (item: StreamItem, id: number | undefined) =>
  item.type === 'message'
    ? item.message.id === id
    : item.messages.some((message) => message.id === id);

/** For example "12 步内部过程（3 次思考 · 9 次工具调用）". A call and its result are one step. */
export function describeSteps(messages: Message[]): string {
  const count = (kind: Message['kind']) => messages.filter((m) => m.kind === kind).length;
  const thoughts = count('thinking');
  const calls = count('tool_call');
  // A result without its call, for example because the source did not record the call.
  const results = Math.max(0, count('tool_result') - calls);
  const others = count('text');
  const parts = [
    thoughts && `${thoughts} 次思考`,
    calls && `${calls} 次工具调用`,
    results && `${results} 条工具结果`,
    others && `${others} 条系统消息`,
  ].filter(Boolean);
  return `${thoughts + calls + results + others} 步内部过程（${parts.join(' · ')}）`;
}
