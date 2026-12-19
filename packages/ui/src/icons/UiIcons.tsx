import { ICON_VIEW_BOX, iconStrokeProps } from "./iconProps";

interface UiIconProps {
  className?: string;
}

/** Lucide arrow-up — send a message to the assistant. */
export function IconArrowUp({ className }: UiIconProps = {}) {
  return (
    <svg
      className={className}
      viewBox={ICON_VIEW_BOX}
      aria-hidden="true"
      {...iconStrokeProps}
    >
      <path d="m5 12 7-7 7 7" />
      <path d="M12 19V5" />
    </svg>
  );
}
