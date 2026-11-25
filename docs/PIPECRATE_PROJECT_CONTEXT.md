# PipeCrate - Project Context and Implementation Blueprint

> **Document purpose:** Give an AI coding agent enough context to design and implement PipeCrate without relying on the conversation that led to it.
>
> **Status:** Product requirements and target architecture. This is **not** a statement that these features already exist or that all proposed technologies are finalized.
>
> **Primary audience:** AI coding agents, maintainers, and contributors.
>
> **Product:** PipeCrate (open source)
>
> **Tagline:** Pick your stack. Ship your data platform.

---

## 0. Agent instructions - read this first

You are helping build **PipeCrate**, an open-source, modular **Data Engineering Project Factory**. Its main product is a lightweight setup experience that generates and manages **independent, deployable data engineering projects**.

**Do not interpret PipeCrate as a monolithic data platform where every technology starts by default.** The key value is **selective installation, project generation, and lifecycle management**. A batch-only project must not pull, install, or start Kafka/Flink/Debezium.

Implementation priorities:

1. Make the **smallest working vertical slice** first: clone -> bootstrap -> localhost UI -> select modules -> validate -> generate files -> start selected Compose services -> inspect status.
2. Use a **declarative project specification** and a **module registry**. The UI and CLI must invoke the same core logic.
3. Generate projects that are **readable, versioned, Git-friendly, and independently operable** without the PipeCrate UI running in production.
4. Keep optional modules optional. Do not add heavyweight infrastructure unless it is selected or is a real dependency of a selected component.
5. Provide a **Data Serving / Consumption** path so downstream users can access curated data for BI and analytics.
6. Prefer existing tools (Docker Compose, Helm/Helmfile later, Terraform later) rather than reinventing their functionality.
7. **Do not pretend templates are deployable if they are placeholders.** Mark incomplete module adapters and block unsupported actions with meaningful errors.
8. Do not silently implement out-of-scope features. Record assumptions in a short decision log and keep a practical MVP boundary.

When working from this document, treat **"Decided"** as confirmed product direction and **"Proposed"** as a design recommendation subject to technical validation.

---

## 1. What PipeCrate is

PipeCrate is an **open-source, modular data engineering platform builder**.

The user should be able to:

1. Clone the PipeCrate repository.
2. Run a very lightweight bootstrap command, such as `./setup.sh`.
3. Open a local web UI.
4. Create a project and choose the required data engineering technologies and workload patterns.
5. Let PipeCrate resolve dependencies, validate compatibility, and generate a complete project structure and deployment configuration.
6. Start **only the chosen components** in a local development environment.
7. Develop ingestion, transformation, orchestration, quality checks, and analytics-serving outputs within the generated project.
8. Deploy or update one component, a selected group, or the entire configured system.
9. Change the stack later (for example, add Kafka/Flink), with a **preview of changes** and without deleting existing data or regenerating the entire project from scratch.
10. Keep the generated project operational even if the PipeCrate setup UI is stopped or removed.

### Product promise

**From source systems to analytics-ready data, with a stack selected specifically for each project.**

The product is both:

- A **Project Factory**: configure, generate, update, validate, and manage platform definitions.
- A **Generated Data Platform**: the actual standalone data engineering environment and pipelines produced for a customer/project.

The Project Factory and Generated Data Platform are separate products logically. Production runtime must not depend on a constantly running PipeCrate control-plane UI.

---

## 2. Problem PipeCrate solves

Data engineers often spend significant time repeatedly:

- Choosing a batch, CDC, lakehouse, or streaming architecture.
- Installing and wiring together components such as Airbyte, MinIO, Iceberg, Spark, dbt, Trino, and Airflow.
- Creating Docker Compose files, environment variables, credentials, and service dependencies.
- Building boilerplate directory structures, pipelines, CI/CD and deployment scripts.
- Making stacks deployable and maintainable across environments.
- Creating SQL endpoints and curated datasets consumable by BI/analytics teams.

A single fixed stack is wasteful: a project that only needs batch analytics should not be forced to run Kafka and Flink.

PipeCrate addresses this by offering a **modular, configuration-driven, dependency-aware project generator and lifecycle manager**.

---

## 3. Confirmed product requirements versus proposals

### Decided requirements

- Project name/brand: **PipeCrate**.
- PipeCrate is intended to be **open source**.
- Clone-first experience with a minimal bootstrap and a web UI.
- Users can choose technologies per project.
- Unselected modules must not run; heavy unused infrastructure must be avoided.
- Dependencies must be detected and handled.
- A generated project must contain a usable environment, code organization, configuration, and deployment resources.
- Deployment should support **individual components** as well as the **entire stack**.
- Long-term deployment targets include local/on-prem and cloud; **Docker Compose is the first target**.
- The user must be able to configure or extend a generated project later.
- The platform must provide a **downstream data consumption layer** for BI and analytics, not stop at data ingestion/storage.
- The concrete example project in scope here is `customer-data-platform` with Compose and the eight selected modules specified below.

### Proposed, not finalized

- Setup/backend stack: React + Vite, Python + FastAPI, Typer CLI, Pydantic, YAML, Jinja2.
- Iceberg catalog implementation: Apache Polaris (candidate; verify compatibility before pinning).
- CI/CD: GitHub Actions as a default template.
- Future deployment adapters: Helm/Helmfile and Terraform.
- Future optional BI modules: Apache Superset or Metabase.
- Future optional serving sinks: ClickHouse, cloud warehouses, PostgreSQL marts, APIs.
- Open-source license, repository organization, release policy and exact component versions remain to be decided.

