from sqlalchemy import select
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.orm import Session

from app.models.user import User


class UserSyncPersistenceError(Exception):
    pass


def _normalize_optional_text(value: str | None, *, max_length: int) -> str | None:
    if value is None:
        return None
    stripped = value.strip()
    if not stripped:
        return None
    return stripped[:max_length]


def sync_clerk_user(
    db: Session,
    *,
    clerk_user_id: str,
    email: str,
    first_name: str | None = None,
    last_name: str | None = None,
    image_url: str | None = None,
) -> User:
    """Idempotently find or synchronize a PostgreSQL user from Clerk claims."""
    normalized_clerk_id = clerk_user_id.strip()
    normalized_email = email.strip().lower()
    if not normalized_clerk_id or not normalized_email:
        raise ValueError("clerk_user_id and email are required")

    normalized_first_name = _normalize_optional_text(first_name, max_length=255)
    normalized_last_name = _normalize_optional_text(last_name, max_length=255)
    normalized_image_url = _normalize_optional_text(image_url, max_length=2048)

    try:
        existing = db.scalar(
            select(User).where(User.clerk_user_id == normalized_clerk_id)
        )
        if existing is None:
            candidate = User(
                clerk_user_id=normalized_clerk_id,
                email=normalized_email,
                first_name=normalized_first_name,
                last_name=normalized_last_name,
                image_url=normalized_image_url,
                is_active=True,
            )
            try:
                with db.begin_nested():
                    db.add(candidate)
                    db.flush()
                db.commit()
                db.refresh(candidate)
                return candidate
            except IntegrityError:
                existing = db.scalar(
                    select(User).where(User.clerk_user_id == normalized_clerk_id)
                )
                if existing is None:
                    raise

        changed = False
        if existing.email != normalized_email:
            existing.email = normalized_email
            changed = True
        for field_name, new_value in (
            ("first_name", normalized_first_name),
            ("last_name", normalized_last_name),
            ("image_url", normalized_image_url),
        ):
            if new_value is not None and getattr(existing, field_name) != new_value:
                setattr(existing, field_name, new_value)
                changed = True

        if changed:
            db.flush()
            db.commit()
            db.refresh(existing)
        return existing
    except SQLAlchemyError as exc:
        db.rollback()
        raise UserSyncPersistenceError("Failed to synchronize user") from exc
