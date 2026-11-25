// Static choices for onboarding. Availability of warehouse options is checked against the
// module registry, so an option only becomes selectable once its modules exist.

export interface Option {
  id: string;
  title: string;
  subtitle?: string;
  description: string;
  mark: string;          // short monogram shown in the tile
  tone: Tone;
  modules?: string[];    // modules enabled by this choice
  config?: Record<string, Record<string, unknown>>;  // preset config per module
  recommended?: boolean;
  soon?: boolean;
  ready?: boolean;  // works today, but is set up inside the PipeCrate App
}

export type Tone = "blue" | "teal" | "violet" | "amber" | "rose" | "slate" | "green";

export const INDUSTRIES: Option[] = [
  { id: "ecommerce", title: "E-commerce & retail", mark: "EC", tone: "amber",
    description: "Orders, products, customers, carts" },
  { id: "marketing", title: "Marketing & agencies", mark: "MK", tone: "rose",
    description: "Ad spend, campaigns, web analytics" },
  { id: "saas", title: "SaaS & software", mark: "SA", tone: "violet",
    description: "Subscriptions, product usage, billing" },
  { id: "finance", title: "Finance & fintech", mark: "FI", tone: "green",
    description: "Transactions, accounts, risk" },
  { id: "logistics", title: "Logistics & supply chain", mark: "LG", tone: "teal",
    description: "Shipments, inventory, routes" },
  { id: "healthcare", title: "Healthcare", mark: "HC", tone: "blue",
    description: "Visits, claims, operations" },
  { id: "education", title: "Education", mark: "ED", tone: "slate",
    description: "Enrolment, courses, engagement" },
  { id: "other", title: "Something else", mark: "··", tone: "slate",
    description: "General-purpose starting point" },
];

export const WAREHOUSES: Option[] = [
  { id: "lakehouse", title: "Lakehouse", subtitle: "SeaweedFS + Trino", mark: "LH", tone: "blue",
    recommended: true, modules: ["seaweedfs", "trino"],
    description: "Files in S3-compatible storage (bronze, silver, gold), queried with SQL " +
      "through Trino. Grows with your data." },
  { id: "postgres", title: "PostgreSQL", subtitle: "Single database", mark: "PG", tone: "teal",
    modules: ["postgres"], config: { postgres: { databases: ["analytics"] } },
    description: "One Postgres database named analytics. The simplest option for small " +
      "data (up to tens of GB)." },
  { id: "iceberg", title: "Iceberg tables", subtitle: "On the lakehouse", mark: "IC",
    tone: "violet", soon: true,
    description: "Open table format with schema evolution and time travel." },
  { id: "clickhouse", title: "ClickHouse", subtitle: "Columnar database", mark: "CH",
    tone: "amber", soon: true, description: "Very fast aggregations on event data." },
  { id: "duckdb", title: "DuckDB", subtitle: "Embedded", mark: "DK", tone: "slate", soon: true,
    description: "Analytics in a single file, no server to run." },
  { id: "bigquery", title: "BigQuery", subtitle: "Bring your own", mark: "BQ", tone: "green",
    soon: true, description: "Use an existing Google Cloud project." },
];

export interface SourceGroup {
  title: string;
  sources: Option[];
}

// Sources are added in the PipeCrate App once the platform runs. Only sources a business can
// connect with its own account, with no approval from the provider, are listed (D-019).
export const SOURCE_GROUPS: SourceGroup[] = [
  { title: "Databases", sources: [
    { id: "src-postgres", title: "PostgreSQL", mark: "PG", tone: "teal", ready: true,
      description: "Tables, full or incremental" },
    { id: "src-mysql", title: "MySQL / MariaDB", mark: "MY", tone: "blue", ready: true,
      description: "Tables, full or incremental" },
    { id: "src-sqlserver", title: "SQL Server", mark: "MS", tone: "rose", soon: true,
      description: "Tables, full or incremental" },
    { id: "src-mongodb", title: "MongoDB", mark: "MG", tone: "green", soon: true,
      description: "Collections as tables" },
  ] },
  { title: "Marketing & analytics", sources: [
    { id: "ga4", title: "Google Analytics 4", mark: "GA", tone: "amber", soon: true,
      description: "Service account in your Google Cloud" },
    { id: "facebook-ads", title: "Facebook Ads", mark: "FB", tone: "violet", soon: true,
      description: "Your own ad accounts" },
  ] },
  { title: "Sales & e-commerce", sources: [
    { id: "haravan", title: "Haravan", mark: "HV", tone: "teal", soon: true,
      description: "Orders, customers, products" },
    { id: "kiotviet", title: "KiotViet", mark: "KV", tone: "green", soon: true,
      description: "Sales, products, inventory" },
    { id: "shopify", title: "Shopify", mark: "SH", tone: "green", soon: true,
      description: "Orders, products, customers" },
  ] },
  { title: "Apps & files", sources: [
    { id: "google-sheets", title: "Google Sheets", mark: "GS", tone: "green", soon: true,
      description: "Sheets as tables" },
    { id: "hubspot", title: "HubSpot", mark: "HS", tone: "amber", soon: true,
      description: "Contacts, deals, companies" },
    { id: "rest-api", title: "Any REST API", mark: "{}", tone: "slate", soon: true,
      description: "Described in a form" },
  ] },
];
