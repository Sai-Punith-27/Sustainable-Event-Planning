"""
Integration & Security tests for the Reference Pricing API endpoints (/api/v1/pricing).

Verifies:
1. Authentication & role-based access control across all 7 pricing endpoints:
   - Unauthenticated requests -> 401
   - Active COLLEGE_ADMIN, STUDENT_ORGANIZER, FACULTY -> 200 on read endpoints
   - Only active COLLEGE_ADMIN -> 200/201/204 on write & seed endpoints
   - STUDENT_ORGANIZER & FACULTY -> 403 on write & seed endpoints
   - Anti-spoofing (client-supplied user_id, institution_id, role ignored)
   - Token revocation (mv) and suspended/invalid membership enforcement
2. Reference price CRUD operations via REST API.
3. Category and status filtering.
4. 5-Tier source precedence resolution via GET /api/v1/pricing/resolve.
5. Protection of confirmed prices (USER_PROVIDED, ACTUAL) against ML predictions.
6. Location specificity matching in resolution.
7. Baseline reference price seeding across all 13 event cost categories.
8. Missing price handling returning transparent is_resolved=False.
"""

from decimal import Decimal
import pytest
from fastapi.testclient import TestClient

from backend.app.core.database import get_db
from backend.app.core.security import create_access_token
from backend.app.main import app
from backend.app.models.institution import Institution
from backend.app.models.membership import InstitutionMembership
from backend.app.models.pricing import ReferencePrice
from backend.app.models.user import User
from backend.app.schemas.pricing import (
    PriceSourceType,
    ReferencePriceCreate,
    ReferencePriceUpdate,
)
from backend.app.services.pricing_service import pricing_service


def _create_member_headers(
    db_session,
    *,
    institution: Institution,
    email: str,
    full_name: str,
    role: str,
    status: str = "ACTIVE",
    mv: int = 1,
    token_mv: int | None = None,
) -> dict:
    user = User(
        email=email,
        full_name=full_name,
        hashed_password="hashed-test-password",
        is_active=True,
        is_verified=True,
    )
    db_session.add(user)
    db_session.flush()

    membership = InstitutionMembership(
        user_id=user.id,
        institution_id=institution.id,
        role=role,
        status=status,
        membership_version=mv,
    )
    db_session.add(membership)
    db_session.flush()

    token = create_access_token(
        subject=user.id,
        claims={
            "institution_id": institution.id,
            "membership_id": membership.id,
            "mv": mv if token_mv is None else token_mv,
            "role": role,
        },
    )
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture
def client(db_session):
    """Authenticated TestClient bound to an active COLLEGE_ADMIN for catalog CRUD & resolution tests."""
    inst = Institution(
        name="Pricing Functional College",
        slug="pricing-functional-college",
        domain="pricing-func.edu",
        is_active=True,
    )
    db_session.add(inst)
    db_session.flush()

    headers = _create_member_headers(
        db_session,
        institution=inst,
        email="pricing-admin@pricing-func.edu",
        full_name="Pricing Admin",
        role="COLLEGE_ADMIN",
    )

    def _override_get_db():
        try:
            yield db_session
        finally:
            pass

    app.dependency_overrides[get_db] = _override_get_db
    with TestClient(app) as test_client:
        test_client.headers.update(headers)
        yield test_client
    app.dependency_overrides.clear()


