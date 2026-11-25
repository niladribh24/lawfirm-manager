import { Children, isValidElement, type ReactNode } from "react";
import { Link } from "react-router-dom";
import ReactMarkdown, { type Components } from "react-markdown";
import remarkGfm from "remark-gfm";
import { ArrowLeft, Briefcase } from "lucide-react";
import guide from "../../../docs/USER_GUIDE.md?raw";
import { useAuth } from "../auth/AuthContext";
import Layout from "../components/Layout";
import { usePage } from "../components/pageMeta";
import { Spinner } from "../components/ui";

/** Plain text of a heading's children, for ids and the table of contents. */
function textOf(node: ReactNode): string {
  return Children.toArray(node).map((c) => (typeof c === "string" || typeof c === "number" ? String(c)
    : isValidElement<{ children?: ReactNode }>(c) ? textOf(c.props.children) : "")).join("");
}
const slug = (s: string) => s.toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "");

const TOC = [...guide.matchAll(/^## (.+)$/gm)].map((m) => ({ title: m[1].replace(/[`*]/g, ""), id: slug(m[1].replace(/[`*]/g, "")) }));

const components: Components = {
  h2: ({ children }) => <h2 id={slug(textOf(children))} className="scroll-mt-20">{children}</h2>,
  h3: ({ children }) => <h3 id={slug(textOf(children))} className="scroll-mt-20">{children}</h3>,
  // GitHub renders ```mermaid blocks as diagrams; here the source is shown as a labelled block
  pre: ({ children }) => {
    const child = Children.toArray(children)[0];
    const cls = isValidElement<{ className?: string }>(child) ? child.props.className ?? "" : "";
    return (
      <div className="not-prose my-5 overflow-hidden rounded-xl border border-slate-200">
        {cls.includes("mermaid") && <div className="border-b border-slate-200 bg-slate-50 px-4 py-1.5 text-xs font-medium text-slate-600">
          Diagram (Mermaid source; rendered as a picture on GitHub)</div>}
        <pre className="overflow-x-auto bg-white p-4 font-mono text-xs leading-relaxed text-slate-800">{children}</pre>
      </div>
    );
  },
  table: ({ children }) => <div className="not-prose my-5 overflow-x-auto rounded-xl border border-slate-200">
    <table className="min-w-full divide-y divide-slate-200 text-sm">{children}</table></div>,
  th: ({ children, style }) => <th style={style} className="bg-slate-50 px-3 py-2 text-left text-xs font-semibold uppercase tracking-wide text-slate-600">{children}</th>,
  td: ({ children, style }) => <td style={style} className="border-t border-slate-100 px-3 py-2 align-top text-slate-700">{children}</td>,
  a: ({ href, children }) => href?.startsWith("#") || /^https?:/.test(href ?? "")
    ? <a href={href} className="text-brand-600 hover:text-brand-700" {...(/^https?:/.test(href ?? "") ? { target: "_blank", rel: "noreferrer" } : {})}>{children}</a>
    : <span className="font-medium text-slate-900">{children}</span>,   // repo-relative links (../README.md) have no page here
};

function Guide() {
  return (
    <div className="grid gap-8 xl:grid-cols-[minmax(0,1fr)_14rem]">
      <article className="card prose prose-slate max-w-none p-6 prose-headings:tracking-tight prose-h1:text-2xl prose-h2:mt-10 prose-h2:border-t
                          prose-h2:border-slate-200 prose-h2:pt-8 prose-h2:text-xl prose-code:rounded prose-code:bg-slate-100 prose-code:px-1
                          prose-code:py-0.5 prose-code:font-medium prose-code:before:content-none prose-code:after:content-none sm:p-10">
        {/* react-markdown never renders raw HTML from the file (no rehype-raw) */}
        <ReactMarkdown remarkPlugins={[remarkGfm]} components={components}>{guide}</ReactMarkdown>
      </article>
      <nav aria-label="On this page" className="hidden xl:block">
        <div className="sticky top-20">
          <p className="text-xs font-semibold uppercase tracking-wide text-slate-600">On this page</p>
          <ul className="mt-3 space-y-1.5 border-l border-slate-200 text-sm">
            {TOC.map((t) => <li key={t.id}><a href={`#${t.id}`} className="-ml-px block border-l border-transparent pl-3 text-slate-600 hover:border-slate-400 hover:text-slate-900">{t.title}</a></li>)}
          </ul>
        </div>
      </nav>
    </div>
  );
}

/** Public route: inside the app shell when signed in, a minimal shell when signed out. */
export default function HelpPage() {
  const { user, loading } = useAuth();
  usePage("Help");
  if (loading) return <div className="p-10"><Spinner /></div>;
  if (user) return <Layout><Guide /></Layout>;
  return (
    <div className="min-h-screen">
      <header className="sticky top-0 z-30 border-b border-slate-200 bg-white/90 backdrop-blur">
        <div className="mx-auto flex h-14 max-w-content items-center justify-between px-4 lg:px-8">
          <div className="flex items-center gap-2.5">
            <div className="flex h-8 w-8 items-center justify-center rounded-lg bg-brand-600 text-white" aria-hidden><Briefcase className="h-4 w-4" /></div>
            <span className="text-sm font-semibold text-slate-900">Legal Case Management System</span>
          </div>
          <div className="flex items-center gap-4 text-sm">
            <Link to="/signup" className="link">Create an account</Link>
            <Link to="/login" className="inline-flex items-center gap-1.5 font-medium text-slate-700 hover:text-slate-900">
              <ArrowLeft className="h-4 w-4" aria-hidden />Sign in</Link>
          </div>
        </div>
      </header>
      <main className="mx-auto max-w-content px-4 py-6 lg:px-8 lg:py-8"><Guide /></main>
    </div>
  );
}
