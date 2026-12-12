import { AlertDialog } from "radix-ui"
import { createRoot } from "react-dom/client"
import { cn } from "./utils"

interface Notice {
  title: string
  description?: string
  confirmLabel?: string
  cancelLabel?: string
  destructive?: boolean
}

function present(notice: Notice | string, alertOnly: boolean) {
  const { title, description, confirmLabel, cancelLabel, destructive } =
    typeof notice === "string" ? { title: notice } : notice
  const opener = document.activeElement
  const container = opener?.closest("dialog[open]") ?? document.querySelector<HTMLDialogElement>("dialog:modal") ?? document.body
  const host = document.createElement("div")
  container.append(host)
  const root = createRoot(host)
  return new Promise<boolean>(resolve => {
    let accepted = false
    function close() {
      root.unmount()
      host.remove()
      if (opener instanceof HTMLElement && opener.isConnected) opener.focus({ preventScroll: true })
      resolve(accepted)
    }
    root.render(
      <AlertDialog.Root defaultOpen onOpenChange={open => { if (!open) queueMicrotask(close) }}>
        <AlertDialog.Portal container={container}>
          <AlertDialog.Overlay data-slot="alert-dialog-overlay" className="fixed inset-0 z-[2147483002] bg-black/40" />
          <AlertDialog.Content data-slot="alert-dialog-content"
            className="fixed top-1/2 left-1/2 z-[2147483003] max-h-[90dvh] w-[min(400px,calc(100vw-32px))] -translate-x-1/2 -translate-y-1/2 overflow-auto rounded-xl bg-(--app-pbg) p-5 text-(--hp4-ink) shadow-(--hp4-elevation-lg) ring-1 ring-(--hp4-line)">
            <AlertDialog.Title className="m-0 text-base font-semibold tracking-tight">{title}</AlertDialog.Title>
            <AlertDialog.Description className={cn("m-0 mt-2 text-sm leading-relaxed whitespace-pre-line text-(--hp4-ink-2)", !description && "sr-only")}>
              {description || title}
            </AlertDialog.Description>
            <div className="mt-5 flex flex-wrap justify-end gap-2">
              {!alertOnly && <AlertDialog.Cancel type="button" className="b3-btn b3-btn-raised">{cancelLabel || "Cancel"}</AlertDialog.Cancel>}
              <AlertDialog.Action type="button" data-slot="alert-dialog-action"
                className={cn("b3-btn", destructive ? "b3-btn-danger" : "b3-btn-brand")}
                onClick={() => { accepted = true }}>{confirmLabel || (alertOnly ? "OK" : "Confirm")}</AlertDialog.Action>
            </div>
          </AlertDialog.Content>
        </AlertDialog.Portal>
      </AlertDialog.Root>
    )
  })
}

// Serialize requests so a second notice never steals the first dialog's focus.
let pending = Promise.resolve(false)
export function confirm(notice: Notice | string) {
  return pending = pending.then(() => present(notice, false))
}
export function alert(notice: Notice | string) {
  return pending = pending.then(() => present(notice, true))
}