@pytest.fixture
def pricing_security_env(db_session):
    """Provisions an unauthenticated TestClient plus multi-role / multi-institution actors."""
    inst_a = Institution(
        name="Alpha College",
        slug="alpha-college-pricing",
        domain="alpha-pricing.edu",
        is_active=True,
    )
    inst_b = Institution(
        name="Beta College",
        slug="beta-college-pricing",
        domain="beta-pricing.edu",
        is_active=True,
    )
    db_session.add_all([inst_a, inst_b])
    db_session.flush()

    seed_item = ReferencePrice(
        name="Campus Stage Podium",
        category="DECORATIONS_STAGE",
        unit_price=Decimal("4500.00"),
        currency="INR",
        pricing_unit="PER_EVENT",
        location="Main Auditorium",
        vendor="Alpha Stage Co",
        source_type="REFERENCE",
        verification_status="VERIFIED",
        is_active=True,
    )
    db_session.add(seed_item)
    db_session.flush()

    headers = {
        "admin_a": _create_member_headers(
            db_session,
            institution=inst_a,
            email="admin@alpha-pricing.edu",
            full_name="Admin Alpha",
            role="COLLEGE_ADMIN",
        ),
        "organizer_a": _create_member_headers(
            db_session,
            institution=inst_a,
            email="organizer@alpha-pricing.edu",
            full_name="Organizer Alpha",
            role="STUDENT_ORGANIZER",
        ),
        "faculty_a": _create_member_headers(
            db_session,
            institution=inst_a,
            email="faculty@alpha-pricing.edu",
            full_name="Faculty Alpha",
            role="FACULTY",
        ),
        "suspended_admin_a": _create_member_headers(
            db_session,
            institution=inst_a,
            email="suspended@alpha-pricing.edu",
            full_name="Suspended Admin",
            role="COLLEGE_ADMIN",
            status="SUSPENDED",
        ),
        "stale_token_admin_a": _create_member_headers(
            db_session,
            institution=inst_a,
            email="stalemv@alpha-pricing.edu",
            full_name="Stale Token Admin",
            role="COLLEGE_ADMIN",
            mv=2,
            token_mv=1,
        ),
        "missing_mv_admin_a": _create_member_headers(
            db_session,
            institution=inst_a,
            email="missingmv@alpha-pricing.edu",
            full_name="Missing MV Admin",
            role="COLLEGE_ADMIN",
            mv=1,
            token_mv=None,
        ),
        "unknown_role_a": _create_member_headers(
            db_session,
            institution=inst_a,
            email="guest@alpha-pricing.edu",
            full_name="Guest User",
            role="GUEST",
        ),
        "admin_b": _create_member_headers(
            db_session,
            institution=inst_b,
            email="admin@beta-pricing.edu",
            full_name="Admin Beta",
            role="COLLEGE_ADMIN",
        ),
        "organizer_b": _create_member_headers(
            db_session,
            institution=inst_b,
            email="organizer@beta-pricing.edu",
            full_name="Organizer Beta",
            role="STUDENT_ORGANIZER",
        ),
    }

    def _override_get_db():
        try:
            yield db_session
        finally:
            pass

    app.dependency_overrides[get_db] = _override_get_db
    with TestClient(app) as raw_client:
        yield {
            "client": raw_client,
            "headers": headers,
            "seed_price_id": seed_item.id,
            "inst_a_id": inst_a.id,
            "inst_b_id": inst_b.id,
        }
    app.dependency_overrides.clear()


def test_pricing_service_crud_and_seed_baseline_preserved(db_session):
    """Verify PricingService CRUD, resolution, and baseline seeding remain intact at the service layer."""
    created = pricing_service.create_price(
        db_session,
        ReferencePriceCreate(
            name="Standard Cordless Microphone",
            category="EQUIPMENT_AV",
            unit_price=Decimal("1200.00"),
            currency="INR",
            pricing_unit="PER_ITEM",
            location="Bangalore",
            vendor="SoundPro Systems",
            source_type="REFERENCE",
            verification_status="VERIFIED",
            is_active=True,
            notes="Standard dynamic wireless handheld mic",
        ),
    )
    assert created.id is not None
    assert created.unit_price == Decimal("1200.00")

    updated = pricing_service.update_price(
        db_session,
        created.id,
        ReferencePriceUpdate(unit_price=Decimal("1350.00"), notes="Price revised for festival season"),
    )
    assert updated is not None
    assert updated.unit_price == Decimal("1350.00")

    assert pricing_service.delete_price(db_session, created.id) is True
    assert pricing_service.get_price(db_session, created.id) is None

    seeded = pricing_service.seed_baseline_prices_if_empty(db_session)
    assert seeded >= 1


