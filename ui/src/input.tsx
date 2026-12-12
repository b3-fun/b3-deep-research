import * as React from "react"

import { cn } from "./utils"

function Input({ className, type, ...props }: React.ComponentProps<"input">) {
  return (
    <input
      type={type}
      data-slot="input"
      className={cn(
        "h-9 max-md:min-h-11 w-full min-w-0 rounded-[10px] border border-(--hp4-line-strong) bg-(--hp4-surface) px-3 py-1 text-base text-(--hp4-ink) transition-[border-color,box-shadow] duration-200 outline-none md:text-sm",
        "placeholder:text-(--hp4-ink-3) selection:bg-(--hp4-ink) selection:text-(--hp4-bg)",
        "file:inline-flex file:h-7 file:border-0 file:bg-transparent file:text-sm file:font-medium file:text-(--hp4-ink)",
        "hover:border-(--hp4-ink-3) focus-visible:border-(--hp4-focus) focus-visible:ring-3 focus-visible:ring-(--hp4-focus)/16",
        "disabled:pointer-events-none disabled:cursor-not-allowed disabled:opacity-50",
        "aria-invalid:border-(--hp4-danger) aria-invalid:focus-visible:border-(--hp4-danger) aria-invalid:focus-visible:ring-(--hp4-danger)/16",
        className
      )}
      {...props}
    />
  )
}

export { Input }
