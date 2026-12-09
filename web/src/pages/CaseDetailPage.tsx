import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { Link, useParams, useSearchParams } from "react-router-dom";
import { AxiosError } from "axios";
import { Bot, Building2, FileQuestion, Gavel, User, UserCheck } from "lucide-react";
import * as ep from "../api/endpoints";
import { useAuth } from "../auth/AuthContext";
import { Badge, EmptyState, Tabs } from "../components/ui";
import { ErrorBanner } from "../components/forms";
import { usePage } from "../components/pageMeta";
import { parseApiError } from "../lib/errors";
import { date } from "../lib/format";
import OverviewTab from "./case/OverviewTab";
import HearingsTab from "./case/HearingsTab";
import DocumentsTab from "./case/DocumentsTab";
import NotesTab from "./case/NotesTab";
import BillingTab from "./case/BillingTab";

type TabId = "overview" | "hearings" | "documents" | "notes" | "billing";

export default function CaseDetailPage() {
  const caseId = Number(useParams().caseId);
  const { can } = useAuth();
  const [sp, setSp] = useSearchParams();
  const [tab, setTabState] = useState<TabId>((sp.get("tab") as TabId) ?? "overview");
  const setTab = (t: TabId) => { setTabState(t); setSp({ tab: t }, { replace: true }); };
  const q = useQuery({ queryKey: ["case", caseId], queryFn: () => ep.getCase(caseId), enabled: Number.isFinite(caseId) });
  usePage(q.data?.court_case_no ?? `Case #${caseId}`, [{ label: "Cases", to: "/cases" }]);

  if (q.isLoading) {
    return <div className="space-y-4"><div className="card h-40 animate-pulse" /><div className="card h-80 animate-pulse" /></div>;
  }
  if (q.error) {
    const notFound = q.error instanceof AxiosError && q.error.response?.status === 404;
    return (
      <div className="mx-auto mt-10 max-w-lg">
        {notFound ? (
          <EmptyState icon={FileQuestion} title="Case not found" action={<Link to="/cases" className="link">Back to cases</Link>}>
            Case #{caseId} does not exist <b>or you are not allowed to see it</b>. PostgreSQL Row-Level Security hides cases you are
            not assigned to, so the API cannot tell the two apart and answers 404.
          </EmptyState>
        ) : <ErrorBanner error={parseApiError(q.error)} />}
      </div>
    );
  }
  const c = q.data!;
  const tabs: { id: TabId; label: string }[] = [
    { id: "overview", label: "Overview" },
    { id: "hearings", label: `Hearings (${c.hearings.length})` },
    { id: "documents", label: `Documents (${c.documents.length})` },
    ...(can("admin", "lawyer") ? [{ id: "notes" as TabId, label: `Notes (${c.notes?.length ?? 0})` }] : []),
    { id: "billing", label: `Billing (${c.invoices.length})` },
  ];
  const facts = [
    { icon: User, label: "Client", value: c.client_name },
    { icon: Building2, label: "Court", value: c.court_name },
    { icon: UserCheck, label: "Lead lawyer", value: c.lead_lawyer_name ?? "Not assigned" },
    { icon: Gavel, label: "Filed", value: `${date(c.filing_date)} · ${c.duration_days} days${c.closing_date ? ` · closed ${date(c.closing_date)}` : ""}` },
  ];

  return (
    <div className="space-y-6">
      <section className="card p-6">
        <div className="flex flex-wrap items-center gap-2">
          <span className="font-mono text-sm text-slate-600">{c.court_case_no}</span>
          <Badge>{c.status}</Badge><Badge>{c.priority}</Badge><Badge>{c.case_type}</Badge>
          <Link to={`/assistant?case=${c.case_id}`} className="ml-auto inline-flex items-center gap-1.5 rounded-lg border border-slate-200 px-2.5 py-1 text-xs font-medium text-slate-700 hover:bg-slate-50">
            <Bot className="h-3.5 w-3.5" aria-hidden /> Ask assistant</Link>
        </div>
        <h1 className="mt-2 page-title">{c.title}</h1>
        <dl className="mt-5 grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
          {facts.map((f) => (
            <div key={f.label} className="flex gap-3">
              <f.icon className="mt-0.5 h-4 w-4 shrink-0 text-slate-500" aria-hidden />
              <div className="min-w-0"><dt className="text-xs font-medium uppercase tracking-wide text-slate-600">{f.label}</dt>
                <dd className="truncate text-sm text-slate-900" title={String(f.value)}>{f.value}</dd></div>
            </div>
          ))}
        </dl>
      </section>
      <Tabs tabs={tabs} active={tab} onChange={setTab} />
      {tab === "overview" && <OverviewTab c={c} />}
      {tab === "hearings" && <HearingsTab c={c} />}
      {tab === "documents" && <DocumentsTab c={c} />}
      {tab === "notes" && can("admin", "lawyer") && <NotesTab c={c} />}
      {tab === "billing" && <BillingTab c={c} />}
    </div>
  );
}
