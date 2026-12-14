import { createRoot } from "react-dom/client"
import { useState } from "react"
import { Dialog } from "radix-ui"
import { ArrowRight, ArrowUpRight, CircleHelp, LayoutGrid, X } from "lucide-react"
import { guide } from "./demo"
import { cn } from "./utils"

const repo = "https://github.com/b3-fun/" + guide.repo
const storageKey = "b3iq:guide:" + guide.repo
const external = { target: "_blank", rel: "noopener noreferrer" }

function firstVisit() {
  try { return localStorage.getItem(storageKey) !== "dismissed" }
  catch { return true }
}

function Guide() {
  const [open, setOpen] = useState(firstVisit)
  function change(next: boolean) {
    setOpen(next)
    if (!next) {
      try { localStorage.setItem(storageKey, "dismissed") }
      catch { /* The dialog still closes when storage is blocked. */ }
    }
  }
  return (
    <Dialog.Root open={open} onOpenChange={change}>
      <Dialog.Trigger type="button" title="How this demo works" aria-label="Demo guide"
        className="b3-btn b3-btn-raised b3-guide-toggle" data-size="sm">
        <CircleHelp aria-hidden="true" /><span>Guide</span>
      </Dialog.Trigger>
      <Dialog.Portal>
        <Dialog.Overlay className="b3-guide-overlay fixed inset-0 z-[2147483000]" />
        <Dialog.Content data-slot="demo-guide" className="b3-guide fixed z-[2147483001] overflow-y-auto"
          onOpenAutoFocus={event => {
            event.preventDefault()
            document.getElementById("b3-guide-title")?.focus({preventScroll:true})
          }}
          onKeyDown={event => event.stopPropagation()}>
          <div className="b3-guide-body">
            <div className="b3-guide-meta">
              <a {...external} href="https://b3iq.org/" aria-label="B3IQ home">
                <svg className="b3-guide-logo" viewBox="91 66 671 150" aria-hidden="true" fill="currentColor">
                  <path d="M340.85 126.832H348.265C355.751 126.832 361.26 126.196 364.791 124.925C368.464 123.654 370.3 120.193 370.3 114.543C370.3 108.046 369.029 103.808 366.486 101.831C363.944 99.7122 358.364 98.6528 349.748 98.6528H347.841L326.435 98.0172L308.206 98.6528C301.991 98.6528 297.259 99.7828 294.01 102.043C290.903 104.162 289.349 108.187 289.349 114.119V117.933H249.517C249.517 100.983 252.201 89.2598 257.568 82.7624C263.077 76.265 271.622 72.522 283.205 71.5332C294.928 70.4032 301.363 69.7676 306.73 69.6264C312.239 69.3439 319.302 69.2026 327.918 69.2026H333.638L364.367 69.8382C380.47 69.8382 392.123 72.5926 399.326 78.1013C406.671 83.4687 410.344 93.921 410.344 109.458C410.344 113.978 410.061 117.792 409.496 120.899C408.931 124.007 407.66 127.044 405.682 130.01C403.846 132.835 400.315 135.165 395.089 137.002C388.874 138.697 384.495 139.897 381.953 140.603C394.241 142.016 402.646 144.841 407.166 149.078C411.686 153.175 413.945 161.296 413.945 173.444C413.945 185.873 410.414 195.408 403.352 202.046C396.431 208.544 381.529 211.792 358.647 211.792H327.282L302.273 211.581C283.629 211.581 269.998 209.038 261.382 203.953C252.907 198.727 248.67 187.357 248.67 169.842L249.093 162.214H287.866C287.866 169.701 289.137 174.997 291.68 178.105C294.222 181.071 299.166 182.554 306.511 182.554L328.977 182.766H350.596L355.469 182.978C360.978 182.978 365.356 182.06 368.605 180.224C371.995 178.387 373.69 174.785 373.69 169.418C373.69 163.486 372.348 159.46 369.664 157.341C366.981 155.081 362.602 153.951 356.528 153.951L346.146 154.163H314.358V126.832H340.85Z" />
                  <path d="M95.5195 70.0996H212.04C228.294 70.0996 237.159 71.5772 244.548 75.1657C255.946 81.0762 260.59 90.5751 260.59 108.518C260.59 126.46 254.258 136.381 240.959 138.914C254.258 142.397 260.379 152.846 260.379 173.322C260.379 193.797 255.735 200.13 244.548 206.04C238.004 209.418 228.294 210.895 212.04 210.895H95.5195V70.0996ZM198.741 126.249C206.974 126.249 209.929 125.827 212.673 124.56C216.051 122.66 218.162 118.861 218.162 114.006C218.162 109.151 215.417 104.085 210.773 102.396C208.029 101.552 205.918 101.341 197.686 101.341H137.315V126.249H198.741ZM198.741 179.443C206.974 179.443 209.929 179.021 212.673 177.754C216.051 175.855 218.162 172.055 218.162 167.2C218.162 162.345 215.417 157.279 210.773 155.59C208.029 154.746 205.918 154.535 197.686 154.535H137.315V179.443H198.741Z" />
                  <path d="M752.637 183.037C754.944 174.44 755.573 164.899 755.573 140.155C755.573 102.306 753.476 91.4023 744.354 81.8613C733.555 70.6428 723.49 68.9653 667.083 68.9653C610.676 68.9653 600.611 70.6428 589.812 81.8613C580.691 91.4023 578.594 102.306 578.594 140.155C578.594 178.005 580.691 189.118 589.812 198.659C600.611 209.878 610.676 211.555 667.083 211.555C723.49 211.555 733.555 209.982 744.564 198.449L755.887 205.893L765.324 191.425L752.637 183.142V183.037ZM604.805 186.812C599.353 181.15 597.885 171.504 597.885 140.365C597.885 109.226 599.353 99.3705 604.805 93.604C610.991 86.8939 621.476 85.5309 667.083 85.5309C712.691 85.5309 723.28 86.8939 729.466 93.7088C734.918 99.3705 736.386 109.331 736.386 140.051C736.386 170.77 735.967 164.689 735.128 171.924L681.657 137.429L672.221 152.003L728.208 188.07C720.764 194.465 713.32 195.094 665.615 195.094C617.911 195.094 611.306 193.941 604.7 186.916L604.805 186.812Z" />
                  <path d="M505.769 70.1001H486.771V210.896H505.769V70.1001Z" />
                  <path d="M578.594 210.895V191.897H413.945V210.895H578.594Z" />
                  <path d="M578.594 89.098V70.1001H413.945V89.098H578.594Z" />
                </svg>
              </a>
              <span>Demo guide</span>
              <Dialog.Close className="b3-btn b3-btn-ghost" data-icon="" data-size="sm" aria-label="Close guide" type="button">
                <X aria-hidden="true" />
              </Dialog.Close>
            </div>
            <Dialog.Title tabIndex={-1} id="b3-guide-title">{guide.title}</Dialog.Title>
            <Dialog.Description className="b3-guide-summary">{guide.summary}</Dialog.Description>
            <ol>
              {guide.steps.map(({icon: Icon, title, text}, i) =>
                <li key={title}>
                  <div aria-hidden="true" className={cn("b3-guide-step", i === guide.steps.length - 1 && "b3-guide-finish")}>
                    <Icon size={17} strokeWidth={1.8} />
                  </div>
                  <div><strong>{title}</strong><p>{text}</p></div>
                </li>
              )}
            </ol>
            <div className="b3-guide-actions">
              <Dialog.Close type="button" className="b3-btn b3-btn-brand" data-guide-start="">
                {guide.action}<ArrowRight aria-hidden="true" />
              </Dialog.Close>
              <a {...external} className="b3-btn b3-btn-raised" href={"https://b3iq.org/deploy?repo=" + repo}>
                Deploy on B3IQ <ArrowUpRight aria-hidden="true" />
              </a>
            </div>
          </div>
          <div className="b3-guide-links">
            <a {...external} href={repo}>
              <svg width="16" height="16" viewBox="0 0 24 24" fill="currentColor" aria-hidden="true"><path d="M12 .5a12 12 0 0 0-3.79 23.39c.6.11.82-.26.82-.58v-2.24c-3.34.73-4.04-1.42-4.04-1.42-.55-1.39-1.34-1.76-1.34-1.76-1.09-.75.08-.73.08-.73 1.21.09 1.85 1.24 1.85 1.24 1.07 1.84 2.81 1.31 3.5 1 .11-.77.42-1.3.76-1.6-2.67-.3-5.47-1.33-5.47-5.94 0-1.31.47-2.38 1.24-3.22-.13-.31-.54-1.53.11-3.18 0 0 1.01-.32 3.3 1.23a11.46 11.46 0 0 1 6 0c2.29-1.55 3.3-1.23 3.3-1.23.65 1.65.24 2.87.12 3.18.77.84 1.23 1.91 1.23 3.22 0 4.62-2.81 5.63-5.48 5.93.43.37.81 1.1.81 2.22v3.3c0 .32.22.7.83.58A12 12 0 0 0 12 .5Z"/></svg>
              View on GitHub
            </a>
            <a {...external} href="https://b3iq.org/platform/templates"><LayoutGrid size={15} aria-hidden="true" />All templates</a>
          </div>
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  )
}

// Only on the app shell. Standalone players, embeds and exports stay clean.
const host = document.querySelector("[data-demo-guide]")
if (host) createRoot(host).render(<Guide />)