Do **not** present the proposals as already agreed implementation decisions.

---

## 4. Core design principles

1. **Modular first.** Each technology is an optional module with explicit metadata and dependencies.
2. **No hidden heavyweight services.** Nothing like Kafka/Flink should start because it is listed in a repository.
3. **Declarative source of truth.** A project file (proposed name: `pipecrate.yaml`) defines selected modules and their configuration.
4. **Shared engine, multiple interfaces.** UI and CLI call the same validation/resolution/generation logic.
5. **Idempotent generation.** Re-running a generator should be predictable and should not destroy user-authored files.
6. **Changes are previewable.** Adding/removing/updating components should show a plan/diff before an apply action.
7. **Project independence.** The generated project can be version-controlled, developed, deployed and operated without the PipeCrate UI.
8. **Runtime-aware modules.** Differentiate services, one-shot jobs, logical components and external services.
9. **Downstream-ready data.** Support curated datasets, SQL query endpoints, documentation, and access patterns for BI users.
10. **Security and operability by default.** Validate credentials, persist data intentionally, expose health checks, and avoid public management endpoints.
11. **Portable design, scoped MVP.** Compose first; design interfaces to support Kubernetes/cloud later without implementing them prematurely.
12. **Documentation is a feature.** Every generated component and integration needs instructions a developer can follow.

---

## 5. Primary user journeys

### Journey A: Batch-only analytics platform

1. User clones PipeCrate and runs `./setup.sh`.
2. User opens local UI (illustrative address: `http://localhost:8080`).
3. User creates `customer-data-platform`.
4. User selects Airbyte, MinIO, Iceberg, an Iceberg catalog, Spark, dbt Core, Trino, and Airflow.
5. User selects Docker Compose as deployment target.
6. The UI shows selected modules, implicit dependencies, resource considerations, generated artifacts and warnings.
7. User clicks **Generate Project**.
8. PipeCrate produces a standalone project, verifies configuration, then offers **Start Selected Stack**.
9. Only the required selected services and their **actual required infrastructure dependencies** start; Spark and dbt may run as jobs, not permanent servers.
10. A sample dataset/pipeline can be used to validate an end-to-end path through curated Gold data and a Trino SQL query.
11. A BI analyst connects to Trino from an authorized BI tool and builds dashboards.

**Important:** A selected Airbyte module is not proof that an arbitrary source connector can run without source credentials. The UI must distinguish platform readiness from source-integration readiness.

### Journey B: Add streaming later

1. User opens an existing project in PipeCrate.
2. User selects a streaming template and enables Kafka and Flink; may also enable Debezium for CDC.
3. Dependency resolver identifies required new services, connections and configuration.
4. User previews the added/modified/unchanged resources and data impact.
5. PipeCrate generates only the new/affected manifests without overwriting user pipeline code or deleting storage.
6. User deploys new components separately, or applies an entire-stack change.

### Journey C: Deploy a single component

1. User runs `pipecrate deploy trino` (proposed CLI) or selects Trino in the UI.
2. The system checks dependencies, configuration and deployed state.
3. It previews required changes and can optionally apply missing dependencies with consent.
4. It deploys or updates Trino only, leaving unrelated healthy components untouched.
5. The operator can view logs, health and relevant endpoint information.

### Journey D: Use an external/managed service

1. User chooses `external` mode for an eligible component (for example object storage, Kafka, or Airbyte depending on supported adapters).
2. PipeCrate asks for endpoint and secret references, not embedded plaintext passwords.
3. It validates connectivity and generates client configuration rather than installing that service locally.

---

## 6. Reference architecture

```text
                      PIPECRATE PROJECT FACTORY
+-------------------------------------------------------------+
| Bootstrap (lightweight)                                     |
|     |                                                       |
|     v                                                       |
| Local Web UI <----> Local API / CLI                          |
|                       |                                     |
|                       v                                     |
|             Project Specification                           |
|                       |                                     |
|                       v                                     |
|            Configuration Validator                          |
|                       |                                     |
|                       v                                     |
|              Dependency Resolver                            |
|                       |                                     |
|                       v                                     |
|              Component Registry                             |
|                       |                                     |
|                       v                                     |
|           Generator / Reconciler / Planner                  |
|                       |                                     |
|                       v                                     |
|              Deployment Adapters                            |
|            Compose now; K8s/cloud later                    |
+-----------------------|-------------------------------------+
                        |
                        v
            GENERATED PROJECT (INDEPENDENT)
+-------------------------------------------------------------+
| Repo: pipecrate.yaml, pipeline code, config, tests, docs    |
| Manifests: Docker Compose, env examples, scripts, CI        |
| Ingestion -> Processing -> Lakehouse -> Serving -> BI        |
| Monitoring, DQ, secrets, recovery, deploy capabilities      |
+-------------------------------------------------------------+
```

### Functional subsystems

**Bootstrapper**
- Installs/starts only what is needed to serve the local configuration experience.
- Checks local prerequisites and launches UI/API.
- Must **not** start the data platform by default.

**Project Manager**
- Create/open projects; track target, project config, selected modules and generator version.
- Reads project state from files in the project repo. No database required for MVP.

**Component Registry**
- Stores module definitions, constraints, capabilities, templates, defaults, dependencies, and lifecycle metadata.
- Must support registration of new technology modules without editing unrelated core code.

**Dependency Resolver & Validator**
- Computes the dependency graph, detects cycles and conflicts, checks missing settings, and validates module/target compatibility.
- Distinguishes hard dependencies, alternative providers, optional capabilities and external connections.

