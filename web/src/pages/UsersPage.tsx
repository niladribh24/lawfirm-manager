import { useEffect, useState } from "react";
import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Controller } from "react-hook-form";
import { KeyRound, Power, Search, ShieldPlus, UserPlus, UserRoundX } from "lucide-react";
import * as ep from "../api/endpoints";
import { useAuth } from "../auth/AuthContext";
import { Badge, Button, Card, EmptyState, Modal, PageHeader, Pagination, SkeletonTable, SlideOver, Table } from "../components/ui";
import {
  ErrorBanner, Field, FormActions, FormGrid, FormHeader, PasswordStrength, SourceBadge, inputCls, useSubmitErrors, useValidatedForm,
} from "../components/forms";
import { useToast } from "../components/toast";
import { usePage } from "../components/pageMeta";
import { SPECIALIZATIONS } from "../lib/enums";
import {
  adminCreateSchema, lawyerCreateSchema, passwordResetSchema,
  type AdminCreateForm, type LawyerCreateForm, type PasswordResetForm,
} from "../lib/schemas";
import { parseApiError, type ApiErrorBody } from "../lib/errors";
import { date } from "../lib/format";
import type { AppUserRow } from "../lib/types";

const SIZE = 20;

export default function UsersPage() {
  usePage("Users");
  const { user: me } = useAuth();
  const [qInput, setQInput] = useState("");
  const [q, setQ] = useState("");
  const [role, setRole] = useState("");
  const [active, setActive] = useState("");
  const [page, setPage] = useState(1);
  const [creating, setCreating] = useState<"lawyer" | "admin" | null>(null);
  const [resetting, setResetting] = useState<AppUserRow | null>(null);
  const [toggling, setToggling] = useState<AppUserRow | null>(null);

  useEffect(() => {
    const t = setTimeout(() => { setQ(qInput.trim()); setPage(1); }, 300);
    return () => clearTimeout(t);
  }, [qInput]);

  const params = { q, role, active, page, size: SIZE };
  const list = useQuery({ queryKey: ["users", params], queryFn: () => ep.listUsers(params), placeholderData: keepPreviousData });
  const filtered = !!(q || role || active);
  const reset = () => { setQInput(""); setRole(""); setActive(""); setPage(1); };

  return (
    <>
      <PageHeader title="Users"
        description="Login accounts. Clients sign up themselves at /signup; lawyer and admin accounts are created here."
        actions={<>
          <Button variant="secondary" icon={ShieldPlus} onClick={() => setCreating("admin")}>New admin</Button>
          <Button icon={UserPlus} onClick={() => setCreating("lawyer")}>New lawyer</Button>
        </>} />

      <Card flush>
        <div className="flex flex-wrap items-center gap-3 border-b border-slate-200 p-4">
          <label className="relative w-full sm:w-80">
            <span className="sr-only">Search username or name</span>
            <Search className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-slate-500" aria-hidden />
            <input className="input pl-9" placeholder="Search username or name…" value={qInput} onChange={(e) => setQInput(e.target.value)} />
          </label>
          <label className="w-full sm:w-40"><span className="sr-only">Role</span>
            <select className="input" value={role} onChange={(e) => { setRole(e.target.value); setPage(1); }}>
              <option value="">All roles</option><option value="admin">admin</option><option value="lawyer">lawyer</option><option value="client">client</option>
            </select>
          </label>
          <label className="w-full sm:w-40"><span className="sr-only">Status</span>
            <select className="input" value={active} onChange={(e) => { setActive(e.target.value); setPage(1); }}>
              <option value="">Any status</option><option value="true">Active</option><option value="false">Disabled</option>
            </select>
          </label>
          {filtered && <Button variant="ghost" size="sm" onClick={reset}>Clear filters</Button>}
        </div>
        {list.isLoading ? <SkeletonTable cols={6} /> : list.error ? <div className="p-5"><ErrorBanner error={parseApiError(list.error)} /></div> :
          list.data!.items.length === 0 ? (
            <div className="p-5"><EmptyState icon={UserRoundX} title="No users match"
              action={<Button variant="secondary" onClick={reset}>Clear filters</Button>}>Try another name, role or status.</EmptyState></div>
          ) : (
            <>
              <Table head={["User", "Role", "Linked to", "Status", "Created", ""]} maxHeight="calc(100vh - 20rem)">
                {list.data!.items.map((u) => {
                  const self = u.user_id === me?.user_id;
                  return (
                    <tr key={u.user_id}>
                      <td className="td">
                        <div className="font-medium text-slate-900">{u.username}{self && <span className="ml-1.5 text-xs font-normal text-slate-600">(you)</span>}</div>
                        <div className="text-xs tabular-nums text-slate-600">user #{u.user_id}{u.email ? ` · ${u.email}` : ""}</div>
                      </td>
                      <td className="td"><Badge>{u.role}</Badge></td>
                      <td className="td whitespace-nowrap">{u.display_name}
                        <div className="text-xs tabular-nums text-slate-600">
                          {u.lawyer_id ? `lawyer #${u.lawyer_id}` : u.client_id ? `client #${u.client_id}` : "no profile row"}
                        </div>
                      </td>
                      <td className="td">{u.is_active ? <Badge tone="Active">Active</Badge> : <Badge tone="Disabled">Disabled</Badge>}</td>
                      <td className="td whitespace-nowrap tabular-nums">{date(u.created_at)}</td>
                      <td className="td whitespace-nowrap text-right">
                        <Button variant="ghost" size="sm" icon={KeyRound} onClick={() => setResetting(u)}>Reset password</Button>
                        <Button variant="ghost" size="sm" icon={Power} onClick={() => setToggling(u)}>{u.is_active ? "Disable" : "Enable"}</Button>
                      </td>
                    </tr>
                  );
                })}
              </Table>
              <Pagination page={page} size={SIZE} total={list.data!.total} onPage={setPage} />
            </>
          )}
      </Card>

      {creating === "lawyer" && <CreateLawyer onClose={() => setCreating(null)} />}
      {creating === "admin" && <CreateAdmin onClose={() => setCreating(null)} />}
      {resetting && <ResetPassword u={resetting} onClose={() => setResetting(null)} />}
      {toggling && <ToggleActive u={toggling} onClose={() => setToggling(null)} />}
    </>
  );
}

