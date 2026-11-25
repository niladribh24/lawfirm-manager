import { useState } from "react";
import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { RefreshCw, ScrollText } from "lucide-react";
import * as ep from "../api/endpoints";
import { Badge, Button, Card, DL, EmptyState, PageHeader, Pagination, SkeletonTable, SlideOver, Table } from "../components/ui";
import { ErrorBanner } from "../components/forms";
import { usePage } from "../components/pageMeta";
import { parseApiError } from "../lib/errors";
import { dateTime } from "../lib/format";
import type { AuditRow } from "../lib/types";

const TABLES = ["legal_case", "case_assignment", "hearing", "document", "invoice", "payment", "client", "lawyer", "app_user"];
const OPERATIONS = ["INSERT", "UPDATE", "DELETE"];
const SIZE = 20;
const OP_TONE: Record<string, string> = { INSERT: "Active", UPDATE: "Open", DELETE: "Overdue" };   // green / blue / red

/** Only the fields that changed between old_data and new_data (bookkeeping columns skipped). */
function diff(oldD: Record<string, unknown> | null, newD: Record<string, unknown> | null) {
  const keys = new Set([...Object.keys(oldD ?? {}), ...Object.keys(newD ?? {})]);
  return [...keys].filter((k) => k !== "updated_at" && k !== "created_at")
    .filter((k) => JSON.stringify(oldD?.[k]) !== JSON.stringify(newD?.[k]))
    .map((k) => ({ k, before: oldD?.[k], after: newD?.[k] }));
}
const show = (v: unknown) => (v === undefined ? "—" : v === null ? "null" : typeof v === "object" ? JSON.stringify(v) : String(v));
const pk = (r: Record<string, unknown>) => Object.entries(r).map(([k, v]) => `${k}=${v}`).join(", ");

export default function AuditPage() {
  usePage("Audit log");
  const [table, setTable] = useState("");
  const [operation, setOperation] = useState("");
  const [page, setPage] = useState(1);
  const [open, setOpen] = useState<AuditRow | null>(null);
  const params = { table, operation, page, size: SIZE };
  const q = useQuery({ queryKey: ["audit", params], queryFn: () => ep.auditLog(params), placeholderData: keepPreviousData });
  const filtered = !!(table || operation);
  const reset = () => { setTable(""); setOperation(""); setPage(1); };

  const select = (value: string, set: (v: string) => void, options: string[], label: string) => (
    <label className="w-full sm:w-48">
      <span className="sr-only">{label}</span>
      <select className="input" value={value} onChange={(e) => { set(e.target.value); setPage(1); }}>
        <option value="">All {label.toLowerCase()}</option>
        {options.map((o) => <option key={o}>{o}</option>)}
      </select>
    </label>
  );

  return (
    <>
      <PageHeader title="Audit log"
        description="Written by triggers on every change. Append-only: UPDATE, DELETE and TRUNCATE are blocked, even for admins. Password hashes and document text are redacted."
        actions={<Button variant="secondary" icon={RefreshCw} busy={q.isFetching && !q.isLoading} onClick={() => q.refetch()}>Refresh</Button>} />
      <Card flush>
        <div className="flex flex-wrap items-center gap-3 border-b border-slate-200 p-4">
          {select(table, setTable, TABLES, "Tables")}
          {select(operation, setOperation, OPERATIONS, "Operations")}
          {filtered && <Button variant="ghost" size="sm" onClick={reset}>Clear filters</Button>}
          {q.data && <span className="ml-auto text-xs text-slate-600">{q.data.total.toLocaleString("en-IN")} rows</span>}
        </div>
        {q.isLoading ? <SkeletonTable cols={6} /> : q.error ? <div className="p-5"><ErrorBanner error={parseApiError(q.error)} /></div> :
          q.data!.items.length === 0 ? (
            <div className="p-5">
              <EmptyState icon={ScrollText} title={filtered ? "No rows match these filters" : "No audit rows yet"}
                action={filtered ? <Button variant="secondary" onClick={reset}>Clear filters</Button> : undefined}>
                {filtered ? "Try another table or operation." : "Seeding is not audited. Change something (e.g. a case priority) and refresh."}
              </EmptyState>
            </div>
          ) : (
            <>
              <Table head={["#", "When", "Table", "Operation", "Row", "Changed by", "Changes"]} maxHeight="calc(100vh - 20rem)">
                {q.data!.items.map((a) => {
                  const changes = diff(a.old_data, a.new_data);
                  return (
                    <tr key={a.audit_id} className="cursor-pointer" onClick={() => setOpen(a)}>
                      <td className="td tabular-nums text-slate-600">{a.audit_id}</td>
                      <td className="td whitespace-nowrap tabular-nums">{dateTime(a.changed_at)}</td>
                      <td className="td font-mono text-xs">{a.table_name}</td>
                      <td className="td"><Badge tone={OP_TONE[a.operation]}>{a.operation}</Badge></td>
                      <td className="td whitespace-nowrap font-mono text-xs">{pk(a.row_pk)}</td>
                      <td className="td whitespace-nowrap">
                        <span className="font-medium text-slate-900">{a.changed_by_username ?? a.changed_by ?? "—"}</span>
                        {a.changed_by_role && <span className="ml-1.5 text-xs text-slate-600">{a.changed_by_role}</span>}
                      </td>
                      <td className="td max-w-xs">
                        <div className="truncate text-xs text-slate-600">
                          {a.operation === "UPDATE" ? changes.slice(0, 2).map((c) => `${c.k}: ${show(c.before)} → ${show(c.after)}`).join("; ")
                            : `${changes.length} fields`}
                        </div>
                      </td>
                    </tr>
                  );
                })}
              </Table>
              <Pagination page={page} size={SIZE} total={q.data!.total} onPage={setPage} />
            </>
          )}
      </Card>
      {open && <AuditDetail row={open} onClose={() => setOpen(null)} />}
    </>
  );
}