**Project Generator / Reconciler**
- Renders selected manifests and starter files deterministically.
- Preserves user-written code, records generated file ownership, and can preview a reconfiguration diff.
- Needs a migration-aware approach for changed versions or stateful services.

**Deployment Adapter**
- Encapsulates Compose commands now, with interfaces for Helm/Kubernetes later.
- Supports plan, up, down, deploy/update one component, status, logs and validate.

**Data Platform Templates**
- Provide reusable examples for ingestion, batch transforms, lakehouse tables, orchestration, data quality and BI serving.

---

## 7. Reference project: customer-data-platform

**Project ID:** `customer-data-platform`  
**Deployment target:** Docker Compose  
**Workload profile:** Batch analytics / lakehouse (no streaming)  
**Selected modules (explicit):**

1. Airbyte
2. MinIO
3. Apache Iceberg
4. Iceberg Catalog
5. Apache Spark
6. dbt Core
7. Trino
8. Apache Airflow

**Not selected:** Kafka, Flink, Debezium, ClickHouse, Superset, Metabase, Redis, and any other optional stack components.

### Module roles and runtime types

| Selected module | Role | Runtime class | Notes |
|---|---|---|---|
| Airbyte | Batch source ingestion | Service/control-plane or external adapter | Deployment method must be verified per supported Airbyte release. |
| MinIO | S3-compatible object storage | Long-running service | Requires persistent data volumes and credentials. |
| Apache Iceberg | Table format for lakehouse | **Logical / library** | **Not** a permanent `iceberg` server container. Used by engines with catalog/storage configuration. |
| Iceberg Catalog | Iceberg table metadata catalog | Long-running service or external adapter | Proposed Apache Polaris; requires persistence/auth and compatible engine config. |
| Apache Spark | Batch compute | On-demand job, optionally cluster | Do not run permanent workers unless deployment mode needs them. |
| dbt Core | SQL transformations/tests/docs | On-demand job | Needs an appropriate adapter and supported SQL engine target. |
| Trino | SQL serving/query | Long-running service | Connects to Iceberg catalog and object storage. |
| Apache Airflow | Scheduling/orchestration | Long-running control-plane + job execution | Requires metadata database and properly configured executor/runtime. |

### Example batch/analytics flow

```text
Data Source(s)
     |
     v
   Airbyte  ---> Bronze objects / landing tables (depending on connector)
     |
     v
  MinIO (object storage) + Iceberg (table format) + Iceberg Catalog
     |
     v
  Spark batch transformation and/or dbt SQL transformation
     |
     v
  Iceberg Silver -> Iceberg Gold (data marts, tested metrics)
     |
     v
    Trino SQL endpoint
     |
     +----> Power BI / Tableau / external SQL clients
     +----> Optional Superset/Metabase (if selected in future)

Airflow: schedules and coordinates batch jobs and quality checks.
```

**Do not assume Airbyte universally writes directly to Iceberg.** Implement and test the specific supported ingestion destination/landing path. A viable first implementation may land files in MinIO and then use Spark to materialize Iceberg tables, with the exact approach validated against connector capabilities.

### BI / analytics consumption requirement

The platform is not complete just because files land in MinIO. For the above example, it must expose:

- A documented SQL endpoint (Trino) and authentication/configuration instructions.
- Discoverable curated Iceberg schemas/tables (preferably a `gold` data mart convention).
- Sample facts, dimensions, and business-friendly analytics models (fixtures/demo only; no fabricated customer data).
- At least one example SQL query that runs successfully against curated data.
- A data dictionary / table description and basic quality/freshness checks.
- Instructions for a downstream BI user to connect, with read-only permissions where feasible.

**Trino is the selected query engine, not a BI dashboard application.** Superset/Metabase should remain future optional modules, not silently installed in this batch-only selection.

---

## 8. Module registry contract (proposed)

Each module should have a manifest and deployment templates. Example layout:

```text
modules/
  minio/
    module.yaml
    config.schema.json
    defaults.yaml
    compose/
      compose.yaml.j2
    docs/
      README.md
    checks/
      health.py
  trino/
    module.yaml
    config.schema.json
    defaults.yaml
    compose/
      compose.yaml.j2
    config/
      iceberg.properties.j2
    docs/
      README.md
  iceberg/
    module.yaml                 # logical/table-format module
    config.schema.json
    docs/
      README.md
```

Illustrative `module.yaml` contract:

```yaml
apiVersion: pipecrate.io/v1alpha1
kind: Module
metadata:
  id: trino
  displayName: Trino
  category: serving
spec:
  runtimeKind: service # service | job | logical | external
  targets: [compose]
  provides:
    - capability: sql.query
  dependencies:
    - capability: iceberg.catalog
      requiredWhen: "config.catalog.type == 'iceberg'"
    - capability: object.storage
      requiredWhen: "config.catalog.type == 'iceberg'"
  compose:
    template: compose/compose.yaml.j2
  configuration:
    schema: config.schema.json
    defaults: defaults.yaml
  operations:
    - validate
    - start
    - stop
    - status
    - logs
```

**Important for implementation:** `requiredWhen` is illustrative. Do not introduce arbitrary expression evaluation or `eval` into manifests. Use a constrained, typed condition syntax (or a validated resolver implementation) instead.

Recommended manifest fields:

- Stable module ID, display name, category, description.
- Version and compatibility ranges, with a tested version matrix.
- Supported deployment targets and modes (`selfHosted`, `external`, `job`, etc.).
- Hard dependencies, conditional dependencies, alternatives and incompatible module constraints.
- Provided and required capabilities (rather than only hardcoding technology names).
- Config schema, defaults, secret references, ports, volumes, resource hints.
- Installation templates and health/readiness probes.
- Operations supported by that runtime kind.
- Example usage, limitations, uninstall cautions and troubleshooting docs.

