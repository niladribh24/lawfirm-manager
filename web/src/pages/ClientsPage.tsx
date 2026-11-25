import { useEffect, useState } from "react";
import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Building2, PencilLine, Plus, Search, User, UserSearch } from "lucide-react";
import * as ep from "../api/endpoints";
import { useAuth } from "../auth/AuthContext";
import { Button, Card, EmptyState, Modal, PageHeader, Pagination, SkeletonTable, Table } from "../components/ui";
import {
  ErrorBanner, Field, FormActions, FormGrid, FormHeader, inputCls, useSubmitErrors, useValidatedForm,
} from "../components/forms";
import { useToast } from "../components/toast";
import { usePage } from "../components/pageMeta";
import { CLIENT_TYPES } from "../lib/enums";
import {
  clientSchema, clientUpdateSchema, splitPhones, type ClientForm, type ClientUpdateForm,
} from "../lib/schemas";
import { parseApiError } from "../lib/errors";
import { date } from "../lib/format";
import type { Client } from "../lib/types";

const SIZE = 15;
const DB_ALIASES = { uq_client_email: "email", chk_client_email: "email", chk_client_pincode: "pincode",
  chk_client_phone: "phones", chk_client_lname_by_type: "lname", uq_client_phone: "phones" };

export default function ClientsPage() {
  usePage("Clients");
  const { can } = useAuth();
  const [qInput, setQInput] = useState("");
  const [q, setQ] = useState("");
  const [type, setType] = useState("");
  const [page, setPage] = useState(1);
  const [creating, setCreating] = useState(false);
  const [editing, setEditing] = useState<Client | null>(null);

  useEffect(() => {
    const t = setTimeout(() => { setQ(qInput.trim()); setPage(1); }, 300);
    return () => clearTimeout(t);
  }, [qInput]);

  const params = { q, client_type: type, page, size: SIZE };
  const list = useQuery({ queryKey: ["clients", params], queryFn: () => ep.listClients(params), placeholderData: keepPreviousData });
  const filtered = !!(q || type);
  const reset = () => { setQInput(""); setType(""); setPage(1); };

  return (
    <>
      <PageHeader title="Clients"
        description={can("admin") ? "Individuals and companies the firm represents. Clients can also sign up themselves."
          : "Read-only: the clients of your assigned cases (Row-Level Security)."}
        actions={can("admin") && <Button icon={Plus} onClick={() => setCreating(true)}>New client</Button>} />

      <Card flush>
        <div className="flex flex-wrap items-center gap-3 border-b border-slate-200 p-4">
          <label className="relative w-full sm:w-80">
            <span className="sr-only">Search name or email</span>
            <Search className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-slate-500" aria-hidden />
            <input className="input pl-9" placeholder="Search name or email…" value={qInput} onChange={(e) => setQInput(e.target.value)} />
          </label>
          <label className="w-full sm:w-44">
            <span className="sr-only">Client type</span>
            <select className="input" value={type} onChange={(e) => { setType(e.target.value); setPage(1); }}>
              <option value="">All client types</option>
              {CLIENT_TYPES.map((t) => <option key={t}>{t}</option>)}
            </select>
          </label>
          {filtered && <Button variant="ghost" size="sm" onClick={reset}>Clear filters</Button>}
        </div>
        {list.isLoading ? <SkeletonTable cols={6} /> : list.error ? <div className="p-5"><ErrorBanner error={parseApiError(list.error)} /></div> :
          list.data!.items.length === 0 ? (
            <div className="p-5">
              <EmptyState icon={UserSearch} title={filtered ? "No clients match" : "No clients yet"}
                action={filtered ? <Button variant="secondary" onClick={reset}>Clear filters</Button>
                  : can("admin") ? <Button icon={Plus} onClick={() => setCreating(true)}>New client</Button> : undefined}>
                {filtered ? "Try a different name or email." : "Registered clients will appear here."}
              </EmptyState>
            </div>
          ) : (
            <>
              <Table head={["Client", "Type", "Email", "Phones", "City", "Registered", ""]} maxHeight="calc(100vh - 20rem)">
                {list.data!.items.map((c) => (
                  <tr key={c.client_id}>
                    <td className="td">
                      <div className="flex items-center gap-3">
                        <div className="flex h-8 w-8 shrink-0 items-center justify-center rounded-full bg-slate-100 text-slate-600" aria-hidden>
                          {c.client_type === "Corporate" ? <Building2 className="h-4 w-4" /> : <User className="h-4 w-4" />}
                        </div>
                        <div className="min-w-0">
                          <div className="truncate font-medium text-slate-900">{c.name}</div>
                          <div className="text-xs tabular-nums text-slate-600">#{c.client_id}</div>
                        </div>
                      </div>
                    </td>
                    <td className="td">{c.client_type}</td>
                    <td className="td">{c.email}</td>
                    <td className="td whitespace-nowrap text-xs tabular-nums">{c.phones.map((p) => <div key={p}>{p}</div>)}</td>
                    <td className="td whitespace-nowrap">{c.city} <span className="text-xs tabular-nums text-slate-600">{c.pincode}</span></td>
                    <td className="td whitespace-nowrap tabular-nums">{date(c.reg_date)}</td>
                    <td className="td text-right">
                      {can("admin") && <Button variant="ghost" size="sm" icon={PencilLine} onClick={() => setEditing(c)}>Edit</Button>}
                    </td>
                  </tr>
                ))}
              </Table>
              <Pagination page={page} size={SIZE} total={list.data!.total} onPage={setPage} />
            </>
          )}
      </Card>
      {creating && <CreateClientModal onClose={() => setCreating(false)} />}
      {editing && <EditClientModal client={editing} onClose={() => setEditing(null)} />}
    </>
  );
}

