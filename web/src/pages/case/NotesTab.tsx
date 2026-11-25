import { useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Lock, MessageSquarePlus, NotebookPen } from "lucide-react";
import { useAuth } from "../../auth/AuthContext";
import * as ep from "../../api/endpoints";
import { Badge, Button, Card, EmptyState } from "../../components/ui";
import {
  ErrorBanner, Field, FormActions, FormHeader, inputCls, useSubmitErrors, useValidatedForm,
} from "../../components/forms";
import { useToast } from "../../components/toast";
import { NOTE_TYPES } from "../../lib/enums";
import { noteSchema, type NoteForm } from "../../lib/schemas";
import { date } from "../../lib/format";
import type { CaseDetail } from "../../lib/types";

export default function NotesTab({ c }: { c: CaseDetail }) {
  const { can } = useAuth();
  const notes = [...(c.notes ?? [])].reverse();
  const [type, setType] = useState("");
  const shown = type ? notes.filter((n) => n.note_type === type) : notes;
  const canWrite = can("lawyer");

  return (
    <div className="grid gap-6 xl:grid-cols-3">
      <Card title="Internal notes" flush className={canWrite ? "xl:col-span-2" : "xl:col-span-3"}
        description={<span className="inline-flex items-center gap-1.5"><Lock className="h-3.5 w-3.5" aria-hidden />Never visible to clients (no grant on case_note for role_client)</span>}
        actions={notes.length > 0 && (
          <label><span className="sr-only">Filter by note type</span>
            <select className="input h-8 w-44 py-1 text-xs" value={type} onChange={(e) => setType(e.target.value)}>
              <option value="">All types</option>
              {NOTE_TYPES.map((t) => <option key={t}>{t}</option>)}
            </select>
          </label>
        )}>
        {shown.length === 0 ? (
          <div className="p-5">
            <EmptyState icon={NotebookPen} title={type ? `No ${type} notes` : "No notes yet"}>
              {canWrite ? "Record research, meetings and strategy here. Only assigned lawyers can write notes." :
                "Assigned lawyers record research, meetings and strategy here."}
            </EmptyState>
          </div>
        ) : (
          <ul className="divide-y divide-slate-100">
            {shown.map((n) => {
              const initials = n.lawyer_name.split(/\s+/).map((w) => w[0]).slice(0, 2).join("").toUpperCase();
              return (
                <li key={n.note_id} className="flex gap-4 px-5 py-4">
                  <div className="flex h-9 w-9 shrink-0 items-center justify-center rounded-full bg-slate-100 text-xs font-semibold text-slate-700" aria-hidden>
                    {initials}
                  </div>
                  <div className="min-w-0 flex-1">
                    <div className="flex flex-wrap items-center gap-x-2 gap-y-1">
                      <span className="font-medium text-slate-900">{n.lawyer_name}</span>
                      <Badge>{n.note_type}</Badge>
                      <span className="text-xs tabular-nums text-slate-600">{date(n.created_on)}</span>
                    </div>
                    <p className="mt-1 whitespace-pre-line text-sm leading-relaxed text-slate-700">{n.content}</p>
                  </div>
                </li>
              );
            })}
          </ul>
        )}
      </Card>
      {canWrite && <NoteFormCard c={c} />}
    </div>
  );
}

function NoteFormCard({ c }: { c: CaseDetail }) {
  const qc = useQueryClient();
  const toast = useToast();
  const { register, handleSubmit, setError, reset, watch, formState: { errors } } = useValidatedForm<NoteForm>(noteSchema, {
    note_type: "Strategy", content: "",
  });
  const { banner, clear, onError } = useSubmitErrors(setError, ["note_type", "content"]);
  const len = (watch("content") ?? "").length;
  const m = useMutation({
    mutationFn: (v: NoteForm) => ep.addNote(c.case_id, v),
    onSuccess: (n) => { toast.success("Note added", `${n.note_type} · visible to the firm only`); reset({ note_type: n.note_type, content: "" });
      qc.invalidateQueries({ queryKey: ["case", c.case_id] }); },
    onError,
  });
  return (
    <Card title="Add note" description="Runs add_case_note(); only lawyers assigned to this case">
      <form noValidate onSubmit={handleSubmit((v) => { clear(); m.mutate(v); })} className="space-y-5">
        <FormHeader />
        <Field label="Type" error={errors.note_type}>
          <select className={inputCls(errors.note_type)} {...register("note_type")}>{NOTE_TYPES.map((t) => <option key={t}>{t}</option>)}</select>
        </Field>
        <Field label="Note" error={errors.content} hint={`${len.toLocaleString("en-IN")} / 4,000 characters`}>
          <textarea rows={7} className={inputCls(errors.content)} {...register("content")} />
        </Field>
        <ErrorBanner error={banner} />
        <FormActions><Button type="submit" busy={m.isPending} icon={MessageSquarePlus}>Add note</Button></FormActions>
      </form>
    </Card>
  );
}
