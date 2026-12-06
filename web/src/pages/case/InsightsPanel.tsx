import type { ReactNode } from "react";
import { AlertTriangle, Building2, CalendarClock, Loader2, RefreshCw, User } from "lucide-react";
import { Badge, Button } from "../../components/ui";
import { date, dateTime } from "../../lib/format";
import type { AnalysisStatus, Deadline, DeadlineStatus, DocumentInsight } from "../../lib/insights";

/** Pending / Processing / Done / Failed. Processing spins so a running analysis is visible. */
export function AnalysisBadge({ status }: { status: AnalysisStatus | string }) {
  if (status === "Processing") {
    return (
      <span className="inline-flex items-center gap-1 whitespace-nowrap rounded-md bg-sky-50 px-2 py-0.5 text-xs font-medium text-sky-700 ring-1 ring-inset ring-sky-600/20">
        <Loader2 className="h-3 w-3 animate-spin" aria-hidden />Processing
      </span>
    );
  }
  return <Badge>{status}</Badge>;
}

const CHIP: Record<DeadlineStatus, string> = {
  urgent: "bg-red-50 text-red-700 ring-red-600/30",
  upcoming: "bg-amber-50 text-amber-800 ring-amber-600/30",
  later: "bg-sky-50 text-sky-700 ring-sky-600/20",
  past: "bg-slate-100 text-slate-500 ring-slate-400/20",
};
const WHEN = (d: { days_left: number; status: DeadlineStatus }) =>
  d.status === "past" ? `${-d.days_left} d ago` : d.days_left === 0 ? "today" : `in ${d.days_left} d`;

/** Deadline chip coloured by urgency against app_today(): urgent <= 7 d, upcoming <= 30 d, later, past. */
export function DeadlineChip({ d }: { d: Pick<Deadline, "date" | "days_left" | "status" | "trigger" | "sentence"> }) {
  return (
    <span title={`${d.trigger}: ${d.sentence}`}
      className={`inline-flex items-center gap-1.5 whitespace-nowrap rounded-full px-2.5 py-1 text-xs font-medium ring-1 ring-inset ${CHIP[d.status]}`}>
      <CalendarClock className="h-3.5 w-3.5" aria-hidden />
      {date(d.date)}
      <span className="font-normal opacity-80">· {d.status} · {WHEN(d)}</span>
    </span>
  );
}

function Section({ title, count, children }: { title: string; count?: number; children: ReactNode }) {
  return (
    <section>
      <h4 className="mb-2 text-xs font-semibold uppercase tracking-wide text-slate-500">
        {title}{count != null && <span className="ml-1 font-normal normal-case text-slate-400">({count})</span>}
      </h4>
      {children}
    </section>
  );
}

const None = ({ children = "None found" }: { children?: ReactNode }) => <p className="text-sm text-slate-500">{children}</p>;

