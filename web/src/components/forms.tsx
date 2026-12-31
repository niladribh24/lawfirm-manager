import { createContext, useCallback, useContext, useMemo, useRef, useState, type ReactNode } from "react";
import { useForm, type DefaultValues, type FieldError as RhfFieldError, type FieldValues, type Resolver,
  type UseFormSetError } from "react-hook-form";
import { zodResolver } from "@hookform/resolvers/zod";
import type { ZodTypeAny } from "zod";
import { AlertCircle, Check, FlaskConical, X } from "lucide-react";
import { applyApiError, parseApiError, type ApiErrorBody, type ErrorSource } from "../lib/errors";
import { useToast } from "./toast";
import { passwordChecks } from "../lib/schemas";

/* ---------------------------------------------------------------------------------------------
 * "Validation demo" mode: when ON, forms skip the browser (Zod) checks and send exactly what was
 * typed, so the same bad input can be shown being caught by the API (Pydantic) or the database.
 * ------------------------------------------------------------------------------------------- */
const DemoCtx = createContext<{ demo: boolean; setDemo: (v: boolean) => void }>({ demo: false, setDemo: () => {} });
const DEMO_KEY = "legal-cms.validation-demo";

export function DemoProvider({ children }: { children: ReactNode }) {
  const [demo, setDemoState] = useState(sessionStorage.getItem(DEMO_KEY) === "1");
  const setDemo = useCallback((v: boolean) => {
    sessionStorage.setItem(DEMO_KEY, v ? "1" : "0");
    setDemoState(v);
  }, []);
  return <DemoCtx.Provider value={{ demo, setDemo }}>{children}</DemoCtx.Provider>;
}
export const useDemo = () => useContext(DemoCtx);

export function DemoToggle() {
  const { demo, setDemo } = useDemo();
  return (
    <label className={`inline-flex cursor-pointer select-none items-center gap-2 rounded-lg border px-2.5 py-1 text-xs font-medium
                       ${demo ? "border-amber-300 bg-amber-50 text-amber-900" : "border-slate-200 bg-white text-slate-600"}`}
      title="Skip the browser checks so the API and the database have to catch bad input">
      <input type="checkbox" className="h-3.5 w-3.5 rounded accent-amber-600" checked={demo} onChange={(e) => setDemo(e.target.checked)} />
      <FlaskConical className="h-3.5 w-3.5" aria-hidden />
      Validation demo{demo ? ": browser checks off" : ""}
    </label>
  );
}

/** useForm with a Zod resolver that is bypassed while demo mode is on. Values stay raw strings. */
export function useValidatedForm<T extends FieldValues>(schema: ZodTypeAny, defaultValues: DefaultValues<T>) {
  const { demo } = useDemo();
  const demoRef = useRef(demo);
  demoRef.current = demo;
  const zr = useMemo(() => zodResolver(schema, undefined, { raw: true }), [schema]);
  const zrRef = useRef(zr);
  zrRef.current = zr;
  const resolver = useCallback<Resolver<T>>(
    (values, ctx, opts) => (demoRef.current ? { values, errors: {} } : (zrRef.current as unknown as Resolver<T>)(values, ctx, opts)),
    [],
  );
  return useForm<T>({ resolver, defaultValues, mode: "onSubmit" });
}

/* --------------------------------------------------------------------------------------------- */
const SOURCE_STYLE: Record<ErrorSource, string> = {
  browser: "bg-sky-50 text-sky-800 ring-sky-600/20",
  api: "bg-violet-50 text-violet-800 ring-violet-600/20",
  database: "bg-rose-50 text-rose-800 ring-rose-600/20",
};
const SOURCE_LABEL: Record<ErrorSource, string> = { browser: "Browser · Zod", api: "API · Pydantic", database: "Database · PostgreSQL" };

export function SourceBadge({ source }: { source: ErrorSource }) {
  return (
    <span className={`inline-flex shrink-0 items-center gap-1 rounded px-1.5 py-px text-[11px] font-medium ring-1 ring-inset ${SOURCE_STYLE[source]}`}
      title="Which validation layer rejected this input">
      caught by: {SOURCE_LABEL[source]}
    </span>
  );
}

const sourceOf = (e: RhfFieldError): ErrorSource => (e.type === "api" ? "api" : e.type === "database" ? "database" : "browser");

