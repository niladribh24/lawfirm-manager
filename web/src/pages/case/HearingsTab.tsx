import { useMemo, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { CalendarPlus, CalendarX2, CheckCircle2, Clock } from "lucide-react";
import * as ep from "../../api/endpoints";
import { useAuth } from "../../auth/AuthContext";
import { Badge, Button, Card, EmptyState, Modal, SlideOver } from "../../components/ui";
import {
  ErrorBanner, Field, FormActions, FormHeader, inputCls, useSubmitErrors, useValidatedForm,
} from "../../components/forms";
import { useToast } from "../../components/toast";
import { HEARING_OUTCOMES, HEARING_PURPOSES } from "../../lib/enums";
import { hearingSchema, outcomeSchema, type HearingForm, type OutcomeForm } from "../../lib/schemas";
import { date } from "../../lib/format";
import type { CaseDetail, Hearing } from "../../lib/types";

export default function HearingsTab({ c }: { c: CaseDetail }) {
  const { can } = useAuth();
  // "today" is the database's app_today() (pinned to 2026-11-30 for the seeded data), not the PC clock
  const today = useQuery({ queryKey: ["dashboard"], queryFn: ep.dashboard }).data?.today ?? null;
  const [scheduling, setScheduling] = useState(false);
  const [recording, setRecording] = useState<Hearing | null>(null);
  const canSchedule = can("admin", "lawyer") && c.status !== "Closed";

  return (
    <Card title="Hearings" description={`Strictly increasing dates, judge from ${c.court_name}`}
      actions={canSchedule && <Button size="sm" icon={CalendarPlus} onClick={() => setScheduling(true)}>Schedule hearing</Button>}>
      {c.hearings.length === 0 ? (
        <EmptyState icon={CalendarX2} title="No hearings yet"
          action={canSchedule ? <Button icon={CalendarPlus} onClick={() => setScheduling(true)}>Schedule the first hearing</Button> : undefined} />
      ) : (
        <ol className="relative ml-2 space-y-6 border-l border-slate-200 pl-6">
          {c.hearings.map((h) => {
            const done = !!h.outcome;
            const canRecord = can("lawyer") && !done && !!today && h.hearing_date <= today && c.status !== "Closed";
            return (
              <li key={h.hearing_no} className="relative">
                <span className={`absolute -left-[33px] flex h-5 w-5 items-center justify-center rounded-full ring-4 ring-white
                  ${done ? "bg-slate-900 text-white" : "bg-amber-100 text-amber-700"}`} aria-hidden>
                  {done ? <CheckCircle2 className="h-3.5 w-3.5" /> : <Clock className="h-3 w-3" />}
                </span>
                <div className="flex flex-wrap items-center gap-2">
                  <span className="font-semibold text-slate-900 tabular-nums">{date(h.hearing_date)}</span>
                  <span className="text-slate-600">#{h.hearing_no} · {h.purpose}</span>
                  {done ? <Badge>{h.outcome}</Badge> : <Badge tone="Scheduled">Scheduled</Badge>}
                </div>
                <p className="mt-0.5 text-sm text-slate-600">{h.judge_name}{h.next_date ? ` · next hearing ${date(h.next_date)}` : ""}</p>
                {canRecord && <Button size="sm" variant="secondary" className="mt-2" onClick={() => setRecording(h)}>Record outcome</Button>}
              </li>
            );
          })}
        </ol>
      )}
      {can("lawyer") && today && <p className="mt-5 text-xs text-slate-600">Outcomes can be recorded once the hearing date is reached (today: {date(today)}).</p>}
      {scheduling && <ScheduleSlideOver c={c} onClose={() => setScheduling(false)} />}
      {recording && <OutcomeModal c={c} h={recording} onClose={() => setRecording(null)} />}
    </Card>
  );
}

const H_FIELDS = ["hearing_date", "purpose", "judge_id"] as const;

function ScheduleSlideOver({ c, onClose }: { c: CaseDetail; onClose: () => void }) {
  const qc = useQueryClient();
  const toast = useToast();
  const courts = useQuery({ queryKey: ["courts"], queryFn: ep.courts });
  const judges = courts.data?.find((x) => x.court_id === c.court_id)?.judges ?? [];
  const last = c.hearings[c.hearings.length - 1]?.hearing_date;
  const schema = useMemo(() => hearingSchema(c.filing_date, last), [c.filing_date, last]);
  const { register, handleSubmit, setError, formState: { errors } } = useValidatedForm<HearingForm>(schema, {
    hearing_date: "", purpose: c.hearings.length ? "Evidence" : "First Hearing", judge_id: "",
  });
  const { banner, clear, onError } = useSubmitErrors(setError, H_FIELDS);
  const m = useMutation({
    mutationFn: (v: HearingForm) => ep.scheduleHearing(c.case_id, {
      hearing_date: v.hearing_date, purpose: v.purpose, judge_id: Number(v.judge_id) || v.judge_id,
    }),
    onSuccess: (h) => { toast.success(`Hearing #${h.hearing_no} scheduled`, `${date(h.hearing_date)} · ${h.purpose}`); onClose();
      qc.invalidateQueries({ queryKey: ["case", c.case_id] }); qc.invalidateQueries({ queryKey: ["dashboard"] }); },
    onError,
  });
  return (
    <SlideOver title="Schedule hearing" description="Runs schedule_hearing(): numbers the hearing and links the previous one" open onClose={onClose}>
      <form noValidate onSubmit={handleSubmit((v) => { clear(); m.mutate(v); })} className="space-y-5">
        <FormHeader />
        <Field label="Date" error={errors.hearing_date} hint={`Filed ${date(c.filing_date)}${last ? ` · last hearing ${date(last)}` : ""}`}>
          <input type="date" className={inputCls(errors.hearing_date)} {...register("hearing_date")} />
        </Field>
        <Field label="Purpose" error={errors.purpose}>
          <select className={inputCls(errors.purpose)} {...register("purpose")}>{HEARING_PURPOSES.map((p) => <option key={p}>{p}</option>)}</select>
        </Field>
        <Field label="Judge" error={errors.judge_id} hint="Only judges sitting at this case's court">
          <select className={inputCls(errors.judge_id)} {...register("judge_id")}>
            <option value="">Select…</option>
            {judges.map((j) => <option key={j.judge_id} value={j.judge_id}>{j.name} · {j.designation}</option>)}
          </select>
        </Field>
        <ErrorBanner error={banner} />
        <FormActions><Button type="button" variant="secondary" onClick={onClose}>Cancel</Button><Button type="submit" busy={m.isPending}>Schedule</Button></FormActions>
      </form>
    </SlideOver>
  );
}

function OutcomeModal({ c, h, onClose }: { c: CaseDetail; h: Hearing; onClose: () => void }) {
  const qc = useQueryClient();
  const toast = useToast();
  const schema = useMemo(() => outcomeSchema(c.case_type), [c.case_type]);
  const { register, handleSubmit, setError, formState: { errors } } = useValidatedForm<OutcomeForm>(schema, { outcome: "Adjourned" });
  const { banner, clear, onError } = useSubmitErrors(setError, ["outcome"]);
  const m = useMutation({
    mutationFn: (v: OutcomeForm) => ep.recordOutcome(c.case_id, h.hearing_no, v),
    onSuccess: (r) => { toast.success("Outcome recorded", `Case status is now ${r.case_status}`); onClose();
      qc.invalidateQueries({ queryKey: ["case", c.case_id] }); qc.invalidateQueries({ queryKey: ["cases"] });
      qc.invalidateQueries({ queryKey: ["lawyer-directory"] }); },
    onError,
  });
  return (
    <Modal title={`Record outcome · hearing #${h.hearing_no}`} description={`${date(h.hearing_date)} · ${h.purpose}. A final outcome closes the case.`}
      open onClose={onClose}>
      <form noValidate onSubmit={handleSubmit((v) => { clear(); m.mutate(v); })} className="space-y-5">
        <FormHeader />
        <Field label="Outcome" error={errors.outcome}>
          <select className={inputCls(errors.outcome)} {...register("outcome")}>{HEARING_OUTCOMES.map((o) => <option key={o}>{o}</option>)}</select>
        </Field>
        <ErrorBanner error={banner} />
        <FormActions><Button type="button" variant="secondary" onClick={onClose}>Cancel</Button><Button type="submit" busy={m.isPending}>Save outcome</Button></FormActions>
      </form>
    </Modal>
  );
}
