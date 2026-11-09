"""
Database Seeding Script for Baseline Event Planning Assumptions.

Seeds documented reference assumptions for waste and food planning into
the configured PostgreSQL database using SQLAlchemy. Idempotent: checks
for parameter existence prior to insertion to avoid duplicates.
"""

import sys
from decimal import Decimal
from typing import Dict, Any

from backend.app.core.database import SessionLocal
from backend.app.models.assumption import Assumption
from backend.app.planning.assumption_engine.defaults import DEFAULT_REFERENCE_ASSUMPTIONS


def seed_baseline_assumptions() -> int:
    """Seeds baseline reference assumptions into the database. Returns count of newly inserted rows."""
    db = SessionLocal()
    inserted_count = 0
    try:
        for param, data in DEFAULT_REFERENCE_ASSUMPTIONS.items():
            existing = db.query(Assumption).filter(
                Assumption.event_id.is_(None),
                Assumption.parameter == param,
            ).first()

            if not existing:
                assumption = Assumption(
                    event_id=None,
                    category=data["category"],
                    parameter=param,
                    value=data["value"],
                    unit=data["unit"],
                    source_type=data["source_type"],
                    description=data.get("description"),
                    confidence=data.get("confidence"),
                    reference_notes=data.get("reference_notes"),
                )
                db.add(assumption)
                inserted_count += 1
                print(f"  + Seeded assumption: {param} = {data['value']} {data['unit']} ({data['source_type']})")
            else:
                print(f"  [OK] Assumption already exists: {param} = {existing.value} {existing.unit}")

        db.commit()
        print(f"\nSeeding complete! {inserted_count} new baseline assumptions added.")
        return inserted_count
    except Exception as e:
        db.rollback()
        print(f"ERROR: Seeding failed: {e}", file=sys.stderr)
        raise
    finally:
        db.close()


if __name__ == "__main__":
    print("Seeding baseline reference assumptions into PostgreSQL database...")
    seed_baseline_assumptions()