const CREATE_FIELDS = ["client_type", "fname", "lname", "email", "street", "city", "pincode", "phones"] as const;

function CreateClientModal({ onClose }: { onClose: () => void }) {
  const qc = useQueryClient();
  const toast = useToast();
  const { register, handleSubmit, setError, watch, formState: { errors } } = useValidatedForm<ClientForm>(clientSchema, {
    client_type: "Individual", fname: "", lname: "", email: "", street: "", city: "Bengaluru", pincode: "", phones: "",
  });
  const { banner, clear, onError } = useSubmitErrors(setError, CREATE_FIELDS, DB_ALIASES);
  const corporate = watch("client_type") === "Corporate";
  const m = useMutation({
    mutationFn: (v: ClientForm) => ep.createClient({
      client_type: v.client_type, fname: v.fname, lname: v.lname || null, email: v.email, street: v.street,
      city: v.city, pincode: v.pincode, phones: splitPhones(v.phones),
    }),
    onSuccess: (c) => {
      toast.success(`Client #${c.client_id} ${c.name} registered.`, "Created by an admin, so it has no login (clients who want one sign up at /signup).");
      qc.invalidateQueries({ queryKey: ["clients"] }); onClose();
    },
    onError,
  });
  return (
    <Modal title="Register a client" description="Inserts into client + client_phone (admin only)" open onClose={onClose} wide>
      <form noValidate onSubmit={handleSubmit((v) => { clear(); m.mutate(v); })} className="space-y-5">
        <FormHeader />
        <FormGrid>
          <Field label="Client type" error={errors.client_type}>
            <select className={inputCls(errors.client_type)} {...register("client_type")}>{CLIENT_TYPES.map((t) => <option key={t}>{t}</option>)}</select>
          </Field>
          <Field label="Email" error={errors.email}><input type="email" className={inputCls(errors.email)} {...register("email")} /></Field>
          <Field label={corporate ? "Company name" : "First name"} error={errors.fname}>
            <input className={inputCls(errors.fname)} {...register("fname")} />
          </Field>
          <Field label="Last name" error={errors.lname} hint={corporate ? "Leave empty for companies" : undefined}>
            <input className={inputCls(errors.lname)} {...register("lname")} />
          </Field>
          <Field label="Street" error={errors.street} className="md:col-span-2">
            <input className={inputCls(errors.street)} {...register("street")} />
          </Field>
          <Field label="City" error={errors.city}><input className={inputCls(errors.city)} {...register("city")} /></Field>
          <Field label="Pincode" error={errors.pincode} hint="6 digits, e.g. 560001">
            <input inputMode="numeric" className={inputCls(errors.pincode)} {...register("pincode")} />
          </Field>
          <Field label="Phones" error={errors.phones} hint="1–3 numbers, comma-separated, e.g. +919812345678" className="md:col-span-2">
            <input className={inputCls(errors.phones)} {...register("phones")} />
          </Field>
        </FormGrid>
        <ErrorBanner error={banner} />
        <FormActions>
          <Button type="button" variant="secondary" onClick={onClose}>Cancel</Button>
          <Button type="submit" busy={m.isPending}>Register client</Button>
        </FormActions>
      </form>
    </Modal>
  );
}

const EDIT_FIELDS = ["email", "street", "city", "pincode", "phones"] as const;

function EditClientModal({ client, onClose }: { client: Client; onClose: () => void }) {
  const qc = useQueryClient();
  const toast = useToast();
  const { register, handleSubmit, setError, formState: { errors } } = useValidatedForm<ClientUpdateForm>(clientUpdateSchema, {
    email: client.email, street: client.street, city: client.city, pincode: client.pincode, phones: client.phones.join(", "),
  });
  const { banner, clear, onError } = useSubmitErrors(setError, EDIT_FIELDS, DB_ALIASES);
  const m = useMutation({
    mutationFn: (v: ClientUpdateForm) => ep.updateClient(client.client_id, { ...v, phones: splitPhones(v.phones) }),
    onSuccess: () => { toast.success("Client updated", client.name); qc.invalidateQueries({ queryKey: ["clients"] }); onClose(); },
    onError,
  });
  return (
    <Modal title={`Edit ${client.name}`} description={`Client #${client.client_id} · ${client.client_type}`} open onClose={onClose}>
      <form noValidate onSubmit={handleSubmit((v) => { clear(); m.mutate(v); })} className="space-y-5">
        <FormHeader />
        <Field label="Email" error={errors.email}><input type="email" className={inputCls(errors.email)} {...register("email")} /></Field>
        <Field label="Street" error={errors.street}><input className={inputCls(errors.street)} {...register("street")} /></Field>
        <FormGrid>
          <Field label="City" error={errors.city}><input className={inputCls(errors.city)} {...register("city")} /></Field>
          <Field label="Pincode" error={errors.pincode}><input inputMode="numeric" className={inputCls(errors.pincode)} {...register("pincode")} /></Field>
        </FormGrid>
        <Field label="Phones" error={errors.phones} hint="comma-separated"><input className={inputCls(errors.phones)} {...register("phones")} /></Field>
        <ErrorBanner error={banner} />
        <FormActions>
          <Button type="button" variant="secondary" onClick={onClose}>Cancel</Button>
          <Button type="submit" busy={m.isPending}>Save changes</Button>
        </FormActions>
      </form>
    </Modal>
  );
}