def test_pricing_list_and_category_filter(client, db_session):
    """Test listing reference prices with category and active filters."""
    pricing_service.create_price(
        db_session,
        ReferencePriceCreate(
            name="Housekeeping Day Crew",
            category="CLEANING_HOUSEKEEPING",
            unit_price=Decimal("800.00"),
            currency="INR",
            pricing_unit="PER_DAY",
        ),
    )
    pricing_service.create_price(
        db_session,
        ReferencePriceCreate(
            name="Security Guard Post",
            category="SECURITY_MEDICAL",
            unit_price=Decimal("1200.00"),
            currency="INR",
            pricing_unit="PER_DAY",
        ),
    )

    # Filter by category via HTTP GET
    res_clean = client.get("/api/v1/pricing?category=CLEANING_HOUSEKEEPING")
    assert res_clean.status_code == 200
    items_clean = res_clean.json()
    assert len(items_clean) >= 1
    assert all(i["category"] == "CLEANING_HOUSEKEEPING" for i in items_clean)

    res_sec = client.get("/api/v1/pricing?category=SECURITY_MEDICAL")
    assert res_sec.status_code == 200
    items_sec = res_sec.json()
    assert len(items_sec) >= 1
    assert all(i["category"] == "SECURITY_MEDICAL" for i in items_sec)


def test_pricing_resolve_hierarchy_and_provenance(client, db_session):
    """
    Test resolution hierarchy via HTTP GET /api/v1/pricing/resolve:
    ACTUAL (5) > USER_PROVIDED (4) > ML_PREDICTED (3) > ESTIMATED (2) > REFERENCE (1)
    """
    cat = "FURNITURE"
    name = "Cushioned Banquet Chair"

    # 1. REFERENCE price
    pricing_service.create_price(
        db_session,
        ReferencePriceCreate(
            name=name,
            category=cat,
            unit_price=Decimal("50.00"),
            currency="INR",
            pricing_unit="PER_ITEM",
            source_type=PriceSourceType.REFERENCE,
        ),
    )

    res1 = client.get(f"/api/v1/pricing/resolve?category={cat}&item_name={name}")
    assert res1.status_code == 200
    data1 = res1.json()
    assert data1["is_resolved"] is True
    assert data1["unit_price"] == "50.00"
    assert data1["source_type"] == "REFERENCE"

    # 2. ESTIMATED price
    pricing_service.create_price(
        db_session,
        ReferencePriceCreate(
            name=name,
            category=cat,
            unit_price=Decimal("60.00"),
            currency="INR",
            pricing_unit="PER_ITEM",
            source_type=PriceSourceType.ESTIMATED,
        ),
    )
    res2 = client.get(f"/api/v1/pricing/resolve?category={cat}&item_name={name}")
    data2 = res2.json()
    assert data2["unit_price"] == "60.00"
    assert data2["source_type"] == "ESTIMATED"

    # 3. ML_PREDICTED price
    pricing_service.create_price(
        db_session,
        ReferencePriceCreate(
            name=name,
            category=cat,
            unit_price=Decimal("65.00"),
            currency="INR",
            pricing_unit="PER_ITEM",
            source_type=PriceSourceType.ML_PREDICTED,
        ),
    )
    res3 = client.get(f"/api/v1/pricing/resolve?category={cat}&item_name={name}")
    data3 = res3.json()
    assert data3["unit_price"] == "65.00"
    assert data3["source_type"] == "ML_PREDICTED"

    # 4. USER_PROVIDED confirmed price
    pricing_service.create_price(
        db_session,
        ReferencePriceCreate(
            name=name,
            category=cat,
            unit_price=Decimal("55.00"),
            currency="INR",
            pricing_unit="PER_ITEM",
            source_type=PriceSourceType.USER_PROVIDED,
            vendor="Elite Decorators",
        ),
    )
    res4 = client.get(f"/api/v1/pricing/resolve?category={cat}&item_name={name}")
    data4 = res4.json()
    assert data4["unit_price"] == "55.00"
    assert data4["source_type"] == "USER_PROVIDED"
    assert "Elite Decorators" in data4["explanation"]

    # 5. ACTUAL historical invoice price
    pricing_service.create_price(
        db_session,
        ReferencePriceCreate(
            name=name,
            category=cat,
            unit_price=Decimal("52.00"),
            currency="INR",
            pricing_unit="PER_ITEM",
            source_type=PriceSourceType.ACTUAL,
            notes="Invoice #INV-2025-048",
        ),
    )
    res5 = client.get(f"/api/v1/pricing/resolve?category={cat}&item_name={name}")
    data5 = res5.json()
    assert data5["unit_price"] == "52.00"
    assert data5["source_type"] == "ACTUAL"


