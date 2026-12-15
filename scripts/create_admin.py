import argparse
import uuid
from getpass import getpass

from app import app
from models import AdminUser, db
from sqlalchemy import or_
from werkzeug.security import generate_password_hash


def main():
    parser = argparse.ArgumentParser(
        description="Create an administrator in the configured database."
    )
    parser.add_argument("--username", required=True)
    parser.add_argument("--email", required=True)
    parser.add_argument("--full-name", required=True)
    args = parser.parse_args()

    if (
        not args.username.strip()
        or not args.email.strip()
        or not args.full_name.strip()
    ):
        parser.error("Username, email, and full name must not be blank.")
    if len(args.username) > 120 or len(args.email) > 254 or len(args.full_name) > 160:
        parser.error("Username, email, or full name exceeds the allowed length.")

    password = getpass("Admin password (minimum 12 characters): ")
    confirmation = getpass("Confirm admin password: ")
    if password != confirmation:
        parser.error("Passwords do not match.")
    if len(password) < 12:
        parser.error("Password must be at least 12 characters long.")

    with app.app_context():
        existing = AdminUser.query.filter(
            or_(
                AdminUser.username == args.username,
                AdminUser.email == args.email,
            )
        ).first()
        if existing:
            parser.error("An account already uses that username or email.")

        user = AdminUser(
            id=uuid.uuid4().hex,
            username=args.username,
            email=args.email,
            password_hash=generate_password_hash(password),
            role="admin",
            full_name=args.full_name,
        )
        db.session.add(user)
        db.session.commit()

    print(f"Created admin account for {args.username}.")


if __name__ == "__main__":
    main()