### Dependency model

Resolve **capabilities**, not just a list of selected products. Examples:

- Trino with an Iceberg catalog needs a configured catalog and object storage access.
- Iceberg is a table format, not a standalone service.
- Apache Polaris (if chosen) may need an internal metadata store, which is an implicit infrastructure dependency.
- Airflow needs a metadata database and an executor appropriate to its deployment mode.
- A dbt project needs a supported adapter and a reachable execution engine/warehouse.
- Spark writing Iceberg needs compatible libraries/extensions, catalog configuration and object-store connectivity.
- Airbyte may have distinct runtime infrastructure requirements depending on its version/deployment method.
- Kafka/Flink must not be introduced as dependencies of batch-only modules without a real, validated reason.

Dependency resolution output should include:

```text
Explicit modules
+ Implicit infrastructure dependencies
+ External dependencies/configuration requirements
+ Resource footprint estimate (rough, labeled estimate)
+ Port conflict and compatibility warnings
+ Generated plan
```

If a component is unsupported on the requested target, **fail visibly with an alternative**, not a fake Compose template.

---

## 9. Project specification: pipecrate.yaml (proposed)

`pipecrate.yaml` is the human-readable, version-controlled **source of truth**. It is not allowed to contain plaintext credentials.

Example for `customer-data-platform`:

```yaml
apiVersion: pipecrate.io/v1alpha1
kind: DataPlatformProject
metadata:
  name: customer-data-platform
spec:
  deployment:
    target: compose
    environment: dev
    projectName: customer-data-platform

  modules:
    airbyte:
      enabled: true
      mode: selfHosted # only if supported by pinned release/adapter
    minio:
      enabled: true
      mode: selfHosted
    iceberg:
      enabled: true
      mode: logical
    icebergCatalog:
      enabled: true
      provider: polaris # proposed; validate before use
    spark:
      enabled: true
      mode: job
    dbt:
      enabled: true
      mode: job
    trino:
      enabled: true
      mode: selfHosted
    airflow:
      enabled: true
      mode: selfHosted

  data:
    conventions:
      zones: [bronze, silver, gold]
      servingSchema: gold

  features:
    demoPipeline: true
    biServing: true

  secrets:
    provider: envFile # local dev only; production support later
```

This is a **design example**, not yet a validated implementation schema. Schema design should distinguish:

- User-selected modules from auto-resolved infrastructure services.
- User-owned data and secret settings from generated runtime configuration.
- Dev values from production overlays.
- Requested state from actual running state.
- Component version pins from framework template version pins.

Potential files:

- `pipecrate.yaml`: declared project intent.
- `pipecrate.lock.yaml`: resolved module versions, dependencies, template hashes and compatibility info.
- `.env.example`: documented keys only; safe to commit.
- `.env`: local developer secrets; gitignored.
- `config/environments/{dev,staging,prod}.yaml`: environment overlays, non-secret values only.

---

## 10. Generated project structure

Target generated repository (adjust names pragmatically, but keep logical separation):

```text
customer-data-platform/
├── README.md
├── pipecrate.yaml
├── pipecrate.lock.yaml
├── .env.example
├── .gitignore
├── Makefile
├── docs/
│   ├── architecture.md
│   ├── deployment.md
│   ├── operations.md
│   ├── data-consumption.md
│   ├── decisions.md
│   └── data-dictionary.md
├── config/
│   └── environments/
│       ├── dev.yaml
│       ├── staging.yaml
│       └── prod.yaml
├── pipelines/
│   ├── ingestion/
│   ├── batch/
│   ├── orchestration/
│   └── quality/
├── analytics/
│   ├── dbt/
│   │   ├── dbt_project.yml
│   │   ├── models/
│   │   │   ├── staging/
│   │   │   └── marts/
│   │   └── tests/
│   └── queries/
├── components/
│   └── overrides/
├── deploy/
│   └── compose/
│       ├── compose.yaml
│       ├── modules/
│       └── configs/
├── scripts/
│   ├── validate.sh
│   ├── up.sh
│   ├── down.sh
│   ├── status.sh
│   └── deploy-component.sh
├── tests/
│   ├── generator/
│   ├── integration/
│   └── data_quality/
└── .github/
    └── workflows/
        ├── validate.yml
        └── test.yml
```

Structure should be **lean**. Generate only relevant module-specific files. Empty directories shown here are conceptual; do not force placeholder folders for unselected technology stacks.

### Generated documentation must answer

- What modules were selected and why?
- Which additional dependencies were resolved automatically?
- How do developers start, stop, and inspect the platform?
- What are the safe defaults, ports, volumes, and external endpoints?
- How do developers run sample ingestion, Spark jobs, dbt models, and Airflow DAGs?
- How do BI consumers query the Gold layer?
- Which pieces are demo-only, development-only, or not production-hardened?
- How to configure external sources without hardcoding credentials?
- How to upgrade a single component and protect persistent data?

---

## 11. Bootstrap and user interface

### Bootstrap target

Developer workflow (proposed):

```bash
git clone <pipecrate-repo-url>
cd pipecrate
./setup.sh
# Open the locally reported UI address
```

The bootstrap should:

1. Detect OS and prerequisites (at least Docker Engine/Compose for Compose operations; add sensible checks for UI runtime).
2. Report missing prerequisites with actionable instructions.
3. Launch **only** the lightweight local UI/API.
4. Bind management services to loopback by default.
5. Not pull images for an unselected data platform.
6. Offer a CLI path when browser/UI is not desirable.