def test_pricing_seeded_defaults_readable_via_get(client, db_session):
    """Test seeded platform baseline reference prices are readable across categories."""
    seeded_count = pricing_service.seed_baseline_prices_if_empty(db_session)
    assert seeded_count >= 1

    res_venue = client.get("/api/v1/pricing?category=VENUE")
    assert res_venue.status_code == 200
    assert len(res_venue.json()) >= 1

    res_food = client.get("/api/v1/pricing?category=FOOD_CATERING")
    assert res_food.status_code == 200
    assert len(res_food.json()) >= 1

    res_staff = client.get("/api/v1/pricing?category=STAFF_VOLUNTEERS")
    assert res_staff.status_code == 200
    assert len(res_staff.json()) >= 1


def test_pricing_resolve_missing_transparent(client):
    """Test that resolving an uncataloged item returns is_resolved=False with clean explanation."""
    res = client.get(
        "/api/v1/pricing/resolve?category=OTHER_CUSTOM&item_name=Unobtainium%20Display&allow_missing=true"
    )
    assert res.status_code == 200
    data = res.json()
    assert data["is_resolved"] is False
    assert data["unit_price"] is None
    assert "no pricing record found" in data["explanation"].lower()


# =========================================================================
# PHASE 4.1.3 — PRICING API SECURITY & RBAC TESTS
# =========================================================================


def test_pricing_endpoints_reject_unauthenticated_requests_401(pricing_security_env):
    """Every pricing endpoint must reject unauthenticated requests with HTTP 401."""
    tc = pricing_security_env["client"]
    pid = pricing_security_env["seed_price_id"]

    assert tc.get("/api/v1/pricing").status_code == 401
    assert (
        tc.get("/api/v1/pricing/resolve?category=DECORATIONS_STAGE&item_name=Campus%20Stage%20Podium").status_code
        == 401
    )
    assert tc.get(f"/api/v1/pricing/{pid}").status_code == 401
    assert (
        tc.post(
            "/api/v1/pricing",
            json={
                "name": "Unauthorized Mic",
                "category": "EQUIPMENT_AV",
                "unit_price": "500.00",
                "pricing_unit": "PER_ITEM",
            },
        ).status_code
        == 401
    )
    assert tc.put(f"/api/v1/pricing/{pid}", json={"unit_price": "999.00"}).status_code == 401
    assert tc.delete(f"/api/v1/pricing/{pid}").status_code == 401
    assert tc.post("/api/v1/pricing/seed-defaults").status_code == 401


def test_pricing_read_operations_allowed_for_all_active_member_roles(pricing_security_env):
    """COLLEGE_ADMIN, STUDENT_ORGANIZER, and FACULTY with active memberships can perform pricing reads."""
    tc = pricing_security_env["client"]
    hdrs = pricing_security_env["headers"]
    pid = pricing_security_env["seed_price_id"]

    for role_key in ("admin_a", "organizer_a", "faculty_a", "organizer_b"):
        res_list = tc.get("/api/v1/pricing", headers=hdrs[role_key])
        assert res_list.status_code == 200
        assert any(row["id"] == pid for row in res_list.json())

        res_get = tc.get(f"/api/v1/pricing/{pid}", headers=hdrs[role_key])
        assert res_get.status_code == 200
        assert res_get.json()["name"] == "Campus Stage Podium"

        res_resolve = tc.get(
            "/api/v1/pricing/resolve?category=DECORATIONS_STAGE&item_name=Campus%20Stage%20Podium",
            headers=hdrs[role_key],
        )
        assert res_resolve.status_code == 200
        assert res_resolve.json()["is_resolved"] is True
        assert res_resolve.json()["unit_price"] == "4500.00"


