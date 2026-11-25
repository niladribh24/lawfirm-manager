import { useMemo, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Clock, FilePlus2, IndianRupee, Info, ReceiptIndianRupee, Wallet } from "lucide-react";
import * as ep from "../../api/endpoints";
import { useAuth } from "../../auth/AuthContext";
import { Badge, Button, Card, EmptyState, SkeletonTable, SlideOver, Table } from "../../components/ui";
import {
  ErrorBanner, Field, FormActions, FormHeader, inputCls, useSubmitErrors, useValidatedForm,
} from "../../components/forms";
import { useToast } from "../../components/toast";
import { PAYMENT_MODES } from "../../lib/enums";
import {
  invoiceSchema, paymentSchema, timeEntrySchema, type InvoiceForm, type PaymentForm, type TimeEntryForm,
} from "../../lib/schemas";
import { parseApiError } from "../../lib/errors";
import { date, money } from "../../lib/format";
import type { CaseDetail, InvoiceRow } from "../../lib/types";

const useToday = () => useQuery({ queryKey: ["dashboard"], queryFn: ep.dashboard }).data?.today ?? null;

export default function BillingTab({ c }: { c: CaseDetail }) {
  const { can } = useAuth();
  const [selected, setSelected] = useState<number | null>(null);
  const billed = c.invoices.reduce((s, i) => s + Number(i.total_amount), 0);
  const paid = c.invoices.reduce((s, i) => s + Number(i.amount_paid), 0);
  const overdue = c.invoices.filter((i) => i.status === "Overdue").length;
  const side = can("lawyer") && c.status !== "Closed" || can("admin");

  return (
    <div className="space-y-6">
      <div className="grid gap-4 sm:grid-cols-3">
        <Summary icon={ReceiptIndianRupee} label="Billed" value={money(billed)} caption={`${c.invoices.length} invoice${c.invoices.length === 1 ? "" : "s"} incl. 18% GST`} />
        <Summary icon={Wallet} label="Paid" value={money(paid)} caption={billed ? `${Math.round((paid / billed) * 100)}% collected` : "Nothing billed yet"} />
        <Summary icon={IndianRupee} label="Outstanding" value={money(billed - paid)} caption={overdue ? `${overdue} overdue` : "None overdue"} alert={overdue > 0} />
      </div>

      <div className="grid gap-6 xl:grid-cols-3">
        <div className={`space-y-6 ${side ? "xl:col-span-2" : "xl:col-span-3"}`}>
          <Card title="Invoices" description="Click an invoice for its payments" flush>
            {c.invoices.length === 0 ? (
              <div className="p-5"><EmptyState icon={ReceiptIndianRupee} title="No invoices yet">
                {can("admin") ? "Generate one from the logged time with the form on the right." : "Invoices raised on this case will appear here."}
              </EmptyState></div>
            ) : (
              <Table head={["Invoice", "Period", "Issued", "Due", "Total", "Paid", "Status", ""]} numeric={[4, 5]}>
                {c.invoices.map((i) => (
                  <tr key={i.invoice_id} className="cursor-pointer" onClick={() => setSelected(i.invoice_id)}>
                    <td className="td font-medium text-slate-900 tabular-nums">#{i.invoice_id}</td>
                    <td className="td whitespace-nowrap text-xs tabular-nums">{date(i.period_start)} – {date(i.period_end)}</td>
                    <td className="td whitespace-nowrap tabular-nums">{date(i.issue_date)}</td>
                    <td className="td whitespace-nowrap tabular-nums">{date(i.due_date)}</td>
                    <td className="td num whitespace-nowrap font-medium text-slate-900">{money(i.total_amount)}</td>
                    <td className="td num whitespace-nowrap">{money(i.amount_paid)}</td>
                    <td className="td"><Badge>{i.status}</Badge></td>
                    <td className="td text-right"><button className="link text-sm" onClick={(e) => { e.stopPropagation(); setSelected(i.invoice_id); }}>Open</button></td>
                  </tr>
                ))}
              </Table>
            )}
          </Card>
          {can("admin", "lawyer") && <TimeEntries c={c} />}
          {can("client") && (
            <p className="flex items-center gap-2 text-sm text-slate-600"><Info className="h-4 w-4" aria-hidden />
              Invoices are raised by the firm. Time entries and internal notes are not visible to clients.</p>
          )}
        </div>
        {side && (
          <div className="space-y-6">
            {can("lawyer") && c.status !== "Closed" && <LogTimeForm c={c} />}
            {can("admin") && <GenerateInvoiceForm c={c} onCreated={setSelected} />}
          </div>
        )}
      </div>
      {selected != null && <InvoicePanel id={selected} canPay={can("admin")} caseId={c.case_id} onClose={() => setSelected(null)} />}
    </div>
  );
}