const LAWYER_FIELDS = ["username", "bar_id", "fname", "lname", "email", "phone", "enrollment_date", "hourly_rate",
  "supervisor_id", "specializations", "password", "password_confirm"] as const;
const LAWYER_ALIASES = { uq_lawyer_bar_id: "bar_id", chk_lawyer_bar_id: "bar_id", chk_lawyer_bar_year: "bar_id",
  uq_lawyer_email: "email", chk_lawyer_email: "email", chk_lawyer_phone: "phone", chk_lawyer_hourly_rate: "hourly_rate",
  uq_app_user_username: "username" };

function CreateLawyer({ onClose }: { onClose: () => void }) {
  const qc = useQueryClient();
  const toast = useToast();
  const lawyers = useQuery({ queryKey: ["lawyers", "all"], queryFn: () => ep.listLawyers({ size: 100 }) });
  const { register, control, handleSubmit, setError, watch, formState: { errors } } = useValidatedForm<LawyerCreateForm>(lawyerCreateSchema, {
    username: "", bar_id: "", fname: "", lname: "", email: "", phone: "", enrollment_date: "", hourly_rate: "",
    supervisor_id: "", specializations: [], password: "", password_confirm: "",
  });
  const { banner, clear, onError } = useSubmitErrors(setError, LAWYER_FIELDS, LAWYER_ALIASES);
  const m = useMutation({
    mutationFn: (v: LawyerCreateForm) => ep.createLawyerUser({
      ...v, supervisor_id: v.supervisor_id ? Number(v.supervisor_id) || v.supervisor_id : null,
    }),
    onSuccess: (u) => {
      toast.success(`Lawyer ${u.display_name} created`, `Login ${u.username} (user #${u.user_id}, lawyer #${u.lawyer_id}) can sign in now.`);
      qc.invalidateQueries({ queryKey: ["users"] });
      qc.invalidateQueries({ queryKey: ["lawyers"] });
      qc.invalidateQueries({ queryKey: ["lawyer-directory"] });
      qc.invalidateQueries({ queryKey: ["dashboard"] });
      onClose();
    },
    onError,
  });
  return (
    <SlideOver title="New lawyer" description="Runs admin_create_lawyer(): lawyer row, specializations and login in one transaction" open onClose={onClose} wide>
      <form noValidate onSubmit={handleSubmit((v) => { clear(); m.mutate(v); })} className="space-y-5">
        <FormHeader />
        <FormGrid>
          <Field label="First name" error={errors.fname}><input className={inputCls(errors.fname)} {...register("fname")} /></Field>
          <Field label="Last name" error={errors.lname}><input className={inputCls(errors.lname)} {...register("lname")} /></Field>
          <Field label="Email" error={errors.email}><input type="email" className={inputCls(errors.email)} {...register("email")} /></Field>
          <Field label="Phone" error={errors.phone} hint="+91 mobile, e.g. +919812345678"><input className={inputCls(errors.phone)} {...register("phone")} /></Field>
          <Field label="Bar enrollment id" error={errors.bar_id} hint="e.g. KAR/1234/2015 (year = enrollment year)">
            <input className={inputCls(errors.bar_id)} {...register("bar_id")} />
          </Field>
          <Field label="Enrollment date" error={errors.enrollment_date}>
            <input type="date" className={inputCls(errors.enrollment_date)} {...register("enrollment_date")} />
          </Field>
          <Field label="Hourly rate (₹)" error={errors.hourly_rate}><input inputMode="decimal" className={inputCls(errors.hourly_rate)} {...register("hourly_rate")} /></Field>
          <Field label="Supervisor (optional)" error={errors.supervisor_id}>
            <select className={inputCls(errors.supervisor_id)} {...register("supervisor_id")}>
              <option value="">None</option>
              {lawyers.data?.items.map((l) => <option key={l.lawyer_id} value={l.lawyer_id}>{l.full_name} · {l.experience_yrs} yrs</option>)}
            </select>
          </Field>
        </FormGrid>
        <Controller control={control} name="specializations" render={({ field }) => {
          const val = (field.value ?? []) as string[];
          const toggle = (s: string) => field.onChange(val.includes(s) ? val.filter((x) => x !== s) : [...val, s]);
          return (
            <fieldset>
              <legend className="label">Specializations <span className="font-normal text-slate-600">(1 to 3)</span></legend>
              <div className="flex flex-wrap gap-2">
                {SPECIALIZATIONS.map((s) => (
                  <label key={s} className={`inline-flex cursor-pointer items-center gap-2 rounded-lg border px-3 py-1.5 text-sm font-medium transition-colors
                    ${val.includes(s) ? "border-brand-300 bg-brand-50 text-brand-700" : "border-slate-300 text-slate-700 hover:bg-slate-50"}`}>
                    <input type="checkbox" className="h-3.5 w-3.5 accent-brand-600" checked={val.includes(s)} onChange={() => toggle(s)} />{s}
                  </label>
                ))}
              </div>
              {errors.specializations?.message && (
                <p className="mt-1.5 flex flex-wrap items-center gap-x-2 gap-y-1 text-xs text-red-700" role="alert">
                  <span>{errors.specializations.message}</span>
                  <SourceBadge source={errors.specializations.type === "api" ? "api" : errors.specializations.type === "database" ? "database" : "browser"} />
                </p>
              )}
            </fieldset>
          );
        }} />
        <div className="border-t border-slate-200 pt-5">
          <h3 className="section-title">Login</h3>
          <div className="mt-4"><FormGrid>
            <Field label="Username" error={errors.username} hint="lower-case, e.g. adv.firstname.lastname" className="md:col-span-2">
              <input autoComplete="off" className={inputCls(errors.username)} {...register("username")} />
            </Field>
            <Field label="Initial password" error={errors.password}>
              <input type="password" autoComplete="new-password" className={inputCls(errors.password)} {...register("password")} />
              <PasswordStrength value={watch("password")} />
            </Field>
            <Field label="Confirm password" error={errors.password_confirm}>
              <input type="password" autoComplete="new-password" className={inputCls(errors.password_confirm)} {...register("password_confirm")} />
            </Field>
          </FormGrid></div>
        </div>
        <ErrorBanner error={banner} />
        <FormActions>
          <Button type="button" variant="secondary" onClick={onClose}>Cancel</Button>
          <Button type="submit" busy={m.isPending}>Create lawyer</Button>
        </FormActions>
      </form>
    </SlideOver>
  );
}

