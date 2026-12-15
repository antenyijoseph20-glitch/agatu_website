import json
import uuid
from datetime import datetime, timezone
from pathlib import Path

from app import app
from models import AdminUser, ContactMessage, NewsArticle, db


DATA_DIR = Path(app.root_path) / "data"

REQUIRED_FIELDS = {
    "users.json": {
        "id", "username", "email", "password_hash", "role", "full_name",
    },
    "news.json": {
        "id", "slug", "title", "category", "summary", "content",
    },
    "messages.json": {
        "name", "email", "subject", "category", "message", "submitted_at",
    },
}


def load_records(filename, data_dir=DATA_DIR):
    """Load and validate a JSON list of record objects."""
    path = Path(data_dir) / filename

    if not path.exists():
        return []

    try:
        with path.open(encoding="utf-8") as file:
            records = json.load(file)
    except json.JSONDecodeError as error:
        raise ValueError(f"{filename} contains invalid JSON.") from error

    if not isinstance(records, list):
        raise ValueError(f"{filename} must contain a JSON list.")

    required_fields = REQUIRED_FIELDS[filename]

    for index, record in enumerate(records):
        if not isinstance(record, dict):
            raise ValueError(
                f"{filename} record {index + 1} must be a JSON object."
            )

        missing = required_fields - record.keys()
        if missing:
            fields = ", ".join(sorted(missing))
            raise ValueError(
                f"{filename} record {index + 1} is missing: {fields}."
            )

    return records


def parse_submitted_at(value):
    """Convert a supported timestamp into an aware UTC datetime."""
    if not isinstance(value, str) or not value.strip():
        raise ValueError("Contact message submitted_at must be a date string.")

    try:
        if value.endswith(" UTC"):
            parsed = datetime.strptime(
                value, "%Y-%m-%d %H:%M:%S UTC"
            ).replace(tzinfo=timezone.utc)
        else:
            parsed = datetime.fromisoformat(value)
            if parsed.tzinfo is None:
                parsed = parsed.replace(tzinfo=timezone.utc)
            else:
                parsed = parsed.astimezone(timezone.utc)
    except ValueError as error:
        raise ValueError(
            f"Invalid contact message timestamp: {value!r}."
        ) from error

    return parsed


def _required_text(record, field, filename, index):
    value = record[field]
    if not isinstance(value, str) or not value.strip():
        raise ValueError(
            f"{filename} record {index} has an invalid {field}."
        )
    return value


def _required_id(record, filename, index):
    value = record["id"]

    if isinstance(value, bool) or not isinstance(value, (str, int)):
        raise ValueError(
            f"{filename} record {index} has an invalid id."
        )

    value = str(value).strip()
    if not value:
        raise ValueError(
            f"{filename} record {index} has an invalid id."
        )

    return value


def _message_id(record):
    """Generate a stable ID when a legacy message has no ID."""
    if record.get("id") is not None:
        value = str(record["id"]).strip()
        if not value:
            raise ValueError("A contact message ID cannot be empty.")
        return value

    stable_record = json.dumps(
        record, sort_keys=True, ensure_ascii=False, default=str
    )
    return uuid.uuid5(uuid.NAMESPACE_URL, stable_record).hex


def migrate_records(data_dir=DATA_DIR):
    """Import legacy JSON records in one transaction; safe to rerun."""
    with app.app_context():
        imported_users = 0
        imported_news = 0
        imported_messages = 0

        try:
            users = load_records("users.json", data_dir)
            news = load_records("news.json", data_dir)
            messages = load_records("messages.json", data_dir)

            for index, record in enumerate(users, start=1):
                username = _required_text(
                    record, "username", "users.json", index
                )
                email = _required_text(record, "email", "users.json", index)
                password_hash = _required_text(
                    record, "password_hash", "users.json", index
                )
                role = _required_text(record, "role", "users.json", index)
                full_name = _required_text(
                    record, "full_name", "users.json", index
                )
                user_id = _required_id(record, "users.json", index)

                existing = AdminUser.query.filter(
                    (AdminUser.id == user_id)
                    | (AdminUser.username == username)
                    | (AdminUser.email == email)
                ).first()

                if existing:
                    continue

                db.session.add(
                    AdminUser(
                        id=user_id,
                        username=username,
                        email=email,
                        password_hash=password_hash,
                        role=role,
                        full_name=full_name,
                    )
                )
                db.session.flush()
                imported_users += 1

            current_position = db.session.query(
                db.func.max(NewsArticle.position)
            ).scalar()
            position = (current_position if current_position is not None else -1) + 1

            for index, record in enumerate(news, start=1):
                article_id = _required_id(record, "news.json", index)
                slug = _required_text(record, "slug", "news.json", index)

                existing = NewsArticle.query.filter(
                    (NewsArticle.id == article_id)
                    | (NewsArticle.slug == slug)
                ).first()

                if existing:
                    continue

                additional_images = record.get("additional_images") or []
                if (
                    not isinstance(additional_images, list)
                    or not all(isinstance(item, str) for item in additional_images)
                ):
                    raise ValueError(
                        f"news.json record {index} has invalid additional_images."
                    )

                is_published = record.get("is_published", True)
                if not isinstance(is_published, bool):
                    raise ValueError(
                        f"news.json record {index} has an invalid is_published value."
                    )

                db.session.add(
                    NewsArticle(
                        id=article_id,
                        position=position,
                        slug=slug,
                        title=_required_text(
                            record, "title", "news.json", index
                        ),
                        category=_required_text(
                            record, "category", "news.json", index
                        ),
                        summary=_required_text(
                            record, "summary", "news.json", index
                        ),
                        content=_required_text(
                            record, "content", "news.json", index
                        ),
                        image_file=record.get("image_file") or "default_news.jpg",
                        additional_images=additional_images,
                        author=record.get("author") or "Agatu LGA Media Office",
                        created_at=record.get("created_at") or "",
                        is_published=is_published,
                    )
                )
                db.session.flush()
                position += 1
                imported_news += 1

            for index, record in enumerate(messages, start=1):
                message_id = _message_id(record)

                if db.session.get(ContactMessage, message_id):
                    continue

                is_read = record.get("is_read", False)
                if not isinstance(is_read, bool):
                    raise ValueError(
                        f"messages.json record {index} has an invalid is_read value."
                    )

                db.session.add(
                    ContactMessage(
                        id=message_id,
                        name=_required_text(
                            record, "name", "messages.json", index
                        ),
                        email=_required_text(
                            record, "email", "messages.json", index
                        ),
                        subject=_required_text(
                            record, "subject", "messages.json", index
                        ),
                        category=_required_text(
                            record, "category", "messages.json", index
                        ),
                        message=_required_text(
                            record, "message", "messages.json", index
                        ),
                        submitted_at=parse_submitted_at(
                            record["submitted_at"]
                        ),
                        is_read=is_read,
                    )
                )
                db.session.flush()
                imported_messages += 1

            db.session.commit()

        except Exception:
            db.session.rollback()
            raise

    return imported_users, imported_news, imported_messages


if __name__ == "__main__":
    users, news, messages = migrate_records()
    print(
        "Imported "
        f"{users} users, {news} news articles, and "
        f"{messages} contact messages."
    )
