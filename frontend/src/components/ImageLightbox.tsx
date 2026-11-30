import { useEffect, useState } from "react";
import "./ImageLightbox.css";

// Click-to-expand viewer for a thumbnail image (report photos, annotated
// or not) -- a plain fixed-position overlay, not the browser Fullscreen
// API, so it works identically on every click with no permission dance.
// Esc or clicking the backdrop closes it.
export function ExpandableImage({ src, alt, className }: { src: string; alt: string; className?: string }) {
  const [open, setOpen] = useState(false);

  useEffect(() => {
    if (!open) return;
    function onKey(e: KeyboardEvent) {
      if (e.key === "Escape") setOpen(false);
    }
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [open]);

  return (
    <>
      <div
        className="lb-trigger"
        onClick={() => setOpen(true)}
        role="button"
        tabIndex={0}
        aria-label="Expand image"
        onKeyDown={(e) => (e.key === "Enter" || e.key === " ") && setOpen(true)}
      >
        <img src={src} alt={alt} className={className} />
        <span className="lb-zoom-badge" aria-hidden="true">
          ⤢
        </span>
      </div>
      {open && (
        <div className="lb-backdrop" onClick={() => setOpen(false)}>
          <button type="button" className="lb-close" aria-label="Close" onClick={() => setOpen(false)}>
            ×
          </button>
          <img src={src} alt={alt} className="lb-full-image" onClick={(e) => e.stopPropagation()} />
        </div>
      )}
    </>
  );
}
