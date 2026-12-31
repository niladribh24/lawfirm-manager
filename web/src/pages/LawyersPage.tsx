import { useEffect, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { Link, useParams, useSearchParams } from "react-router-dom";
import { Briefcase, CalendarClock, Search, Trophy } from "lucide-react";
import * as ep from "../api/endpoints";
import { ErrorBanner } from "../components/forms";
import { usePage } from "../components/pageMeta";
import { Badge, Card, EmptyState, PageHeader, Pagination, SkeletonTable, StatCard, Table, Tabs } from "../components/ui";
import { parseApiError } from "../lib/errors";

const SIZE = 20;
const SUCCESS_DEFINITION = "Successes count closed cases whose final outcome was Decreed or Acquitted.";
const CASE_VIEWS = [
  { id: "current", label: "Current cases" },
  { id: "all", label: "All cases" },
] as const;
type CaseView = (typeof CASE_VIEWS)[number]["id"];

function AccountBadge({ active }: { active: boolean | null }) {
  return <Badge>{active === null ? "No login" : active ? "Active" : "Disabled"}</Badge>;
}

export default function LawyersPage() {
  usePage("Lawyers");
  const [input, setInput] = useState("");
  const [q, setQ] = useState("");
  const [page, setPage] = useState(1);
  useEffect(() => {
    const timer = setTimeout(() => {
      setQ(input.trim());
      setPage(1);
    }, 300);
    return () => clearTimeout(timer);
  }, [input]);

  const params = { page, size: SIZE, q };
  const directory = useQuery({ queryKey: ["lawyer-directory", params], queryFn: () => ep.lawyerDirectory(params) });
  const data = directory.data;

  return (
    <>
      <PageHeader title="Lawyers" description={SUCCESS_DEFINITION} />
      <Card flush>
        <div className="border-b border-slate-200 p-4">
          <label className="relative block w-full sm:w-80">
            <span className="sr-only">Search lawyers by name or bar ID</span>
            <Search className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-slate-500" aria-hidden />
            <input type="search" className="input pl-9" placeholder="Search name or bar ID" maxLength={100}
              value={input} onChange={(e) => setInput(e.target.value)} />
          </label>
        </div>
        {directory.error ? (
          <div className="p-5"><ErrorBanner error={parseApiError(directory.error)} /></div>
        ) : !data ? (
          <SkeletonTable cols={6} />
        ) : (
          <>
            {data.items.length ? (
              <Table head={["Lawyer", "Specializations", "Account", "All cases", "Current cases", "Successes"]} numeric={[3, 4, 5]}>
                {data.items.map((lawyer) => (
                  <tr key={lawyer.lawyer_id}>
                    <td className="td">
                      <Link to={`/lawyers/${lawyer.lawyer_id}`} className="link">{lawyer.full_name}</Link>
                      <div className="text-xs text-slate-600">{lawyer.bar_id}</div>
                    </td>
                    <td className="td">{lawyer.specializations ?? "—"}</td>
                    <td className="td"><AccountBadge active={lawyer.is_active} /></td>
                    <td className="td num">
                      <Link to={`/lawyers/${lawyer.lawyer_id}?view=all`} className="link"
                        aria-label={`View all ${lawyer.total_cases} cases for ${lawyer.full_name}`}>{lawyer.total_cases}</Link>
                    </td>
                    <td className="td num">
                      <Link to={`/lawyers/${lawyer.lawyer_id}`} className="link"
                        aria-label={`View ${lawyer.current_cases} current cases for ${lawyer.full_name}`}>{lawyer.current_cases}</Link>
                    </td>
                    <td className="td num">{lawyer.successes}</td>
                  </tr>
                ))}
              </Table>
            ) : (
              <div className="p-5"><EmptyState title={q ? "No lawyers match your search" : "No lawyers to show"} /></div>
            )}
            {(data.total > SIZE || page > 1) && <Pagination page={page} size={SIZE} total={data.total} onPage={setPage} />}
          </>
        )}
      </Card>
    </>
  );
}

export function LawyerDetailPage() {
  const { lawyerId = "" } = useParams();
  const [searchParams, setSearchParams] = useSearchParams();
  const view: CaseView = searchParams.get("view") === "all" ? "all" : "current";
  const requestedPage = Number(searchParams.get("page") ?? "1");
  const page = Number.isInteger(requestedPage) && requestedPage >= 1 && requestedPage <= 100000 ? requestedPage : 1;
  const params = { page, size: SIZE, current_only: String(view === "current") };
  const detail = useQuery({
    queryKey: ["lawyer-directory", lawyerId, params],
    queryFn: () => ep.lawyerCases(lawyerId, params),
    placeholderData: (previous, previousQuery) => previousQuery?.queryKey[1] === lawyerId ? previous : undefined,
  });
  const lawyer = detail.data?.lawyer;
  usePage(lawyer?.full_name ?? "Lawyer", [{ label: "Lawyers", to: "/lawyers" }]);

  if (detail.error) return <ErrorBanner error={parseApiError(detail.error)} />;
  if (!lawyer) return <Card flush><SkeletonTable cols={5} /></Card>;

  const cases = detail.data!.cases;
  return (
    <>
      <PageHeader title={lawyer.full_name} description={[
        lawyer.bar_id, lawyer.specializations,
      ].filter(Boolean).join(" · ")} actions={<AccountBadge active={lawyer.is_active} />} />
      <div className="mb-6 grid gap-4 sm:grid-cols-3">
        <StatCard icon={Briefcase} label="All cases" value={lawyer.total_cases} />
        <StatCard icon={CalendarClock} label="Current cases" value={lawyer.current_cases} caption="Open, in progress or adjourned" />
        <StatCard icon={Trophy} label="Successes" value={lawyer.successes} caption="Closed as Decreed or Acquitted" />
      </div>
      <Card flush>
        <Tabs tabs={[...CASE_VIEWS]} active={view} onChange={(next) => setSearchParams({ view: next })} />
        {detail.isPlaceholderData ? <SkeletonTable cols={5} /> : (
          <>
            {cases.items.length ? (
              <Table head={["Case", "Type", "Assignment", "Status", "Final outcome"]}>
                {cases.items.map((c) => (
                  <tr key={c.case_id}>
                    <td className="td">
                      <Link to={`/cases/${c.case_id}`} className="link">{c.title}</Link>
                      <div className="text-xs text-slate-600">{c.court_case_no}</div>
                    </td>
                    <td className="td">{c.case_type}</td>
                    <td className="td">{c.assignment_role}</td>
                    <td className="td"><Badge>{c.status}</Badge></td>
                    <td className="td">{c.final_outcome ?? (c.status === "Closed" ? "Unrecorded" : "—")}</td>
                  </tr>
                ))}
              </Table>
            ) : (
              <div className="p-5"><EmptyState title={view === "current" ? "No current cases" : "No assigned cases"} /></div>
            )}
            {(cases.total > SIZE || page > 1) && (
              <Pagination page={page} size={SIZE} total={cases.total}
                onPage={(next) => setSearchParams({ view, page: String(next) })} />
            )}
          </>
        )}
      </Card>
    </>
  );
}
