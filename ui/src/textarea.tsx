import * as React from "react"

import { cn } from "./utils"

function Textarea({ className, ...props }: React.ComponentProps<"textarea">) {
  return (
    <textarea
      data-slot="textarea"
      className={cn(
        "flex field-sizing-content min-h-20 w-full rounded-[10px] border border-(--hp4-line-strong) bg-(--hp4-surface) px-3 py-2 text-base leading-[1.5] text-(--hp4-ink) transition-[border-color,box-shadow] duration-200 outline-none md:text-sm",
        "placeholder:text-(--hp4-ink-3)",
        "hover:border-(--hp4-ink-3) focus-visible:border-(--hp4-focus) focus-visible:ring-3 focus-visible:ring-(--hp4-focus)/16",
        "disabled:cursor-not-allowed disabled:opacity-50",
        "aria-invalid:border-(--hp4-danger) aria-invalid:focus-visible:border-(--hp4-danger) aria-invalid:focus-visible:ring-(--hp4-danger)/16",
        className
      )}
      {...props}
    />
  )
}

export { Textarea }
