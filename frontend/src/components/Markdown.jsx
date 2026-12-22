import React from "react";

import { safeUrl } from "../features/aiReviewTools.js";

/**
 * A small, safe Markdown preview: headings, lists, quotes, code, bold, italics
 * and links. It builds React elements and never HTML, so markup in the text
 * is shown as text. Images are shown as their description.
 */
export const Markdown = ({ text }) => <div className="md">{blocks(text || "")}</div>;

function blocks(text) {
  const lines = text.replace(/\r\n?/g, "\n").split("\n");
  const out = [];
  let i = 0;
  const take = (test) => {
    const taken = [];
    while (i < lines.length && test(lines[i])) taken.push(lines[i++]);
    return taken;
  };
  while (i < lines.length) {
    const line = lines[i];
    const key = i;
    const fence = /^\s*(`{3,}|~{3,})/.exec(line);
    if (fence) {
      i += 1;
      const code = take((l) => !l.trim().startsWith(fence[1]));
      i += 1;
      out.push(<pre key={key}><code>{code.join("\n")}</code></pre>);
      continue;
    }
    const heading = /^(#{1,6})\s+(.*)$/.exec(line);
    if (heading) {
      i += 1;
      // The page has its own h1 and h2.
      const Tag = `h${Math.min(6, heading[1].length + 2)}`;
      out.push(<Tag key={key}>{inline(heading[2])}</Tag>);
    } else if (/^\s*([-*+]|\d+[.)])\s+/.test(line)) {
      const ordered = /^\s*\d/.test(line);
      const Tag = ordered ? "ol" : "ul";
      const items = take((l) => /^\s*([-*+]|\d+[.)])\s+/.test(l) && /^\s*\d/.test(l) === ordered);
      out.push(<Tag key={key}>{items.map((item, n) => <li key={n}>{listItem(item)}</li>)}</Tag>);
    } else if (/^\s*>/.test(line)) {
      const quote = take((l) => /^\s*>/.test(l)).map((l) => l.replace(/^\s*>\s?/, ""));
      out.push(<blockquote key={key}>{blocks(quote.join("\n"))}</blockquote>);
    } else if (/^\s*([-*_])(\s*\1){2,}\s*$/.test(line)) {
      i += 1;
      out.push(<hr key={key} />);
    } else if (!line.trim()) {
      i += 1;
    } else {
      const words = [lines[i++]];
      words.push(...take((l) => l.trim() && !/^(#{1,6}\s|\s*(>|`{3}|~{3}|[-*+]\s|\d+[.)]\s))/.test(l)));
      out.push(<p key={key}>{inline(words.join("\n"))}</p>);
    }
  }
  return out;
}

function listItem(line) {
  const text = line.replace(/^\s*([-*+]|\d+[.)])\s+/, "");
  const task = /^\[([ xX])\]\s+(.*)$/.exec(text);
  if (!task) return inline(text);
  return <>{task[1] === " " ? "☐ " : "☑ "}{inline(task[2])}</>;
}

const INLINE =
  /(`+)([\s\S]+?)\1|!\[([^\]]*)\]\([^)\s]*\)|\[([^\]]+)\]\(([^)\s]+)\)|\*\*([\s\S]+?)\*\*|\*([^*\n]+)\*/g;

function inline(text) {
  const plain = text.replaceAll("&lt;", "<");
  const out = [];
  let last = 0;
  for (const m of plain.matchAll(INLINE)) {
    if (m.index > last) out.push(plain.slice(last, m.index));
    last = m.index + m[0].length;
    const key = m.index;
    if (m[1]) out.push(<code key={key}>{m[2]}</code>);
    else if (m[3] !== undefined) out.push(m[3]);
    else if (m[4]) {
      const url = safeUrl(m[5]);
      out.push(url
        ? <a key={key} href={url} target="_blank" rel="noopener noreferrer">{m[4]}</a>
        : m[4]);
    } else if (m[6]) out.push(<strong key={key}>{inline(m[6])}</strong>);
    else out.push(<em key={key}>{m[7]}</em>);
  }
  if (last < plain.length) out.push(plain.slice(last));
  return out;
}
