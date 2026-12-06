/** A gilt horizontal rule with a glyph in the middle, used to separate sections. */
export function Ornament({ glyph = "✠" }: { glyph?: string }) {
  return (
    <div className="ornament" role="separator">
      <span aria-hidden="true">{glyph}</span>
    </div>
  );
}