### Suggested UI workflow

**Screen 1 - New/Open Project**
- Project name, project path, description, deployment target.

**Screen 2 - Choose Workloads**
- Batch ETL/ELT, CDC, streaming, lakehouse, BI/analytics, data migration, reverse ETL.
- These workload templates are presets, not forced bundles.

**Screen 3 - Choose Modules**
- Group modules by Ingestion, Storage, Processing, Orchestration, Serving and Observability.
- Show explicit modules, implicit dependencies, runtime mode and external-service choices.
- Display compatibility/warning badges and resource hints.

**Screen 4 - Configure**
- Ports, storage volumes, environment profile, resource options, source/destination endpoints, secret references.

**Screen 5 - Preview**
- Generated file tree, selected service plan, required dependencies, conflicts, warnings and approximate resource impact.
- For existing projects, show a meaningful config/manifests diff and risk flags.

**Screen 6 - Generate & Operate**
- Generate project, validate, start selected components, inspect health/logs, and see data-consumption instructions.

### Minimum functionality in UI

- Create/open project.
- Select/deselect modules.
- Resolve and explain dependencies.
- Validate config and generate a deterministic file tree.
- Start/stop selected Compose services (where implemented).
- See status, logs and readiness.
- View a deployment preview before apply.
- Save and reopen a previously generated project.

Avoid building a full drag-and-drop DAG designer in MVP.

---

## 12. CLI design (proposed)

The CLI should call the same application services as the UI. The exact command syntax can evolve.

```bash
# Factory/project operations
pipecrate init
pipecrate open ./customer-data-platform
pipecrate validate
pipecrate plan
pipecrate generate

# Platform lifecycle
pipecrate up
pipecrate down
pipecrate status
pipecrate logs trino
pipecrate deploy trino
pipecrate deploy --all
pipecrate restart trino

# Project evolution
pipecrate modules list
pipecrate modules add kafka
pipecrate plan
pipecrate apply
```

CLI design requirements:

- Commands accept a project path or operate from its working directory.
- `plan` must not modify the runtime.
- `generate` changes files only, not running infrastructure, unless explicitly requested by user.
- Destructive operations are explicit and require confirmation.
- Support machine-readable diagnostics (`--json`) when useful for CI.
- Project scripts in the generated repo must still allow operation with raw Docker Compose even if the PipeCrate CLI is not installed.
- Exit codes and errors must clearly indicate validation failure, unsupported module, missing dependency, runtime failure and user cancellation.

---

## 13. Docker Compose deployment design

**Compose is the first supported target.** It is not a declaration that every upstream product offers a stable official Compose installer.

### Compose generation strategy

- Generate **only** the enabled services and their actual implicit dependencies.
- Use a stable Compose project name derived from the project ID to prevent cross-project collisions.
- Pin images by tested versions (or digests where appropriate); avoid mutable `latest` tags.
- Keep per-module definitions composable, and generate a deployable merged entrypoint (or explicitly documented `-f` invocation sequence).
- Configure persistent named volumes or host paths for stateful services intentionally.
- Include sensible health checks, port configuration, network isolation and restart behavior.
- Keep management dashboards and databases inaccessible from public interfaces by default.
- Use separate init/migration jobs where required.
- Support resource-conscious dev defaults; do not claim that they are production HA settings.

### Example generated operations

```bash
# Illustrative generated-script interface, not yet existing commands
./scripts/validate.sh
./scripts/up.sh
./scripts/status.sh
./scripts/deploy-component.sh trino
./scripts/down.sh

# Inspect or operate directly with Docker Compose when needed
docker compose -f deploy/compose/compose.yaml config
docker compose -f deploy/compose/compose.yaml ps
```

### Per-component deployment semantics

For `deploy trino`:

1. Resolve Trino's required catalog/storage connections.
2. Verify the dependencies exist and are ready; if absent, produce a plan.
3. Apply just the relevant service configuration; avoid unnecessary recreation of unrelated services.
4. Wait for readiness checks and report endpoint/config guidance.
5. Provide logs and troubleshooting links.

For `deploy --all`:

1. Validate the complete project config.
2. Compute a dependency-safe order.
3. Start infrastructure dependencies, services and necessary init jobs.
4. Report failures and partial success honestly.
5. Do not delete data on a failed deploy.

For stateful services, do **not** promise universal automatic rollback: backup/restore and migration compatibility are separate responsibilities.

### Airbyte compatibility risk - must validate

Airbyte packaging and supported deployment paths can change by version. Before implementing a Compose-managed Airbyte module:

- Confirm the exact supported Airbyte version and installation mechanism.
- Avoid shipping an outdated, unmaintained or fabricated Compose stack as if officially supported.
- If current supported installation requires a different runtime, either implement a clear adapter with prerequisites, offer an `external` Airbyte mode, or mark `selfHosted + compose` unsupported with an explanation.
- Keep this incompatibility visible in UI planning and tests.

The user selected Airbyte and Compose as a **desired project configuration**; a coding agent must validate the exact implementation feasibility instead of silently inventing it.

---

## 14. Data serving and downstream BI/analytics

**This is a core requirement, not an optional afterthought.** PipeCrate should produce data consumable by downstream analysts, BI tools and other applications.

### Layered model

```text
Source -> Ingestion -> Bronze -> Silver -> Gold -> Serving -> Consumers
                              |        |         |
                          validation  curated   SQL/BI access
```

Expected capability types:

