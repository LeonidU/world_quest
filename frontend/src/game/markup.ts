/**
 * Roleplay markup shared by the player and the models (as on janitorai):
 * *text in asterisks* is an action or description, everything else is spoken aloud.
 */

export type Segment = { kind: "act" | "say"; text: string };

/** Split one paragraph into actions and speech. Runs of asterisks (`*`, `**`) toggle;
 * an unclosed asterisk makes the rest an action, so streamed text renders sensibly. */
export function parseLine(line: string): Segment[] {
  const out: Segment[] = [];
  line.split(/\*+/).forEach((part, i) => {
    if (!part.trim()) return;
    const kind = i % 2 === 1 ? "act" : "say";
    const text = out.length === 0 ? part.trimStart() : part;
    const last = out.at(-1);
    if (last && last.kind === kind) last.text += text;
    else out.push({ kind, text });
  });
  if (out.length) out[out.length - 1].text = out[out.length - 1].text.trimEnd();
  return out;
}

/** Paragraphs (one per line) of segments; blank lines are dropped. */
export function parseMarkup(text: string): Segment[][] {
  return text
    .split(/\n/)
    .map(parseLine)
    .filter((p) => p.length > 0);
}

/** Wrap the selection of a textarea in asterisks (or insert a pair with the caret inside). */
export function wrapAction(value: string, start: number, end: number): { value: string; caret: number } {
  const selected = value.slice(start, end).replace(/^\*+|\*+$/g, "").trim();
  if (!selected) {
    return { value: value.slice(0, start) + "**" + value.slice(end), caret: start + 1 };
  }
  const wrapped = `*${selected}*`;
  return { value: value.slice(0, start) + wrapped + value.slice(end), caret: start + wrapped.length };
}

/** A character's line may open with a stage remark: "(выкрикивая) Я пришёл…". */
export function splitRemark(text: string): { remark: string; rest: string } {
  const m = /^\s*\(([^()]{1,160})\)\s*/.exec(text);
  return m ? { remark: m[1].trim(), rest: text.slice(m[0].length) } : { remark: "", rest: text };
}
