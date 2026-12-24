"""Super Admins are managed only here, on the server, never through the API (contract §6.9).

python -m app.super_admin create ama@example.com --first-name Ama --last-name Mensah
python -m app.super_admin reset-password ama@example.com
python -m app.super_admin disable ama@example.com
python -m app.super_admin enable ama@example.com
"""

import argparse
import sys
from datetime import UTC, datetime

from pydantic import TypeAdapter, ValidationError
from sqlalchemy.orm import Session

from app.core import security
from app.core.audit import Trail
from app.core.config import Settings
from app.core.database import make_engine, open_session
from app.models import Role, User, UserStatus
from app.repositories import sessions, users
from app.schemas.common import Email
from app.services.auth import issue_temporary_password


def run(db: Session, args: argparse.Namespace) -> str:
    try:
        email = TypeAdapter(Email).validate_python(args.email)
    except ValidationError:
        sys.exit("That is not a valid email address.")
    user = users.by_login(db, email)
    password = None
    if args.command == "create":
        if user:
            sys.exit("That email address is already in use.")
        first, last = args.first_name.strip(), args.last_name.strip()
        if not (0 < len(first) <= 80 and 0 < len(last) <= 80):
            sys.exit("Give a first name and a last name of at most 80 characters.")
        password = security.temporary_password()
        user = User(role=Role.SUPER_ADMIN, email=email, first_name=first, last_name=last)
        user.password_hash = security.hash_password(password)
        db.add(user)
        db.flush()
    elif user is None or user.role != Role.SUPER_ADMIN:
        sys.exit("There is no Super Admin with that email address.")
    elif args.command == "reset-password":
        password = issue_temporary_password(db, user)
    else:
        user = users.lock(db, user.id)
        user.status = UserStatus.ACTIVE if args.command == "enable" else UserStatus.INACTIVE
        if args.command == "disable":
            sessions.end(db, datetime.now(UTC), user_id=user.id)
    trail = Trail(action=f"super_admin.{args.command.replace('-', '_')}")
    trail.about(user)
    trail.success(db)
    db.commit()
    if password is None:
        return f"{email}: {user.status}"
    return (
        f"Sign in as {email}\nTemporary password, shown only once: {password}\nIt must be changed at the first sign-in."
    )


def main() -> None:
    parser = argparse.ArgumentParser(prog="python -m app.super_admin", description="Manage Super Admins.")
    commands = parser.add_subparsers(dest="command", required=True)
    for name in ("create", "reset-password", "disable", "enable"):
        command = commands.add_parser(name)
        command.add_argument("email")
        if name == "create":
            command.add_argument("--first-name", required=True)
            command.add_argument("--last-name", required=True)
    args = parser.parse_args()
    with open_session(make_engine(Settings().database_url)) as db:
        print(run(db, args))


if __name__ == "__main__":
    main()