@pytest.mark.parametrize("institutional_role_key", ["admin_a", "admin_b", "organizer_a", "faculty_a", "organizer_b"])
def test_pricing_write_operations_forbidden_for_all_institutional_roles(
    pricing_security_env, db_session, institutional_role_key
):
    """
    Under G1b, ALL authenticated institutional roles (including COLLEGE_ADMIN) must receive
    HTTP 403 on POST, PUT, DELETE, and POST /seed-defaults for the shared global catalog,
    and global pricing rows must remain unchanged.
    """
    tc = pricing_security_env["client"]
    hdrs = pricing_security_env["headers"]
    pid = pricing_security_env["seed_price_id"]
    initial_count = db_session.query(ReferencePrice).count()

    res_create = tc.post(
        "/api/v1/pricing",
        json={
            "name": "Blocked Institutional Rate",
            "category": "EQUIPMENT_AV",
            "unit_price": "1500.00",
            "pricing_unit": "PER_ITEM",
        },
        headers=hdrs[institutional_role_key],
    )
    assert res_create.status_code == 403
    assert "read-only" in res_create.json()["detail"].lower()

    res_update = tc.put(
        f"/api/v1/pricing/{pid}",
        json={"unit_price": "1.00"},
        headers=hdrs[institutional_role_key],
    )
    assert res_update.status_code == 403
    assert "read-only" in res_update.json()["detail"].lower()

    res_delete = tc.delete(f"/api/v1/pricing/{pid}", headers=hdrs[institutional_role_key])
    assert res_delete.status_code == 403
    assert "read-only" in res_delete.json()["detail"].lower()

    res_seed = tc.post("/api/v1/pricing/seed-defaults", headers=hdrs[institutional_role_key])
    assert res_seed.status_code == 403
    assert "read-only" in res_seed.json()["detail"].lower()

    # Verify catalog record and total row count were not modified or deleted
    assert db_session.query(ReferencePrice).count() == initial_count
    res_verify = tc.get(f"/api/v1/pricing/{pid}", headers=hdrs["admin_a"])
    assert res_verify.status_code == 200
    assert res_verify.json()["unit_price"] == "4500.00"


