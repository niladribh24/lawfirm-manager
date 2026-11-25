import { useEffect, useState } from "react";
import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link, useNavigate } from "react-router-dom";
import { FolderSearch, Plus, Search } from "lucide-react";
import * as ep from "../api/endpoints";
import { useAuth } from "../auth/AuthContext";
import { Badge, Button, Card, EmptyState, Modal, PageHeader, Pagination, SkeletonTable, Table } from "../components/ui";
import {
  ErrorBanner, Field, FormActions, FormGrid, FormHeader, inputCls, useSubmitErrors, useValidatedForm,
} from "../components/forms";
import { useToast } from "../components/toast";
import { usePage } from "../components/pageMeta";
import { CASE_STATUSES, CASE_TYPES, PRIORITIES } from "../lib/enums";
import { caseSchema, type CaseForm } from "../lib/schemas";
import { parseApiError } from "../lib/errors";
import { date } from "../lib/format";

const SIZE = 15;

export default function CasesPage() {
  usePage("Cases");
  const { can, user } = useAuth();
  const [status, setStatus] = useState("");
  const [caseType, setCaseType] = useState("");
  const [priority, setPriority] = useState("");
  const [qInput, setQInput] = useState("");
  const [q, setQ] = useState("");
  const [page, setPage] = useState(1);
  const [creating, setCreating] = useState(false);

  useEffect(() => {
    const t = setTimeout(() => { setQ(qInput.trim()); setPage(1); }, 300);
    return () => clearTimeout(t);
  }, [qInput]);

  const params = { status, case_type: caseType, priority, q, page, size: SIZE };
  const list = useQuery({ queryKey: ["cases", params], queryFn: () => ep.listCases(params), placeholderData: keepPreviousData });
  const filtered = !!(status || caseType || priority || q);
  const reset = () => { setStatus(""); setCaseType(""); setPriority(""); setQInput(""); setPage(1); };

  const select = (value: string, set: (v: string) => void, options: readonly string[], label: string) => (
    <label className="w-full sm:w-44">
      <span className="sr-only">{label}</span>
      <select className="input" value={value} onChange={(e) => { set(e.target.value); setPage(1); }}>
        <option value="">All {label.toLowerCase()}</option>
        {options.map((o) => <option key={o}>{o}</option>)}
      </select>
    </label>
  );

  return (
    <>
      <PageHeader title="Cases"
        description={{ admin: "Every matter in the firm.", lawyer: "Cases you are assigned to (Lead or Associate).",
          client: "Your matters with the firm." }[user!.role]}
        actions={can("admin") && <Button icon={Plus} onClick={() => setCreating(true)}>New case</Button>} />

      <Card flush>
        <div className="flex flex-wrap items-center gap-3 border-b border-slate-200 p-4">
          <label className="relative w-full sm:w-80">
            <span className="sr-only">Search title or case number</span>
            <Search className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-slate-500" aria-hidden />
            <input className="input pl-9" placeholder="Search title or case number…" value={qInput} onChange={(e) => setQInput(e.target.value)} />
          </label>
          {select(status, setStatus, CASE_STATUSES, "Statuses")}
          {select(caseType, setCaseType, CASE_TYPES, "Types")}
          {select(priority, setPriority, PRIORITIES, "Priorities")}
          {filtered && <Button variant="ghost" size="sm" onClick={reset}>Clear filters</Button>}
        </div>
        {list.isLoading ? <SkeletonTable cols={6} /> : list.error ? <div className="p-5"><ErrorBanner error={parseApiError(list.error)} /></div> :
          list.data!.items.length === 0 ? (
            <div className="p-5">
              <EmptyState icon={FolderSearch} title={filtered ? "No cases match these filters" : "No cases yet"}
                action={filtered ? <Button variant="secondary" onClick={reset}>Clear filters</Button>
                  : can("admin") ? <Button icon={Plus} onClick={() => setCreating(true)}>New case</Button> : undefined}>
                {filtered ? "Try a different search or remove a filter." : "Cases you can access will appear here."}
              </EmptyState>
            </div>
          ) : (
            <>
              <Table head={["Case no.", "Title", "Type", "Status", "Priority", "Lead lawyer", "Filed"]} maxHeight="calc(100vh - 20rem)">
                {list.data!.items.map((c) => (
                  <tr key={c.case_id}>
                    <td className="td whitespace-nowrap"><Link className="link" to={`/cases/${c.case_id}`}>{c.court_case_no}</Link></td>
                    <td className="td max-w-sm"><div className="truncate font-medium text-slate-900" title={c.title}>{c.title}</div>
                      <div className="truncate text-xs text-slate-600">{c.court_name}</div></td>
                    <td className="td">{c.case_type}</td>
                    <td className="td"><Badge>{c.status}</Badge></td>
                    <td className="td"><Badge>{c.priority}</Badge></td>
                    <td className="td whitespace-nowrap">{c.lead_lawyer_name ?? <span className="text-slate-500">—</span>}</td>
                    <td className="td whitespace-nowrap tabular-nums">{date(c.filing_date)}</td>
                  </tr>
                ))}
              </Table>
              <Pagination page={page} size={SIZE} total={list.data!.total} onPage={setPage} />
            </>
          )}
      </Card>

      <NewCaseModal open={creating} onClose={() => setCreating(false)} />
    </>
  );
}

