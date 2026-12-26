import { DEMO_DATA } from "./demo-data";
import type {
  FieldHubProject,
  MaterialRequest,
  OverviewResponse,
  ProgressClaim,
  SiteItem,
} from "./types";

function getConfig() {
  const url = (process.env.FIELDHUB_URL || "").trim().replace(/\/+$/, "");
  const key = (process.env.FIELDHUB_API_KEY || "").trim();
  const db = (process.env.FIELDHUB_DB || "").trim();
  return { url, key, db };
}

function isAllowedUrl(rawUrl: string): boolean {
  try {
    const parsed = new URL(rawUrl);
    return (
      parsed.protocol === "https:" ||
      parsed.hostname === "localhost" ||
      parsed.hostname === "127.0.0.1"
    );
  } catch {
    return false;
  }
}

async function searchRead<T>(
  model: string,
  domain: unknown[],
  fields: string[],
  limit = 100,
  order?: string
): Promise<T[]> {
  const { url, key, db } = getConfig();
  if (!isAllowedUrl(url)) {
    throw new Error("FIELDHUB_URL must use https (or localhost for development).");
  }

  const headers: Record<string, string> = {
    Authorization: `bearer ${key}`,
    "Content-Type": "application/json",
  };
  if (db) {
    headers["X-Odoo-Database"] = db;
  }

  const body: Record<string, unknown> = {
    domain,
    fields,
    limit: Math.max(1, Math.min(limit, 200)),
  };
  if (order) {
    body.order = order;
  }

  const response = await fetch(`${url}/json/2/${model}/search_read`, {
    method: "POST",
    headers,
    body: JSON.stringify(body),
    redirect: "manual",
    cache: "no-store",
    signal: AbortSignal.timeout(15000),
  });

  if (response.status >= 300 && response.status < 400) {
    throw new Error(`FieldHub redirected the request (${response.status}); redirects are blocked to protect the API key.`);
  }

  if (!response.ok) {
    let message = response.statusText;
    try {
      const payload = (await response.json()) as { message?: string };
      if (payload?.message) message = payload.message;
    } catch {
      // ignore non-JSON error body
    }
    throw new Error(`FieldHub refused ${model} (${response.status}): ${message}`);
  }

  return (await response.json()) as T[];
}

export async function getOverview(): Promise<OverviewResponse> {
  const { url, key } = getConfig();
  const fetchedAt = new Date().toISOString();

  if (!url || !key) {
    return { mode: "demo", fetchedAt, data: DEMO_DATA };
  }

  try {
    const [projects, siteItems, claims, materials] = await Promise.all([
      searchRead<FieldHubProject>(
        "project.project",
        [],
        ["name", "partner_id", "mep_site_address", "mep_contract_value", "mep_progress"],
        50,
        "name"
      ),
      searchRead<SiteItem>(
        "fieldhub.site.record",
        [["state", "in", ["open", "answered"]]],
        ["reference", "name", "kind", "trade", "state", "due_date", "overdue", "project_id"],
        100,
        "due_date, id"
      ),
      searchRead<ProgressClaim>(
        "mep.ra.bill",
        [],
        ["project_id", "partner_id", "gross_amount", "this_certificate", "retention_deduction", "net_payable", "state"],
        50,
        "id desc"
      ),
      searchRead<MaterialRequest>(
        "mep.material.request",
        [["state", "not in", ["signed", "cancelled"]]],
        ["name", "project_id", "required_by", "state", "has_shortfall"],
        50,
        "required_by, id"
      ),
    ]);

    return {
      mode: "live",
      fetchedAt,
      data: { projects, siteItems, claims, materials },
    };
  } catch (err) {
    const message = err instanceof Error ? err.message : "Failed to connect to FieldHub.";
    return {
      mode: "demo",
      error: message,
      fetchedAt,
      data: DEMO_DATA,
    };
  }
}
