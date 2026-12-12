import * as React from "react"
import { CheckIcon } from "lucide-react"
import { Checkbox as CheckboxPrimitive } from "radix-ui"

import { cn } from "./utils"

function Checkbox({
  className,
  ...props
}: React.ComponentProps<typeof CheckboxPrimitive.Root>) {
  return (
    <CheckboxPrimitive.Root
      data-slot="checkbox"
      className={cn(
        "peer size-[18px] shrink-0 rounded-[5px] border border-[color:var(--app-control-line,var(--hp4-rule-strong,var(--hp4-line-strong)))] bg-(--hp4-surface) transition-[border-color,background-color] duration-200 outline-hidden",
        "hover:border-(--hp4-ink-3) focus-visible:outline-2 focus-visible:outline-solid focus-visible:outline-(--hp4-focus) focus-visible:outline-offset-2",
        "disabled:cursor-not-allowed disabled:opacity-50 aria-invalid:border-(--hp4-danger)",
        "data-[state=checked]:border-(--hp4-ink) data-[state=checked]:bg-(--hp4-ink) data-[state=checked]:text-(--hp4-bg)",
        className
      )}
      {...props}
    >
      <CheckboxPrimitive.Indicator
        data-slot="checkbox-indicator"
        className="grid place-content-center text-current transition-none"
      >
        <CheckIcon className="size-3.5" strokeWidth={2.75} />
      </CheckboxPrimitive.Indicator>
    </CheckboxPrimitive.Root>
  )
}

export { Checkbox }