const CASE_FIELDS = ["client_id", "court_id", "court_case_no", "title", "case_type", "priority", "filing_date"] as const;

function NewCaseModal({ open, onClose }: { open: boolean; onClose: () => void }) {
  const qc = useQueryClient();
  const nav = useNavigate();
  const toast = useToast();
  const clients = useQuery({ queryKey: ["clients", "all"], queryFn: () => ep.listClients({ size: 100 }), enabled: open });
  const courts = useQuery({ queryKey: ["courts"], queryFn: ep.courts, enabled: open });
  const { register, handleSubmit, setError, formState: { errors } } = useValidatedForm<CaseForm>(caseSchema, {
    client_id: "", court_id: "", court_case_no: "", title: "", case_type: "Civil", priority: "Medium", filing_date: "",
  });
  const { banner, clear, onError } = useSubmitErrors(setError, CASE_FIELDS, { uq_case_court_case_no: "court_case_no" });
  const create = useMutation({
    mutationFn: (v: CaseForm) => ep.createCase({
      client_id: Number(v.client_id) || v.client_id, court_id: Number(v.court_id) || v.court_id,
      court_case_no: v.court_case_no, title: v.title, case_type: v.case_type, priority: v.priority,
      filing_date: v.filing_date || undefined,
    }),
    onSuccess: (c) => {
      toast.success("Case opened", `${c.court_case_no} · ${c.title}`);
      qc.invalidateQueries({ queryKey: ["cases"] }); qc.invalidateQueries({ queryKey: ["dashboard"] });
      nav(`/cases/${c.case_id}`);
    },
    onError,
  });

  return (
    <Modal title="Open a new case" description="Runs create_case() in PostgreSQL" open={open} onClose={onClose} wide>
      <form onSubmit={handleSubmit((v) => { clear(); create.mutate(v); })} noValidate className="space-y-5">
        <FormHeader />
        <FormGrid>
          <Field label="Client" error={errors.client_id}>
            <select className={inputCls(errors.client_id)} {...register("client_id")}>
              <option value="">Select a client…</option>
              {clients.data?.items.map((c) => <option key={c.client_id} value={c.client_id}>{c.name} (#{c.client_id})</option>)}
            </select>
          </Field>
          <Field label="Court" error={errors.court_id}>
            <select className={inputCls(errors.court_id)} {...register("court_id")}>
              <option value="">Select a court…</option>
              {courts.data?.map((c) => <option key={c.court_id} value={c.court_id}>{c.court_name}</option>)}
            </select>
          </Field>
          <Field label="Court case number" error={errors.court_case_no} hint="e.g. O.S. 4321/2026">
            <input className={inputCls(errors.court_case_no)} {...register("court_case_no")} />
          </Field>
          <Field label="Case type" error={errors.case_type}>
            <select className={inputCls(errors.case_type)} {...register("case_type")}>{CASE_TYPES.map((t) => <option key={t}>{t}</option>)}</select>
          </Field>
          <Field label="Title" error={errors.title} hint="<Petitioner> vs <Respondent>" className="md:col-span-2">
            <input className={inputCls(errors.title)} {...register("title")} />
          </Field>
          <Field label="Priority" error={errors.priority}>
            <select className={inputCls(errors.priority)} {...register("priority")}>{PRIORITIES.map((p) => <option key={p}>{p}</option>)}</select>
          </Field>
          <Field label="Filing date (optional)" error={errors.filing_date} hint="Defaults to today (app_today)">
            <input type="date" className={inputCls(errors.filing_date)} {...register("filing_date")} />
          </Field>
        </FormGrid>
        <ErrorBanner error={banner} />
        <FormActions>
          <Button type="button" variant="secondary" onClick={onClose}>Cancel</Button>
          <Button type="submit" busy={create.isPending}>Create case</Button>
        </FormActions>
      </form>
    </Modal>
  );
}
