import { useEffect, useState, type FormEvent } from "react";
import { useQuery } from "@tanstack/react-query";
import { Link, useSearchParams } from "react-router-dom";
import { ArrowRight, Briefcase, FileSearch, Search, SearchX } from "lucide-react";
import * as ep from "../api/endpoints";
import { Badge, Button, Card, EmptyState } from "../components/ui";
import { ErrorBanner } from "../components/forms";
import { usePage } from "../components/pageMeta";
import { parseApiError } from "../lib/errors";
import { date, safeSnippet } from "../lib/format";
import { FileBadge } from "./case/DocumentsTab";

const EXAMPLES = ["arbitration", "\"legal notice\" -arbitration", "bail", "sale deed Bengaluru", "Section 420 IPC"];

export default function SearchPage() {
  usePage("Search");
  const [sp, setSp] = useSearchParams();
  const q = sp.get("q") ?? "";
  const mode = sp.get("mode") === "semantic" ? "semantic" : "keyword";
  const [input, setInput] = useState(q);
  useEffect(() => setInput(q), [q]);           // the top-bar search also navigates here
  const res = useQuery({ queryKey: ["search", q, mode], queryFn: () => ep.search(q, 20, mode), enabled: q.trim().length >= 2 });
  const submit = (e: FormEvent) => { e.preventDefault(); setSp({ q: input.trim(), mode }); };
  const docs = res.data?.documents ?? [];
  const cases = res.data?.cases ?? [];

  return (
    <div className="space-y-6">
      <div>
        <h1 className="page-title">Search</h1>
        <p className="page-subtitle">
          Search document text by keyword or meaning, and look up case titles.
        </p>
      </div>

      <Card>
        <form onSubmit={submit} role="search" className="flex flex-col gap-3 sm:flex-row">
          <label className="relative flex-1">
            <span className="sr-only">Search query</span>
            <Search className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-slate-500" aria-hidden />
            <input className="input h-10 pl-9" placeholder='e.g. arbitration, "legal notice" -lease' value={input}
              onChange={(e) => setInput(e.target.value)} autoFocus />
          </label>
          <select aria-label="Search mode" className="input h-10 shrink-0 sm:w-40" value={mode}
            onChange={(e) => setSp({ q, mode: e.target.value })}>
            <option value="keyword">Keyword</option>
            <option value="semantic">Semantic</option>
          </select>
          <Button type="submit" className="h-10">Search</Button>
        </form>
        <div className="mt-3 flex flex-wrap items-center gap-2 text-xs">
          <span className="text-slate-600">Try:</span>
          {EXAMPLES.map((x) => (
            <button key={x} onClick={() => setSp({ q: x, mode })}
              className="rounded-full border border-slate-200 bg-white px-2.5 py-1 font-medium text-slate-700 hover:border-brand-300 hover:text-brand-700">{x}</button>
          ))}
        </div>
        {mode === "keyword" ? <p className="mt-3 text-xs text-slate-600">
          Quotes match a phrase, <code>-word</code> excludes a word, <code>or</code> matches either side
          (PostgreSQL <code>websearch_to_tsquery</code>, ranked with <code>ts_rank</code>).
        </p> : <p className="mt-3 text-xs text-slate-600">Describe what you are looking for in plain English.</p>}
      </Card>

      {q.trim().length < 2 ? (
        <EmptyState icon={FileSearch} title="Search documents and cases">Type at least 2 characters, or pick an example above.</EmptyState>
      ) : res.isLoading ? (
        <div className="space-y-3" aria-busy="true">
          {Array.from({ length: 4 }).map((_, i) => <div key={i} className="card space-y-2 p-5"><div className="skeleton h-4 w-1/3" /><div className="skeleton h-3" /><div className="skeleton h-3 w-2/3" /></div>)}
        </div>
      ) : res.error ? <ErrorBanner error={parseApiError(res.error)} /> : docs.length + cases.length === 0 ? (
        <EmptyState icon={SearchX} title={`No results for “${q}”`}>Check the spelling, try fewer words, or remove an excluded term.</EmptyState>
      ) : (
        <div className="grid gap-6 xl:grid-cols-3">
          <section className="space-y-3 xl:col-span-2" aria-label="Document results">
            <h2 className="section-title">Documents <span className="font-normal text-slate-600">({docs.length})</span></h2>
            {docs.length === 0 ? <p className="text-sm text-slate-600">No document text matches.</p> : docs.map((d) => (
              <Link key={d.doc_id} to={`/cases/${d.case_id}?tab=documents`}
                className="card group block p-5 transition-colors hover:border-brand-300">
                <div className="flex items-start gap-4">
                  <FileBadge format={d.file_format} className="hidden sm:flex" />
                  <div className="min-w-0 flex-1">
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="font-medium text-slate-900 group-hover:text-brand-700">{d.title}</span>
                      <Badge>{d.doc_type}</Badge>
                    </div>
                    <p className="mt-0.5 text-xs text-slate-600">
                      <span className="font-mono">{d.court_case_no}</span> · uploaded {date(d.upload_date)} · relevance {Number(d.rank).toFixed(3)}
                    </p>
                    {/* snippet is HTML-escaped first; only <mark> from ts_headline is re-enabled (format.safeSnippet) */}
                    <p className="mt-2 text-sm leading-relaxed text-slate-700" dangerouslySetInnerHTML={{ __html: `…${safeSnippet(d.snippet)}…` }} />
                  </div>
                  <ArrowRight className="mt-1 h-4 w-4 shrink-0 text-slate-400 group-hover:text-brand-600" aria-hidden />
                </div>
              </Link>
            ))}
          </section>
          <section className="space-y-3" aria-label="Case results">
            <h2 className="section-title">Cases <span className="font-normal text-slate-600">({cases.length})</span></h2>
            {cases.length === 0 ? <p className="text-sm text-slate-600">No case title matches.</p> : (
              <Card flush>
                <ul className="divide-y divide-slate-100">
                  {cases.map((c) => (
                    <li key={c.case_id}>
                      <Link to={`/cases/${c.case_id}`} className="flex gap-3 px-5 py-4 hover:bg-slate-50">
                        <Briefcase className="mt-0.5 h-4 w-4 shrink-0 text-slate-500" aria-hidden />
                        <div className="min-w-0">
                          <p className="font-mono text-xs text-slate-600">{c.court_case_no}</p>
                          <p className="truncate font-medium text-slate-900" title={c.title}>{c.title}</p>
                          <div className="mt-1 flex gap-1.5"><Badge>{c.status}</Badge><Badge>{c.case_type}</Badge></div>
                        </div>
                      </Link>
                    </li>
                  ))}
                </ul>
              </Card>
            )}
          </section>
        </div>
      )}
    </div>
  );
}
