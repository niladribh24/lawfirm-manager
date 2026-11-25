import { useEffect } from "react";
import { useMutation } from "@tanstack/react-query";
import { Link, Navigate, useNavigate } from "react-router-dom";
import { useAuth } from "../auth/AuthContext";
import AuthShell from "../components/AuthShell";
import { Button } from "../components/ui";
import { useToast } from "../components/toast";
import {
  ErrorBanner, Field, FormGrid, FormHeader, PasswordStrength, inputCls, useSubmitErrors, useValidatedForm,
} from "../components/forms";
import { CLIENT_TYPES } from "../lib/enums";
import { signupSchema, type SignupForm } from "../lib/schemas";

const FIELDS = ["client_type", "fname", "lname", "email", "phone", "street", "city", "pincode", "username", "password",
  "password_confirm"] as const;

export default function SignupPage() {
  const { user, register: signUp } = useAuth();
  const nav = useNavigate();
  const toast = useToast();
  useEffect(() => { document.title = "Create an account · Legal Case Management System"; }, []);
  const { register, handleSubmit, setError, watch, formState: { errors } } = useValidatedForm<SignupForm>(signupSchema, {
    client_type: "Individual", fname: "", lname: "", email: "", phone: "+91", street: "", city: "Bengaluru", pincode: "",
    username: "", password: "", password_confirm: "",
  });
  const { banner, clear, onError } = useSubmitErrors(setError, FIELDS);
  const corporate = watch("client_type") === "Corporate";
  const m = useMutation({
    mutationFn: (v: SignupForm) => signUp({ ...v, lname: v.lname || null, username: v.username.trim().toLowerCase() }),
    onSuccess: () => { toast.success("Account created", "Welcome! You are signed in as a client."); nav("/", { replace: true }); },
    onError,
  });

  if (user) return <Navigate to="/" replace />;

  return (
    <AuthShell>
      <h2 className="page-title">Create a client account</h2>
      <p className="page-subtitle">
        For clients of the firm. Lawyer and administrator accounts are created by an administrator.
      </p>
      <form noValidate onSubmit={handleSubmit((v) => { clear(); m.mutate(v); })} className="mt-6 space-y-5">
        <FormHeader><span className="text-xs text-slate-600">All fields are required unless noted.</span></FormHeader>
        <fieldset className="space-y-4">
          <legend className="section-title mb-3">About you</legend>
          <Field label="I am registering as" error={errors.client_type}>
            <select className={inputCls(errors.client_type)} {...register("client_type")}>
              {CLIENT_TYPES.map((t) => <option key={t} value={t}>{t === "Individual" ? "An individual" : "A company"}</option>)}
            </select>
          </Field>
          <FormGrid>
            <Field label={corporate ? "Company name" : "First name"} error={errors.fname}>
              <input className={inputCls(errors.fname)} autoComplete={corporate ? "organization" : "given-name"} {...register("fname")} />
            </Field>
            <Field label={corporate ? "Last name (leave empty)" : "Last name"} error={errors.lname}>
              <input className={inputCls(errors.lname)} autoComplete="family-name" {...register("lname")} />
            </Field>
            <Field label="Email" error={errors.email}>
              <input type="email" className={inputCls(errors.email)} autoComplete="email" {...register("email")} />
            </Field>
            <Field label="Mobile" error={errors.phone} hint="+91 followed by 10 digits">
              <input className={inputCls(errors.phone)} autoComplete="tel" {...register("phone")} />
            </Field>
          </FormGrid>
          <Field label="Street address" error={errors.street}>
            <input className={inputCls(errors.street)} autoComplete="street-address" {...register("street")} />
          </Field>
          <FormGrid>
            <Field label="City" error={errors.city}><input className={inputCls(errors.city)} autoComplete="address-level2" {...register("city")} /></Field>
            <Field label="Pincode" error={errors.pincode}><input className={inputCls(errors.pincode)} inputMode="numeric" autoComplete="postal-code" {...register("pincode")} /></Field>
          </FormGrid>
        </fieldset>
        <fieldset className="space-y-4 border-t border-slate-200 pt-5">
          <legend className="section-title mb-3">Sign-in details</legend>
          <Field label="Username" error={errors.username} hint="Lower-case letters, digits, . _ - (3–60)">
            <input className={inputCls(errors.username)} autoComplete="username" {...register("username")} />
          </Field>
          <FormGrid>
            <Field label="Password" error={errors.password}>
              <input type="password" className={inputCls(errors.password)} autoComplete="new-password" {...register("password")} />
            </Field>
            <Field label="Confirm password" error={errors.password_confirm}>
              <input type="password" className={inputCls(errors.password_confirm)} autoComplete="new-password" {...register("password_confirm")} />
            </Field>
          </FormGrid>
          <PasswordStrength value={watch("password")} />
        </fieldset>
        <ErrorBanner error={banner} />
        <Button type="submit" busy={m.isPending} className="w-full">Create account</Button>
      </form>
      <p className="mt-6 border-t border-slate-200 pt-6 text-sm text-slate-600">
        Already have an account? <Link to="/login" className="link">Sign in</Link> · <Link to="/help" className="link">Help</Link>
      </p>
    </AuthShell>
  );
}