function CreateAdmin({ onClose }: { onClose: () => void }) {
  const qc = useQueryClient();
  const toast = useToast();
  const { register, handleSubmit, setError, watch, formState: { errors } } = useValidatedForm<AdminCreateForm>(adminCreateSchema, {
    username: "", password: "", password_confirm: "",
  });
  const { banner, clear, onError } = useSubmitErrors(setError, ["username", "password", "password_confirm"], { uq_app_user_username: "username" });
  const m = useMutation({
    mutationFn: (v: AdminCreateForm) => ep.createAdminUser(v),
    onSuccess: (u) => { toast.success(`Admin ${u.username} created`, `user #${u.user_id}`); qc.invalidateQueries({ queryKey: ["users"] }); onClose(); },
    onError,
  });
  return (
    <Modal title="New admin" description="Runs admin_create_admin(). Admins see every case, invoice and the audit log." open onClose={onClose}>
      <form noValidate onSubmit={handleSubmit((v) => { clear(); m.mutate(v); })} className="space-y-5">
        <FormHeader />
        <Field label="Username" error={errors.username}><input autoComplete="off" className={inputCls(errors.username)} {...register("username")} /></Field>
        <Field label="Password" error={errors.password}>
          <input type="password" autoComplete="new-password" className={inputCls(errors.password)} {...register("password")} />
          <PasswordStrength value={watch("password")} />
        </Field>
        <Field label="Confirm password" error={errors.password_confirm}>
          <input type="password" autoComplete="new-password" className={inputCls(errors.password_confirm)} {...register("password_confirm")} />
        </Field>
        <ErrorBanner error={banner} />
        <FormActions>
          <Button type="button" variant="secondary" onClick={onClose}>Cancel</Button>
          <Button type="submit" busy={m.isPending}>Create admin</Button>
        </FormActions>
      </form>
    </Modal>
  );
}

