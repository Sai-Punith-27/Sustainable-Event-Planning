"""
Administrative CLI tool for initial college and administrator provisioning.
Usage:
    python -m backend.app.cli.init_admin
    python -m backend.app.cli.init_admin --institution-name "IISc Bangalore" --admin-email "admin@iisc.ac.in" --admin-name "Campus Admin" --password "secure-passphrase-2026"
"""

import argparse
import getpass
import sys

from backend.app.core.database import SessionLocal
from backend.app.services.provisioning_service import provisioning_service


def parse_args():
    parser = argparse.ArgumentParser(
        description="Provision the initial college, its first administrator, and active membership."
    )
    parser.add_argument(
        "--institution-name",
        type=str,
        help="Official name of the institution/college.",
    )
    parser.add_argument(
        "--institution-slug",
        type=str,
        default=None,
        help="URL-friendly slug for the institution (optional).",
    )
    parser.add_argument(
        "--institution-domain",
        type=str,
        default=None,
        help="Official domain (e.g. iisc.ac.in) for the institution (optional).",
    )
    parser.add_argument(
        "--admin-email",
        type=str,
        help="Administrator account email address.",
    )
    parser.add_argument(
        "--admin-name",
        type=str,
        help="Administrator full name.",
    )
    parser.add_argument(
        "--admin-department",
        type=str,
        default="Campus Administration",
        help="Administrator department (optional).",
    )
    parser.add_argument(
        "--password",
        type=str,
        default=None,
        help="Administrator password (min 12 characters). If omitted, prompts securely.",
    )
    return parser.parse_args()


def main():
    args = parse_args()

    institution_name = args.institution_name
    admin_email = args.admin_email
    admin_name = args.admin_name
    password = args.password
    department = args.admin_department
    slug = args.institution_slug
    domain = args.institution_domain

    # Interactive prompts if arguments not supplied via flags
    if not institution_name:
        institution_name = input("Enter institution name: ").strip()
    if not admin_email:
        admin_email = input("Enter administrator email: ").strip()
    if not admin_name:
        admin_name = input("Enter administrator full name: ").strip()
    if not password:
        password = getpass.getpass("Enter administrator password (min 12 characters): ")
        password_confirm = getpass.getpass("Confirm password: ")
        if password != password_confirm:
            print("Error: Passwords do not match.", file=sys.stderr)
            sys.exit(1)

    db = SessionLocal()
    try:
        if provisioning_service.is_provisioned(db):
            print(
                "Error: Initial college provisioning has already occurred. "
                "Duplicate provisioning is rejected.",
                file=sys.stderr,
            )
            sys.exit(1)

        institution, user, membership = (
            provisioning_service.provision_initial_college_and_admin(
                db=db,
                institution_name=institution_name,
                admin_email=admin_email,
                admin_full_name=admin_name,
                admin_password=password,
                institution_slug=slug,
                institution_domain=domain,
                admin_department=department,
            )
        )

        print("\nProvisioning completed successfully:")
        print(f"  Institution ID:   {institution.id}")
        print(f"  Institution Name: {institution.name}")
        print(f"  Institution Slug: {institution.slug}")
        print(f"  Admin User ID:    {user.id}")
        print(f"  Admin Email:      {user.email}")
        print(f"  Membership Role:  {membership.role}")
        print(f"  Membership Status:{membership.status}")
        print("\nInitial administrator is ready to sign in.\n")
        sys.exit(0)
    except Exception as e:
        print(f"Error provisioning institution: {str(e)}", file=sys.stderr)
        sys.exit(1)
    finally:
        db.close()


if __name__ == "__main__":
    main()
