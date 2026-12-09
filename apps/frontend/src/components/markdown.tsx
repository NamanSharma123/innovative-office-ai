/**
 * The small part of Markdown that answers use: headings, lists, tables, code and bold. It builds React elements only,
 * never HTML, and shows links and pictures as plain text, because an answer is untrusted text.
 */
import { Fragment, type ReactNode } from 'react';

const INLINE = /(`[^`\n]+`|\*\*[^*\n]+\*\*|\*[^*\s][^*\n]*\*)/;

function inline(text: string): ReactNode {
  return text.split(INLINE).map((part, index) => {
    if (part.length > 1 && part.startsWith('`') && part.endsWith('`')) return <code key={index}>{part.slice(1, -1)}</code>;
    if (part.length > 4 && part.startsWith('**') && part.endsWith('**')) return <strong key={index}>{part.slice(2, -2)}</strong>;
    if (part.length > 2 && part.startsWith('*') && part.endsWith('*')) return <em key={index}>{part.slice(1, -1)}</em>;
    return <Fragment key={index}>{part}</Fragment>;
  });
}

const BULLET = /^\s*[-*•]\s+(.*)$/;
const NUMBERED = /^\s*(\d{1,3})[.)]\s+(.*)$/;
const HEADING = /^(#{1,6})\s+(.*)$/;
const ROW = /^\s*\|(.+)\|\s*$/;
const RULE = /^\s*\|?[\s:|-]+\|?\s*$/;

const cells = (line: string) => (ROW.exec(line)?.[1] ?? '').split('|').map((cell) => cell.trim());

export function Markdown({ text }: { text: string }) {
  const lines = text.split('\n');
  const blocks: ReactNode[] = [];
  let index = 0;
  const at = (position: number) => lines[position] ?? '';
  while (index < lines.length) {
    const line = at(index);
    const key = index;
    if (line.trim().startsWith('```')) {
      const code: string[] = [];
      for (index += 1; index < lines.length && !at(index).trim().startsWith('```'); index += 1) code.push(at(index));
      index += 1;
      blocks.push(<pre key={key} tabIndex={0}><code>{code.join('\n')}</code></pre>);
      continue;
    }
    const heading = HEADING.exec(line);
    if (heading) {
      const Level = (heading[1]?.length ?? 1) <= 2 ? 'h3' : 'h4';
      blocks.push(<Level key={key}>{inline(heading[2] ?? '')}</Level>);
      index += 1;
      continue;
    }
    if (BULLET.test(line) || NUMBERED.test(line)) {
      const ordered = NUMBERED.test(line);
      const pattern = ordered ? NUMBERED : BULLET;
      const start = ordered ? Number(NUMBERED.exec(line)?.[1] ?? 1) : undefined;
      const items: ReactNode[] = [];
      while (index < lines.length && pattern.test(at(index))) {
        const found = pattern.exec(at(index));
        items.push(<li key={index}>{inline((ordered ? found?.[2] : found?.[1]) ?? '')}</li>);
        index += 1;
      }
      blocks.push(ordered ? <ol key={key} start={start}>{items}</ol> : <ul key={key}>{items}</ul>);
      continue;
    }
    if (ROW.test(line) && RULE.test(at(index + 1))) {
      const head = cells(line);
      const body: string[][] = [];
      for (index += 2; index < lines.length && ROW.test(at(index)); index += 1) body.push(cells(at(index)));
      blocks.push(
        <table key={key}>
          <thead><tr>{head.map((cell, column) => <th key={column}>{inline(cell)}</th>)}</tr></thead>
          <tbody>{body.map((row, number) => <tr key={number}>{row.map((cell, column) => <td key={column}>{inline(cell)}</td>)}</tr>)}</tbody>
        </table>,
      );
      continue;
    }
    if (!line.trim()) {
      index += 1;
      continue;
    }
    const paragraph = [line];
    for (index += 1; index < lines.length; index += 1) {
      const next = at(index);
      if (!next.trim() || next.trim().startsWith('```') || HEADING.test(next) || BULLET.test(next) || NUMBERED.test(next) || ROW.test(next)) break;
      paragraph.push(next);
    }
    blocks.push(<p key={key}>{inline(paragraph.join('\n'))}</p>);
  }
  return <div className="markdown">{blocks}</div>;
}
