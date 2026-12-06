import { LancetIcon } from "./icons";

export function Brand({ size = "sm" }: { size?: "sm" | "lg" }) {
  return (
    <span className={`brand brand-${size}`}>
      <LancetIcon />
      World Quest
    </span>
  );
}
