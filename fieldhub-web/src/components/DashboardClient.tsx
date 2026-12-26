"use client";

import { useMemo, useState } from "react";
import {
  AlertTriangle,
  Building2,
  ClipboardList,
  FileSpreadsheet,
  HardHat,
  Package,
  RefreshCw,
  Search,
} from "lucide-react";
import type { Many2One, OverviewResponse } from "@/lib/types";

type Tab = "overview" | "projects" | "site" | "claims" | "materials";

function relationName(value: Many2One): string {
  return Array.isArray(value) ? value[1] : "—";
}

function currency(amount: number): string {
  return new Intl.NumberFormat("en-US", {
    style: "currency",
    currency: "USD",
    maximumFractionDigits: 0,
  }).format(amount || 0);
}

function statusClasses(state: string, overdue = false): string {
  if (overdue || state === "shortage") return "bg-rose-100 text-rose-800 border-rose-200";
  switch (state) {
    case "paid":
    case "invoiced":
    case "certified":
    case "approved":
    case "delivered":
    case "issued":
    case "answered":
      return "bg-emerald-100 text-emerald-800 border-emerald-200";
    case "submitted":
    case "ordered":
    case "stock_checked":
      return "bg-amber-100 text-amber-800 border-amber-200";
    default:
      return "bg-sky-100 text-sky-800 border-sky-200";
  }
}

