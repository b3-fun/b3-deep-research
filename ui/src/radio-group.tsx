import type { ComponentProps } from "react"
import { RadioGroup as Primitive } from "radix-ui"
import { cn } from "./utils"

export function RadioGroup({ className, ...props }: ComponentProps<typeof Primitive.Root>) {
  return <Primitive.Root data-slot="radio-group" className={cn("flex items-center gap-1", className)} {...props} />
}

// Segmented treatment for short, mutually exclusive mode names.
export function RadioGroupItem({ className, ...props }: ComponentProps<typeof Primitive.Item>) {
  return <Primitive.Item data-slot="radio-group-item" className={cn(
    "inline-flex min-h-8 flex-1 items-center justify-center rounded-md border-0 bg-transparent px-3 text-sm font-medium text-(--hp4-ink-2)",
    "hover:text-(--hp4-ink) data-[state=checked]:bg-(--app-pbg) data-[state=checked]:text-(--hp4-ink) data-[state=checked]:shadow-(--app-raised)",
    className
  )} {...props} />
}
