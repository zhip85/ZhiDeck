"""Idempotently create the first platform administrator after production migrations."""

from sqlalchemy import select

from beework.config import settings
from beework.db import SessionLocal
from beework.models import User
from beework.security import hash_password


def bootstrap_platform_admin() -> None:
    email = settings.bootstrap_platform_admin_email.strip().lower()
    with SessionLocal.begin() as db:
        user = db.scalar(select(User).where(User.email == email))
        if user is None:
            db.add(
                User(
                    email=email,
                    display_name=settings.bootstrap_platform_admin_name.strip(),
                    password_hash=hash_password(settings.bootstrap_platform_admin_password),
                    is_platform_admin=True,
                )
            )
        elif not user.is_platform_admin:
            raise RuntimeError(
                "BOOTSTRAP_PLATFORM_ADMIN_EMAIL belongs to an existing non-platform user; "
                "refusing to grant platform administrator privileges automatically"
            )


if __name__ == "__main__":
    bootstrap_platform_admin()