function Summary({ icon: Icon, label, value, caption, alert }:
  { icon: typeof Clock; label: string; value: string; caption: string; alert?: boolean }) {
  return (
    <div className="card flex items-start gap-4 p-5">
      <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-lg bg-slate-100 text-slate-700"><Icon className="h-5 w-5" /></div>
      <div className="min-w-0">
        <p className="text-sm font-medium text-slate-600">{label}</p>
        <p className="mt-1 text-xl font-semibold tracking-tight text-slate-900 tabular-nums">{value}</p>
        <p className={`mt-1 text-xs ${alert ? "font-medium text-red-700" : "text-slate-600"}`}>{caption}</p>
      </div>
    </div>
  );
}

function TimeEntries({ c }: { c: CaseDetail }) {
  const q = useQuery({ queryKey: ["time", c.case_id], queryFn: () => ep.listTime(c.case_id) });
  const items = q.data?.items ?? [];
  const total = items.reduce((s, t) => s + Number(t.amount), 0);
  const hours = items.reduce((s, t) => s + Number(t.hours), 0);
  return (
    <Card title="Time entries" flush
      description={q.data ? `${q.data.total} entr${q.data.total === 1 ? "y" : "ies"} · ${hours.toLocaleString("en-IN")} h · ${money(total)} at the lawyers' rates` : undefined}>
      {q.isLoading ? <SkeletonTable rows={4} cols={5} /> : q.error ? <div className="p-5"><ErrorBanner error={parseApiError(q.error)} /></div> :
        items.length === 0 ? <div className="p-5"><EmptyState icon={Clock} title="No billable hours logged">Assigned lawyers log their time here; invoices are built from it.</EmptyState></div> : (
          <Table head={["Date", "Lawyer", "Description", "Hours", "Rate", "Amount"]} numeric={[3, 4, 5]} maxHeight="24rem">
            {items.map((t) => (
              <tr key={t.entry_id}>
                <td className="td whitespace-nowrap tabular-nums">{date(t.work_date)}</td>
                <td className="td whitespace-nowrap">{t.lawyer_name}</td>
                <td className="td max-w-xs"><div className="truncate" title={t.description}>{t.description}</div></td>
                <td className="td num">{Number(t.hours).toFixed(1)}</td>
                <td className="td num whitespace-nowrap">{money(t.hourly_rate)}</td>
                <td className="td num whitespace-nowrap font-medium text-slate-900">{money(t.amount)}</td>
              </tr>
            ))}
          </Table>
        )}
    </Card>
  );
}

const TIME_FIELDS = ["hours", "description", "work_date"] as const;

function LogTimeForm({ c }: { c: CaseDetail }) {
  const qc = useQueryClient();
  const toast = useToast();
  const { register, handleSubmit, setError, reset, formState: { errors } } = useValidatedForm<TimeEntryForm>(timeEntrySchema, {
    hours: "", description: "", work_date: "",
  });
  const { banner, clear, onError } = useSubmitErrors(setError, TIME_FIELDS);
  const m = useMutation({
    mutationFn: (v: TimeEntryForm) => ep.logTime(c.case_id, { hours: v.hours, description: v.description, work_date: v.work_date || undefined }),
    onSuccess: (t) => { toast.success(`Logged ${t.hours} h on ${date(t.work_date)}`, `${money(t.amount)} at ${money(t.hourly_rate)}/h`); reset();
      qc.invalidateQueries({ queryKey: ["time", c.case_id] }); },
    onError,
  });
  return (
    <Card title="Log billable hours" description="Runs log_time_entry(); you must be assigned to the case">
      <form noValidate onSubmit={handleSubmit((v) => { clear(); m.mutate(v); })} className="space-y-5">
        <FormHeader />
        <Field label="Hours" error={errors.hours} hint="0.5 – 24, in steps of 0.5">
          <input inputMode="decimal" className={inputCls(errors.hours)} {...register("hours")} />
        </Field>
        <Field label="Description" error={errors.description}>
          <input className={inputCls(errors.description)} {...register("description")} />
        </Field>
        <Field label="Work date (optional)" error={errors.work_date} hint="Defaults to today (app_today)">
          <input type="date" className={inputCls(errors.work_date)} {...register("work_date")} />
        </Field>
        <ErrorBanner error={banner} />
        <FormActions><Button type="submit" busy={m.isPending} icon={Clock}>Log time</Button></FormActions>
      </form>
    </Card>
  );
}

