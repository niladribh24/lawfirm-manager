import type { ReactNode } from "react";
import { Link, Navigate, useLocation } from "react-router-dom";
import { Lock } from "lucide-react";
import { useAuth } from "./AuthContext";
import type { Role } from "../lib/enums";
import { EmptyState, Spinner } from "../components/ui";
import { usePage } from "../components/pageMeta";

/** Route guard (UX only - the API and the database enforce the same rules again). */
export function RequireAuth({ roles, children }: { roles?: Role[]; children: ReactNode }) {
  const { user, loading } = useAuth();
  const loc = useLocation();
  if (loading) return <div className="p-10"><Spinner /></div>;
  if (!user) return <Navigate to="/login" replace state={{ from: loc.pathname + loc.search }} />;
  if (roles && !roles.includes(user.role)) return <Forbidden roles={roles} />;
  return <>{children}</>;
}

export function Forbidden({ roles }: { roles: Role[] }) {
  const { user } = useAuth();
  usePage("Access blocked");
  return (
    <div className="mx-auto mt-10 max-w-lg">
      <EmptyState icon={Lock} title="Access blocked" action={<Link to="/" className="link">Back to dashboard</Link>}>
        This page is for <b>{roles.join(" / ")}</b> users and you are signed in as <b>{user?.role}</b>. Even if this
        check were bypassed, the API would answer 403 and PostgreSQL Row-Level Security would return no rows.
      </EmptyState>
    </div>
  );
}
