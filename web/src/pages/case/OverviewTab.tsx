import { useMemo, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { PencilLine, UserPlus, Users } from "lucide-react";
import * as ep from "../../api/endpoints";
import { useAuth } from "../../auth/AuthContext";
import { Badge, Button, Card, DL, EmptyState, Modal, Notice, SkeletonTable, Table } from "../../components/ui";
import {
  ErrorBanner, Field, FieldError, FormActions, FormGrid, FormHeader, inputCls, useSubmitErrors, useValidatedForm,
} from "../../components/forms";
import { useToast } from "../../components/toast";
import { ASSIGNMENT_ROLES, CASE_STATUSES, PRIORITIES } from "../../lib/enums";
import { assignmentSchema, caseUpdateSchema, type AssignmentForm, type CaseUpdateForm } from "../../lib/schemas";
import { parseApiError } from "../../lib/errors";
import { date } from "../../lib/format";
import type { CaseDetail } from "../../lib/types";

export default function OverviewTab({ c }: { c: CaseDetail }) {
  const { can } = useAuth();
  const [assigning, setAssigning] = useState(false);
  const [editing, setEditing] = useState(false);
  const open = c.status !== "Closed";
  return (
    <div className="grid gap-6 xl:grid-cols-3">
      <div className="space-y-6 xl:col-span-2">
        <Card title="Lawyers" description="One Lead per case; Associates support"
          actions={can("admin") && open && <Button size="sm" variant="secondary" icon={UserPlus} onClick={() => setAssigning(true)}>Assign lawyer</Button>} flush>
          {c.lawyers.length === 0 ? <div className="p-5"><EmptyState icon={Users} title="No lawyer assigned yet"
            action={can("admin") && open ? <Button icon={UserPlus} onClick={() => setAssigning(true)}>Assign the Lead</Button> : undefined} /></div> : (
            <Table head={["Lawyer", "Role", "Assigned"]}>
              {c.lawyers.map((l) => (
                <tr key={l.lawyer_id}><td className="td font-medium text-slate-900">{l.name}</td>
                  <td className="td"><Badge>{l.role}</Badge></td><td className="td tabular-nums">{date(l.assigned_date)}</td></tr>
              ))}
            </Table>
          )}
        </Card>
        <Card title="Parties" flush>
          {c.parties.length === 0 ? <div className="p-5"><EmptyState title="No parties recorded" /></div> : (
            <Table head={["Name", "Type", "Role", "Since"]}>
              {c.parties.map((p) => (
                <tr key={p.party_id}><td className="td font-medium text-slate-900">{p.name}</td><td className="td">{p.party_type}</td>
                  <td className="td">{p.party_role}</td><td className="td tabular-nums">{date(p.engagement_date)}</td></tr>
              ))}
            </Table>
          )}
        </Card>
      </div>
      <div className="space-y-6">
        <Card title="Status" actions={can("admin", "lawyer") && <Button size="sm" variant="secondary" icon={PencilLine} onClick={() => setEditing(true)}>Change</Button>}>
          <DL items={[["Status", <Badge key="s">{c.status}</Badge>], ["Priority", <Badge key="p">{c.priority}</Badge>],
            ["Filed", date(c.filing_date)], ["Closed", date(c.closing_date)],
            ["Duration", <span key="d">{c.duration_days} days <span className="text-xs text-slate-600">(derived in v_case)</span></span>]]} />
        </Card>
        <Card title="Client">
          {c.client ? <DL items={[["Name", c.client.name], ["Type", c.client.client_type], ["Email", c.client.email],
            ["City", c.client.city], ["Phones", c.client.phones.join(", ")]]} /> : <p className="text-slate-600">Not visible.</p>}
        </Card>
        <Card title="Court"><DL items={[["Name", c.court.court_name], ["Type", c.court.court_type], ["Place", `${c.court.city}, ${c.court.state}`]]} /></Card>
      </div>
      <AssignModal c={c} open={assigning} onClose={() => setAssigning(false)} />
      <StatusModal c={c} open={editing} onClose={() => setEditing(false)} />
    </div>
  );
}

const STATUS_FIELDS = ["status", "priority", "closing_date"] as const;

function StatusModal({ c, open, onClose }: { c: CaseDetail; open: boolean; onClose: () => void }) {
  const qc = useQueryClient();
  const toast = useToast();
  const schema = useMemo(() => caseUpdateSchema(c.filing_date), [c.filing_date]);
  const { register, handleSubmit, setError, formState: { errors } } = useValidatedForm<CaseUpdateForm>(schema, {
    status: c.status, priority: c.priority, closing_date: c.closing_date ?? "",
  });
  const { banner, clear, onError } = useSubmitErrors(setError, STATUS_FIELDS, {
    chk_case_closing_after_filing: "closing_date", chk_case_closed_has_closing_date: "closing_date" });
  const m = useMutation({
    mutationFn: (v: CaseUpdateForm) => ep.updateCase(c.case_id, {
      status: v.status, priority: v.priority, ...(v.closing_date ? { closing_date: v.closing_date } : {}),
    }),
    onSuccess: (r) => { toast.success("Case updated", `${r.status} · ${r.priority} (recorded in the audit log)`); onClose();
      qc.invalidateQueries({ queryKey: ["case", c.case_id] }); qc.invalidateQueries({ queryKey: ["cases"] }); },
    onError,
  });
  return (
    <Modal title="Change status" description={c.court_case_no} open={open} onClose={onClose}>
      <form noValidate onSubmit={handleSubmit((v) => { clear(); m.mutate(v); })} className="space-y-5">
        <FormHeader />
        <FormGrid>
          <Field label="Status" error={errors.status}>
            <select className={inputCls(errors.status)} {...register("status")}>{CASE_STATUSES.map((s) => <option key={s}>{s}</option>)}</select>
          </Field>
          <Field label="Priority" error={errors.priority}>
            <select className={inputCls(errors.priority)} {...register("priority")}>{PRIORITIES.map((s) => <option key={s}>{s}</option>)}</select>
          </Field>
          <Field label="Closing date" error={errors.closing_date} hint="Only when the status is Closed" className="md:col-span-2">
            <input type="date" className={inputCls(errors.closing_date)} {...register("closing_date")} />
          </Field>
        </FormGrid>
        <ErrorBanner error={banner} />
        <FormActions><Button type="button" variant="secondary" onClick={onClose}>Cancel</Button><Button type="submit" busy={m.isPending}>Save</Button></FormActions>
      </form>
    </Modal>
  );
}

function AssignModal({ c, open, onClose }: { c: CaseDetail; open: boolean; onClose: () => void }) {
  const qc = useQueryClient();
  const toast = useToast();
  const candidates = useQuery({
    queryKey: ["case", c.case_id, "lawyer-candidates"], queryFn: () => ep.lawyerCandidates(c.case_id), enabled: open });
  const { register, handleSubmit, setError, reset, formState: { errors } } = useValidatedForm<AssignmentForm>(assignmentSchema, {
    lawyer_id: "", role: c.lawyers.some((l) => l.role === "Lead") ? "Associate" : "Lead",
  });
  const { banner, clear, onError } = useSubmitErrors(setError, ["lawyer_id", "role"]);
  const [warning, setWarning] = useState<string | null>(null);
  const m = useMutation({
    mutationFn: (v: AssignmentForm) => ep.assignLawyer(c.case_id, { lawyer_id: Number(v.lawyer_id) || v.lawyer_id, role: v.role }),
    onSuccess: (r) => {
      qc.invalidateQueries({ queryKey: ["case", c.case_id] });
      if (r.warning) { setWarning(r.message); toast.success("Lawyer assigned (with a warning)", r.message); }
      else { toast.success("Lawyer assigned", r.message.replace(/^OK: /, "")); reset(); onClose(); }
    },
    onError,
  });
  return (
    <Modal title="Assign a lawyer" description="Runs assign_lawyer_to_case(): one Lead per case, Lead before Associates" open={open} wide
      onClose={() => { setWarning(null); onClose(); }}>
      <form noValidate onSubmit={handleSubmit((v) => { clear(); setWarning(null); m.mutate(v); })} className="space-y-5">
        <FormHeader />
        <div className="flex flex-wrap items-center gap-2 text-sm text-slate-700">
          Case priority <Badge>{c.priority}</Badge> <span aria-hidden>·</span> Showing <b>{c.case_type}</b> specialists only
        </div>
        <fieldset>
          <legend className="label">Lawyer</legend>
          {candidates.isPending ? <SkeletonTable rows={4} cols={4} />
            : candidates.isError ? <ErrorBanner error={parseApiError(candidates.error)} />
            : candidates.data.length === 0 ? <EmptyState icon={Users} title={`No other lawyer has the ${c.case_type} specialization`} /> : (
            <div className="rounded-lg border border-slate-200">
              <Table head={["Lawyer", "Experience", "Active cases", "Win rate"]} maxHeight="40vh">
                {candidates.data.map((l) => (
                  <tr key={l.lawyer_id}>
                    <td className="td">
                      <label className="flex cursor-pointer items-start gap-3">
                        <input type="radio" className="mt-1" value={l.lawyer_id} {...register("lawyer_id")} />
                        <span><span className="block font-medium text-slate-900">{l.full_name}</span>
                          <span className="block text-xs text-slate-600">{l.specializations}</span></span>
                      </label>
                    </td>
                    <td className="td tabular-nums">{l.experience_yrs} yrs</td>
                    <td className="td tabular-nums">{l.active_cases}
                      <span className="block text-xs text-slate-600">{l.active_high_priority} high or urgent</span></td>
                    <td className="td tabular-nums">{l.win_rate_pct === null ? "–" : `${l.win_rate_pct}%`}
                      <span className="block text-xs text-slate-600">
                        {l.decided_cases === 0 ? "no decided cases" : `${l.won_cases} of ${l.decided_cases} decided`}</span></td>
                  </tr>
                ))}
              </Table>
            </div>
          )}
          <FieldError error={errors.lawyer_id} />
          <p className="mt-1.5 text-xs text-slate-600">Fewest active cases first. Win rate covers closed cases decided for or against our client.</p>
        </fieldset>
        <Field label="Role" error={errors.role}>
          <select className={inputCls(errors.role)} {...register("role")}>{ASSIGNMENT_ROLES.map((r) => <option key={r}>{r}</option>)}</select>
        </Field>
        <ErrorBanner error={banner} />
        {warning && <Notice tone="warning">{warning}</Notice>}
        <FormActions>
          <Button type="button" variant="secondary" onClick={() => { setWarning(null); onClose(); }}>{warning ? "Done" : "Cancel"}</Button>
          <Button type="submit" busy={m.isPending}>Assign</Button>
        </FormActions>
      </form>
    </Modal>
  );
}
