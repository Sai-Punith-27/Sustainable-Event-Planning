# EcoPlan — AI-Based Sustainable Event Planning Assistant

EcoPlan is a full-stack **Modular Monolith** web application designed to help college event organizers, collaborators, faculty reviewers, and institutional administrators plan sustainable campus events within an explicit budget, cost-provenance model, and governance workflow.

> [!NOTE]
> The core planning engine, cost/feasibility calculator, sustainability scorer, and rule-based recommendation system operate **deterministically** without external paid APIs, live AI/ML model inference, or hardware sensors.

---

## 1. Implemented Features

- **Multi-Tenant Authentication & Role-Based Governance:**
  - JWT access tokens (`15` min default) + `HttpOnly` refresh token cookies with SHA-256 token rotation, concurrency grace window, and `membership_version` revocation enforcement.
  - Argon2 password hashing (`argon2-cffi`), IP + credential sliding-window rate limiting, and optional trusted-proxy CIDR handling.
  - Institutional roles: `COLLEGE_ADMIN`, `STUDENT_ORGANIZER`, `FACULTY` (`bootstrap`, invitation onboarding, legacy event claim/reassignment, collaborator access management, and admin audit logs).
  - Controlled development login bypass (`ENABLE_DEV_LOGIN` / `/api/v1/auth/dev-login`) active **only** when `ENVIRONMENT=development` and automatically rejected at startup in staging/production.
- **Guided Event Planning Wizard (`frontend/src/pages/`):**
  - **Step 1 — Event Creation & Editing:** Supports `TECH_FEST`, `CULTURAL_FEST`, `HACKATHON`, `WORKSHOP`, `CONFERENCE`, `SPORTS_EVENT`, `FAREWELL`, `DEPARTMENT_EVENT`, and `OTHER` with optimistic concurrency (`lock_version`), auto-save conflict recovery (`EventConflictPanel`), and local draft recovery.
  - **Step 2 — Budget Configuration:** Event budget targets in `INR` (or configured currency) using exact `Numeric(12, 2)` / `Decimal` arithmetic.
  - **Step 3 — Food Planning:** Independent pricing for `Lunch`, `Dinner`, `Snacks` (selectable tiers: Budget ₹50, Standard ₹80 default, Premium ₹100), and `Refreshments` (default ₹40 editable), calculated per category as `portions × rate`.
  - **Step 4 — Waste Planning:** Covers food waste reuse/override, packaging waste (`plate`, `cup`, `spoon`, `fork`, `glass`, `other`), plastic waste (`water bottle`, `bag`, `wrapper`, `plastic cup`, `other`), and reusable vs. single-use ratios across `PER_PERSON`, `PER_MEAL`, `PER_EVENT`, and `CUSTOM` bases.
  - **Step 5 — Multi-Plan Generation & Comparison:** Generates three alternatives (`Budget Saver`, `Cost-Waste Balanced`, `Sustainability Focused`) with interval budget feasibility (`FEASIBLE`, `INFEASIBLE`, `UNKNOWN`), item-level provenance (`USER_PROVIDED`, `ACTUAL`, `REFERENCE`, `ASSUMED`), sustainability metrics, expandable detailed cost breakdowns, and printable summary view (`CompletePlanPage`).
  - **Step 6 — Plan Versioning & Persistence:** Snapshot creation (`plan_versions`), version history comparison, draft conflict detection, and event audit logs.
- **Assumption & Read-Only Global Pricing Catalog:**
  - Deterministic `AssumptionResolver` precedence (`EVENT-SPECIFIC` → `GLOBAL` → `MISSING`) with baseline catering and waste ratios.
  - Shared global reference pricing catalog (`/pricing-assumptions`) readable by active institutional users; institutional mutation endpoints (`POST`, `PUT`, `DELETE`, `POST /seed-defaults`) return HTTP `403` (policy G1b).

---

## 2. Technology Stack

| Layer | Technologies Used |
|---|---|
| **Backend** | Python 3.11+, FastAPI (`>=0.110.0`), Uvicorn (`>=0.28.0`), Pydantic v2 & `pydantic-settings`, SQLAlchemy 2.x (`>=2.0.28`), Alembic (`>=1.13.1`), `psycopg` / `psycopg2-binary`, `argon2-cffi`, `PyJWT`, `cryptography`, `email-validator` |
| **Frontend** | React `18.3.1`, TypeScript (`5.6.3`), React Router DOM (`^7.18.7`), Vite (`5.4.11`), Tailwind CSS (`3.4.15`), `lucide-react` |
| **Database** | PostgreSQL (`15+` / `16+`) with separated schema-owner/migration role and non-superuser application runtime role |
| **Testing** | Backend: `pytest` + `httpx` (in-memory SQLite isolation + live PostgreSQL test suites); Frontend: `vitest` + `@testing-library/react` + `jsdom` |

