# Phase 4.1.3 — Technical Architecture & Implementation Plan
## Plan Persistence, Creator Ownership, Event Collaboration & Faculty Review Lifecycle

**Project:** AI-Based Sustainable Event Planning Assistant  
**Milestone:** Phase 4.1.3 (Planning and Architecture Specification)  
**Status:** Architecture Design Document (Read-Only Planning)  
**Target Branch:** `feature/multi-plan` | **Latest Checkpoint:** `451aad9`

---

## 1. Executive Summary & Architectural Scope

Phase 4.1.1 delivered the cryptographic and authentication foundation (Argon2id hashing, PyJWT HS256 tokens, sliding-window rate limiting, and dual-token rotation with a 10s AES-256-GCM grace window). Phase 4.1.2 established multi-role institution governance, 256-bit hashed invitation lifecycles, and atomic membership management across `COLLEGE_ADMIN`, `FACULTY`, and `STUDENT_ORGANIZER` roles.

However, all generated event planning outputs—food servings, waste estimations, multi-plan alternatives, and complete execution schedules/checklists—currently reside in the browser's ephemeral `sessionStorage`. Closing the tab or logging out permanently discards the organizer's working state. Furthermore, events currently lack creator association, institution scoping, cross-organizer collaboration controls, and formal faculty approval workflows.

### Phase 4.1.3 Core Objectives
1. **PostgreSQL Plan Persistence & Ownership:** Migrate event configurations, domain estimates, and complete plans from ephemeral client `sessionStorage` into persistent PostgreSQL relational storage. Bind every new event to its creating `STUDENT_ORGANIZER` and their home `Institution`.
2. **Safe Legacy Record Treatment:** Safely preserve the 44 existing events in the development database without assuming a known creator or dropping tables.
3. **Event-Level Collaboration:** Enable event creators to invite fellow student organizers from the same institution with explicit, granular permissions (`VIEW`, `EDIT`, `SUBMIT`).
4. **Faculty Review & Administrative Oversight:** Enable explicit assignment of faculty reviewers to events. Faculty access is strictly scoped to assigned events (no blanket read access across the college). College Administrators retain institution-wide read and reassignment oversight.
5. **Formal Approval Workflow & Immutable Version Snapshots:** Implement a state machine (`DRAFT` $\rightarrow$ `SUBMITTED` $\rightarrow$ `APPROVED`, and `CHANGES_REQUESTED` $\rightarrow$ `DRAFT` $\rightarrow$ `SUBMITTED`) backed by immutable JSONB plan version snapshots that guarantee previous submissions and approved plans are never silently overwritten.
6. **Unified Frontend Experience:** Introduce in-memory `AuthContext` with silent cookie-based token refresh, an organizer personal dashboard ("My Events", "Shared with Me", "Assigned Reviews"), draft save/resume capabilities, collaborator management modals, and a dedicated faculty review interface.

---

## 2. Baseline Audit & Legacy Record Preservation Strategy

### 2.1 Current System State
- **Git Branch & HEAD:** `feature/multi-plan` at commit `451aad9`. Zero staged files; unstaged files and untracked files from Phase 4.1.1 and Phase 4.1.2 remain cleanly preserved.
- **Database Status:**
  - `sustainable_events` (Development DB): 44 legacy events from Phases 1–3, revision `003_pricing_and_assumptions`.
  - `sustainable_events_test` (Test DB): 0 events, revision `005_institution_governance`.
