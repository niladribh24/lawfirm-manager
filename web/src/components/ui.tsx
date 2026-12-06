import { useEffect, useId, type ButtonHTMLAttributes, type ComponentType, type ReactNode } from "react";
import { ChevronLeft, ChevronRight, Inbox, Loader2, X } from "lucide-react";

/* ------------------------------------------------------------------ buttons */
type Variant = "primary" | "secondary" | "danger" | "ghost";
const VARIANTS: Record<Variant, string> = {
  primary: "bg-brand-600 text-white shadow-sm hover:bg-brand-700 disabled:bg-brand-300",
  secondary: "border border-slate-300 bg-white text-slate-700 shadow-sm hover:bg-slate-50 disabled:text-slate-500",
  danger: "bg-red-600 text-white shadow-sm hover:bg-red-700 disabled:bg-red-300",
  ghost: "text-slate-600 hover:bg-slate-100 hover:text-slate-900",
};
export function Button({ variant = "primary", busy, icon: Icon, size = "md", className = "", children, ...rest }:
  ButtonHTMLAttributes<HTMLButtonElement> & { variant?: Variant; busy?: boolean; size?: "sm" | "md";
    icon?: ComponentType<{ className?: string }> }) {
  const sz = size === "sm" ? "h-8 px-2.5 text-xs" : "h-9 px-3.5 text-sm";
  return (
    <button className={`inline-flex items-center justify-center gap-2 rounded-lg font-medium transition-colors
                        disabled:cursor-not-allowed ${sz} ${VARIANTS[variant]} ${className}`}
      disabled={busy || rest.disabled} {...rest}>
      {busy ? <Loader2 className="h-4 w-4 animate-spin" aria-hidden /> : Icon ? <Icon className="h-4 w-4" aria-hidden /> : null}
      {children}
    </button>
  );
}

export function Spinner({ label = "Loading…" }: { label?: string }) {
  return <div className="flex items-center gap-2 text-slate-600"><Loader2 className="h-4 w-4 animate-spin" aria-hidden />{label}</div>;
}

/* ------------------------------------------------------------------ badges (semantic colours only) */
const GREEN = "bg-emerald-50 text-emerald-700 ring-emerald-600/20";
const AMBER = "bg-amber-50 text-amber-800 ring-amber-600/20";
const RED = "bg-red-50 text-red-700 ring-red-600/20";
const BLUE = "bg-sky-50 text-sky-700 ring-sky-600/20";
const SLATE = "bg-slate-100 text-slate-700 ring-slate-500/20";
const TONES: Record<string, string> = {
  Paid: GREEN, Closed: GREEN, Done: GREEN, Active: GREEN, Decreed: GREEN, Acquitted: GREEN,
  Adjourned: AMBER, "Partially Paid": AMBER, Pending: AMBER, Scheduled: AMBER, "Order Reserved": AMBER,
  Overdue: RED, Urgent: RED, Disabled: RED, Dismissed: RED, Convicted: RED, Failed: RED,
  Open: BLUE, "In Progress": BLUE, "Interim Relief Granted": BLUE, Processing: BLUE,
};
export function Badge({ children, tone }: { children: ReactNode; tone?: string }) {
  const cls = TONES[tone ?? String(children)] ?? SLATE;
  return (
    <span className={`inline-flex items-center whitespace-nowrap rounded-md px-2 py-0.5 text-xs font-medium ring-1 ring-inset ${cls}`}>
      {children}
    </span>
  );
}

/* ------------------------------------------------------------------ surfaces */
export function Card({ title, description, actions, children, className = "", flush }:
  { title?: ReactNode; description?: ReactNode; actions?: ReactNode; children: ReactNode; className?: string; flush?: boolean }) {
  return (
    <section className={`card ${className}`}>
      {(title || actions) && (
        <header className="flex flex-wrap items-start justify-between gap-3 border-b border-slate-200 px-5 py-4">
          <div>
            {title && <h2 className="section-title">{title}</h2>}
            {description && <p className="mt-0.5 text-sm text-slate-600">{description}</p>}
          </div>
          {actions && <div className="flex items-center gap-2">{actions}</div>}
        </header>
      )}
      <div className={flush ? "" : "p-5"}>{children}</div>
    </section>
  );
}

export function PageHeader({ title, description, actions }: { title: ReactNode; description?: ReactNode; actions?: ReactNode }) {
  return (
    <div className="mb-6 flex flex-wrap items-end justify-between gap-4">
      <div>
        <h1 className="page-title">{title}</h1>
        {description && <p className="page-subtitle">{description}</p>}
      </div>
      {actions && <div className="flex flex-wrap items-center gap-2">{actions}</div>}
    </div>
  );
}

