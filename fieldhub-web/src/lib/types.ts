export type Many2One = [number, string] | false;

export interface FieldHubProject {
  id: number;
  name: string;
  partner_id: Many2One;
  mep_site_address: string | false;
  mep_contract_value: number;
  mep_progress: number;
}

export interface SiteItem {
  id: number;
  reference: string | false;
  name: string;
  kind: string;
  trade: string | false;
  state: string;
  due_date: string | false;
  overdue: boolean;
  project_id: Many2One;
}

export interface ProgressClaim {
  id: number;
  project_id: Many2One;
  partner_id: Many2One;
  gross_amount: number;
  this_certificate: number;
  retention_deduction: number;
  net_payable: number;
  state: string;
}

export interface MaterialRequest {
  id: number;
  name: string;
  project_id: Many2One;
  required_by: string | false;
  state: string;
  has_shortfall: boolean;
}

export interface OverviewData {
  projects: FieldHubProject[];
  siteItems: SiteItem[];
  claims: ProgressClaim[];
  materials: MaterialRequest[];
}

export interface OverviewResponse {
  mode: "live" | "demo";
  error?: string;
  fetchedAt: string;
  data: OverviewData;
}