function GenerateInvoiceForm({ c, onCreated }: { c: CaseDetail; onCreated: (id: number) => void }) {
  const today = useToday();
  return today ? <GenerateInvoiceInner key={today} c={c} today={today} onCreated={onCreated} /> : null;
}

function GenerateInvoiceInner({ c, today, onCreated }: { c: CaseDetail; today: string; onCreated: (id: number) => void }) {
  const qc = useQueryClient();
  const toast = useToast();
  const { register, handleSubmit, setError, formState: { errors } } = useValidatedForm<InvoiceForm>(invoiceSchema, {
    period_start: `${today.slice(0, 8)}01`, period_end: today,
  });
  const { banner, clear, onError } = useSubmitErrors(setError, ["period_start", "period_end"],
    { chk_invoice_period: "period_end", uq_invoice_case_period: "period_start" });
  const m = useMutation({
    mutationFn: (v: InvoiceForm) => ep.generateInvoice(c.case_id, v),
    onSuccess: (i) => {
      toast.success(`Invoice #${i.invoice_id} raised`, `${money(i.total_amount)} · due ${date(i.due_date)}`);
      onCreated(i.invoice_id);
      qc.invalidateQueries({ queryKey: ["case", c.case_id] }); qc.invalidateQueries({ queryKey: ["dashboard"] });
    },
    onError,
  });
  return (
    <Card title="Generate invoice" description="Σ hours × rate for the period, plus 18% GST; due in 30 days">
      <form noValidate onSubmit={handleSubmit((v) => { clear(); m.mutate(v); })} className="space-y-5">
        <FormHeader />
        <div className="grid grid-cols-2 gap-4">
          <Field label="Period start" error={errors.period_start}><input type="date" className={inputCls(errors.period_start)} {...register("period_start")} /></Field>
          <Field label="Period end" error={errors.period_end}><input type="date" className={inputCls(errors.period_end)} {...register("period_end")} /></Field>
        </div>
        <p className="text-xs text-slate-600">The period must end on or before today ({date(today)}) and must not overlap an earlier invoice.</p>
        <ErrorBanner error={banner} />
        <FormActions><Button type="submit" busy={m.isPending} icon={FilePlus2}>Generate invoice</Button></FormActions>
      </form>
    </Card>
  );
}

