import { lazy, Suspense } from "react";
import { Link, Route, Routes } from "react-router-dom";
import Layout from "./components/Layout";
import { RequireAuth } from "./auth/guards";
import LoginPage from "./pages/LoginPage";
import SignupPage from "./pages/SignupPage";
import DashboardPage from "./pages/DashboardPage";
import CasesPage from "./pages/CasesPage";
import CaseDetailPage from "./pages/CaseDetailPage";
import ClientsPage from "./pages/ClientsPage";
import LawyersPage, { LawyerDetailPage } from "./pages/LawyersPage";
import SearchPage from "./pages/SearchPage";
import AssistantPage from "./pages/AssistantPage";
import AuditPage from "./pages/AuditPage";
import UsersPage from "./pages/UsersPage";
import { Spinner } from "./components/ui";

// the guide + markdown renderer are only downloaded when /help is opened
const HelpPage = lazy(() => import("./pages/HelpPage"));

export default function App() {
  return (
    <Routes>
      <Route path="/login" element={<LoginPage />} />
      <Route path="/signup" element={<SignupPage />} />
      <Route path="/help" element={<Suspense fallback={<div className="p-10"><Spinner /></div>}><HelpPage /></Suspense>} />
      <Route element={<RequireAuth><Layout /></RequireAuth>}>
        <Route index element={<DashboardPage />} />
        <Route path="cases" element={<CasesPage />} />
        <Route path="cases/:caseId" element={<CaseDetailPage />} />
        <Route path="clients" element={<RequireAuth roles={["admin", "lawyer"]}><ClientsPage /></RequireAuth>} />
        <Route path="lawyers" element={<RequireAuth roles={["admin"]}><LawyersPage /></RequireAuth>} />
        <Route path="lawyers/:lawyerId" element={<RequireAuth roles={["admin"]}><LawyerDetailPage /></RequireAuth>} />
        <Route path="search" element={<SearchPage />} />
        <Route path="assistant" element={<AssistantPage />} />
        <Route path="users" element={<RequireAuth roles={["admin"]}><UsersPage /></RequireAuth>} />
        <Route path="audit" element={<RequireAuth roles={["admin"]}><AuditPage /></RequireAuth>} />
        <Route path="*" element={
          <div className="mt-16 text-center text-slate-600">Page not found. <Link to="/" className="link">Dashboard</Link></div>} />
      </Route>
    </Routes>
  );
}
