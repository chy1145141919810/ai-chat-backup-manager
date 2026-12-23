import type { ReactNode } from 'react';

const ENTITIES: Record<string, string> = {
  '&lt;': '<',
  '&gt;': '>',
  '&quot;': '"',
  '&#x27;': "'",
  '&amp;': '&',
};

const decode = (text: string) =>
  text.replace(/&(?:lt|gt|quot|amp|#x27);/g, (entity) => ENTITIES[entity] ?? entity);

/**
 * Render a search snippet. The API sends escaped text in which only <mark> is markup, so the
 * pieces become React nodes and nothing is ever interpreted as HTML.
 */
export function Snippet({ text }: { text: string }): ReactNode {
  return text
    .split(/<mark>(.*?)<\/mark>/s)
    .map((part, index) =>
      index % 2 ? <mark key={index}>{decode(part)}</mark> : <span key={index}>{decode(part)}</span>,
    );
}
