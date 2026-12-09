import { useEffect, useRef, useState, type FormEvent, type KeyboardEvent } from "react";
import { useMutation, useQuery } from "@tanstack/react-query";
import { Link, useSearchParams } from "react-router-dom";
import { Bot, FileText, Briefcase, Send, Trash2, User } from "lucide-react";
import * as ep from "../api/endpoints";
import type { ChatSource, ChatTurn } from "../api/endpoints";
import { Button, Card, EmptyState } from "../components/ui";
import { ErrorBanner } from "../components/forms";
import { usePage } from "../components/pageMeta";
import { parseApiError } from "../lib/errors";

interface Msg extends ChatTurn { sources?: ChatSource[] }

const EXAMPLES_ALL = ["Which of my cases have a hearing in the next two weeks?", "Which documents mention an arbitration clause?",
  "Summarise the most recent legal notice."];
const EXAMPLES_CASE = ["Who are the parties and what are their roles?", "What deadlines come up in this case's documents?",
  "What happened at the last hearing?"];

/** Chat answers come only from records the signed-in user may read (the API retrieves them under
 *  Row-Level Security); a case the user cannot see is a 404 before anything is sent to the model. */
export default function AssistantPage() {
  usePage("Assistant");
  const [sp, setSp] = useSearchParams();
  const caseId = sp.get("case") ? Number(sp.get("case")) : null;
  const cases = useQuery({ queryKey: ["cases", "assistant"], queryFn: () => ep.listCases({ size: 100 }) });
  const [msgs, setMsgs] = useState<Msg[]>([]);
  const [input, setInput] = useState("");
  const end = useRef<HTMLDivElement>(null);
  useEffect(() => { setMsgs([]); }, [caseId]);               // a new scope starts a new conversation
  useEffect(() => { end.current?.scrollIntoView({ behavior: "smooth", block: "end" }); }, [msgs]);

  const m = useMutation({
    mutationFn: (question: string) => ep.chat({
      question, case_id: caseId, history: msgs.slice(-8).map(({ role, content }) => ({ role, content })),
    }),
    onSuccess: (r) => setMsgs((xs) => [...xs, { role: "assistant", content: r.answer, sources: r.sources }]),
  });

  const ask = (q: string) => {
    const question = q.trim();
    if (question.length < 2 || m.isPending) return;
    setMsgs((xs) => [...xs, { role: "user", content: question }]);
    setInput("");
    m.mutate(question);
  };
  const submit = (e: FormEvent) => { e.preventDefault(); ask(input); };
  const onKey = (e: KeyboardEvent<HTMLTextAreaElement>) => {
    if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); ask(input); }
  };
  const scopeCase = cases.data?.items.find((c) => c.case_id === caseId);

  return (
    <div className="space-y-6">
      <div>
        <h1 className="page-title">Assistant</h1>
        <p className="page-subtitle">
          Ask questions about your case files. Answers use only the cases and documents you are allowed to see.
        </p>
      </div>

      <Card>
        <div className="flex flex-col gap-3 sm:flex-row sm:items-end">
          <label className="block flex-1">
            <span className="label">Ask about</span>
            <select className="input" value={caseId ?? ""} aria-label="Case"
              onChange={(e) => setSp(e.target.value ? { case: e.target.value } : {})}>
              <option value="">All my cases</option>
              {cases.data?.items.map((c) => <option key={c.case_id} value={c.case_id}>{c.court_case_no} · {c.title}</option>)}
            </select>
          </label>
          {msgs.length > 0 && <Button variant="secondary" icon={Trash2} onClick={() => setMsgs([])}>New conversation</Button>}
        </div>
        {caseId && scopeCase && (
          <p className="mt-2 text-xs text-slate-600">Answering from <Link className="link" to={`/cases/${caseId}`}>{scopeCase.court_case_no}</Link> only.</p>
        )}
      </Card>

      <Card flush>
        <div className="max-h-[60vh] min-h-[16rem] space-y-4 overflow-y-auto p-5" aria-live="polite">
          {msgs.length === 0 ? (
            <EmptyState icon={Bot} title="Ask a question">
              <span className="flex flex-wrap justify-center gap-2">
                {(caseId ? EXAMPLES_CASE : EXAMPLES_ALL).map((x) => (
                  <button key={x} type="button" onClick={() => ask(x)}
                    className="rounded-full border border-slate-200 px-2.5 py-1 text-xs text-slate-700 hover:bg-slate-50">{x}</button>
                ))}
              </span>
            </EmptyState>
          ) : msgs.map((x, i) => <Bubble key={i} m={x} />)}
          {m.isPending && <p className="flex items-center gap-2 text-sm text-slate-500"><Bot className="h-4 w-4" /> Reading your case files…</p>}
          {m.error && <ErrorBanner error={parseApiError(m.error)} />}
          <div ref={end} />
        </div>
        <form onSubmit={submit} className="flex gap-3 border-t border-slate-200 p-4">
          <label className="flex-1">
            <span className="sr-only">Your question</span>
            <textarea className="input min-h-[2.5rem] resize-y" rows={2} maxLength={2000} value={input}
              placeholder={caseId ? "Ask about this case…" : "Ask about your cases and documents…"}
              onChange={(e) => setInput(e.target.value)} onKeyDown={onKey} />
          </label>
          <Button type="submit" icon={Send} busy={m.isPending} disabled={input.trim().length < 2}>Ask</Button>
        </form>
      </Card>
      <p className="text-xs text-slate-600">
        Answers are generated by an AI model from your files and can be wrong; check the cited documents. Not legal advice.
      </p>
    </div>
  );
}

function Bubble({ m }: { m: Msg }) {
  const mine = m.role === "user";
  return (
    <div className={`flex gap-3 ${mine ? "flex-row-reverse" : ""}`}>
      <div className={`flex h-8 w-8 shrink-0 items-center justify-center rounded-full ${mine ? "bg-brand-600 text-white" : "bg-slate-100 text-slate-700"}`}>
        {mine ? <User className="h-4 w-4" /> : <Bot className="h-4 w-4" />}
      </div>
      <div className={`max-w-[80%] rounded-xl px-4 py-2.5 text-sm ${mine ? "bg-brand-50 text-slate-900" : "bg-slate-50 text-slate-900"}`}>
        <p className="whitespace-pre-wrap">{m.content}</p>
        {!!m.sources?.length && (
          <div className="mt-2 flex flex-wrap gap-1.5 border-t border-slate-200 pt-2">
            {m.sources.map((s) => (
              <Link key={`${s.kind}${s.id}`} to={`/cases/${s.case_id}${s.kind === "document" ? "?tab=documents" : ""}`}
                className="inline-flex max-w-full items-center gap-1 rounded-md border border-slate-200 bg-white px-2 py-0.5 text-xs text-slate-700 hover:bg-slate-100"
                title={s.label}>
                {s.kind === "document" ? <FileText className="h-3 w-3" /> : <Briefcase className="h-3 w-3" />}
                <span className="truncate">{s.kind === "document" ? `doc ${s.id}` : `case ${s.id}`} · {s.label}</span>
              </Link>
            ))}
          </div>
        )}
      </div>
    </div>
  );
}