export function FieldError({ error }: { error?: RhfFieldError }) {
  if (!error?.message) return null;
  return (
    <p className="mt-1.5 flex flex-wrap items-center gap-x-2 gap-y-1 text-xs text-red-700" role="alert">
      <span>{error.message}</span>
      <SourceBadge source={sourceOf(error)} />
    </p>
  );
}

/** Label wraps the control, so every input is labelled (implicit association). */
export function Field({ label, error, children, hint, className = "" }:
  { label: string; error?: RhfFieldError; children: ReactNode; hint?: ReactNode; className?: string }) {
  return (
    <div className={className}>
      <label className="block">
        <span className="label">{label}</span>
        {children}
      </label>
      {hint && !error && <p className="mt-1.5 text-xs text-slate-600">{hint}</p>}
      <FieldError error={error} />
    </div>
  );
}

export const inputCls = (err?: unknown) => `input ${err ? "input-error" : ""}`;

/** Two columns on wide screens. */
export function FormGrid({ children }: { children: ReactNode }) {
  return <div className="grid grid-cols-1 gap-4 md:grid-cols-2">{children}</div>;
}

export function FormActions({ children }: { children: ReactNode }) {
  return <div className="flex justify-end gap-2 border-t border-slate-200 pt-4">{children}</div>;
}

/** Errors the form could not attach to a field (e.g. a business rule from a SQL function). */
export function ErrorBanner({ error }: { error: ApiErrorBody | null }) {
  if (!error) return null;
  return (
    <div className="flex gap-3 rounded-lg border border-red-200 bg-red-50 px-3 py-2.5 text-sm text-red-900" role="alert">
      <AlertCircle className="mt-0.5 h-4 w-4 shrink-0 text-red-600" aria-hidden />
      <div className="min-w-0 space-y-1">
        <div className="flex flex-wrap items-center gap-2"><span className="font-medium">{error.message}</span><SourceBadge source={error.source} /></div>
        {error.hint && <p className="text-xs text-red-800">Hint: {error.hint}</p>}
        <p className="font-mono text-[11px] text-red-700">{error.code}{error.field ? ` · ${error.field}` : ""}</p>
      </div>
    </div>
  );
}

export function FormHeader({ children }: { children?: ReactNode }) {
  return <div className="flex flex-wrap items-center justify-between gap-2">{children ?? <span />}<DemoToggle /></div>;
}

/* --------------------------------------------------------------------------------------------- */
export function PasswordStrength({ value }: { value: string }) {
  const checks = passwordChecks(value ?? "");
  const score = checks.filter((c) => c.ok).length;
  const label = score <= 2 ? "Weak" : score <= 4 ? "Fair" : "Strong";
  const bar = score <= 2 ? "bg-red-500" : score <= 4 ? "bg-amber-500" : "bg-emerald-500";
  return (
    <div className="mt-2 space-y-2" aria-live="polite">
      <div className="flex items-center gap-3">
        <div className="h-1.5 flex-1 overflow-hidden rounded-full bg-slate-200">
          <div className={`h-full rounded-full transition-all ${bar}`} style={{ width: `${(score / checks.length) * 100}%` }} />
        </div>
        <span className="w-14 text-right text-xs font-medium text-slate-700">{value ? label : ""}</span>
      </div>
      <ul className="grid grid-cols-2 gap-x-3 gap-y-0.5 text-xs">
        {checks.map((c) => (
          <li key={c.label} className={`flex items-center gap-1.5 ${c.ok ? "text-emerald-700" : "text-slate-600"}`}>
            {c.ok ? <Check className="h-3.5 w-3.5" aria-hidden /> : <X className="h-3.5 w-3.5" aria-hidden />}{c.label}
          </li>
        ))}
      </ul>
    </div>
  );
}

/**
 * One place for submit errors: API/database errors go on their field when possible (with the
 * "caught by" badge), otherwise into the banner; a toast always summarises the outcome.
 */
export function useSubmitErrors<T extends FieldValues>(
  setError: UseFormSetError<T>, fields: readonly string[], aliases: Record<string, string> = {},
) {
  const toast = useToast();
  const [banner, setBanner] = useState<ApiErrorBody | null>(null);
  const onError = useCallback((e: unknown) => {
    const rest = applyApiError(e, setError, fields, aliases);
    setBanner(rest);
    const src = (rest ?? parseApiError(e)).source;
    toast.error("Not saved", `${rest ? rest.message : "Check the highlighted fields."} (caught by ${src})`);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [setError, toast]);
  return { banner, clear: () => setBanner(null), onError };
}