export function StatCard({ label, value, caption, icon: Icon, tone = "slate" }:
  { label: string; value: ReactNode; caption?: ReactNode; icon: ComponentType<{ className?: string }>;
    tone?: "slate" | "brand" | "red" | "amber" }) {
  const iconTone = { slate: "bg-slate-100 text-slate-700", brand: "bg-brand-50 text-brand-600",
    red: "bg-red-50 text-red-600", amber: "bg-amber-50 text-amber-700" }[tone];
  return (
    <div className="card flex items-start gap-4 p-5">
      <div className={`flex h-10 w-10 shrink-0 items-center justify-center rounded-lg ${iconTone}`}><Icon className="h-5 w-5" /></div>
      <div className="min-w-0">
        <p className="text-sm font-medium text-slate-600">{label}</p>
        <p className="mt-1 text-2xl font-semibold tracking-tight text-slate-900 tabular-nums">{value}</p>
        {caption && <p className="mt-1 truncate text-xs text-slate-600">{caption}</p>}
      </div>
    </div>
  );
}

export function EmptyState({ icon: Icon = Inbox, title, children, action }:
  { icon?: ComponentType<{ className?: string }>; title: string; children?: ReactNode; action?: ReactNode }) {
  return (
    <div className="flex flex-col items-center justify-center rounded-xl border border-dashed border-slate-300 px-6 py-10 text-center">
      <div className="flex h-11 w-11 items-center justify-center rounded-full bg-slate-100"><Icon className="h-5 w-5 text-slate-600" /></div>
      <p className="mt-3 font-medium text-slate-900">{title}</p>
      {children && <p className="mt-1 max-w-sm text-sm text-slate-600">{children}</p>}
      {action && <div className="mt-4">{action}</div>}
    </div>
  );
}

export function Notice({ tone = "info", children }: { tone?: "success" | "info" | "warning"; children: ReactNode }) {
  const cls = { success: "border-emerald-200 bg-emerald-50 text-emerald-800", info: "border-sky-200 bg-sky-50 text-sky-900",
    warning: "border-amber-200 bg-amber-50 text-amber-900" }[tone];
  return <div className={`rounded-lg border px-3 py-2 text-sm ${cls}`}>{children}</div>;
}

/* ------------------------------------------------------------------ skeletons */
export function SkeletonTable({ rows = 6, cols = 5 }: { rows?: number; cols?: number }) {
  return (
    <div className="space-y-3 p-5" aria-busy="true" aria-label="Loading">
      <div className="skeleton h-4 w-1/3" />
      {Array.from({ length: rows }).map((_, r) => (
        <div key={r} className="grid gap-4" style={{ gridTemplateColumns: `repeat(${cols}, minmax(0, 1fr))` }}>
          {Array.from({ length: cols }).map((__, c) => <div key={c} className="skeleton h-4" />)}
        </div>
      ))}
    </div>
  );
}

export function SkeletonCards({ n = 4 }: { n?: number }) {
  return (
    <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 xl:grid-cols-4" aria-busy="true">
      {Array.from({ length: n }).map((_, i) => (
        <div key={i} className="card flex gap-4 p-5"><div className="skeleton h-10 w-10" />
          <div className="flex-1 space-y-2"><div className="skeleton h-3 w-24" /><div className="skeleton h-6 w-16" /></div></div>
      ))}
    </div>
  );
}

/* ------------------------------------------------------------------ tables */
export function Table({ head, children, maxHeight, numeric = [] }:
  { head: ReactNode[]; children: ReactNode; maxHeight?: string; numeric?: number[] }) {
  return (
    <div className="overflow-auto" style={maxHeight ? { maxHeight } : undefined}>
      <table className="min-w-full divide-y divide-slate-200">
        <thead><tr>{head.map((h, i) => <th key={i} scope="col" className={`th ${numeric.includes(i) ? "text-right" : ""}`}>{h}</th>)}</tr></thead>
        <tbody className="divide-y divide-slate-100 bg-white [&>tr:hover]:bg-slate-50">{children}</tbody>
      </table>
    </div>
  );
}