function AuditDetail({ row, onClose }: { row: AuditRow; onClose: () => void }) {
  const changes = diff(row.old_data, row.new_data);
  const [raw, setRaw] = useState(false);
  return (
    <SlideOver title={`${row.operation} ${row.table_name}`} description={`Audit row #${row.audit_id} · ${dateTime(row.changed_at)}`} open onClose={onClose} wide>
      <div className="space-y-6">
        <DL items={[
          ["Operation", <Badge key="o" tone={OP_TONE[row.operation]}>{row.operation}</Badge>],
          ["Table", <code key="t">{row.table_name}</code>],
          ["Row", <code key="r">{pk(row.row_pk)}</code>],
          ["Changed by", `${row.changed_by_username ?? row.changed_by ?? "—"}${row.changed_by_role ? ` (${row.changed_by_role})` : ""}`],
          ["changed_by value", <code key="c">{row.changed_by ?? "null"}</code>],
        ]} />
        <section>
          <div className="flex items-center justify-between">
            <h3 className="section-title">{row.operation === "UPDATE" ? "Changed fields" : row.operation === "INSERT" ? "Inserted values" : "Deleted values"}</h3>
            <Button variant="ghost" size="sm" onClick={() => setRaw(!raw)}>{raw ? "Show diff" : "Show raw JSON"}</Button>
          </div>
          {raw ? (
            <div className="mt-3 grid gap-3 lg:grid-cols-2">
              {(["old_data", "new_data"] as const).map((k) => (
                <div key={k}>
                  <p className="mb-1 font-mono text-xs text-slate-600">{k}</p>
                  <pre className="max-h-[60vh] overflow-auto rounded-lg border border-slate-200 bg-slate-50 p-3 font-mono text-xs text-slate-800">
                    {JSON.stringify(row[k], null, 2) ?? "null"}
                  </pre>
                </div>
              ))}
            </div>
          ) : changes.length === 0 ? <p className="mt-2 text-sm text-slate-600">No field-level changes.</p> : (
            <div className="mt-3 overflow-hidden rounded-xl border border-slate-200">
              <Table head={["Field", "Before", "After"]}>
                {changes.map((c) => (
                  <tr key={c.k}>
                    <td className="td whitespace-nowrap font-mono text-xs text-slate-900">{c.k}</td>
                    <td className="td break-all font-mono text-xs">
                      {c.before === undefined ? <span className="text-slate-400">—</span> : <span className="rounded bg-red-50 px-1 text-red-800 line-through decoration-red-300">{show(c.before)}</span>}
                    </td>
                    <td className="td break-all font-mono text-xs">
                      {c.after === undefined ? <span className="text-slate-400">—</span> : <span className="rounded bg-emerald-50 px-1 text-emerald-800">{show(c.after)}</span>}
                    </td>
                  </tr>
                ))}
              </Table>
            </div>
          )}
        </section>
      </div>
    </SlideOver>
  );
}