---

## 3. Prerequisites

- **Python:** 3.11 or newer
- **Node.js:** 18 or newer (`npm` included)
- **PostgreSQL:** 15 or newer (local or dedicated instance)
- **Git**

> [!WARNING]
> **Docker Notice:** `docker-compose.yml` is currently a legacy placeholder and **not usable out-of-the-box** (`backend/Dockerfile` and `frontend/Dockerfile` do not exist, and its service config predates Phase 4 database role separation). Follow the local setup instructions below.

---

## 4. Environment Configuration (`.env`)

1. Copy the template file in the repository root (**never** commit `.env` to Git):

```powershell
# PowerShell (Windows)
Copy-Item .env.example .env
```

```bash
# macOS / Linux
cp .env.example .env
```

2. Edit `.env` and set strong, non-placeholder values before running migrations or the server:
   - `ENVIRONMENT=development` (or `staging`/`production`)
   - `DATABASE_URL`: Non-superuser PostgreSQL runtime role URL (for example: `postgresql://sustainable_events_runtime:<password>@localhost:5432/sustainable_events_dev`)
   - `MIGRATION_DATABASE_URL`: Schema-owner / administrative PostgreSQL URL used exclusively by Alembic (never reused as `DATABASE_URL`)
   - `SECRET_KEY`, `TOKEN_ENCRYPTION_KEY`, `BOOTSTRAP_SECRET_KEY`: Random secrets (`>=32` characters, `>=8` distinct characters; placeholder values from `.env.example` are rejected in staging/production)
   - `ALLOWED_ORIGINS`: Comma-separated frontend origins (e.g. `http://localhost:5173,http://127.0.0.1:5173`)
   - `VITE_API_BASE_URL=http://localhost:8000/api/v1`

---

## 5. PostgreSQL Setup & Required Database Roles

Migrations `006_event_persistence` and `007_schema_owner_locking_grants` enforce strict separation between administrative schema ownership and application runtime queries:

- **`sustainable_events_app`** (`NOLOGIN` role created/configured during migration `006`): Holds table/routine DML privileges granted to runtime connections.
- **`esc_schema_owner`** (`NOLOGIN` role created in migration `006` and granted minimal `UPDATE (id)` row-lock privileges in `007`): Owns `SECURITY DEFINER` routines; must be grantable by `MIGRATION_DATABASE_URL` (`GRANT esc_schema_owner TO CURRENT_USER`).
- **`esc_dba_maintenance_role`** (`NOLOGIN` maintenance role created in `006`).
- **Dedicated Runtime `LOGIN` Role (e.g., `sustainable_events_runtime`):** Must be `NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS` and inherit `sustainable_events_app`. Startup (`backend/app/core/db_safety.py`) blocks `postgres`, `esc_schema_owner`, `esc_dba_maintenance_role`, or any superuser role in `DATABASE_URL`.

Example local PostgreSQL initialization (executed as a PostgreSQL superuser via `psql`):

```sql
CREATE DATABASE sustainable_events_dev;

-- Runtime LOGIN role (cannot own schema or bypass RLS/permissions)
CREATE ROLE sustainable_events_runtime WITH LOGIN PASSWORD 'your_strong_runtime_password'
  NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT;

-- Allow runtime role to inherit DML grants created by Alembic migrations
CREATE ROLE sustainable_events_app WITH NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT;
GRANT sustainable_events_app TO sustainable_events_runtime;
ALTER ROLE sustainable_events_runtime INHERIT;
```

Set `MIGRATION_DATABASE_URL` in `.env` to your administrative/superuser connection pointing to `sustainable_events_dev`, and set `DATABASE_URL` to `sustainable_events_runtime`.

---

## 6. Backend Installation, Migrations & Startup

Run all backend commands from the **repository root** (`ESC PROJECT/`), because imports resolve through the `backend.app.*` package namespace:

```bash
# 1. Create and activate a virtual environment
python -m venv .venv
# Windows PowerShell: .venv\Scripts\Activate.ps1
# macOS / Linux:      source .venv/bin/activate

# 2. Install Python dependencies
pip install -r backend/requirements.txt
```

### Run Alembic Migrations (`001` through `007`)

`alembic.ini` intentionally leaves `sqlalchemy.url` empty so `database/migrations/env.py` requires `MIGRATION_DATABASE_URL` and rejects restricted runtime roles.

Migration chain:
`001_initial_schema` → `002_enhance_cost_items` → `003_pricing_and_assumptions` → `004_auth_foundation` → `005_institution_governance` → `006_event_persistence` → `007_schema_owner_locking_grants`

```bash
alembic upgrade head
alembic current
```

### Seed Baseline Reference Assumptions

Populate global `REFERENCE` assumptions into PostgreSQL (idempotent):

```bash
python -m scripts.database.seed_assumptions
```

