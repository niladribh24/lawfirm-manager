import { useEffect, useState, type ComponentType, type FormEvent, type ReactNode } from "react";
import { Link, NavLink, Outlet, useLocation, useNavigate } from "react-router-dom";
import {
  Bot, Briefcase, ChevronRight, HelpCircle, LayoutDashboard, LogOut, Menu, Scale, ScrollText, Search, UserCog, Users, X,
} from "lucide-react";
import { useAuth } from "../auth/AuthContext";
import type { Role } from "../lib/enums";
import { usePageMeta } from "./pageMeta";
import { Badge } from "./ui";

export const PRODUCT = "Legal Case Management System";

const NAV: { to: string; label: string; roles: Role[]; icon: ComponentType<{ className?: string }> }[] = [
  { to: "/", label: "Dashboard", roles: ["admin", "lawyer", "client"], icon: LayoutDashboard },
  { to: "/cases", label: "Cases", roles: ["admin", "lawyer", "client"], icon: Briefcase },
  { to: "/lawyers", label: "Lawyers", roles: ["admin"], icon: Scale },
  { to: "/clients", label: "Clients", roles: ["admin", "lawyer"], icon: Users },
  { to: "/search", label: "Search", roles: ["admin", "lawyer", "client"], icon: Search },
  { to: "/assistant", label: "Assistant", roles: ["admin", "lawyer", "client"], icon: Bot },
  { to: "/users", label: "Users", roles: ["admin"], icon: UserCog },
  { to: "/audit", label: "Audit log", roles: ["admin"], icon: ScrollText },
  { to: "/help", label: "Help", roles: ["admin", "lawyer", "client"], icon: HelpCircle },
];

function ProductMark() {
  return (
    <div className="flex items-center gap-2.5 px-5 py-5">
      <div className="flex h-8 w-8 items-center justify-center rounded-lg bg-brand-600 text-white" aria-hidden>
        <Briefcase className="h-4 w-4" />
      </div>
      <div className="leading-tight">
        <div className="text-sm font-semibold text-slate-900">Case Management</div>
        <div className="text-xs text-slate-600">Legal CMS</div>
      </div>
    </div>
  );
}

function Sidebar({ onNavigate }: { onNavigate?: () => void }) {
  const { user, logout } = useAuth();
  const name = (user?.profile?.full_name ?? user?.profile?.name ?? (user?.role === "admin" ? "Administrator" : user?.username)) as string;
  const initials = name.split(/\s+/).map((w) => w[0]).slice(0, 2).join("").toUpperCase();
  return (
    <div className="flex h-full flex-col border-r border-slate-200 bg-white">
      <ProductMark />
      <nav className="flex-1 space-y-0.5 px-3" aria-label="Main">
        {NAV.filter((n) => user && n.roles.includes(user.role)).map((n) => (
          <NavLink key={n.to} to={n.to} end={n.to === "/"} onClick={onNavigate}
            className={({ isActive }) => `flex items-center gap-3 rounded-lg px-3 py-2 text-sm font-medium transition-colors ${isActive
              ? "bg-brand-50 text-brand-700" : "text-slate-600 hover:bg-slate-100 hover:text-slate-900"}`}>
            {({ isActive }) => (<><n.icon className={`h-[18px] w-[18px] ${isActive ? "text-brand-600" : "text-slate-500"}`} />{n.label}</>)}
          </NavLink>
        ))}
      </nav>
      {user && (
        <div className="m-3 rounded-xl border border-slate-200 p-3">
          <div className="flex items-center gap-3">
            <div className="flex h-9 w-9 shrink-0 items-center justify-center rounded-full bg-slate-100 text-xs font-semibold text-slate-700" aria-hidden>
              {initials}
            </div>
            <div className="min-w-0 flex-1">
              <p className="truncate text-sm font-medium text-slate-900">{name}</p>
              <p className="truncate text-xs text-slate-600">{user.username}</p>
            </div>
            <Badge>{user.role}</Badge>
          </div>
          <button onClick={logout}
            className="mt-3 flex w-full items-center justify-center gap-2 rounded-lg border border-slate-200 py-1.5 text-sm font-medium text-slate-700 hover:bg-slate-50">
            <LogOut className="h-4 w-4" aria-hidden />Sign out
          </button>
        </div>
      )}
    </div>
  );
}

function TopBar({ onMenu }: { onMenu: () => void }) {
  const { title, crumbs } = usePageMeta();
  const nav = useNavigate();
  const [q, setQ] = useState("");
  const submit = (e: FormEvent) => {
    e.preventDefault();
    if (q.trim().length >= 2) { nav(`/search?q=${encodeURIComponent(q.trim())}`); setQ(""); }
  };
  return (
    <header className="sticky top-0 z-30 flex h-14 items-center gap-4 border-b border-slate-200 bg-white/90 px-4 backdrop-blur lg:px-8">
      <button onClick={onMenu} className="rounded-md p-1.5 text-slate-600 hover:bg-slate-100 lg:hidden" aria-label="Open navigation">
        <Menu className="h-5 w-5" />
      </button>
      <nav aria-label="Breadcrumb" className="min-w-0 flex-1">
        <ol className="flex items-center gap-1.5 text-sm">
          {crumbs.map((c, i) => (
            <li key={i} className="flex items-center gap-1.5 text-slate-600">
              {c.to ? <Link to={c.to} className="hover:text-slate-900">{c.label}</Link> : <span>{c.label}</span>}
              <ChevronRight className="h-3.5 w-3.5 text-slate-400" aria-hidden />
            </li>
          ))}
          <li className="truncate font-medium text-slate-900" aria-current="page">{title}</li>
        </ol>
      </nav>
      <form onSubmit={submit} role="search" className="hidden w-72 md:block">
        <label className="relative block">
          <span className="sr-only">Search documents and cases</span>
          <Search className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-slate-500" aria-hidden />
          <input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search documents and cases…"
            className="input h-9 pl-9" />
        </label>
      </form>
    </header>
  );
}

/** App shell. Renders the routed page (<Outlet/>) or explicit children (used by the public /help page). */
export default function Layout({ children }: { children?: ReactNode }) {
  const [open, setOpen] = useState(false);
  const loc = useLocation();
  useEffect(() => setOpen(false), [loc.pathname]);
  return (
    <div className="min-h-screen">
      <aside className="fixed inset-y-0 left-0 z-40 hidden w-64 lg:block"><Sidebar /></aside>
      {open && (
        <div className="fixed inset-0 z-50 lg:hidden" role="dialog" aria-modal="true" aria-label="Navigation">
          <div className="absolute inset-0 bg-slate-900/40" onClick={() => setOpen(false)} />
          <div className="absolute inset-y-0 left-0 w-64">
            <Sidebar onNavigate={() => setOpen(false)} />
            <button onClick={() => setOpen(false)} className="absolute right-2 top-4 rounded-md p-1 text-slate-500 hover:bg-slate-100"
              aria-label="Close navigation"><X className="h-5 w-5" /></button>
          </div>
        </div>
      )}
      <div className="lg:pl-64">
        <TopBar onMenu={() => setOpen(true)} />
        <main className="mx-auto max-w-content px-4 py-6 lg:px-8 lg:py-8">{children ?? <Outlet />}</main>
      </div>
    </div>
  );
}
