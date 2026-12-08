import { Fragment, useMemo, useRef, useState, type DragEvent } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Controller } from "react-hook-form";
import { ChevronRight, Download, File as FileIcon, FileText, FileType2, FileUp, FolderOpen, UploadCloud, X } from "lucide-react";
import { api } from "../../api/client";
import * as ep from "../../api/endpoints";
import { useAuth } from "../../auth/AuthContext";
import { Button, Card, DL, EmptyState, SlideOver, Table } from "../../components/ui";
import {
  ErrorBanner, Field, FormHeader, inputCls, useSubmitErrors, useValidatedForm,
} from "../../components/forms";
import { useToast } from "../../components/toast";
import { DOC_TYPES } from "../../lib/enums";
import { uploadSchema, type UploadForm } from "../../lib/schemas";
import { parseApiError } from "../../lib/errors";
import { bytes, date } from "../../lib/format";
import type { CaseDetail } from "../../lib/types";
import { inFlight } from "../../lib/insights";
import { AnalysisBadge, InsightsPanel } from "./InsightsPanel";

const WHEN_SHORT = (n: number) => (n === 0 ? "today" : `in ${n} day${n === 1 ? "" : "s"}`);

/** Neutral tile with an icon per format (colour is reserved for status badges). */
export function FileBadge({ format, className = "" }: { format: string; className?: string }) {
  const f = format.toLowerCase();
  const Icon = f === "pdf" ? FileType2 : f === "docx" ? FileText : f === "txt" ? FileText : FileIcon;
  return (
    <div className={`flex h-9 w-9 shrink-0 flex-col items-center justify-center rounded-lg border border-slate-200 bg-slate-50 text-slate-600 ${className}`}
      aria-hidden>
      <Icon className="h-4 w-4" />
      <span className="text-[8px] font-semibold uppercase leading-none tracking-wide">{f}</span>
    </div>
  );
}

const POLL_MS = 1500;
const POLL_FOR_MS = 90_000;     // after mount / upload / re-analyse; seeded-but-unanalysed docs stay Pending forever