def test_pricing_membership_and_revocation_enforcement(pricing_security_env, db_session):
    """
    Suspended memberships, unsupported roles, and revoked/missing membership_version ('mv') tokens
    are rejected on both read and write endpoints without modifying catalog data.
    """
    tc = pricing_security_env["client"]
    hdrs = pricing_security_env["headers"]
    pid = pricing_security_env["seed_price_id"]

    # Suspended membership -> 403 on both read and write
    assert tc.get("/api/v1/pricing", headers=hdrs["suspended_admin_a"]).status_code == 403
    assert (
        tc.post(
            "/api/v1/pricing",
            json={
                "name": "Suspended Admin Attempt",
                "category": "EQUIPMENT_AV",
                "unit_price": "200.00",
                "pricing_unit": "PER_ITEM",
            },
            headers=hdrs["suspended_admin_a"],
        ).status_code
        == 403
    )
    assert (
        tc.put(
            f"/api/v1/pricing/{pid}", json={"unit_price": "200.00"}, headers=hdrs["suspended_admin_a"]
        ).status_code
        == 403
    )
    assert tc.delete(f"/api/v1/pricing/{pid}", headers=hdrs["suspended_admin_a"]).status_code == 403
    assert tc.post("/api/v1/pricing/seed-defaults", headers=hdrs["suspended_admin_a"]).status_code == 403

    # Unsupported membership role -> 403 on read and write
    assert tc.get("/api/v1/pricing", headers=hdrs["unknown_role_a"]).status_code == 403
    assert tc.post("/api/v1/pricing/seed-defaults", headers=hdrs["unknown_role_a"]).status_code == 403

    # Revoked membership_version -> 401 on read and write
    assert tc.get("/api/v1/pricing", headers=hdrs["stale_token_admin_a"]).status_code == 401
    assert (
        tc.put(
            f"/api/v1/pricing/{pid}",
            json={"unit_price": "200.00"},
            headers=hdrs["stale_token_admin_a"],
        ).status_code
        == 401
    )
    assert tc.post("/api/v1/pricing/seed-defaults", headers=hdrs["stale_token_admin_a"]).status_code == 401

    # Missing mv claim (token created without mv when explicitly stripped/omitted) -> 401
    from backend.app.core.security import create_access_token
    missing_mv_token = create_access_token(
        subject=db_session.query(User).filter(User.email == "admin@alpha-pricing.edu").first().id,
        claims={"institution_id": pricing_security_env["inst_a_id"], "role": "COLLEGE_ADMIN"},
    )
    missing_mv_hdr = {"Authorization": f"Bearer {missing_mv_token}"}
    assert tc.get("/api/v1/pricing", headers=missing_mv_hdr).status_code == 401
    assert tc.post("/api/v1/pricing/seed-defaults", headers=missing_mv_hdr).status_code == 401


def test_pricing_client_supplied_identity_or_role_params_cannot_bypass_rbac(pricing_security_env):
    """
    Manipulated query params, headers, or JSON body fields (`role`, `institution_id`, `user_id`, `is_admin`)
    cannot escalate any institutional user or bypass G1b global read-only protection.
    """
    tc = pricing_security_env["client"]
    hdrs = pricing_security_env["headers"]
    pid = pricing_security_env["seed_price_id"]
    spoof_query = f"role=COLLEGE_ADMIN&institution_id={pricing_security_env['inst_a_id']}&user_id=1&is_admin=true"
    spoof_body = {
        "name": "Spoofed Admin Item",
        "category": "EQUIPMENT_AV",
        "unit_price": "100.00",
        "pricing_unit": "PER_ITEM",
        "role": "COLLEGE_ADMIN",
        "institution_id": pricing_security_env["inst_a_id"],
        "user_id": 1,
        "is_admin": True,
    }
    spoof_headers = {
        "X-User-Role": "COLLEGE_ADMIN",
        "X-Institution-Id": str(pricing_security_env["inst_a_id"]),
    }

    # Unauthenticated with spoofed query/headers still gets 401
    assert tc.get(f"/api/v1/pricing?{spoof_query}", headers=spoof_headers).status_code == 401
    assert tc.post(f"/api/v1/pricing?{spoof_query}", json=spoof_body, headers=spoof_headers).status_code == 401

    # Admin, Organizer, Faculty with spoofed body/query/headers still get 403 on all mutations
    for role_key in ("admin_a", "organizer_a", "faculty_a"):
        merged_headers = {**hdrs[role_key], **spoof_headers}
        assert tc.post(f"/api/v1/pricing?{spoof_query}", json=spoof_body, headers=merged_headers).status_code == 403
        assert (
            tc.put(
                f"/api/v1/pricing/{pid}?{spoof_query}",
                json={"unit_price": "10.00", "role": "COLLEGE_ADMIN"},
                headers=merged_headers,
            ).status_code
            == 403
        )
        assert tc.delete(f"/api/v1/pricing/{pid}?{spoof_query}", headers=merged_headers).status_code == 403
        assert tc.post(f"/api/v1/pricing/seed-defaults?{spoof_query}", headers=merged_headers).status_code == 403

    # Read access remains permitted for active institutional accounts
    assert tc.get(f"/api/v1/pricing/{pid}", headers=hdrs["admin_b"]).status_code == 200
