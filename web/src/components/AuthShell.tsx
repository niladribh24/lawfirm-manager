import type { ReactNode } from "react";
import { Briefcase, CalendarClock, FileSearch, ReceiptIndianRupee } from "lucide-react";

const FEATURES = [
  { icon: CalendarClock, title: "Cases & hearings", text: "Track every matter, assign lawyers and keep the hearing calendar in one place." },
  { icon: FileSearch, title: "Documents & search", text: "Upload pdf, docx or txt files and find any clause with full-text search." },
  { icon: ReceiptIndianRupee, title: "Billing", text: "Log billable hours, raise GST invoices and record payments." },
];

/** Two-column layout for the public pages (login, sign-up). */
export default function AuthShell({ children }: { children: ReactNode }) {
  return (
    <div className="grid min-h-screen lg:grid-cols-[minmax(0,5fr)_minmax(0,6fr)]">
      <section className="hidden flex-col justify-between bg-brand-50 p-12 lg:flex" aria-label="About">
        <div className="flex items-center gap-2.5">
          <div className="flex h-9 w-9 items-center justify-center rounded-lg bg-brand-600 text-white" aria-hidden>
            <Briefcase className="h-5 w-5" />
          </div>
          <span className="text-base font-semibold text-slate-900">Legal Case Management System</span>
        </div>
        <div className="max-w-md">
          <h1 className="text-3xl font-semibold tracking-tight text-slate-900">Run your legal practice from one place.</h1>
          <p className="mt-3 text-base text-slate-600">
            Clients, cases, hearings, documents and billing, with every rule enforced in the database.
          </p>
          <ul className="mt-10 space-y-6">
            {FEATURES.map((f) => (
              <li key={f.title} className="flex gap-4">
                <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-lg bg-white text-brand-600 shadow-card">
                  <f.icon className="h-5 w-5" aria-hidden />
                </div>
                <div>
                  <p className="font-medium text-slate-900">{f.title}</p>
                  <p className="text-sm text-slate-600">{f.text}</p>
                </div>
              </li>
            ))}
          </ul>
        </div>
      </section>
      <section className="flex items-center justify-center bg-white px-4 py-12 sm:px-8">
        <div className="w-full max-w-md">{children}</div>
      </section>
    </div>
  );
}