function InvoicePanel({ id, canPay, caseId, onClose }: { id: number; canPay: boolean; caseId: number; onClose: () => void }) {
  const q = useQuery({ queryKey: ["invoice", id], queryFn: () => ep.getInvoice(id) });
  const inv = q.data;
  return (
    <SlideOver title={`Invoice #${id}`} description={inv ? `${inv.court_case_no ?? ""} · period ${date(inv.period_start)} – ${date(inv.period_end)}` : undefined}
      open onClose={onClose}>
      {q.isLoading ? <SkeletonTable rows={5} cols={2} /> : q.error ? <ErrorBanner error={parseApiError(q.error)} /> : (
        <div className="space-y-6">
          <div className="flex flex-wrap items-center gap-3">
            <Badge>{inv!.status}</Badge>
            <span className="text-sm text-slate-600">Issued {date(inv!.issue_date)} · due {date(inv!.due_date)}</span>
          </div>
          <dl className="divide-y divide-slate-100 rounded-xl border border-slate-200 text-sm">
            {([["Subtotal", money(inv!.subtotal)], ["GST 18%", money(inv!.gst_amount)], ["Total", money(inv!.total_amount)],
               ["Paid", money(inv!.amount_paid)], ["Outstanding", money(inv!.outstanding)]] as const).map(([k, v]) => (
              <div key={k} className={`flex justify-between px-4 py-2.5 ${k === "Total" || k === "Outstanding" ? "font-semibold text-slate-900" : "text-slate-700"}`}>
                <dt>{k}</dt><dd className={`tabular-nums ${k === "Outstanding" && Number(inv!.outstanding) > 0 ? "text-red-700" : ""}`}>{v}</dd>
              </div>
            ))}
          </dl>
          <section>
            <h3 className="section-title">Payments</h3>
            {inv!.payments.length === 0 ? <p className="mt-2 text-sm text-slate-600">No payments yet.</p> : (
              <div className="mt-3 overflow-hidden rounded-xl border border-slate-200">
                <Table head={["#", "Date", "Mode", "Amount"]} numeric={[3]}>
                  {inv!.payments.map((p) => (
                    <tr key={p.payment_no}><td className="td tabular-nums">{p.payment_no}</td><td className="td tabular-nums">{date(p.pay_date)}</td>
                      <td className="td">{p.mode}</td><td className="td num">{money(p.amount)}</td></tr>
                  ))}
                </Table>
              </div>
            )}
          </section>
          {canPay && Number(inv!.outstanding) > 0 && <PaymentForm inv={inv!} caseId={caseId} />}
        </div>
      )}
    </SlideOver>
  );
}

const PAY_FIELDS = ["amount", "mode", "pay_date"] as const;

function PaymentForm({ inv, caseId }: { inv: InvoiceRow; caseId: number }) {
  const qc = useQueryClient();
  const toast = useToast();
  const outstanding = Number(inv.outstanding ?? 0);
  const schema = useMemo(() => paymentSchema(outstanding), [outstanding]);
  const { register, handleSubmit, setError, reset, formState: { errors } } = useValidatedForm<PaymentForm>(schema, {
    amount: "", mode: "NEFT", pay_date: "",
  });
  const { banner, clear, onError } = useSubmitErrors(setError, PAY_FIELDS, { chk_payment_amount_positive: "amount" });
  const m = useMutation({
    mutationFn: (v: PaymentForm) => ep.recordPayment(inv.invoice_id, { amount: v.amount, mode: v.mode, pay_date: v.pay_date || undefined }),
    onSuccess: (r) => {
      toast.success(`Payment #${r.payment_no} recorded`, `Invoice is now ${r.status}, outstanding ${money(r.outstanding)}.`); reset();
      qc.invalidateQueries({ queryKey: ["invoice", inv.invoice_id] }); qc.invalidateQueries({ queryKey: ["case", caseId] });
      qc.invalidateQueries({ queryKey: ["dashboard"] });
    },
    onError,
  });
  return (
    <form noValidate onSubmit={handleSubmit((v) => { clear(); m.mutate(v); })} className="space-y-5 border-t border-slate-200 pt-6">
      <FormHeader><h3 className="section-title">Record payment</h3></FormHeader>
      <p className="-mt-2 text-xs text-slate-600">Runs record_payment(): locks the invoice, rejects overpayment and cash of ₹2,00,000 or more.</p>
      <div className="grid gap-4 sm:grid-cols-3">
        <Field label="Amount (₹)" error={errors.amount} hint={`Outstanding ${money(outstanding)}`} className="sm:col-span-3">
          <input inputMode="decimal" className={inputCls(errors.amount)} {...register("amount")} />
        </Field>
        <Field label="Mode" error={errors.mode} className="sm:col-span-1">
          <select className={inputCls(errors.mode)} {...register("mode")}>{PAYMENT_MODES.map((p) => <option key={p}>{p}</option>)}</select>
        </Field>
        <Field label="Date (optional)" error={errors.pay_date} className="sm:col-span-2">
          <input type="date" className={inputCls(errors.pay_date)} {...register("pay_date")} />
        </Field>
      </div>
      <ErrorBanner error={banner} />
      <FormActions><Button type="submit" busy={m.isPending} icon={Wallet}>Record payment</Button></FormActions>
    </form>
  );
}
