import { parseMarkup } from "./markup";

/** Text with actions and speech set apart: actions italic, speech upright. */
export function RichText({ text }: { text: string }) {
  return parseMarkup(text).map((segments, i) => (
    <p key={i}>
      {segments.map((s, j) =>
        s.kind === "act" ? (
          <i key={j} className="act">{s.text}</i>
        ) : (
          <span key={j} className="say">{s.text}</span>
        ),
      )}
    </p>
  ));
}
