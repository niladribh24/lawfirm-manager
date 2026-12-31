import { useQuery } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import { AlertTriangle, Briefcase, CalendarCheck2, CalendarClock, CalendarX2, IndianRupee, ReceiptText, Scale } from "lucide-react";
import * as ep from "../api/endpoints";
import { CaseloadChart, RevenueChart } from "../components/charts";
import { Badge, Card, EmptyState, PageHeader, SkeletonCards, SkeletonTable, StatCard, Table } from "../components/ui";
import { ErrorBanner } from "../components/forms";
import { usePage } from "../components/pageMeta";
import { date, money, money0 } from "../lib/format";
import { parseApiError } from "../lib/errors";
import { DeadlineChip } from "./case/InsightsPanel";

export default function DashboardPage() {
  usePage("Dashboard");
  const q = useQuery({ queryKey: ["dashboard"], queryFn: ep.dashboard });
  // RLS scopes these per role: admin all cases, lawyer assigned cases, client own cases
  const urgent = useQuery({ queryKey: ["deadlines", "urgent"], queryFn: () => ep.deadlines({ status: "urgent", size: 20 }) });
  const upcoming = useQuery({ queryKey: ["deadlines", "upcoming"], queryFn: () => ep.deadlines({ status: "upcoming", size: 1 }) });

  if (q.error) return <ErrorBanner error={parseApiError(q.error)} />;
  const d = q.data;
  const scope = d && { admin: "Firm-wide figures", lawyer: "Your assigned cases only", client: "Your matters only" }[d.role];

  return (
    <div className="space-y-6">
      <PageHeader title="Dashboard"
        description={d ? <>{scope} · today is <b className="font-medium text-slate-900">{date(d.today)}</b> (database <code>app_today()</code>)</> : "Loading…"} />

      {!d ? <SkeletonCards /> : (
        <div className={`grid grid-cols-1 gap-4 sm:grid-cols-2 ${d.role === "admin" ? "lg:grid-cols-3 2xl:grid-cols-5" : "xl:grid-cols-4"}`}>
          <StatCard icon={Briefcase} tone="brand" label="Open cases" value={d.totals.open_cases}
            caption={Object.entries(d.cases_by_status).map(([k, v]) => `${k} ${v}`).join(" · ")} />
          {d.totals.active_lawyers != null && (
            <Link to="/lawyers" className="rounded-xl hover:ring-2 hover:ring-brand-200">
              <StatCard icon={Scale} label="Active lawyers" value={d.totals.active_lawyers} caption="Enabled lawyer accounts" />
            </Link>
          )}
          <StatCard icon={CalendarClock} label="Hearings in next 7 days" value={d.totals.hearings_next_7_days} caption="From v_upcoming_hearings" />
          <StatCard icon={AlertTriangle} tone={d.totals.overdue_invoices ? "red" : "slate"} label="Overdue invoices"
            value={d.totals.overdue_invoices} caption={`${money(d.totals.overdue_amount)} outstanding`} />
          <StatCard icon={IndianRupee} label={d.role === "client" ? "Billed to you" : "Revenue billed"} value={money0(d.totals.billed)}
            caption={`${money(d.totals.collected)} collected`} />
        </div>
      )}

      <div className="grid gap-6 xl:grid-cols-2">
        <Card title="Upcoming hearings" description="Next 7 days" flush>
          {!d ? <SkeletonTable rows={4} cols={4} /> : d.upcoming_hearings.length === 0
            ? <div className="p-5"><EmptyState icon={CalendarX2} title="No hearings this week" /></div> : (
              <Table head={["Date", "Case", "Purpose", "Priority"]} maxHeight="22rem">
                {d.upcoming_hearings.map((h) => (
                  <tr key={`${h.case_id}-${h.hearing_no}`}>
                    <td className="td whitespace-nowrap"><div className="font-medium text-slate-900">{date(h.hearing_date)}</div>
                      <div className="text-xs text-slate-600">in {h.days_left} day{h.days_left === 1 ? "" : "s"}</div></td>
                    <td className="td"><Link className="link" to={`/cases/${h.case_id}?tab=hearings`}>{h.court_case_no}</Link>
                      <div className="max-w-[16rem] truncate text-xs text-slate-600">{h.title}</div></td>
                    <td className="td">{h.purpose}<div className="text-xs text-slate-600">{h.judge_name}</div></td>
                    <td className="td"><Badge>{h.priority}</Badge></td>
                  </tr>
                ))}
              </Table>
            )}
        </Card>

        <Card title="Urgent deadlines" flush
          description={<>Found in analysed documents, due within 7 days of today
            {upcoming.data ? <> · {upcoming.data.total} more within 30 days</> : null}</>}>
          {urgent.error ? <div className="p-5"><ErrorBanner error={parseApiError(urgent.error)} /></div>
            : !urgent.data ? <SkeletonTable rows={3} cols={3} /> : urgent.data.items.length === 0
            ? <div className="p-5"><EmptyState icon={CalendarCheck2} title="No urgent deadlines">
                Nothing due in the next 7 days{d ? ` (today is ${date(d.today)})` : ""}.</EmptyState></div> : (
              <Table head={["Deadline", "Case", "Document", d?.role === "lawyer" ? "Client" : "Lead lawyer"]} maxHeight="22rem">
                {urgent.data.items.map((x) => (
                  <tr key={`${x.doc_id}-${x.deadline_date}`}>
                    <td className="td whitespace-nowrap">
                      <DeadlineChip d={{ date: x.deadline_date, days_left: x.days_left, status: x.status, trigger: x.trigger, sentence: x.sentence }} />
                    </td>
                    <td className="td"><Link className="link" to={`/cases/${x.case_id}?tab=documents`}>{x.court_case_no}</Link>
                      <div className="max-w-[14rem] truncate text-xs text-slate-600">{x.case_title}</div></td>
                    <td className="td max-w-[14rem]"><div className="truncate">{x.doc_title}</div>
                      <div className="truncate text-xs text-slate-600" title={x.sentence}>{x.trigger}</div></td>
                    <td className="td max-w-[12rem] truncate">{d?.role === "lawyer" ? x.client_name : x.lead_lawyer_name || "—"}</td>
                  </tr>
                ))}
              </Table>
            )}
        </Card>

        <Card title="Overdue invoices" description="Due date passed and not fully paid" flush>
          {!d ? <SkeletonTable rows={4} cols={4} /> : d.overdue_invoices.length === 0
            ? <div className="p-5"><EmptyState icon={ReceiptText} title="Nothing overdue" /></div> : (
              <Table head={["Invoice", "Client", "Due", "Outstanding"]} numeric={[3]} maxHeight="22rem">
                {d.overdue_invoices.map((i) => (
                  <tr key={i.invoice_id}>
                    <td className="td"><Link className="link" to={`/cases/${i.case_id}?tab=billing`}>#{i.invoice_id}</Link>
                      <div className="text-xs text-slate-600">{i.court_case_no}</div></td>
                    <td className="td max-w-[12rem] truncate">{i.client_name}</td>
                    <td className="td whitespace-nowrap">{date(i.due_date)}<div className="text-xs text-red-700">{i.days_overdue} days overdue</div></td>
                    <td className="td num font-medium text-slate-900">{money(i.outstanding)}</td>
                  </tr>
                ))}
              </Table>
            )}
        </Card>

        {d?.caseload_per_lawyer && (
          <Card title="Caseload per lawyer" description="Active cases, and how many of them as Lead">
            <CaseloadChart data={d.caseload_per_lawyer.filter((l) => l.total_cases > 0).slice(0, 12)
              .map((l) => ({ name: l.lawyer_name, active: l.active_cases, lead: l.active_as_lead }))} />
          </Card>
        )}
        {d?.revenue_by_case_type && (
          <Card title="Revenue by case type" description="Invoiced (incl. GST) vs collected">
            <RevenueChart data={d.revenue_by_case_type.map((r) => ({ type: r.case_type, billed: Number(r.total_billed), collected: Number(r.collected) }))} />
          </Card>
        )}
      </div>
    </div>
  );
}