export function DashboardClient({ initial }: { initial: OverviewResponse }) {
  const [payload, setPayload] = useState<OverviewResponse>(initial);
  const [tab, setTab] = useState<Tab>("overview");
  const [query, setQuery] = useState("");
  const [kindFilter, setKindFilter] = useState("all");
  const [overdueOnly, setOverdueOnly] = useState(false);
  const [loading, setLoading] = useState(false);

  async function refresh() {
    setLoading(true);
    try {
      const res = await fetch("/api/overview", { cache: "no-store" });
      if (res.ok) {
        setPayload((await res.json()) as OverviewResponse);
      }
    } finally {
      setLoading(false);
    }
  }

  const { projects, siteItems, claims, materials } = payload.data;

  const totalContract = useMemo(
    () => projects.reduce((sum, p) => sum + (p.mep_contract_value || 0), 0),
    [projects]
  );
  const avgProgress = useMemo(() => {
    if (!projects.length) return 0;
    return Math.round(
      projects.reduce((sum, p) => sum + (p.mep_progress || 0), 0) / projects.length
    );
  }, [projects]);
  const overdueCount = useMemo(
    () => siteItems.filter((item) => item.overdue).length,
    [siteItems]
  );
  const shortfallCount = useMemo(
    () => materials.filter((item) => item.has_shortfall).length,
    [materials]
  );

  const q = query.trim().toLowerCase();

  const filteredProjects = useMemo(
    () =>
      projects.filter(
        (p) =>
          !q ||
          p.name.toLowerCase().includes(q) ||
          relationName(p.partner_id).toLowerCase().includes(q) ||
          (p.mep_site_address || "").toLowerCase().includes(q)
      ),
    [projects, q]
  );

  const filteredSiteItems = useMemo(
    () =>
      siteItems.filter((item) => {
        if (kindFilter !== "all" && item.kind !== kindFilter) return false;
        if (overdueOnly && !item.overdue) return false;
        if (!q) return true;
        return (
          item.name.toLowerCase().includes(q) ||
          (item.reference || "").toLowerCase().includes(q) ||
          (item.trade || "").toLowerCase().includes(q) ||
          relationName(item.project_id).toLowerCase().includes(q)
        );
      }),
    [siteItems, kindFilter, overdueOnly, q]
  );

  const siteKinds = useMemo(
    () => ["all", ...Array.from(new Set(siteItems.map((i) => i.kind)))],
    [siteItems]
  );

  const filteredClaims = useMemo(
    () =>
      claims.filter(
        (claim) =>
          !q ||
          relationName(claim.project_id).toLowerCase().includes(q) ||
          relationName(claim.partner_id).toLowerCase().includes(q) ||
          claim.state.toLowerCase().includes(q)
      ),
    [claims, q]
  );

  const filteredMaterials = useMemo(
    () =>
      materials.filter(
        (item) =>
          !q ||
          item.name.toLowerCase().includes(q) ||
          relationName(item.project_id).toLowerCase().includes(q) ||
          item.state.toLowerCase().includes(q)
      ),
    [materials, q]
  );

  const tabs: { id: Tab; label: string }[] = [
    { id: "overview", label: "Overview" },
    { id: "projects", label: `Projects (${projects.length})` },
    { id: "site", label: `Site Register (${siteItems.length})` },
    { id: "claims", label: `Claims (${claims.length})` },
    { id: "materials", label: `Materials (${materials.length})` },
  ];

  return (
    <div className="min-h-screen bg-slate-50">
      <header className="sticky top-0 z-10 border-b border-slate-200 bg-white/95 backdrop-blur">
        <div className="mx-auto flex max-w-7xl flex-wrap items-center justify-between gap-4 px-4 py-4 sm:px-6 lg:px-8">
          <div className="flex items-center gap-3">
            <div className="flex h-10 w-10 items-center justify-center rounded-xl bg-slate-900 text-white">
              <HardHat className="h-5 w-5" />
            </div>
            <div>
              <h1 className="text-lg font-semibold tracking-tight text-slate-900">
                FieldHub Portal
              </h1>
              <p className="text-xs text-slate-500">
                Read-only site & commercial view · Amplify Gen 3 companion
              </p>
            </div>
          </div>

          <div className="flex items-center gap-3">
            <span
              className={`inline-flex items-center rounded-full border px-2.5 py-1 text-xs font-medium ${
                payload.mode === "live"
                  ? "border-emerald-200 bg-emerald-50 text-emerald-700"
                  : "border-amber-200 bg-amber-50 text-amber-800"
              }`}
            >
              {payload.mode === "live" ? "Live Odoo 20" : "Demo Preview"}
            </span>
            <button
              onClick={refresh}
              disabled={loading}
              className="inline-flex items-center gap-1.5 rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-sm font-medium text-slate-700 hover:bg-slate-50 disabled:opacity-60"
            >
              <RefreshCw className={`h-4 w-4 ${loading ? "animate-spin" : ""}`} />
              Refresh
            </button>
          </div>
        </div>
      </header>

      <main className="mx-auto max-w-7xl px-4 py-6 sm:px-6 lg:px-8">
        {payload.mode === "demo" && (
          <div className="mb-6 rounded-xl border border-amber-200 bg-amber-50 px-4 py-3 text-sm text-amber-900">
            <strong>Showing demo data.</strong>{" "}
            {payload.error ? (
              <span>Could not reach FieldHub: {payload.error}</span>
            ) : (
              <span>
                To connect live data, set{" "}
                <code className="rounded bg-amber-100 px-1 py-0.5 text-xs">FIELDHUB_URL</code>,{" "}
                <code className="rounded bg-amber-100 px-1 py-0.5 text-xs">FIELDHUB_DB</code>, and{" "}
                <code className="rounded bg-amber-100 px-1 py-0.5 text-xs">FIELDHUB_API_KEY</code>{" "}
                in AWS Amplify Environment variables.
              </span>
            )}
          </div>
        )}

        <section className="mb-6 grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
          <KpiCard
            icon={<Building2 className="h-5 w-5 text-slate-700" />}
            label="Contract Value"
            value={currency(totalContract)}
            hint={`${projects.length} active projects · ${avgProgress}% avg`}
          />
          <KpiCard
            icon={<ClipboardList className="h-5 w-5 text-rose-600" />}
            label="Open Site Items"
            value={String(siteItems.length)}
            hint={overdueCount > 0 ? `${overdueCount} overdue` : "None overdue"}
            alert={overdueCount > 0}
          />
          <KpiCard
            icon={<FileSpreadsheet className="h-5 w-5 text-emerald-700" />}
            label="Total Claims Net"
            value={currency(claims.reduce((s, c) => s + (c.net_payable || 0), 0))}
            hint={`${claims.length} progress claims`}
          />
          <KpiCard
            icon={<Package className="h-5 w-5 text-amber-600" />}
            label="Material Requests"
            value={String(materials.length)}
            hint={shortfallCount > 0 ? `${shortfallCount} with shortfall` : "Stock OK"}
            alert={shortfallCount > 0}
          />
        </section>

        <div className="mb-5 flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
          <nav className="flex flex-wrap gap-2">
            {tabs.map((item) => (
              <button
                key={item.id}
                onClick={() => setTab(item.id)}
                className={`rounded-lg px-3.5 py-2 text-sm font-medium transition ${
                  tab === item.id
                    ? "bg-slate-900 text-white shadow-sm"
                    : "bg-white text-slate-700 border border-slate-200 hover:bg-slate-100"
                }`}
              >
                {item.label}
              </button>
            ))}
          </nav>

          <div className="relative w-full sm:w-72">
            <Search className="pointer-events-none absolute left-3 top-2.5 h-4 w-4 text-slate-400" />
            <input
              type="search"
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              placeholder="Search projects, RFIs, trades..."
              className="w-full rounded-lg border border-slate-300 bg-white py-2 pl-9 pr-3 text-sm text-slate-900 placeholder:text-slate-400 focus:border-slate-500 focus:outline-none"
            />
          </div>
        </div>

        {(tab === "overview" || tab === "projects") && (
          <section className="mb-6 rounded-2xl border border-slate-200 bg-white shadow-sm">
            <div className="border-b border-slate-200 px-5 py-4">
              <h2 className="text-base font-semibold text-slate-900">Active Projects</h2>
            </div>
            <div className="divide-y divide-slate-100">
              {filteredProjects.map((project) => (
                <div
                  key={project.id}
                  className="flex flex-col gap-3 px-5 py-4 sm:flex-row sm:items-center sm:justify-between"
                >
                  <div>
                    <p className="font-medium text-slate-900">{project.name}</p>
                    <p className="text-sm text-slate-500">
                      {relationName(project.partner_id)}
                      {project.mep_site_address ? ` · ${project.mep_site_address}` : ""}
                    </p>
                  </div>
                  <div className="flex items-center gap-6">
                    <div className="w-36">
                      <div className="mb-1 flex justify-between text-xs text-slate-600">
                        <span>Installed</span>
                        <span className="font-medium">{Math.round(project.mep_progress || 0)}%</span>
                      </div>
                      <div className="h-2 overflow-hidden rounded-full bg-slate-100">
                        <div
                          className="h-full rounded-full bg-slate-900"
                          style={{ width: `${Math.min(100, Math.max(0, project.mep_progress || 0))}%` }}
                        />
                      </div>
                    </div>
                    <p className="w-28 text-right text-sm font-semibold text-slate-900">
                      {currency(project.mep_contract_value)}
                    </p>
                  </div>
                </div>
              ))}
              {!filteredProjects.length && (
                <p className="px-5 py-8 text-center text-sm text-slate-500">
                  No matching projects found.
                </p>
              )}
            </div>
          </section>
        )}

        {(tab === "overview" || tab === "site") && (
          <section className="mb-6 rounded-2xl border border-slate-200 bg-white shadow-sm">
            <div className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-200 px-5 py-4">
              <h2 className="text-base font-semibold text-slate-900">Open Site Register</h2>
              <div className="flex flex-wrap items-center gap-2">
                <select
                  value={kindFilter}
                  onChange={(e) => setKindFilter(e.target.value)}
                  className="rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-xs font-medium text-slate-700"
                >
                  {siteKinds.map((kind) => (
                    <option key={kind} value={kind}>
                      {kind === "all" ? "All types" : kind.toUpperCase()}
                    </option>
                  ))}
                </select>
                <label className="inline-flex cursor-pointer items-center gap-1.5 rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-xs font-medium text-slate-700">
                  <input
                    type="checkbox"
                    checked={overdueOnly}
                    onChange={(e) => setOverdueOnly(e.target.checked)}
                    className="rounded border-slate-300"
                  />
                  Overdue only
                </label>
              </div>
            </div>
            <div className="overflow-x-auto">
              <table className="w-full text-left text-sm">
                <thead className="bg-slate-50 text-xs uppercase tracking-wide text-slate-500">
                  <tr>
                    <th className="px-5 py-3">Ref</th>
                    <th className="px-5 py-3">Item</th>
                    <th className="px-5 py-3">Type</th>
                    <th className="px-5 py-3">Trade</th>
                    <th className="px-5 py-3">Due</th>
                    <th className="px-5 py-3">Status</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100">
                  {filteredSiteItems.map((item) => (
                    <tr key={item.id} className="hover:bg-slate-50">
                      <td className="whitespace-nowrap px-5 py-3 font-mono text-xs text-slate-600">
                        {item.reference || `#${item.id}`}
                      </td>
                      <td className="px-5 py-3">
                        <p className="font-medium text-slate-900">{item.name}</p>
                        <p className="text-xs text-slate-500">{relationName(item.project_id)}</p>
                      </td>
                      <td className="px-5 py-3 uppercase text-xs font-medium text-slate-600">
                        {item.kind}
                      </td>
                      <td className="px-5 py-3 text-slate-600">{item.trade || "—"}</td>
                      <td className="whitespace-nowrap px-5 py-3 text-slate-600">
                        {item.due_date || "—"}
                      </td>
                      <td className="px-5 py-3">
                        <span
                          className={`inline-flex items-center gap-1 rounded-full border px-2.5 py-0.5 text-xs font-medium ${statusClasses(
                            item.state,
                            item.overdue
                          )}`}
                        >
                          {item.overdue && <AlertTriangle className="h-3 w-3" />}
                          {item.overdue ? "overdue" : item.state}
                        </span>
                      </td>
                    </tr>
                  ))}
                  {!filteredSiteItems.length && (
                    <tr>
                      <td colSpan={6} className="px-5 py-8 text-center text-slate-500">
                        No open site items match the current filter.
                      </td>
                    </tr>
                  )}
                </tbody>
              </table>
            </div>
          </section>
        )}

        {(tab === "overview" || tab === "claims") && (
          <section className="mb-6 rounded-2xl border border-slate-200 bg-white shadow-sm">
            <div className="border-b border-slate-200 px-5 py-4">
              <h2 className="text-base font-semibold text-slate-900">Progress Claims</h2>
            </div>
            <div className="overflow-x-auto">
              <table className="w-full text-left text-sm">
                <thead className="bg-slate-50 text-xs uppercase tracking-wide text-slate-500">
                  <tr>
                    <th className="px-5 py-3">Project</th>
                    <th className="px-5 py-3">Client</th>
                    <th className="px-5 py-3 text-right">Gross to Date</th>
                    <th className="px-5 py-3 text-right">Retention</th>
                    <th className="px-5 py-3 text-right">Net Payable</th>
                    <th className="px-5 py-3">Status</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100">
                  {filteredClaims.map((claim) => (
                    <tr key={claim.id} className="hover:bg-slate-50">
                      <td className="px-5 py-3 font-medium text-slate-900">
                        {relationName(claim.project_id)}
                      </td>
                      <td className="px-5 py-3 text-slate-600">
                        {relationName(claim.partner_id)}
                      </td>
                      <td className="px-5 py-3 text-right text-slate-700">
                        {currency(claim.gross_amount)}
                      </td>
                      <td className="px-5 py-3 text-right text-slate-500">
                        {currency(claim.retention_deduction)}
                      </td>
                      <td className="px-5 py-3 text-right font-semibold text-slate-900">
                        {currency(claim.net_payable)}
                      </td>
                      <td className="px-5 py-3">
                        <span
                          className={`inline-flex rounded-full border px-2.5 py-0.5 text-xs font-medium ${statusClasses(
                            claim.state
                          )}`}
                        >
                          {claim.state}
                        </span>
                      </td>
                    </tr>
                  ))}
                  {!filteredClaims.length && (
                    <tr>
                      <td colSpan={6} className="px-5 py-8 text-center text-slate-500">
                        No progress claims found.
                      </td>
                    </tr>
                  )}
                </tbody>
              </table>
            </div>
          </section>
        )}

        {(tab === "overview" || tab === "materials") && (
          <section className="rounded-2xl border border-slate-200 bg-white shadow-sm">
            <div className="border-b border-slate-200 px-5 py-4">
              <h2 className="text-base font-semibold text-slate-900">Open Material Requests</h2>
            </div>
            <div className="divide-y divide-slate-100">
              {filteredMaterials.map((item) => (
                <div
                  key={item.id}
                  className="flex flex-col gap-2 px-5 py-4 sm:flex-row sm:items-center sm:justify-between"
                >
                  <div>
                    <p className="font-medium text-slate-900">{item.name}</p>
                    <p className="text-sm text-slate-500">
                      {relationName(item.project_id)}
                      {item.required_by ? ` · Required by ${item.required_by}` : ""}
                    </p>
                  </div>
                  <div className="flex items-center gap-2">
                    {item.has_shortfall && (
                      <span className="inline-flex items-center gap-1 rounded-full border border-rose-200 bg-rose-50 px-2.5 py-0.5 text-xs font-medium text-rose-700">
                        <AlertTriangle className="h-3 w-3" />
                        Shortfall
                      </span>
                    )}
                    <span
                      className={`inline-flex rounded-full border px-2.5 py-0.5 text-xs font-medium ${statusClasses(
                        item.state
                      )}`}
                    >
                      {item.state}
                    </span>
                  </div>
                </div>
              ))}
              {!filteredMaterials.length && (
                <p className="px-5 py-8 text-center text-sm text-slate-500">
                  No open material requests found.
                </p>
              )}
            </div>
          </section>
        )}

        <footer
          suppressHydrationWarning
          className="mt-8 text-center text-xs text-slate-400"
        >
          Last updated {new Date(payload.fetchedAt).toLocaleString()}
        </footer>
      </main>
    </div>
  );
}

function KpiCard({
  icon,
  label,
  value,
  hint,
  alert = false,
}: {
  icon: React.ReactNode;
  label: string;
  value: string;
  hint: string;
  alert?: boolean;
}) {
  return (
    <div className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm">
      <div className="flex items-center justify-between">
        <span className="text-sm font-medium text-slate-500">{label}</span>
        {icon}
      </div>
      <p className="mt-2 text-2xl font-semibold tracking-tight text-slate-900">{value}</p>
      <p className={`mt-1 text-xs font-medium ${alert ? "text-rose-600" : "text-slate-500"}`}>
        {hint}
      </p>
    </div>
  );
}