- **Storage**: S3/MinIO, optionally an Iceberg table format for lakehouse projects.
- **Transformation**: Spark for batch and dbt for SQL models when suitable.
- **Modeling**: reusable `staging`, `fact`, `dimension`, `marts` conventions; no assumption that these fit every business domain.
- **Serving**: Trino (selected for reference project), other engines as optional adapters later.
- **Consumption**: query endpoints, SQL clients, Power BI/Tableau integration guidance, optional BI UI modules later.
- **Quality**: data tests, schema checks, freshness/lineage where supported.
- **Governance**: access controls and documentation of curated datasets.

### Minimum analytics-ready success case

A generated batch project should support an explicit, repeatable demo:

1. Load a small documented synthetic/fixture dataset into the configured landing zone.
2. Transform/materialize it into Iceberg tables using the selected engines.
3. Create at least one `gold` table or mart with understandable semantics.
4. Execute a test query through Trino.
5. Verify expected row counts/values and document how a read-only BI client connects.

The fixture loader can be a **demo-only optional profile**; it must not silently deploy a new permanent database or streaming system.

The UI may later expose a "Data Consumers" step where users select Trino, ClickHouse, Superset, Metabase or an external BI client. For current `customer-data-platform`, only **Trino** is selected by default.

---

## 15. Pipeline templates

Workload templates define a useful starting data flow. They should be independent of exact product implementations when possible.

| Template ID | Typical flow | Status for MVP |
|---|---|---|
| `batch_ingestion` | Source -> Airbyte/adapter -> landing zone | Priority |
| `batch_lakehouse` | Landing -> Spark -> Iceberg Bronze/Silver/Gold | Priority |
| `batch_elt` | Source -> warehouse -> dbt | Later/if compatible |
| `cdc_pipeline` | Database -> Debezium -> Kafka -> sink | Later |
| `stream_processing` | Kafka -> Flink -> analytical sink | Later |
| `data_migration` | Source -> Target + reconciliation | Later |
| `reverse_etl` | Curated data -> SaaS/API/CRM | Later |
| `data_export` | Lakehouse -> files/API/ML dataset | Later |

Pipeline template guidelines:

- Every template documents required capabilities and optional replacements.
- Distinguish generic interfaces from technology-specific examples.
- Include setup notes, tests, observability hooks and failure handling.
- Do not claim strong exactly-once semantics unless the full source/processor/sink combination proves them.
- Support incremental/backfill semantics where relevant.

---

## 16. Security, privacy and operational safeguards

### Bootstrap/UI security

- Bind local management UI/API to `127.0.0.1` by default.
- Never expose the Docker socket to a publicly reachable browser endpoint.
- Do not execute arbitrary user-supplied shell strings via API.
- Validate project paths to prevent writing outside allowed directories.
- Restrict operation names/arguments via typed backend contracts.
- Clearly confirm potentially destructive actions.

### Secrets

- Never write actual secrets into `pipecrate.yaml`, README, tracked deployment manifests, or logs.
- Use `.env.example` for names and instructions; local `.env` must be gitignored.
- Add integration points for secret providers later.
- Mask credentials in UI diagnostics, logs and error messages.

### State and data durability

- Use persistent volumes for MinIO, catalog metadata and orchestration metadata as needed.
- An update/reconfiguration must not delete data by default.
- Treat `down` and `destroy` differently; removal of volumes requires explicit consent.
- Support safe migration plans when changing service versions or storage conventions.
- Backups, retention and disaster recovery are production hardening tasks, not magically solved by Compose.

### Production suitability

"Deployable" means that manifests and procedures are technically runnable for the supported target. It does **not** mean production-ready HA/security/cost compliance by default. Explicitly document target limits.

---

## 17. Non-functional requirements

- **Low startup cost:** Only the bootstrapper/UI loads before project selection.
- **Low idle cost:** Avoid idle Spark workers/dbt services when job mode is sufficient.
- **Deterministic output:** Same specification + pinned template versions should yield equivalent generated artifacts.
- **Idempotence:** Re-running generation is safe and has visible file ownership rules.
- **Extensibility:** Add a new module via module manifest + templates + tests, not core rewrites.
- **Testability:** Pure dependency resolver/generator with unit tests, plus Compose integration tests.
- **Portability:** No hardcoded local usernames, absolute developer paths, arbitrary privileged ports, or cloud-specific dependencies in generic templates.
- **Observability:** Startup status, logs, health/readiness; pipeline metrics/quality added in later increments.
- **Documentation:** The generated repo should be understandable to an engineer who never used the generator UI.
- **Version control:** Generated project remains readable and Git-friendly; don't hide the entire platform behind opaque metadata.

---

## 18. Proposed implementation stack

| Concern | Suggested implementation | Reason |
|---|---|---|
| Local UI | React + Vite | Lightweight frontend with flexible module selector |
| Local API | Python + FastAPI | Typed APIs and process orchestration |
| CLI | Python + Typer | Shares Python domain logic with API |
| Model validation | Pydantic + JSON Schema | Config validation and UI form schema |
| Project config | YAML | Human-readable, Git-friendly |
| Templates | Jinja2 with validation | Explicit, testable file generation |
| Registry | File-backed module manifests | No database for initial MVP |
| Deploy adapter v1 | Docker Compose CLI | Simple local lifecycle integration |
| CI v1 | GitHub Actions templates | Common OSS-friendly default |
| Future K8s | Helm/Helmfile | Component-level release management |
| Future infrastructure | Terraform | Cloud/on-prem provisioning where applicable |

Avoid a central database, message broker, distributed task queue, full Kubernetes controller, or complex multi-user authentication system for the initial local-only Project Factory unless a demonstrable requirement arises.