- **Existing Models:** `Event` ([backend/app/models/event.py](file:///c:/Users/saipu/OneDrive/Desktop/ESC%20PROJECT/backend/app/models/event.py)) and `Plan` ([backend/app/models/plan.py](file:///c:/Users/saipu/OneDrive/Desktop/ESC%20PROJECT/backend/app/models/plan.py)) lack `institution_id`, `created_by_user_id`, `status`, `version`, and audit timestamps.
- **Frontend Storage:** [frontend/src/context/PlanningWizardContext.tsx](file:///c:/Users/saipu/OneDrive/Desktop/ESC%20PROJECT/frontend/src/context/PlanningWizardContext.tsx) serializes all wizard state to 14 separate `sessionStorage` keys. No backend persistence exists beyond initial event entity creation.

### 2.2 Safe Treatment of Legacy Records
To satisfy the strict constraint of **zero data loss and no table recreation**:
1. In Migration `006_event_persistence_and_collaboration.py`, columns `institution_id` and `created_by_user_id` on `events` will be added as **`nullable=True`**.
2. Legacy events (`created_by_user_id IS NULL`) will have an added boolean flag `is_legacy = Column(Boolean, default=False, nullable=False, server_default=sa.text("false"))`. The migration executes:
   ```sql
   UPDATE events SET is_legacy = TRUE WHERE created_by_user_id IS NULL;
   ```
3. **Application Enforcement:**
   - Any *new* event created via `POST /api/v1/events` strictly requires the authenticated user's `current_user.id` and active `current_membership.institution_id`.
   - Organizers querying `/api/v1/events` or their dashboard will **only** see events where `created_by_user_id == current_user.id` or where they are an active collaborator. Legacy unowned events are never exposed to standard student organizers.
   - College Administrators receive a specialized administrative endpoint (`POST /api/v1/admin/legacy-events/{id}/claim`) allowing them to associate legacy events with an active organizer and institution when desired, without breaking existing tests.

---

## 3. Data Model & Relational Schema (Migration 006)

```mermaid
erDiagram
    INSTITUTIONS ||--o{ EVENTS : "scopes"
    USERS ||--o{ EVENTS : "creates"
    EVENTS ||--o{ EVENT_COLLABORATORS : "has"
    USERS ||--o{ EVENT_COLLABORATORS : "participates"
    EVENTS ||--o{ EVENT_REVIEWERS : "assigned_to"
    USERS ||--o{ EVENT_REVIEWERS : "reviews"
    EVENTS ||--o{ EVENT_CONFIGURATIONS : "persists_draft"
    EVENTS ||--o{ PLAN_VERSIONS : "snapshots"
    USERS ||--o{ PLAN_VERSIONS : "submits"
    EVENTS ||--o{ EVENT_AUDIT_LOGS : "logs"

    EVENTS {
        int id PK
        int institution_id FK "nullable for legacy"
        int created_by_user_id FK "nullable for legacy"
        string name
        string event_type
        int expected_attendees
        int duration_days
        string location
        string status "DRAFT, SUBMITTED, APPROVED, CHANGES_REQUESTED"
        int active_version_number
        int lock_version "Optimistic Locking"
        boolean is_legacy
        datetime created_at
        datetime updated_at
    }

    EVENT_COLLABORATORS {
        int id PK
        int event_id FK
        int user_id FK
        string permission "VIEW, EDIT, SUBMIT"
        int invited_by_id FK
        datetime created_at
        datetime updated_at
    }

    EVENT_REVIEWERS {
        int id PK
        int event_id FK
        int user_id FK
        int assigned_by_id FK
        string status "ASSIGNED, COMPLETED, REVOKED"
        datetime assigned_at
        datetime updated_at
    }

    EVENT_CONFIGURATIONS {
        int id PK
        int event_id FK "unique"
        jsonb food_config "meals, dietary, budget, costs"
        jsonb waste_config "food waste, packaging, plastic"
        jsonb timing_config "event_date, start_time, end_time"
        jsonb recommendation_decisions "accepted, dismissed"
        int selected_plan_id FK "nullable"
        datetime updated_at
    }

    PLAN_VERSIONS {
        int id PK
        int event_id FK
        int version_number
        string status "DRAFT, SUBMITTED, APPROVED, CHANGES_REQUESTED"
        jsonb snapshot_data "Complete plan, budget, timetable, checklist, resources"
        int submitted_by_id FK
        datetime submitted_at
        int reviewed_by_id FK "nullable"
        datetime reviewed_at "nullable"
        text review_comments "nullable"
        datetime created_at
    }

    EVENT_AUDIT_LOGS {
        int id PK
        int event_id FK
        int actor_user_id FK "nullable"
        string action
        jsonb details
        datetime created_at
    }
```

### 3.1 Table Specifications

#### 1. `events` Enhancements
- `institution_id`: `Integer`, `ForeignKey("institutions.id", ondelete="CASCADE")`, `nullable=True`, `index=True`.
- `created_by_user_id`: `Integer`, `ForeignKey("users.id", ondelete="SET NULL")`, `nullable=True`, `index=True`.
- `status`: `String(30)`, default `'DRAFT'`, nullable=False, indexed. Allowed values: `DRAFT`, `SUBMITTED`, `APPROVED`, `CHANGES_REQUESTED`.
- `active_version_number`: `Integer`, default `1`, nullable=False. Tracks current working version.
- `lock_version`: `Integer`, default `1`, nullable=False. Enforces optimistic concurrency control.
- `is_legacy`: `Boolean`, default `False`, nullable=False.
- `created_at`: `DateTime(timezone=True)`, server_default `sa.func.now()`.
- `updated_at`: `DateTime(timezone=True)`, server_default `sa.func.now()`, onupdate `sa.func.now()`.

#### 2. `event_collaborators` Table
Allows student organizers to share editing or view rights on specific events within the same institution.
- `id`: `Integer`, primary key, autoincrement.
- `event_id`: `Integer`, `ForeignKey("events.id", ondelete="CASCADE")`, nullable=False, index=True.
- `user_id`: `Integer`, `ForeignKey("users.id", ondelete="CASCADE")`, nullable=False, index=True.
- `permission`: `String(20)`, nullable=False. Allowed: `'VIEW'`, `'EDIT'`, `'SUBMIT'`.
- `invited_by_id`: `Integer`, `ForeignKey("users.id", ondelete="SET NULL")`, nullable=True.
- `created_at`: `DateTime(timezone=True)`, server_default `sa.func.now()`.
- `updated_at`: `DateTime(timezone=True)`, server_default `sa.func.now()`.
- **Constraint:** `UniqueConstraint("event_id", "user_id", name="uq_event_collaborator")`.

#### 3. `event_reviewers` Table
Explicitly binds assigned faculty members to specific events for review.
- `id`: `Integer`, primary key, autoincrement.
- `event_id`: `Integer`, `ForeignKey("events.id", ondelete="CASCADE")`, nullable=False, index=True.
- `user_id`: `Integer`, `ForeignKey("users.id", ondelete="CASCADE")`, nullable=False, index=True.
- `assigned_by_id`: `Integer`, `ForeignKey("users.id", ondelete="SET NULL")`, nullable=True.
- `status`: `String(20)`, server_default `'ASSIGNED'`, nullable=False (`ASSIGNED`, `COMPLETED`, `REVOKED`).
- `assigned_at`: `DateTime(timezone=True)`, server_default `sa.func.now()`.
- `updated_at`: `DateTime(timezone=True)`, server_default `sa.func.now()`.
- **Constraint:** `UniqueConstraint("event_id", "user_id", name="uq_event_reviewer")`.

#### 4. `event_configurations` Table
Persists the organizer's active, working draft state so that sessions survive logout and tab closure.
- `id`: `Integer`, primary key, autoincrement.
- `event_id`: `Integer`, `ForeignKey("events.id", ondelete="CASCADE")`, unique=True, nullable=False.
- `food_config`: `JSONB` (or `JSON` on SQLite), storing meal schedules, pricing modes, and dietary preferences.
- `waste_config`: `JSONB`, storing packaging selections, plastic inputs, and waste stream settings.
- `timing_config`: `JSONB`, storing event date, start time, and end time.
- `recommendation_decisions`: `JSONB`, storing applied/dismissed rule adjustments.
- `selected_plan_id`: `Integer`, `ForeignKey("plans.id", ondelete="SET NULL")`, nullable=True.
- `updated_at`: `DateTime(timezone=True)`, server_default `sa.func.now()`, onupdate `sa.func.now()`.

#### 5. `plan_versions` Table
Maintains an immutable historical record of every plan submitted and approved.
- `id`: `Integer`, primary key, autoincrement.
- `event_id`: `Integer`, `ForeignKey("events.id", ondelete="CASCADE")`, nullable=False, index=True.
- `version_number`: `Integer`, nullable=False.
- `status`: `String(30)`, nullable=False (`DRAFT`, `SUBMITTED`, `APPROVED`, `CHANGES_REQUESTED`).
- `snapshot_data`: `JSONB`, nullable=False. Contains complete JSON archive:
  - Event metadata and budget ceiling.
  - Selected plan alternative and cost/sustainability metrics.
  - Food servings, packaging, and waste estimations.
  - The complete 3-phase execution timetable (`PRE_EVENT`, `DURING_EVENT`, `POST_EVENT`).
  - Actionable preparation checklist items.
  - Resource manifest.
  - Sustainability action items.
- `submitted_by_id`: `Integer`, `ForeignKey("users.id", ondelete="SET NULL")`, nullable=True.
- `submitted_at`: `DateTime(timezone=True)`, nullable=False.
- `reviewed_by_id`: `Integer`, `ForeignKey("users.id", ondelete="SET NULL")`, nullable=True.
- `reviewed_at`: `DateTime(timezone=True)`, nullable=True.
- `review_comments`: `Text`, nullable=True.
- `created_at`: `DateTime(timezone=True)`, server_default `sa.func.now()`.
- **Constraint:** `UniqueConstraint("event_id", "version_number", name="uq_event_version_number")`.

#### 6. `event_audit_logs` Table
- `id`: `Integer`, primary key, autoincrement.
- `event_id`: `Integer`, `ForeignKey("events.id", ondelete="CASCADE")`, nullable=False, index=True.
- `actor_user_id`: `Integer`, `ForeignKey("users.id", ondelete="SET NULL")`, nullable=True.
- `action`: `String(50)`, nullable=False.
- `details`: `JSONB`, nullable=True.
- `created_at`: `DateTime(timezone=True)`, server_default `sa.func.now()`, index=True.

---

## 4. Authorization & Access Control Rules

### 4.1 Permission Hierarchy Matrix

| Role / Context | View Event & Drafts | Edit Event Parameters & Drafts | Generate / Select Plans | Submit for Review | Review / Approve / Request Changes | Add/Remove Collaborators | Assign Reviewer | Delete Event |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| **Event Creator** (`STUDENT_ORGANIZER`) | **YES** | **YES** (if Draft) | **YES** (if Draft) | **YES** (if Draft) | NO | **YES** | **YES** | **YES** |
| **Collaborator (`VIEW`)** | **YES** | NO | NO | NO | NO | NO | NO | NO |
| **Collaborator (`EDIT`)** | **YES** | **YES** (if Draft) | **YES** (if Draft) | NO | NO | NO | NO | NO |
| **Collaborator (`SUBMIT`)**| **YES** | **YES** (if Draft) | **YES** (if Draft) | **YES** (if Draft) | NO | NO | NO | NO |
| **Assigned Faculty Reviewer** | **YES** | NO | NO | NO | **YES** (if Submitted) | NO | NO | NO |
| **Unassigned Faculty** | NO | NO | NO | NO | NO | NO | NO | NO |
| **College Administrator** | **YES** (Institution) | **YES** (Governance) | **YES** | NO | **YES** (Override) | **YES** | **YES** | **YES** |
| **Other College User** | NO (404/403) | NO (404/403) | NO (404/403) | NO (404/403) | NO (404/403) | NO (404/403) | NO (404/403) | NO (404/403) |

> [!IMPORTANT]
> **No Blanket Faculty Access:** Faculty members do **not** automatically see or review student events by default. An event is visible to a faculty member **only** if a row exists in `event_reviewers` binding their `user_id` to that `event_id` with `status = 'ASSIGNED'`.

### 4.2 FastAPI Authorization Dependencies
A clean dependency suite will be introduced in `backend/app/api/dependencies/event_auth.py`:
- `get_accessible_event(event_id: int, required_permission: str = "VIEW")`:
  1. Validates JWT access token via `get_current_active_user` and `require_active_membership`.
  2. Queries `Event` matching `event_id` and filters by `institution_id == current_membership.institution_id`.
  3. Evaluates caller role:
     - If `COLLEGE_ADMIN`: Access granted.
     - If `event.created_by_user_id == user.id`: All permissions granted (`VIEW`, `EDIT`, `SUBMIT`).
     - If `user.id` is in `event_collaborators`: Compares granted permission against required permission (`SUBMIT` $\ge$ `EDIT` $\ge$ `VIEW`).
     - If `user.id` is in `event_reviewers` and `required_permission == "VIEW"` or `"REVIEW"`: Grants review access.
     - Otherwise, raises `HTTPException(403, "Access denied: You do not have permission to perform this action on this event.")`.

---

## 5. Plan Approval Lifecycle & Concurrency Control

```mermaid
stateDiagram-v2
    [*] --> DRAFT : Creator creates event

    DRAFT --> SUBMITTED : Creator or SUBMIT-Collaborator submits plan
    note right of SUBMITTED
        Event locked against edits.
        Immutable PlanVersion snapshot created.
    end note

    SUBMITTED --> CHANGES_REQUESTED : Faculty requests revisions
    note right of CHANGES_REQUESTED
        Review comments recorded.
        Plan unlocked back to editable DRAFT state.
    end note

    CHANGES_REQUESTED --> DRAFT : Organizer begins revisions
    DRAFT --> SUBMITTED : Re-submitted with updates (Version incremented)

    SUBMITTED --> APPROVED : Faculty approves plan
    note right of APPROVED
        Plan permanently frozen.
        Approved snapshot archived.
    end note

    APPROVED --> [*]
```

### 5.1 Approval Workflow Rules
1. **Submission Guard:**
   - Pre-condition: Event must have a budget ceiling, a selected sustainable plan alternative (`selected_plan_id IS NOT NULL`), and an assigned Faculty Reviewer.
   - On submission: Status transitions to `SUBMITTED`. An immutable `PlanVersion` record is inserted with `snapshot_data` containing the entire serialized state.
   - Lock enforcement: While in `SUBMITTED`, any attempt to update budget, constraints, food, waste, or plan alternatives returns `409 Conflict ("Event plan is currently locked awaiting faculty review.")`.
2. **Review Action Guard:**
   - Allowed only for the explicitly assigned `event_reviewers` (or `COLLEGE_ADMIN`).
   - Action `APPROVE`: Transitions event and version to `APPROVED`. Immutable approval timestamp and reviewer ID recorded.
   - Action `REQUEST_CHANGES`: Transitions event to `CHANGES_REQUESTED`, records mandatory comments in `review_comments`, and unlocks the event for organizer modification.
3. **Resubmission:**
   - Event advances from `CHANGES_REQUESTED` to `DRAFT`.
   - Organizers modify parameters. Upon re-submission, `active_version_number` increments (e.g. Version 2), preserving Version 1 intact with its historical review feedback.
4. **Optimistic Locking:**
   - Every `Event` update passes an `expected_lock_version` (or `lock_version`). If `event.lock_version != expected_lock_version`, the transaction aborts with `409 Conflict ("Concurrent update conflict. Another organizer has modified this event. Please refresh.")`, preventing silent overwrite races.

---

## 6. Frontend Architecture & User Experience

```mermaid
flowchart TD
    subgraph Client Application
        AuthContext["AuthContext\n(In-Memory Access Token & Refresh Lifecycle)"]
        AxiosClient["apiClient / Interceptor\n(Bearer Token & 401 Auto-Refresh)"]
        Dashboard["Personal Event Dashboard\n(/dashboard)"]
        Wizard["Planning Wizard\n(/events/:id/wizard/*)"]
        ReviewPage["Faculty Review View\n(/events/:id/review)"]
        HistoryDrawer["Plan Version History\n(/events/:id/versions)"]
    end

    subgraph Backend API
        AuthAPI["/api/v1/auth/*"]
        EventsAPI["/api/v1/events/*"]
        PlanningStateAPI["/api/v1/events/:id/state"]
        ReviewAPI["/api/v1/events/:id/review"]
    end

    AuthContext <-->|HttpOnly Cookie Refresh| AuthAPI
    AxiosClient -->|Bearer JWT + CSRF| EventsAPI
    Wizard <-->|Load / Save Drafts| PlanningStateAPI
    ReviewPage <-->|Approve / Changes Requested| ReviewAPI
    Dashboard -->|List My Events & Reviews| EventsAPI
```

### 6.1 In-Memory Authentication & Session Management
- `AuthContext`:
  - Stores `accessToken` in React component state (memory only, never `localStorage`).
  - Performs silent token acquisition on initial page load via `POST /api/v1/auth/refresh` (using `credentials: 'include'` to pass the secure HttpOnly cookie).
  - Listens for 401 responses in `apiClient`. When an access token expires:
    1. Interceptor queues outbound API calls.
    2. Issues a single silent refresh request.
    3. Replays queued requests with the fresh token.
    4. If refresh fails (e.g. session suspended or revoked), redirects cleanly to `/login`.
- `ProtectedRoute`:
  - Guards `/dashboard`, `/events/*`, and `/admin/*`.
  - Redirects unauthenticated visitors to `/login?redirect=...`.

### 6.2 Personal Event Dashboard (`/dashboard`)
Displays categorized views based on the logged-in user's role:
1. **Student Organizer View:**
   - **"My Events"**: Events created by the user with status pills (`Draft`, `Submitted`, `Approved`, `Changes Requested`), progress bars, and "Continue Planning" shortcuts.
   - **"Shared with Me"**: Events where the user is a collaborator, displaying granted permissions (`VIEW`, `EDIT`, `SUBMIT`).
   - "New Event Plan" primary call-to-action button.
2. **Faculty Member View:**
   - **"Assigned Event Reviews"**: Events assigned to the faculty member awaiting action, highlighting budget compliance, attendee numbers, and submission dates.
   - Fast-action buttons: "Review & Decide".
3. **College Administrator View:**
   - Institution-wide event registry with creator names, review statuses, and "Reassign Organizer" administrative options.

### 6.3 Persistent Draft Save and Resume
- Replaces pure `sessionStorage` in `PlanningWizardContext`:
  - On navigating into `/events/:id/*`, the context fetches `GET /api/v1/events/{id}/planning-state`.
  - Form fields across Steps 1 through 7 are populated from the backend.
  - On step completion or explicit "Save Draft" click, client dispatches `PUT /api/v1/events/{id}/planning-state`.
  - When the user logs out or switches browsers, logging back in instantly restores their exact progress.

### 6.4 Collaborator Management Modal
- Accessible from Event details and wizard header by the Event Creator.
- Allows searching institution members by email.
- Assigns role permission:
  - `VIEW`: Read-only.
  - `EDIT`: Can adjust food, waste, budget, and alternatives.
  - `SUBMIT`: Can submit the plan for faculty review.
- Displays active collaborator list with one-click permission updates or removal.

### 6.5 Faculty Review Interface (`/events/:id/review`)
- Dedicated read-only comparison view displaying:
  - Event summary & confirmed budget ceiling.
  - Selected sustainable plan alternative with cost & sustainability breakdown.
  - Meal schedule, food servings, and waste reduction metrics.
  - Execution timetable across Pre-Event, During-Event, and Post-Event phases.
  - Actionable preparation checklist items.
- Reviewer Decision Controls:
  - **"Approve Plan"**: Submits approval with optional laudatory remarks.
  - **"Request Changes"**: Opens mandatory feedback dialog requiring actionable suggestions before unlocking the draft for organizers.

---

## 7. Security, Integrity & Audit Specifications

### 7.1 Security Invariants
1. **Zero Client Trust:** All authorization is enforced in FastAPI route dependencies. Hiding UI buttons does not grant access; backend queries strictly filter on `institution_id` and user permissions.
2. **Strict Institution Boundary:** Cross-institution event manipulation is prevented via mandatory SQL filters (`events.institution_id == current_membership.institution_id`). An attempt by an admin or organizer to query another college's event ID returns `404 Not Found` (preventing ID enumeration).
3. **Immutability of Submitted / Approved Snapshots:** Changes made after submission or approval are rejected at the database transaction layer. Resubmission writes a distinct version row without altering past rows.
4. **Non-Destructive Departure & Reassignment:** When a student organizer graduates or departs (`status = 'DEPARTED'`), their created events are retained. A `COLLEGE_ADMIN` can reassign ownership to an active student organizer via `PUT /api/v1/events/{id}/reassign` with mandatory audit logging (`EVENT_REASSIGNED`).

### 7.2 Event Audit Logging Actions
Every governance and plan transition creates an immutable record in `event_audit_logs`:
- `EVENT_CREATED`: Initial event draft created.
- `EVENT_UPDATED`: Parameters modified.
- `COLLABORATOR_INVITED`: Collaborator added with permission level.
- `COLLABORATOR_PERMISSION_CHANGED`: Permission upgraded or downgraded.
- `COLLABORATOR_REMOVED`: Collaborator revoked.
- `REVIEWER_ASSIGNED`: Faculty reviewer linked.
- `REVIEWER_REMOVED`: Faculty reviewer replaced.
- `PLAN_SUBMITTED`: Plan submitted for review; snapshot archived.
- `PLAN_APPROVED`: Plan formally approved.
- `CHANGES_REQUESTED`: Revisions requested with comments.
- `EVENT_REASSIGNED`: Ownership transferred to new student organizer.

---

## 8. Implementation Sequencing (Small, Testable Milestones)

```mermaid
flowchart LR
    M1["Milestone 4.1.3.1\nPersistence & Schema Layer\n(Migration 006)"]
    M2["Milestone 4.1.3.2\nBackend Ownership & Collaboration API"]
    M3["Milestone 4.1.3.3\nApproval Workflow & Snapshot Engine"]
    M4["Milestone 4.1.3.4\nFrontend AuthContext & Client Interceptor"]
    M5["Milestone 4.1.3.5\nDashboard, State Save & Collaborator UI"]
    M6["Milestone 4.1.3.6\nFaculty Review UI & E2E Verification"]

    M1 --> M2 --> M3 --> M4 --> M5 --> M6
```

### Milestone 4.1.3.1: Data Persistence & Schema Layer (Migration 006)
- **Objective:** Create PostgreSQL tables for draft state, collaboration, reviewer assignments, plan versions, and audit logs. Safely update `events` table with creator and institution columns while preserving all 44 legacy records.
- **Files Modified/Created:**
  - `backend/app/models/event.py` (add creator, institution, status, version columns)
  - `backend/app/models/collaboration.py` (create `EventCollaborator`, `EventReviewer`)
  - `backend/app/models/plan_version.py` (create `EventConfiguration`, `PlanVersion`, `EventAuditLog`)
  - `backend/app/models/__init__.py`
  - `database/migrations/versions/006_event_persistence_and_collaboration.py`
  - `tests/integration/test_persistence_migration_006.py`
- **Database Operations:** Add `events` columns with `nullable=True`; create tables `event_collaborators`, `event_reviewers`, `event_configurations`, `plan_versions`, `event_audit_logs`. Run and verify `alembic upgrade head` and `alembic check` clean.

### Milestone 4.1.3.2: Ownership, Access Control & Event Collaboration Backend API
- **Objective:** Secure `/api/v1/events` endpoints. Implement collaborator invitations and permission management. Enforce creator ownership and institution boundaries.
- **Files Modified/Created:**
  - `backend/app/api/dependencies/event_auth.py` (permission checkers)
  - `backend/app/services/event_service.py` (scoped queries, creator attachment)
  - `backend/app/services/collaboration_service.py` (collaborator invite, update, remove)
  - `backend/app/api/routes/events.py` (apply auth dependencies, add collaboration routes)
  - `backend/app/schemas/collaboration.py`
  - `tests/unit/test_collaboration_service.py`
  - `tests/integration/test_event_collaboration_postgres.py`

### Milestone 4.1.3.3: Approval Workflow, Version Snapshots & Reviewer APIs
- **Objective:** Implement the state machine (`DRAFT` $\rightarrow$ `SUBMITTED` $\rightarrow$ `APPROVED` / `CHANGES_REQUESTED`), immutable `PlanVersion` snapshot generator, and faculty reviewer assignment APIs.
- **Files Modified/Created:**
  - `backend/app/services/plan_approval_service.py` (submission, snapshots, approvals)
  - `backend/app/services/complete_plan_service.py` (integrate snapshot compilation)
  - `backend/app/api/routes/planning.py` (add submit, approve, request-changes endpoints)
  - `backend/app/api/routes/events.py` (add reviewer assignment routes)
  - `backend/app/schemas/approval.py`
  - `tests/unit/test_plan_approval_service.py`
  - `tests/integration/test_plan_approval_postgres.py`

### Milestone 4.1.3.4: Frontend Authentication Foundation & HTTP Client Integration
- **Objective:** Implement client-side in-memory `AuthContext`, silent token refresh, 401 response auto-retry interceptor, login page, and route protection guards.
- **Files Modified/Created:**
  - `frontend/src/context/AuthContext.tsx`
  - `frontend/src/api/client.ts` (attach Bearer header, intercept 401s, auto-refresh)
  - `frontend/src/components/auth/ProtectedRoute.tsx`
  - `frontend/src/pages/LoginPage.tsx`
  - `frontend/src/routes/index.tsx`
  - `frontend/src/test/auth_context.test.tsx`

### Milestone 4.1.3.5: Frontend Dashboard, Save/Restore & Collaborator UI
- **Objective:** Deliver the personal organizer dashboard ("My Events", "Shared with Me"), backend-persisted draft save/restore in `PlanningWizardContext`, and collaborator management modal.
- **Files Modified/Created:**
  - `frontend/src/pages/DashboardPage.tsx`
  - `frontend/src/context/PlanningWizardContext.tsx` (sync with `/planning-state` API)
  - `frontend/src/components/collaboration/CollaboratorModal.tsx`
  - `frontend/src/api/events.ts` (dashboard and collaborator API clients)
  - `frontend/src/test/dashboard_page.test.tsx`
  - `frontend/src/test/planning_persistence.test.tsx`

### Milestone 4.1.3.6: Faculty Review Interface, Approval Flows & End-to-End Verification
- **Objective:** Build the faculty review & decision view, plan version history drawer, and execute full end-to-end regression across all 546 tests and production build.
- **Files Modified/Created:**
  - `frontend/src/pages/FacultyReviewPage.tsx`
  - `frontend/src/components/approval/VersionHistoryDrawer.tsx`
  - `frontend/src/components/approval/DecisionModal.tsx`
  - `tests/e2e/test_event_lifecycle_e2e.py`
  - `frontend/src/test/faculty_review.test.tsx`

---

## 9. Verification Strategy

1. **Schema & Migration Verification:**
   - Execute `alembic upgrade head` and `alembic check` against `sustainable_events_test`.
   - Verify that all 44 existing events in `sustainable_events` remain intact with `is_legacy = True`.
2. **Access Control & Security Matrix:**
   - Test that an unauthorized organizer receives `403 Forbidden` attempting to access another student's event.
   - Test that unassigned faculty members receive `403 Forbidden` attempting to view or review an event.
   - Test that an event in `SUBMITTED` state blocks modification attempts with `409 Conflict`.
   - Test that concurrent updates with stale `lock_version` abort with `409 Conflict`.
3. **Full Suite Regression:**
   - Maintain 100% pass rate across the existing 392 backend tests and 154 frontend tests.
   - Run complete frontend production build (`npm run build`) with zero TypeScript errors.

---

## 10. Conclusion & Read-Only Governance Confirmation
This implementation plan satisfies all user requirements:
- Strictly preserves existing 3-phase planning, dietary preferences, pricing catalogs, and event assumptions without emissions calculations.
- Guarantees backward compatibility for legacy events without table destruction.
- Provides robust, production-grade role-based access control, explicit collaboration, and immutable approval audit trails.
- **Zero code or database changes have been performed.** The project remains cleanly at checkpoint `451aad9`. Awaiting explicit authorization to begin **Milestone 4.1.3.1**.
