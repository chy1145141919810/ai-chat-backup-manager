import { memo, useState } from 'react';
import type { Message } from '../api/types';
import { useMessages } from '../lib/i18n';
import { describeSteps } from '../lib/steps';
import { MessageItem } from './MessageItem';

/** Consecutive steps in one line. The steps are only rendered once it is open. */
export const StepGroup = memo(function StepGroup({
  messages,
  assistant,
  targetId,
}: {
  messages: Message[];
  assistant: string;
  /** Set if one of these messages was opened from a search hit. */
  targetId: number | undefined;
}) {
  const t = useMessages();
  const [open, setOpen] = useState(targetId !== undefined);
  return (
    <details className="fold" open={open} onToggle={(event) => setOpen(event.currentTarget.open)}>
      <summary className="text-muted px-2.5 py-1.5">{describeSteps(messages, t)}</summary>
      {open && (
        <div className="border-border space-y-2 border-t p-2">
          {messages.map((message) => (
            <MessageItem
              key={message.id}
              message={message}
              assistant={assistant}
              highlighted={message.id === targetId}
            />
          ))}
        </div>
      )}
    </details>
  );
});
