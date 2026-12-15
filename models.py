from datetime import timezone

from flask_sqlalchemy import SQLAlchemy


db = SQLAlchemy()


class AdminUser(db.Model):
    __tablename__ = "admin_users"

    id = db.Column(db.String(64), primary_key=True)
    username = db.Column(db.String(120), unique=True, nullable=False)
    email = db.Column(db.String(254), unique=True, nullable=False)
    password_hash = db.Column(db.String(255), nullable=False)
    role = db.Column(db.String(40), nullable=False, default="admin")
    full_name = db.Column(db.String(160), nullable=False)


class NewsArticle(db.Model):
    __tablename__ = "news_articles"

    id = db.Column(db.String(64), primary_key=True)
    position = db.Column(db.Integer, nullable=False, index=True)
    slug = db.Column(db.String(200), nullable=False, unique=True, index=True)
    title = db.Column(db.String(250), nullable=False)
    category = db.Column(db.String(120), nullable=False)
    summary = db.Column(db.Text, nullable=False)
    content = db.Column(db.Text, nullable=False)
    image_file = db.Column(db.String(255), nullable=False)
    additional_images = db.Column(db.JSON, nullable=False, default=list)
    author = db.Column(db.String(160), nullable=False)
    created_at = db.Column(db.String(80), nullable=False)
    is_published = db.Column(db.Boolean, nullable=False, default=True)

    def to_dict(self):
        return {
            "id": self.id,
            "slug": self.slug,
            "title": self.title,
            "category": self.category,
            "summary": self.summary,
            "content": self.content,
            "image_file": self.image_file,
            "additional_images": self.additional_images or [],
            "author": self.author,
            "created_at": self.created_at,
            "is_published": self.is_published,
        }


class ContactMessage(db.Model):
    __tablename__ = "contact_messages"

    id = db.Column(db.String(64), primary_key=True)
    name = db.Column(db.String(100), nullable=False)
    email = db.Column(db.String(254), nullable=False)
    subject = db.Column(db.String(150), nullable=False)
    category = db.Column(db.String(120), nullable=False)
    message = db.Column(db.Text, nullable=False)
    submitted_at = db.Column(db.DateTime(timezone=True), nullable=False, index=True)
    is_read = db.Column(db.Boolean, nullable=False, default=False)

    def to_dict(self):
        submitted_at = self.submitted_at
        if submitted_at.tzinfo is None:
            submitted_at = submitted_at.replace(tzinfo=timezone.utc)
        else:
            submitted_at = submitted_at.astimezone(timezone.utc)

        return {
            "id": self.id,
            "name": self.name,
            "email": self.email,
            "subject": self.subject,
            "category": self.category,
            "message": self.message,
            "submitted_at": submitted_at.strftime("%Y-%m-%d %H:%M:%S UTC"),
            "is_read": self.is_read,
        }