export function InsightsPanel({ ins, canReanalyse, onReanalyse, busy }:
  { ins: DocumentInsight | undefined; canReanalyse: boolean; onReanalyse: () => void; busy: boolean }) {
  if (!ins) return <div className="skeleton h-24" aria-busy="true" />;
  const reBtn = canReanalyse && (
    <Button variant="secondary" size="sm" icon={RefreshCw} busy={busy}
      disabled={ins.analysis_status === "Processing" || ins.analysis_status === "Pending"} onClick={onReanalyse}>
      Re-analyse
    </Button>
  );

  if (ins.analysis_no == null) {
    return (
      <div className="flex flex-wrap items-center justify-between gap-3">
        <p className="text-sm text-slate-600">
          {ins.analysis_status === "Failed" ? <span className="text-red-700">Analysis failed: {ins.analysis_error}</span>
            : ins.analysis_status === "Processing" ? "Analysing this document…"
            : "Not analysed yet. Uploads are analysed automatically; seeded data needs `make seed-full` (or `make nlp-run`)."}
        </p>
        {reBtn}
      </div>
    );
  }

  const ct = ins.predicted_type;
  const evidence = ct ? ins.type_scores.evidence[ct] ?? [] : [];
  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="space-y-1">
          <p className="text-sm text-slate-800">{ins.summary}</p>
          <p className="text-xs text-slate-500">
            Analysis #{ins.analysis_no} · {ins.model_version} · {dateTime(ins.analyzed_on)}
            {ins.analysis_status !== "Done" && <> · now <AnalysisBadge status={ins.analysis_status} /> (showing the previous result)</>}
          </p>
          {ins.analysis_status === "Failed" && <p className="text-xs text-red-700">Last run failed: {ins.analysis_error}</p>}
        </div>
        {reBtn}
      </div>

      <div className="grid gap-5 lg:grid-cols-2">
        <Section title="Case type">
          {ct ? (
            <div className="space-y-2">
              <div className="flex items-center gap-3">
                <span className="font-medium text-slate-900">{ct}</span>
                <div className="h-2 w-32 overflow-hidden rounded-full bg-slate-200" role="meter"
                  aria-valuemin={0} aria-valuemax={100} aria-valuenow={Math.round((ins.confidence ?? 0) * 100)} aria-label="confidence">
                  <div className="h-full rounded-full bg-brand-600" style={{ width: `${(ins.confidence ?? 0) * 100}%` }} />
                </div>
                <span className="text-sm tabular-nums text-slate-600">{Math.round((ins.confidence ?? 0) * 100)}%</span>
              </div>
              {ins.type_mismatch && (
                <p className="flex items-center gap-1.5 text-xs text-amber-800">
                  <AlertTriangle className="h-3.5 w-3.5" aria-hidden />Differs from the case's own type
                </p>
              )}
              <details className="text-xs text-slate-600">
                <summary className="cursor-pointer select-none">Why (keyword and statute evidence)</summary>
                <p className="mt-1">Scores: {Object.entries(ins.type_scores.scores).map(([k, v]) => `${k} ${v}`).join(" · ")}</p>
                <ul className="mt-1 list-inside list-disc">{evidence.map((e) => <li key={e}>{e}</li>)}</ul>
              </details>
            </div>
          ) : <None>No case-type keywords found</None>}
        </Section>

        <Section title="Deadlines" count={ins.deadlines.length}>
          {ins.deadlines.length === 0 ? <None /> : (
            <div className="flex flex-wrap gap-2">{ins.deadlines.map((d) => <DeadlineChip key={d.date} d={d} />)}</div>
          )}
        </Section>

        <Section title="Parties" count={ins.parties.length}>
          {ins.parties.length === 0 ? <None /> : (
            <ul className="space-y-1.5">
              {ins.parties.map((p) => (
                <li key={p.name} className="flex items-center gap-2 text-sm">
                  {p.kind === "ORG" ? <Building2 className="h-4 w-4 text-slate-400" aria-label="organisation" />
                    : <User className="h-4 w-4 text-slate-400" aria-label="person" />}
                  <span className="text-slate-900">{p.name}</span>
                  {p.role_label && <Badge tone={p.role ?? undefined}>{p.role_label}</Badge>}
                </li>
              ))}
            </ul>
          )}
        </Section>

        <Section title="Dates" count={ins.dates.length}>
          {ins.dates.length === 0 ? <None /> : (
            <ul className="space-y-1 text-sm">
              {ins.dates.map((d) => (
                <li key={d.date} className="flex gap-3" title={d.sentence}>
                  <span className="w-24 shrink-0 tabular-nums text-slate-900">{date(d.date)}</span>
                  <span className="truncate text-slate-600">{d.sentence}</span>
                </li>
              ))}
            </ul>
          )}
        </Section>

        <Section title="Citations (case law)" count={ins.citations.length}>
          {ins.citations.length === 0 ? <None /> : (
            <ul className="space-y-1 text-sm">
              {ins.citations.map((c) => (
                <li key={c.text}><span className="font-medium text-slate-900">{c.text}</span>
                  {c.case_name && <span className="text-slate-600"> · {c.case_name}</span>}</li>
              ))}
            </ul>
          )}
        </Section>

        <Section title="Statutory provisions" count={ins.sections.length}>
          {ins.sections.length === 0 ? <None /> : (
            <div className="flex flex-wrap gap-1.5">{ins.sections.map((s) => <Badge key={s.text}>{s.text}</Badge>)}</div>
          )}
        </Section>

        {ins.clauses.length > 0 && (
          <Section title="Clauses" count={ins.clauses.length}>
            <ul className="space-y-1 text-sm">
              {ins.clauses.map((c) => (
                <li key={`${c.number}-${c.heading}`} className="flex items-center gap-2">
                  <span className="w-8 shrink-0 tabular-nums text-slate-500">{c.number}</span>
                  <span className="text-slate-900">{c.heading}</span>
                  {c.type && <Badge tone="Open">{c.type}</Badge>}
                </li>
              ))}
            </ul>
          </Section>
        )}
      </div>
    </div>
  );
}