function ResetPassword({ u, onClose }: { u: AppUserRow; onClose: () => void }) {
  const toast = useToast();
  const { register, handleSubmit, setError, watch, formState: { errors } } = useValidatedForm<PasswordResetForm>(passwordResetSchema, {
    password: "", password_confirm: "",
  });
  const { banner, clear, onError } = useSubmitErrors(setError, ["password", "password_confirm"], { chk_app_user_bcrypt: "password" });
  const m = useMutation({
    mutationFn: (v: PasswordResetForm) => ep.resetPassword(u.user_id, v),
    onSuccess: () => { toast.success("Password updated", `${u.username} must use the new password from now on.`); onClose(); },
    onError,
  });
  return (
    <Modal title={`Reset password · ${u.username}`} description="Runs admin_reset_password(); only the bcrypt hash is stored" open onClose={onClose}>
      <form noValidate onSubmit={handleSubmit((v) => { clear(); m.mutate(v); })} className="space-y-5">
        <FormHeader />
        <Field label="New password" error={errors.password}>
          <input type="password" autoComplete="new-password" className={inputCls(errors.password)} {...register("password")} />
          <PasswordStrength value={watch("password")} />
        </Field>
        <Field label="Confirm password" error={errors.password_confirm}>
          <input type="password" autoComplete="new-password" className={inputCls(errors.password_confirm)} {...register("password_confirm")} />
        </Field>
        <ErrorBanner error={banner} />
        <FormActions>
          <Button type="button" variant="secondary" onClick={onClose}>Cancel</Button>
          <Button type="submit" busy={m.isPending}>Set password</Button>
        </FormActions>
      </form>
    </Modal>
  );
}

function ToggleActive({ u, onClose }: { u: AppUserRow; onClose: () => void }) {
  const qc = useQueryClient();
  const toast = useToast();
  const [error, setError] = useState<ApiErrorBody | null>(null);
  const next = !u.is_active;
  const m = useMutation({
    mutationFn: () => ep.setUserActive(u.user_id, next),
    onSuccess: (r) => {
      toast.success(`${r.username} ${r.is_active ? "enabled" : "disabled"}`);
      qc.invalidateQueries({ queryKey: ["users"] });
      if (r.role === "lawyer") {
        qc.invalidateQueries({ queryKey: ["lawyer-directory"] });
        qc.invalidateQueries({ queryKey: ["dashboard"] });
      }
      onClose();
    },
    onError: (e) => { const err = parseApiError(e); setError(err); toast.error("Not changed", `${err.message} (caught by ${err.source})`); },
  });
  return (
    <Modal title={`${next ? "Enable" : "Disable"} ${u.username}?`} open onClose={onClose}
      description={next ? "The user can sign in again." : "The user can no longer sign in, and any token they hold stops working on the next request."}>
      <div className="space-y-5">
        <ErrorBanner error={error} />
        <FormActions>
          <Button type="button" variant="secondary" onClick={onClose}>Cancel</Button>
          <Button variant={next ? "primary" : "danger"} busy={m.isPending} onClick={() => { setError(null); m.mutate(); }}>
            {next ? "Enable account" : "Disable account"}
          </Button>
        </FormActions>
      </div>
    </Modal>
  );
}
