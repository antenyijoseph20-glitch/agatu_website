import json
from datetime import datetime, timezone
from pathlib import Path
import uuid

from app import app
from models import AdminUser, ContactMessage, NewsArticle, db
from sqlalchemy import or_


DATA_DIR = Path(app.root_path) / "data"


def load_records(filename):
    path = DATA_DIR / filename
    if not path.exists():
        return []
    with path.open(encoding="utf-8") as file:
        records = json.load(file)
    if not isinstance(records, list):
        raise ValueError(f"{path} must contain a JSON list.")
    return records


def parse_submitted_at(value):
    if value.endswith(" UTC"):
        return datetime.strptime(value, "%Y-%m-%d %H:%M:%S UTC").replace(
            tzinfo=timezone.utc
        )
    parsed = datetime.fromisoformat(value)
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def migrate_records():
    with app.app_context():
        imported_users = 0
        imported_news = 0
        imported_messages = 0

        for record in load_records("users.json"):
            existing = AdminUser.query.filter(
                or_(
                    AdminUser.id == str(record["id"]),
                    AdminUser.username == record["username"],
                    AdminUser.email == record["email"],
                )
            ).first()
            if existing:
                continue
            db.session.add(
                AdminUser(
                    id=str(record["id"]),
                    username=record["username"],
                    email=record["email"],
                    password_hash=record["password_hash"],
                    role=record["role"],
                    full_name=record["full_name"],
                )
            )
            imported_users += 1

        position = NewsArticle.query.count()
        for record in load_records("news.json"):
            existing = NewsArticle.query.filter(
                or_(
                    NewsArticle.id == str(record["id"]),
                    NewsArticle.slug == record["slug"],
                )
            ).first()
            if existing:
                continue
            db.session.add(
                NewsArticle(
                    id=str(record["id"]),
                    position=position,
                    slug=record["slug"],
                    title=record["title"],
                    category=record["category"],
                    summary=record["summary"],
                    content=record["content"],
                    image_file=record.get("image_file") or "default_news.jpg",
                    additional_images=record.get("additional_images") or [],
                    author=record.get("author") or "Agatu LGA Media Office",
                    created_at=record.get("created_at") or "",
                    is_published=record.get("is_published", True),
                )
            )
            position += 1
            imported_news += 1

        for record in load_records("messages.json"):
            message_id = str(record.get("id") or uuid.uuid4().hex)
            if db.session.get(ContactMessage, message_id):
                continue
            db.session.add(
                ContactMessage(
                    id=message_id,
                    name=record["name"],
                    email=record["email"],
                    subject=record["subject"],
                    category=record["category"],
                    message=record["message"],
                    submitted_at=parse_submitted_at(record["submitted_at"]),
                    is_read=record.get("is_read", False),
                )
            )
            imported_messages += 1

        db.session.commit()

    return imported_users, imported_news, imported_messages


if __name__ == "__main__":
    users, news, messages = migrate_records()
    print(
        "Imported "
        f"{users} users, {news} news articles, and {messages} contact messages."
    )
