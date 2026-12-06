/** Small inline SVG ornaments. They inherit colour from `currentColor`. */

export function LancetIcon(props: { className?: string }) {
  return (
    <svg viewBox="0 0 16 24" aria-hidden="true" className={props.className}>
      <path
        d="M1.5 23.5V10.5C1.5 5.8 5 2.4 8 0.8c3 1.6 6.5 5 6.5 9.7v13z"
        fill="none"
        stroke="currentColor"
        strokeWidth="1.3"
      />
      <path d="M8 6.5v17M4.5 14h7" stroke="currentColor" strokeWidth="1" />
      <circle cx="8" cy="9.5" r="1.6" fill="currentColor" />
    </svg>
  );
}

/** Rose window: a ring of six petals around a quatrefoil. */
export function RoseWindowIcon(props: { className?: string }) {
  const petals = Array.from({ length: 6 }, (_, i) => {
    const a = (i * Math.PI) / 3;
    return { cx: 20 + Math.cos(a) * 10, cy: 20 + Math.sin(a) * 10 };
  });
  return (
    <svg viewBox="0 0 40 40" aria-hidden="true" className={props.className}>
      <circle cx="20" cy="20" r="18.5" fill="none" stroke="currentColor" strokeWidth="1.3" />
      {petals.map((p, i) => (
        <circle key={i} cx={p.cx} cy={p.cy} r="5.5" fill="none" stroke="currentColor" strokeWidth="1" />
      ))}
      <circle cx="20" cy="20" r="3" fill="currentColor" />
    </svg>
  );
}
