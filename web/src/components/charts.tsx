import { Bar, BarChart, CartesianGrid, Legend, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { money0 } from "../lib/format";

// same palette as the UI: indigo accent, slate for axes and grid
const ACCENT = "#4f46e5";    // indigo-600
const ACCENT_SOFT = "#c7d2fe"; // indigo-200
const AXIS = "#475569";      // slate-600
const GRID = "#e2e8f0";      // slate-200
const tooltipStyle = { borderRadius: 8, border: "1px solid #e2e8f0", fontSize: 12, boxShadow: "0 4px 12px rgb(15 23 42 / 0.08)" };

export function CaseloadChart({ data }: { data: { name: string; active: number; lead: number }[] }) {
  return (
    <ResponsiveContainer width="100%" height={Math.max(220, data.length * 30)}>
      <BarChart data={data} layout="vertical" margin={{ left: 8, right: 16, top: 4, bottom: 4 }}>
        <CartesianGrid horizontal={false} stroke={GRID} />
        <XAxis type="number" allowDecimals={false} tick={{ fill: AXIS, fontSize: 12 }} axisLine={false} tickLine={false} />
        <YAxis type="category" dataKey="name" width={130} tick={{ fill: AXIS, fontSize: 12 }} axisLine={false} tickLine={false} />
        <Tooltip contentStyle={tooltipStyle} cursor={{ fill: "#f1f5f9" }} />
        <Legend wrapperStyle={{ fontSize: 12 }} />
        <Bar dataKey="active" name="Active cases" fill={ACCENT} radius={[0, 4, 4, 0]} barSize={12} />
        <Bar dataKey="lead" name="…as Lead" fill={ACCENT_SOFT} radius={[0, 4, 4, 0]} barSize={12} />
      </BarChart>
    </ResponsiveContainer>
  );
}

export function RevenueChart({ data }: { data: { type: string; billed: number; collected: number }[] }) {
  return (
    <ResponsiveContainer width="100%" height={260}>
      <BarChart data={data} margin={{ left: 8, right: 8, top: 8, bottom: 4 }}>
        <CartesianGrid vertical={false} stroke={GRID} />
        <XAxis dataKey="type" tick={{ fill: AXIS, fontSize: 12 }} axisLine={false} tickLine={false} />
        <YAxis tickFormatter={(v) => (v >= 1e5 ? `₹${(v / 1e5).toFixed(0)}L` : `₹${Math.round(v / 1000)}k`)}
          tick={{ fill: AXIS, fontSize: 12 }} axisLine={false} tickLine={false} width={56} />
        <Tooltip contentStyle={tooltipStyle} cursor={{ fill: "#f1f5f9" }} formatter={(v: number) => money0(v)} />
        <Legend wrapperStyle={{ fontSize: 12 }} />
        <Bar dataKey="billed" name="Billed" fill={ACCENT_SOFT} radius={[4, 4, 0, 0]} />
        <Bar dataKey="collected" name="Collected" fill={ACCENT} radius={[4, 4, 0, 0]} />
      </BarChart>
    </ResponsiveContainer>
  );
}