export function Pagination({ page, size, total, onPage }: { page: number; size: number; total: number; onPage: (p: number) => void }) {
  const pages = Math.max(1, Math.ceil(total / size));
  return (
    <div className="flex items-center justify-between border-t border-slate-200 px-5 py-3 text-sm text-slate-600">
      <span>{total === 0 ? "No results" : <>Showing <b className="font-medium text-slate-900">{(page - 1) * size + 1}–{Math.min(page * size, total)}</b> of <b className="font-medium text-slate-900">{total}</b></>}</span>
      <div className="flex items-center gap-2">
        <Button variant="secondary" size="sm" icon={ChevronLeft} disabled={page <= 1} onClick={() => onPage(page - 1)}>Previous</Button>
        <span className="tabular-nums">{page} / {pages}</span>
        <Button variant="secondary" size="sm" disabled={page >= pages} onClick={() => onPage(page + 1)}>Next<ChevronRight className="h-4 w-4" /></Button>
      </div>
    </div>
  );
}

export function Tabs<T extends string>({ tabs, active, onChange }: { tabs: { id: T; label: string }[]; active: T; onChange: (t: T) => void }) {
  return (
    <div role="tablist" className="flex gap-1 overflow-x-auto border-b border-slate-200">
      {tabs.map((t) => (
        <button key={t.id} role="tab" aria-selected={active === t.id} onClick={() => onChange(t.id)}
          className={`-mb-px whitespace-nowrap border-b-2 px-4 py-2.5 text-sm font-medium transition-colors ${active === t.id
            ? "border-brand-600 text-brand-700" : "border-transparent text-slate-600 hover:border-slate-300 hover:text-slate-900"}`}>
          {t.label}
        </button>
      ))}
    </div>
  );
}

/* ------------------------------------------------------------------ overlays */
function useEscape(open: boolean, onClose: () => void) {
  useEffect(() => {
    if (!open) return;
    const esc = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", esc);
    return () => window.removeEventListener("keydown", esc);
  }, [open, onClose]);
}

export function Modal({ title, description, open, onClose, children, wide }:
  { title: string; description?: ReactNode; open: boolean; onClose: () => void; children: ReactNode; wide?: boolean }) {
  useEscape(open, onClose);
  const id = useId();
  if (!open) return null;
  return (
    <div className="fixed inset-0 z-50 flex items-start justify-center overflow-y-auto bg-slate-900/40 p-4 pt-[8vh]" onMouseDown={onClose}>
      <div role="dialog" aria-modal="true" aria-labelledby={id}
        className={`card w-full shadow-panel ${wide ? "max-w-3xl" : "max-w-lg"}`} onMouseDown={(e) => e.stopPropagation()}>
        <header className="flex items-start justify-between gap-4 border-b border-slate-200 px-6 py-4">
          <div>
            <h2 id={id} className="section-title">{title}</h2>
            {description && <p className="mt-0.5 text-sm text-slate-600">{description}</p>}
          </div>
          <button onClick={onClose} className="rounded-md p-1 text-slate-500 hover:bg-slate-100" aria-label="Close"><X className="h-5 w-5" /></button>
        </header>
        <div className="px-6 py-5">{children}</div>
      </div>
    </div>
  );
}

export function SlideOver({ title, description, open, onClose, children, wide }:
  { title: ReactNode; description?: ReactNode; open: boolean; onClose: () => void; children: ReactNode; wide?: boolean }) {
  useEscape(open, onClose);
  const id = useId();
  if (!open) return null;
  return (
    <div className="fixed inset-0 z-50 flex justify-end bg-slate-900/30" onMouseDown={onClose}>
      <aside role="dialog" aria-modal="true" aria-labelledby={id} onMouseDown={(e) => e.stopPropagation()}
        className={`flex h-full w-full flex-col border-l border-slate-200 bg-white shadow-panel ${wide ? "max-w-3xl" : "max-w-xl"}`}>
        <header className="flex items-start justify-between gap-4 border-b border-slate-200 px-6 py-4">
          <div className="min-w-0">
            <h2 id={id} className="section-title truncate">{title}</h2>
            {description && <p className="mt-0.5 text-sm text-slate-600">{description}</p>}
          </div>
          <button onClick={onClose} className="rounded-md p-1 text-slate-500 hover:bg-slate-100" aria-label="Close"><X className="h-5 w-5" /></button>
        </header>
        <div className="flex-1 overflow-y-auto px-6 py-5">{children}</div>
      </aside>
    </div>
  );
}

/* ------------------------------------------------------------------ description list */
export function DL({ items }: { items: [ReactNode, ReactNode][] }) {
  return (
    <dl className="grid grid-cols-[auto_1fr] gap-x-6 gap-y-2 text-sm">
      {items.map(([k, v], i) => (
        <div key={i} className="contents"><dt className="text-slate-600">{k}</dt><dd className="text-slate-900">{v}</dd></div>
      ))}
    </dl>
  );
}