export default function DocumentsTab({ c }: { c: CaseDetail }) {
  const { can } = useAuth();
  const qc = useQueryClient();
  const toast = useToast();
  const [viewing, setViewing] = useState<number | null>(null);
  const [open, setOpen] = useState<Set<number>>(new Set());
  const [pollUntil, setPollUntil] = useState(() => Date.now() + POLL_FOR_MS);
  const canUpload = can("admin", "lawyer");

  // insights carry each document's live analysis_status; poll while any is Pending / Processing
  const iq = useQuery({
    queryKey: ["insights", c.case_id],
    queryFn: () => ep.caseInsights(c.case_id),
    refetchInterval: (q) =>
      q.state.data?.documents.some((d) => inFlight(d.analysis_status)) && Date.now() < pollUntil ? POLL_MS : false,
  });
  const byDoc = useMemo(() => new Map((iq.data?.documents ?? []).map((d) => [d.doc_id, d])), [iq.data]);
  const statusOf = (d: { doc_id: number; analysis_status: string }) => byDoc.get(d.doc_id)?.analysis_status ?? d.analysis_status;
  const pollAgain = () => setPollUntil(Date.now() + POLL_FOR_MS);

  const re = useMutation({
    mutationFn: (docId: number) => ep.reanalyze(docId),
    onSuccess: (r) => {
      toast.success("Re-analysis queued", `Document ${r.doc_id}: ${r.message}`);
      pollAgain();
      qc.invalidateQueries({ queryKey: ["insights", c.case_id] });
    },
    onError: (e) => toast.error("Re-analysis refused", parseApiError(e).message),
  });
  const toggle = (id: number) => setOpen((s) => { const n = new Set(s); if (n.has(id)) n.delete(id); else n.add(id); return n; });

  return (
    <div className="grid gap-6 xl:grid-cols-3">
      <Card title="Documents" flush className={canUpload ? "xl:col-span-2" : "xl:col-span-3"}
        description="Text is extracted on upload, indexed for full-text search and analysed (parties, dates, citations, clauses, deadlines)">
        {c.documents.length === 0 ? (
          <div className="p-5">
            <EmptyState icon={FolderOpen} title="No documents yet">
              {canUpload ? "Drop a pdf, docx or txt file on the upload panel to add the first one." : "Documents filed on this case will appear here."}
            </EmptyState>
          </div>
        ) : (
          <Table head={["", "Document", "Analysis", "Type", "Uploaded", "Size", ""]} numeric={[5]}>
            {c.documents.map((d) => (
              <Fragment key={d.doc_id}>
              <tr className={`cursor-pointer ${viewing === d.doc_id ? "bg-brand-50/60" : ""}`} onClick={() => toggle(d.doc_id)}>
                <td className="td w-8 pr-0">
                  <button aria-expanded={open.has(d.doc_id)} aria-label={`${open.has(d.doc_id) ? "Hide" : "Show"} insights for ${d.title}`}
                    className="rounded p-1 text-slate-500 hover:bg-slate-100" onClick={(e) => { e.stopPropagation(); toggle(d.doc_id); }}>
                    <ChevronRight className={`h-4 w-4 transition-transform ${open.has(d.doc_id) ? "rotate-90" : ""}`} />
                  </button>
                </td>
                <td className="td max-w-xs">
                  <div className="flex items-center gap-3">
                    <FileBadge format={d.file_format} />
                    <div className="min-w-0">
                      <div className="truncate font-medium text-slate-900" title={d.title}>{d.title}</div>
                      <div className="truncate text-xs text-slate-600">{d.file_name ?? `${d.doc_id}.${d.file_format}`}</div>
                    </div>
                  </div>
                </td>
                <td className="td"><AnalysisBadge status={statusOf(d)} />
                  {(() => { const u = byDoc.get(d.doc_id)?.deadlines.find((x) => x.status === "urgent");
                    return u ? <div className="mt-1 text-xs font-medium text-red-700">deadline {WHEN_SHORT(u.days_left)}</div> : null; })()}
                </td>
                <td className="td whitespace-nowrap">{d.doc_type}
                  {d.hearing_no ? <div className="text-xs text-slate-600">hearing #{d.hearing_no}</div> : null}</td>
                <td className="td whitespace-nowrap tabular-nums">{date(d.upload_date)}</td>
                <td className="td num whitespace-nowrap">{bytes(d.file_size_bytes)}</td>
                <td className="td text-right">
                  <button className="link text-sm" onClick={(e) => { e.stopPropagation(); setViewing(d.doc_id); }}>View text</button>
                </td>
              </tr>
              {open.has(d.doc_id) && (
                <tr className="bg-slate-50/60 hover:bg-slate-50/60">
                  <td />
                  <td colSpan={6} className="px-4 pb-5 pt-2">
                    {iq.error ? <ErrorBanner error={parseApiError(iq.error)} /> : (
                      <InsightsPanel ins={byDoc.get(d.doc_id)} canReanalyse={canUpload}
                        busy={re.isPending && re.variables === d.doc_id} onReanalyse={() => re.mutate(d.doc_id)} />
                    )}
                  </td>
                </tr>
              )}
              </Fragment>
            ))}
          </Table>
        )}
      </Card>
      {canUpload && <UploadCard c={c} onUploaded={pollAgain} />}
      {viewing != null && <Viewer docId={viewing} onClose={() => setViewing(null)} />}
    </div>
  );
}

async function downloadText(docId: number, title: string) {
  // fetched with the bearer token (a bare <a href> would not send it)
  const r = await api.get(`/documents/${docId}/download`, { responseType: "blob" });
  const url = URL.createObjectURL(r.data as Blob);
  const a = document.createElement("a");
  a.href = url; a.download = `${title.replace(/[^\w.-]+/g, "_") || docId}.txt`; a.click(); URL.revokeObjectURL(url);
}

function Viewer({ docId, onClose }: { docId: number; onClose: () => void }) {
  const q = useQuery({ queryKey: ["document", docId], queryFn: () => ep.getDocument(docId) });
  const d = q.data;
  return (
    <SlideOver title={d ? d.title : "Document"} description={d ? `${d.doc_type} · ${d.file_name ?? ""}` : undefined} open onClose={onClose} wide>
      {q.isLoading ? (
        <div className="space-y-3" aria-busy="true">
          <div className="skeleton h-4 w-1/2" /><div className="skeleton h-4 w-1/3" />
          {Array.from({ length: 10 }).map((_, i) => <div key={i} className="skeleton h-3" />)}
        </div>
      ) : q.error ? <ErrorBanner error={parseApiError(q.error)} /> : (
        <div className="space-y-5">
          <div className="flex flex-wrap items-start justify-between gap-4">
            <DL items={[
              ["Type", d!.doc_type], ["Format", d!.file_format.toUpperCase()], ["Uploaded", date(d!.upload_date)],
              ["Original size", bytes(d!.file_size_bytes)], ["Extracted text", `${d!.content_text.length.toLocaleString("en-IN")} characters`],
              ["Analysis", <AnalysisBadge key="a" status={d!.analysis_status} />],
            ]} />
            <Button variant="secondary" size="sm" icon={Download} onClick={() => downloadText(docId, d!.title)}>Download .txt</Button>
          </div>
          {/* rendered as text: React escapes it, so an uploaded document can never inject HTML */}
          <pre className="whitespace-pre-wrap rounded-lg border border-slate-200 bg-slate-50 p-5 font-serif text-[13px] leading-relaxed text-slate-800">
            {d!.content_text}
          </pre>
        </div>
      )}
    </SlideOver>
  );
}

const UP_FIELDS = ["doc_type", "title", "file"] as const;

function UploadCard({ c, onUploaded }: { c: CaseDetail; onUploaded: () => void }) {
  const qc = useQueryClient();
  const toast = useToast();
  const schema = useMemo(() => uploadSchema(c.case_type), [c.case_type]);
  const defaultType = ({ Criminal: "FIR", Family: "Petition", Civil: "Contract", Property: "Sale Deed" } as Record<string, string>)[c.case_type] ?? "Affidavit";
  const { control, register, handleSubmit, setError, reset, formState: { errors } } = useValidatedForm<UploadForm>(schema, {
    doc_type: defaultType, title: "", file: null,
  });
  const { banner, clear, onError } = useSubmitErrors(setError, UP_FIELDS);
  const [drag, setDrag] = useState(false);
  const input = useRef<HTMLInputElement>(null);
  const m = useMutation({
    mutationFn: (v: UploadForm) => {
      const fd = new FormData();
      fd.append("doc_type", v.doc_type);
      if (v.title) fd.append("title", v.title);
      if (v.file) fd.append("file", v.file);
      return ep.uploadDocument(c.case_id, fd);
    },
    onSuccess: (d) => {
      toast.success(`Uploaded "${d.title}"`, `${d.extracted_chars.toLocaleString("en-IN")} characters extracted and indexed; analysis running.`);
      onUploaded();
      reset({ doc_type: defaultType, title: "", file: null });
      if (input.current) input.current.value = "";
      qc.invalidateQueries({ queryKey: ["case", c.case_id] });
      qc.invalidateQueries({ queryKey: ["insights", c.case_id] });
      qc.invalidateQueries({ queryKey: ["search"] });
    },
    onError,
  });

  return (
    <Card title="Upload document" description="pdf · docx · txt, up to 10 MB">
      <form noValidate onSubmit={handleSubmit((v) => { clear(); m.mutate(v); })} className="space-y-5">
        <FormHeader />
        <Controller control={control} name="file" render={({ field }) => {
          const take = (f?: File | null) => field.onChange(f ?? null);
          const onDrop = (e: DragEvent) => { e.preventDefault(); setDrag(false); take(e.dataTransfer.files?.[0]); };
          const file = field.value instanceof File ? field.value : null;
          return (
            <Field label="File" error={errors.file as never}>
              <div role="button" tabIndex={0}
                onDragOver={(e) => { e.preventDefault(); setDrag(true); }} onDragLeave={() => setDrag(false)} onDrop={onDrop}
                onClick={() => input.current?.click()}
                onKeyDown={(e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); input.current?.click(); } }}
                className={`flex cursor-pointer flex-col items-center justify-center rounded-xl border-2 border-dashed px-4 py-8 text-center transition-colors
                  ${drag ? "border-brand-500 bg-brand-50" : errors.file ? "border-red-300 bg-red-50/40" : "border-slate-300 hover:border-brand-400 hover:bg-slate-50"}`}>
                {file ? (
                  <div className="flex w-full items-center gap-3 text-left">
                    <FileBadge format={file.name.split(".").pop() ?? ""} />
                    <div className="min-w-0 flex-1">
                      <p className="truncate font-medium text-slate-900">{file.name}</p>
                      <p className="text-xs text-slate-600">{bytes(file.size)}</p>
                    </div>
                    <button type="button" aria-label="Remove file" className="rounded p-1 text-slate-500 hover:bg-slate-100"
                      onClick={(e) => { e.stopPropagation(); take(null); if (input.current) input.current.value = ""; }}>
                      <X className="h-4 w-4" />
                    </button>
                  </div>
                ) : (
                  <>
                    <UploadCloud className={`h-8 w-8 ${drag ? "text-brand-600" : "text-slate-400"}`} aria-hidden />
                    <p className="mt-2 text-sm text-slate-700"><span className="link">Click to browse</span> or drag a file here</p>
                    <p className="mt-1 text-xs text-slate-600">The text is extracted, stored for search and analysed</p>
                  </>
                )}
                <input ref={input} type="file" className="hidden" onChange={(e) => take(e.target.files?.[0])} />
              </div>
            </Field>
          );
        }} />
        <Field label="Document type" error={errors.doc_type} hint={`Some types only fit certain cases (this is a ${c.case_type} case)`}>
          <select className={inputCls(errors.doc_type)} {...register("doc_type")}>
            {DOC_TYPES.map((t) => <option key={t}>{t}</option>)}
          </select>
        </Field>
        <Field label="Title (optional)" error={errors.title} hint="Defaults to the file name">
          <input className={inputCls(errors.title)} {...register("title")} />
        </Field>
        <ErrorBanner error={banner} />
        <Button type="submit" busy={m.isPending} icon={FileUp} className="w-full">Upload</Button>
      </form>
    </Card>
  );
}
