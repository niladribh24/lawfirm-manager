import { AxiosError } from "axios";
import type { FieldValues, Path, UseFormSetError } from "react-hook-form";

export type ErrorSource = "browser" | "api" | "database";

export interface ApiErrorBody {
  code: string;
  message: string;
  field?: string | null;
  source: "api" | "database";
  hint?: string;
  details?: { field: string; message: string }[];
}

/** Normalises anything thrown by axios into the API's error shape. */
export function parseApiError(e: unknown): ApiErrorBody {
  if (e instanceof AxiosError) {
    const body = e.response?.data as { error?: ApiErrorBody } | undefined;
    if (body?.error) return body.error;
    if (!e.response) return { code: "network_error", message: "Cannot reach the API. Is `make api` running?", source: "api" };
    return { code: `http_${e.response.status}`, message: e.message, source: "api" };
  }
  return { code: "error", message: e instanceof Error ? e.message : String(e), source: "api" };
}

/**
 * Puts an API/database error on the matching form field (RHF error `type` = the source, which the
 * <FieldError> uses for its "caught by" badge). Returns the error when it could not be attached to a
 * field, so the form shows it in an <ErrorBanner>. `aliases` maps DB constraint names / API field
 * paths to form fields, e.g. { chk_case_closing_after_filing: "closing_date" }.
 */
export function applyApiError<T extends FieldValues>(
  e: unknown, setError: UseFormSetError<T>, fields: readonly string[], aliases: Record<string, string> = {},
): ApiErrorBody | null {
  const err = parseApiError(e);
  const toField = (f?: string | null) => {
    if (!f) return null;
    const name = aliases[f] ?? f.split(".")[0];
    return fields.includes(name) ? name : null;
  };
  let placed = false;
  const items = err.details?.length ? err.details : [{ field: err.field ?? "", message: err.message }];
  for (const d of items) {
    const name = toField(d.field);
    if (name) {
      setError(name as Path<T>, { type: err.source, message: d.message + (err.hint ? ` — ${err.hint}` : "") });
      placed = true;
    }
  }
  return placed ? null : err;
}