*(Optionally, you can also run `psql` against `database/seed/01_default_assumptions.sql` **after** `alembic upgrade head` completes.)*

### Provision First Institution & Admin (Optional for Staging/Production Login)

```bash
python -m backend.app.cli.init_admin
```

### Start the FastAPI Server

```bash
uvicorn backend.app.main:app --host 0.0.0.0 --port 8000 --reload
```

- Health check: `GET http://localhost:8000/health` and `GET http://localhost:8000/api/v1/health`

---

## 7. Frontend Installation & Startup

Open a second terminal in `frontend/`:

```bash
cd frontend
npm install
npm run dev
```

- Vite dev server runs on `http://localhost:5173` and proxies `/api` requests to `http://localhost:8000` (`frontend/vite.config.ts`).
- Production static bundle build:

```bash
cd frontend
npm run build
```

---

## 8. API Documentation Access

When the FastAPI server is running on port `8000`:

- **Swagger UI:** `http://localhost:8000/docs`
- **ReDoc:** `http://localhost:8000/redoc`
- **OpenAPI JSON Schema:** `http://localhost:8000/openapi.json`

---

## 9. Running Tests

### Backend Tests (`pytest` from Repository Root)

1. **Offline Unit & SQLite Integration Tests** (uses in-memory SQLite via `tests/conftest.py` when `TEST_DATABASE_URL` is unset):

```bash
# Unit test suite only:
pytest tests/unit

# Full unit + SQLite integration suite (excluding PostgreSQL-only suites):
pytest tests/unit tests/integration -k "not postgres" --ignore=tests/integration/test_persistence_triggers_and_security.py
```

*(Note: PostgreSQL-specific suites assert `TEST_DATABASE_URL` contains `sustainable_events_test` so they never touch `sustainable_events_dev` or `sustainable_events`.)*

2. **Full Suite Including PostgreSQL Governance, Trigger & Migration Tests:**

Set `TEST_DATABASE_URL` to a dedicated PostgreSQL test database named `sustainable_events_test` (and `RESTRICTED_TEST_DATABASE_URL` / `RESTRICTED_RUNTIME_TEST_PASSWORD` for `tests/integration/test_restricted_role_audit_postgres.py`), then run:

```bash
pytest
```

### Frontend Tests (`Vitest` & TypeScript from `frontend/`)

```bash
cd frontend
npx tsc --noEmit
npx vitest run
npm run build
```

---

## 10. Repository Layout

```text
ESC PROJECT/
├── alembic.ini                 # Alembic config (enforces MIGRATION_DATABASE_URL)
├── .env.example                # Environment template (copy to .env locally)
├── backend/
│   ├── requirements.txt
│   └── app/                    # FastAPI routes, dependencies, core security, models, schemas, services, planning, cli
├── config/                     # Default assumptions config & module READMEs
├── database/
│   ├── migrations/             # Alembic env.py + revisions 001..007
│   └── seed/                   # 01_default_assumptions.sql
├── docs/                       # Architecture, schema, API, planning, and ADR docs
├── frontend/                   # React 18 + TypeScript + Vite + Tailwind + Vitest
├── scripts/database/           # Idempotent Python baseline assumption seeder
└── tests/                      # Unit, SQLite/PostgreSQL integration, and migration tests
```

---

## 11. Current Limitations & Unsupported Features

- **Unimplemented Planning Domains:** `backend/app/planning/modules/` contains active engines for **Food** and **Waste** only; `energy`, `materials`, `transport`, `vendors`, `venue`, `water`, `paper waste`, `ai`, `ml`, `location`, `optimization`, `reporting`, and `sustainability` package stubs remain future roadmap placeholders.
- **No Carbon/CO₂, IoT, or Live ML Models:** EcoPlan does **not** compute carbon footprints/CO₂ emissions, connect to IoT/hardware sensors, or execute trained ML predictions.
- **Global Reference Pricing Read-Only (G1b):** Institutional accounts (`COLLEGE_ADMIN`, `STUDENT_ORGANIZER`, `FACULTY`) have read-only access to the shared global reference pricing catalog; per-institution catalog management (G2) is not yet implemented.
- **No Native PDF/CSV Export:** `CompletePlanPage` provides formatted printable browser output (`window.print()`); server-side PDF/CSV export generation is not implemented.
- **Organizer Submission UI Hidden:** Backend submission/faculty-review APIs and `/reviews` portal exist and remain enforced (including the HTTP `422` `UNKNOWN` budget-feasibility gate), while organizer-side "Submit for Faculty Review" triggers are hidden in the current UI workflow.
- **Docker Compose Not Ready:** `docker-compose.yml` is incomplete (missing Dockerfiles and incompatible with split runtime/migration PostgreSQL roles); use the native local Python + Node.js + PostgreSQL workflow above.

---

For deeper component references, see [docs/README.md](docs/README.md).