---

## 19. Proposed PipeCrate source repository

```text
pipecrate/
├── README.md
├── LICENSE                      # choose and verify license separately
├── CONTRIBUTING.md
├── docs/
│   ├── product-context.md
│   ├── architecture.md
│   ├── module-contract.md
│   ├── generator-contract.md
│   └── decisions.md
├── apps/
│   ├── web/                     # setup UI
│   └── api/                     # local orchestration API
├── packages/
│   └── core/                    # models, validator, resolver, generator, planner
├── cli/                         # proposed Typer CLI
├── modules/
│   ├── airbyte/
│   ├── minio/
│   ├── iceberg/
│   ├── iceberg-catalog/
│   ├── spark/
│   ├── dbt/
│   ├── trino/
│   └── airflow/
├── templates/
│   ├── project-base/
│   └── pipelines/
├── deployment/
│   └── bootstrap/
├── examples/
│   └── customer-data-platform/
├── tests/
│   ├── core/
│   ├── golden-files/
│   └── integration/
└── setup.sh
```

Core boundaries:

```text
UI / CLI
   -> ProjectService
   -> Validator
   -> DependencyResolver
   -> Planner
   -> Generator
   -> DeploymentAdapter
```

**Keep generator core independent of UI**. It should be usable headlessly in CI and unit tests.

---

## 20. Initial API surfaces (illustrative)

A local backend can implement typed endpoints such as:

| Operation | Suggested endpoint | Notes |
|---|---|---|
| List available modules | `GET /api/modules` | Includes manifest, compatibility, capabilities |
| Create/open project draft | `POST /api/projects` | Validates project path/name |
| Validate project | `POST /api/projects/validate` | Read-only |
| Resolve stack and preview | `POST /api/projects/plan` | Read-only; returns dependency graph and file diff |
| Generate files | `POST /api/projects/generate` | Explicit write action |
| Start selected modules | `POST /api/runtime/up` | Local deployment adapter |
| Deploy selected module | `POST /api/runtime/deploy` | Typed target module ID, no shell input |
| Stop selected modules | `POST /api/runtime/down` | Preserve data by default |
| Inspect status | `GET /api/runtime/status` | Actual observed runtime state |
| Stream/fetch logs | `GET /api/runtime/logs` | Sensitive data redacted |

These are candidate API shapes, not pre-existing endpoints. Avoid building APIs that expose unrestricted command execution or arbitrary paths.

---

## 21. Suggested implementation plan

### Phase 0 - Architecture contracts and core models

Deliver:

- Short ADRs for project config, module registry, dependency model and file ownership.
- Pydantic project/module schemas.
- Registry loader and schema validation.
- Resolver and plan generator with unit tests.
- Example manifests for **MinIO** and **Trino** (or another small compatible service pair).

**Exit criterion:** A headless command can validate a YAML project and print exact selected modules, dependencies and problems. No web UI required yet.

### Phase 1 - Minimal project generator + local UI

Deliver:

- Bootstrap script, local UI and API.
- Create/open project form, module picker and dependency preview.
- Deterministic generation of minimal Git-ready project files.
- Docker Compose adapter for supported modules.
- Component up/down/status/logs controls.
- Golden-file tests for generated manifests.

**Exit criterion:** Clone -> bootstrap -> choose a small supported stack -> generate -> start/inspect without installing unselected modules.

### Phase 2 - customer-data-platform batch/lakehouse vertical slice

Deliver:

- MinIO with persistent volumes and documented ports/credentials.
- Tested Iceberg catalog integration (Polaris candidate).
- Spark execution approach for batch writes.
- Trino + Iceberg catalog connectivity.
- dbt Core runner and verified adapter compatibility.
- Airflow scheduler plus metadata DB, with a minimal sample DAG.
- Airbyte integration via **tested, supported** Compose installation or explicitly supported external adapter.
- Small fixture dataset, sample transformations, quality checks and Gold mart.
- Read-only SQL query via Trino and downstream BI connection instructions.

**Exit criterion:** Repeatable end-to-end analytics demo reaches SQL serving with verified output, while Kafka/Flink/Debezium remain absent.

### Phase 3 - Change management and deploy operations

Deliver:

- Re-open an existing generated project.
- Add/remove/update a module with dependency and compatibility planning.
- Diff generated files without overwriting user-authored files.
- Deploy/restart one module and deploy all.
- Version lockfile, safe upgrades and stateful-data warning flows.
- CI template for validation and basic integration tests.

**Exit criterion:** Modify an existing project safely and apply only required service changes.

### Phase 4 - Expanded use cases and targets (after MVP)

Deliver in increments:

- Kafka/Flink/Debezium streaming and CDC modules.
- Schema registry and contracts.
- Optional BI UI and real-time serving modules.
- Managed/external service modes.
- Kubernetes/Helm adapter and cloud infrastructure templates.
- Stronger observability, lineage, security and backup/restore workflows.

**Exit criterion:** New modules/targets use existing contracts rather than forcing a core redesign.

---

## 22. MVP acceptance criteria

A first release should be judged using verifiable behaviors, not feature names.

### Clone and configure

- [ ] A new developer can clone PipeCrate and launch the local setup interface by following the README.
- [ ] The bootstrap does not start any unselected data platform components.
- [ ] The UI can create `customer-data-platform` with target `compose`.
- [ ] Users can select exactly the eight explicit modules listed in Section 7.
- [ ] Dependency resolution shows required implicit infrastructure and blockers.
- [ ] Missing/unsupported options are reported before generation or deployment.

