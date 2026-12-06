import type { ElementType, ReactNode } from "react";
import { RoseWindowIcon } from "./icons";

type PanelProps = {
  children: ReactNode;
  className?: string;
  /** Crown the panel with a pointed gothic arch and a rose window. */
  arched?: boolean;
  as?: ElementType;
};

/** A framed slab of stone: the basic container for forms, lists and text. */
export function Panel({ children, className = "", arched = false, as: Tag = "section" }: PanelProps) {
  return (
    <Tag className={`panel ${arched ? "arched" : ""} ${className}`.trim()}>
      {arched && (
        <>
          <svg className="arch" viewBox="0 0 400 120" preserveAspectRatio="none" aria-hidden="true">
            <path className="fill" d="M0 120.5C0 60 110 30 200 0c90 30 200 60 200 120.5z" />
            <path className="edge" d="M0.5 120.5C0.5 60 110 30.5 200 1c90 29.5 199.5 59.5 199.5 119.5" vectorEffect="non-scaling-stroke" />
            <path className="gilt" d="M6 120.5C6 63 113 36 200 9.5c87 26.5 194 53.5 194 111" vectorEffect="non-scaling-stroke" />
          </svg>
          <RoseWindowIcon className="arch-crown" />
        </>
      )}
      {children}
    </Tag>
  );
}