### Generate and run

- [ ] Generated files are readable, repeatable, versioned and Git-friendly.
- [ ] Docker Compose validates successfully for supported selected modules.
- [ ] Kafka, Flink, Debezium and unrelated BI tools do not appear as active services.
- [ ] `up`, `down`, `status`, and `logs` work for implemented runtime modules.
- [ ] A single component can be deployed without recreating unrelated services unnecessarily.
- [ ] State is preserved across restart/reconfiguration by default.
- [ ] The generated project works without a running PipeCrate UI.

### Analytics-ready output

- [ ] A documented fixture dataset can be ingested/loaded.
- [ ] Iceberg catalog and storage connectivity are validated.
- [ ] A batch transformation creates an understandable Silver/Gold dataset.
- [ ] A verified SQL query via Trino returns expected values.
- [ ] Generated docs explain BI tool connectivity and read-only access.

### Reliability and developer quality

- [ ] Config/manifest validation and resolver unit tests pass.
- [ ] Generated outputs are covered by golden-file/snapshot tests.
- [ ] Secrets are not committed or printed in logs.
- [ ] Unsupported versions/targets cannot silently pass as working templates.
- [ ] The README includes setup, troubleshooting, known limits and cleanup instructions.

---

## 23. Explicit non-goals for the first release

Do **not** build these in MVP unless explicitly re-scoped:

- A general-purpose commercial data integration service.
- A new alternative to Airflow, Spark, Flink or Kafka.
- A visual drag-and-drop pipeline canvas.
- A distributed SaaS control plane or shared multi-tenant admin backend.
- Automatic production-grade HA and disaster recovery for every module.
- Every cloud provider and every managed service from day one.
- All possible source connectors and analytics sinks.
- Fully automatic schema evolution, migration or exactly-once guarantees for arbitrary pipelines.
- A mandatory built-in BI dashboard app when users only selected Trino.
- Automatic deletion of data volumes when removing a module.

---

## 24. Technical risks and decisions to validate early

1. **Airbyte + Compose feasibility:** Confirm supported deployment modes per pinned release; avoid obsolete installation assumptions.
2. **Iceberg catalog choice:** Verify Polaris/Nessie/other candidate with the chosen Spark, Trino and Iceberg versions.
3. **dbt adapter choice:** A dbt project needs a compatible SQL target and adapter, not just a `dbt` executable.
4. **Spark runtime model:** Choose local one-shot job, standalone Spark, or external cluster based on actual workload; do not run idle workers unnecessarily.
5. **Airflow packaging:** Select minimal compatible scheduler/executor and metadata DB layout; keep extra services controlled.
6. **Version compatibility:** Maintain a tested module version matrix; pin working combinations.
7. **Generator ownership:** Specify how custom user edits survive regeneration and how managed files are detected.
8. **Secrets and privileges:** A local orchestration server controlling Docker is sensitive; keep localhost-only, typed operations, and no arbitrary shell execution.
9. **BI connectivity:** Define query access/auth and network boundaries rather than opening Trino broadly.
10. **Resource pressure:** The full selected batch stack may still be substantial; provide preflight RAM/disk guidance and per-component modes.
11. **Deployment claims:** Define the difference between locally deployable, single-host production viable, and Kubernetes/cloud production-ready.

For unknowns, put a TODO or ADR in the implementation. Do not invent unsupported compatibility.

---

## 25. Suggested first agent task

If asked to **start implementing** PipeCrate (rather than just review its architecture), take this order:

1. Inspect current repository state, if any, and do not overwrite unrelated user work.
2. Create `docs/decisions.md` documenting initial assumptions.
3. Implement typed project and module manifest schemas.
4. Implement a pure registry loader, dependency resolver, validator and planner, with tests.
5. Add the first two fully working module adapters and a tiny generated Compose project.
6. Add the lightweight UI + CLI on top of that tested core.
7. Expand one module at a time until the `customer-data-platform` batch/lakehouse reference scenario is fully functional.
8. Demonstrate that Kafka/Flink/Debezium are not deployed in batch-only mode.
9. Add analytics-ready Gold output and verified Trino query as a vertical-slice acceptance test.
10. Only then extend to module reconfiguration, independent deploy operations and more deployment targets.

**Do not scaffold dozens of fake modules to create the appearance of coverage.** A few fully tested modules and a coherent extension contract are more valuable than many placeholders.

---

## 26. Short project summary for README / GitHub

**PipeCrate** is an open-source toolkit for building modular, deployment-ready data engineering platforms. Clone the repository, choose the technologies your project needs through a local UI, generate a reproducible project, and deploy only the required components. Start with batch ingestion, lakehouse processing and analytics-ready SQL serving; expand to CDC, streaming and cloud targets as your needs evolve. PipeCrate keeps platform configuration declarative, dependencies visible, and generated projects independent from the setup tool.

**Tagline:** **Pick your stack. Ship your data platform.**

**Product principle:** **From data sources to analytics-ready data, without forcing unused infrastructure into every project.**

---

## 27. Definition of success

PipeCrate is successful when a developer can go from a fresh clone to a tailored, reproducible, understandable data engineering project **without manually stitching together every infrastructure component**, while maintaining the freedom to change individual parts and expose trustworthy data to downstream BI/analytics consumers.

**First proof point:** `customer-data-platform` with Airbyte, MinIO, Iceberg, an Iceberg Catalog, Spark, dbt Core, Trino and Airflow on a supported Compose-based setup; no unnecessary streaming stack; an end-to-end verified Gold dataset queryable via Trino; and the ability to manage supported components individually or as a whole.
