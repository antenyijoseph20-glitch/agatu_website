import os
import json
import re
import uuid
from datetime import datetime, timezone
from functools import wraps

import bleach
from PIL import Image, UnidentifiedImageError
from flask import (
    Flask,
    render_template,
    request,
    flash,
    redirect,
    url_for,
    abort,
    send_from_directory,
)
from flask_wtf.csrf import CSRFProtect
from flask_migrate import Migrate
from flask_login import (
    LoginManager,
    UserMixin,
    login_user,
    logout_user,
    login_required,
    current_user,
)
from sqlalchemy import or_, text
from sqlalchemy.exc import SQLAlchemyError
from werkzeug.security import check_password_hash
from werkzeug.utils import safe_join

from data.departments import DEPARTMENTS, LGEA_BOARD, HEALTH_BOARD
from data.administrations import ADMINISTRATIONS
from data.profile import CHAIRMAN_INFO
from data.projects import PROJECTS
from data.wards import WARDS
from forms import ContactForm
from models import AdminUser, ContactMessage, NewsArticle, db

app = Flask(__name__)
app.config["SECRET_KEY"] = os.environ.get("FLASK_SECRET_KEY")
if not app.config["SECRET_KEY"]:
    raise RuntimeError(
        "FLASK_SECRET_KEY is required. Set it in your environment before starting the app."
    )

require_persistent_storage = os.environ.get(
    "REQUIRE_PERSISTENT_STORAGE", "false"
).lower() in {"1", "true", "yes"}
database_url = os.environ.get("DATABASE_URL")
upload_folder = os.environ.get("UPLOAD_FOLDER")
if require_persistent_storage and not database_url:
    raise RuntimeError(
        "DATABASE_URL is required when persistent storage is enabled."
    )
if require_persistent_storage and not upload_folder:
    raise RuntimeError(
        "UPLOAD_FOLDER is required when persistent storage is enabled."
    )

database_url = database_url or "sqlite:///agatu.db"
if database_url.startswith("postgres://"):
    database_url = database_url.replace(
        "postgres://", "postgresql+psycopg://", 1
    )
elif database_url.startswith("postgresql://"):
    database_url = database_url.replace(
        "postgresql://", "postgresql+psycopg://", 1
    )

os.makedirs(app.instance_path, exist_ok=True)
app.config["SQLALCHEMY_DATABASE_URI"] = database_url
app.config["SQLALCHEMY_TRACK_MODIFICATIONS"] = False
app.config["SQLALCHEMY_ENGINE_OPTIONS"] = {"pool_pre_ping": True}
app.config["SESSION_COOKIE_HTTPONLY"] = True
app.config["SESSION_COOKIE_SAMESITE"] = "Lax"
app.config["SESSION_COOKIE_SECURE"] = os.environ.get(
    "SESSION_COOKIE_SECURE", "false"
).lower() in {"1", "true", "yes"}
app.config["UPLOAD_FOLDER"] = upload_folder or os.path.join(
    app.root_path, "static", "images"
)

db.init_app(app)
migrate = Migrate(app, db)

database_dialect = database_url.split(":", 1)[0]
app.logger.info(
    "Agatu website initialized. Configured database dialect: %s.",
    database_dialect,
)

# Limit each incoming request, including uploaded photos, to 5 MiB.
app.config["MAX_CONTENT_LENGTH"] = 5 * 1024 * 1024

csrf = CSRFProtect(app)
@app.errorhandler(413)
def handle_request_too_large(error):
    return (
        render_template("errors/413.html"),
        413,
    )


@app.errorhandler(403)
def handle_forbidden(error):
    return render_template("errors/403.html"), 403


@app.errorhandler(404)
def handle_not_found(error):
    return render_template("errors/404.html"), 404


@app.errorhandler(500)
def handle_internal_error(error):
    db.session.rollback()
    return render_template("errors/500.html"), 500


# --- Flask-Login Configuration ---
login_manager = LoginManager()
login_manager.init_app(app)
login_manager.login_view = "login"
login_manager.login_message_category = "warning"


class User(UserMixin):
    def __init__(self, user_data):
        self.id = user_data["id"]
        self.username = user_data["username"]
        self.email = user_data["email"]
        self.role = user_data["role"]
        self.full_name = user_data["full_name"]


@login_manager.user_loader
def load_user(user_id):
    user = db.session.get(AdminUser, str(user_id))
    if not user:
        return None
    return User(
        {
            "id": user.id,
            "username": user.username,
            "email": user.email,
            "role": user.role,
            "full_name": user.full_name,
        }
    )


# --- Helper Functions for Data Persistence ---
def get_contact_messages():
    messages = ContactMessage.query.order_by(
        ContactMessage.submitted_at.desc()
    ).all()
    return [message.to_dict() for message in messages]

def load_news_from_json():
    """Load public news from the bundled JSON file when the database fails."""
    news_path = os.path.join(app.root_path, "data", "news.json")

    try:
        with open(news_path, encoding="utf-8") as news_file:
            articles = json.load(news_file)

        if not isinstance(articles, list):
            raise ValueError("News JSON must contain a list of articles.")

        valid_articles = [
            article for article in articles
            if isinstance(article, dict)
        ]

        if len(valid_articles) != len(articles):
            app.logger.warning(
                "Skipped invalid entries in the JSON news fallback."
            )

        app.logger.info(
            "Loaded %d news articles from the JSON fallback.",
            len(valid_articles),
        )
        return valid_articles

    except (OSError, json.JSONDecodeError, ValueError):
        app.logger.exception("Unable to load the JSON news fallback.")
        return []


def load_news_from_database():
    """Load news articles strictly from the configured database."""
    articles = NewsArticle.query.order_by(
        NewsArticle.position.asc(), NewsArticle.id.asc()
    ).all()
    return [article.to_dict() for article in articles]


def load_news():
    """Load public news, falling back to JSON when the database fails."""
    try:
        return load_news_from_database()

    except SQLAlchemyError:
        db.session.rollback()
        app.logger.exception(
            "Database news query failed; attempting JSON fallback."
        )
        return load_news_from_json()

def simple_slug(text):
    text = text.lower()
    text = re.sub(r'[^a-z0-9]+', '-', text)
    return text.strip('-')

def sanitize_news_content(content):
    return bleach.clean(
        content,
        tags=[
            "p", "br", "strong", "b", "em", "i", "u",
            "ul", "ol", "li", "h2", "h3", "blockquote", "a",
        ],
        attributes={"a": ["href", "title"]},
        protocols=["http", "https", "mailto"],
        strip=True,
    )


def unique_news_slug(title, exclude_article_id=None):
    base_slug = (simple_slug(title)[:180].rstrip("-") or uuid.uuid4().hex)
    slug = base_slug
    suffix = 2
    existing = NewsArticle.query.filter_by(slug=slug)
    if exclude_article_id:
        existing = existing.filter(NewsArticle.id != exclude_article_id)
    while existing.first():
        slug = f"{base_slug}-{suffix}"
        suffix += 1
        existing = NewsArticle.query.filter_by(slug=slug)
        if exclude_article_id:
            existing = existing.filter(NewsArticle.id != exclude_article_id)
    return slug


def admin_required(view):
    @wraps(view)
    @login_required
    def wrapped_view(*args, **kwargs):
        if current_user.role != "admin":
            abort(403)
        return view(*args, **kwargs)

    return wrapped_view


def save_news_image(upload):
    if not upload or not upload.filename:
        return None

    destination = None
    try:
        with Image.open(upload.stream) as uploaded_image:
            image_format = uploaded_image.format
            if image_format not in {"JPEG", "PNG", "WEBP"}:
                raise ValueError("Unsupported image format")
            uploaded_image.verify()

        upload.stream.seek(0)
        with Image.open(upload.stream) as uploaded_image:
            extension_by_format = {
                "JPEG": ".jpg",
                "PNG": ".png",
                "WEBP": ".webp",
            }
            image_file = f"{uuid.uuid4().hex}{extension_by_format[image_format]}"
            upload_folder = app.config["UPLOAD_FOLDER"]
            os.makedirs(upload_folder, exist_ok=True)
            destination = os.path.join(upload_folder, image_file)
            uploaded_image.save(destination, format=image_format)
            return image_file
    except (
        UnidentifiedImageError,
        Image.DecompressionBombError,
        OSError,
        ValueError,
    ) as error:
        if destination and os.path.exists(destination):
            os.remove(destination)
        raise ValueError(
            "Upload a valid JPEG, PNG, or WEBP image under 5 MiB."
        ) from error


def load_directory_records(filename):
    """Load a JSON directory without changing its source records."""
    path = os.path.join(app.root_path, "data", filename)
    try:
        with open(path, "r", encoding="utf-8") as file:
            records = json.load(file)
    except (OSError, json.JSONDecodeError):
        app.logger.exception("Could not load directory data: %s", filename)
        return []

    return records if isinstance(records, list) else []


def filter_directory_records(records, query, ward_key, selected_ward, selected_status):
    """Filter directory records while retaining their original field values."""
    filtered = []

    for record in records:
        record_ward = str(record.get(ward_key) or "").strip()
        record_status = str(record.get("verification_status") or "").strip()

        if selected_ward and record_ward != selected_ward:
            continue

        if selected_status and record_status != selected_status:
            continue

        searchable_text = " ".join(
            str(value)
            for value in record.values()
            if value is not None
        ).casefold()

        if query and query.casefold() not in searchable_text:
            continue

        filtered.append(record)

    return filtered


def directory_filter_options(records, ward_key):
    """Build filter choices from values actually present in the data."""
    wards = sorted(
        {
            str(record.get(ward_key)).strip()
            for record in records
            if record.get(ward_key)
        },
        key=str.casefold,
    )
    statuses = sorted(
        {
            str(record.get("verification_status")).strip()
            for record in records
            if record.get("verification_status")
        },
        key=str.casefold,
    )
    return wards, statuses


@app.route("/schools")
def schools_directory():
    records = load_directory_records("schools.json")
    query = request.args.get("q", "").strip()
    selected_ward = request.args.get("ward", "").strip()
    selected_status = request.args.get("status", "").strip()
    wards, statuses = directory_filter_options(records, "ward")

    filtered = filter_directory_records(
        records, query, "ward", selected_ward, selected_status
    )

    return render_template(
        "schools.html",
        info=CHAIRMAN_INFO,
        schools=filtered,
        total_count=len(records),
        query=query,
        wards=wards,
        statuses=statuses,
        selected_ward=selected_ward,
        selected_status=selected_status,
    )


@app.route("/health-facilities")
def health_facilities_directory():
    records = load_directory_records("health_facilities.json")
    query = request.args.get("q", "").strip()
    selected_ward = request.args.get("ward", "").strip()
    selected_status = request.args.get("status", "").strip()
    wards, statuses = directory_filter_options(records, "ward_source")

    filtered = filter_directory_records(
        records, query, "ward_source", selected_ward, selected_status
    )

    return render_template(
        "health_facilities.html",
        info=CHAIRMAN_INFO,
        facilities=filtered,
        total_count=len(records),
        query=query,
        wards=wards,
        statuses=statuses,
        selected_ward=selected_ward,
        selected_status=selected_status,
    )


@app.route("/news-images/<path:filename>")
def news_image(filename):
    upload_path = safe_join(app.config["UPLOAD_FOLDER"], filename)
    if upload_path and os.path.isfile(upload_path):
        return send_from_directory(app.config["UPLOAD_FOLDER"], filename)
    image_directory = os.path.join(app.static_folder, "images")
    return send_from_directory(image_directory, filename)


@app.route("/health")
def health_check():
    try:
        db.session.execute(text("SELECT 1"))
    except SQLAlchemyError:
        db.session.rollback()
        app.logger.exception("Database health check failed.")
        return {"status": "unavailable"}, 503
    return {"status": "ok"}, 200


# --- Core Public Routes ---
@app.route("/")
def home():
    news_items = [
        item for item in load_news()
        if item.get("is_published", True)
    ]
    return render_template(
        "index.html",
        info=CHAIRMAN_INFO,
        projects=PROJECTS[:3],
        news=news_items[:3],
    )


@app.route("/about")
def about():
    return render_template("about.html", info=CHAIRMAN_INFO)


@app.route("/departments")
def departments():
    return render_template(
        "departments.html",
        departments=DEPARTMENTS,
        lgea=LGEA_BOARD,
        health_board=HEALTH_BOARD,
    )


@app.route("/projects")
def projects():
    return render_template("projects.html", info=CHAIRMAN_INFO, projects=PROJECTS)


@app.route("/project/<int:project_id>")
def project_detail(project_id):
    project = next((p for p in PROJECTS if p["id"] == project_id), None)
    if not project:
        flash("Project not found.", "warning")
        return redirect(url_for("projects"))
    return render_template("project_detail.html", info=CHAIRMAN_INFO, project=project)


@app.route("/wards")
def wards():
    return render_template("wards.html", info=CHAIRMAN_INFO, wards=WARDS)


@app.route("/administrations")
def administrations():
    return render_template(
        "administrations.html",
        info=CHAIRMAN_INFO,
        administrations=ADMINISTRATIONS,
    )


# --- Dynamic News & Blog Routes ---
# --- Dynamic News & Blog Routes ---
@app.route("/news")
def news_list():
    category = request.args.get("category", "").strip()
    query = request.args.get("q", "").strip().lower()

    all_news = load_news()
    filtered_news = [n for n in all_news if n.get("is_published", True)]

    if category:
        filtered_news = [
            n for n in filtered_news
            if n.get("category", "").lower() == category.lower()
        ]

    if query:
        filtered_news = [
            n for n in filtered_news
            if query in n.get("title", "").lower()
            or query in n.get("content", "").lower()
        ]

    return render_template(
        "news.html",
        info=CHAIRMAN_INFO,
        news=filtered_news,
        active_category=category,
        search_query=query,
    )

@app.route("/news/<slug>")
def news_detail(slug):
    all_news = load_news()
    post = next((n for n in all_news if n.get("slug") == slug and n.get("is_published", True)), None)
    if not post:
        flash("News article not found.", "warning")
        return redirect(url_for("news_list"))

    post["content"] = sanitize_news_content(str(post.get("content") or ""))
    recent_posts = [n for n in all_news if n.get("slug") != slug and n.get("is_published", True)][:3]
    return render_template("news_detail.html", info=CHAIRMAN_INFO, post=post, recent_posts=recent_posts)


# --- Interactive Contact Form ---
@app.route("/contact", methods=["GET", "POST"])
def contact():
    form = ContactForm()
    if form.validate_on_submit():
        submitted_at = datetime.now(timezone.utc)
        message = ContactMessage(
            id=uuid.uuid4().hex,
            name=form.name.data.strip(),
            email=form.email.data.strip(),
            subject=form.subject.data.strip(),
            category=form.category.data,
            message=form.message.data.strip(),
            submitted_at=submitted_at,
            is_read=False,
        )
        db.session.add(message)
        db.session.commit()

        flash(
            "Thank you! Your message has been received successfully. The Agatu Council team will respond shortly.",
            "success",
        )
        return redirect(url_for("contact"))

    return render_template("contact.html", info=CHAIRMAN_INFO, form=form)


# --- Authentication Routes ---
@app.route("/login", methods=["GET", "POST"])
def login():
    if current_user.is_authenticated:
        return redirect(url_for("admin_dashboard"))

    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")

        user_data = AdminUser.query.filter(
            or_(AdminUser.username == username, AdminUser.email == username)
        ).first()

        if user_data and check_password_hash(user_data.password_hash, password):
            user_obj = User(
                {
                    "id": user_data.id,
                    "username": user_data.username,
                    "email": user_data.email,
                    "role": user_data.role,
                    "full_name": user_data.full_name,
                }
            )
            login_user(user_obj)
            flash(f"Welcome back, {user_obj.full_name}!", "success")
            next_page = request.args.get("next", "")
            if (
                next_page.startswith("/")
                and not next_page.startswith("//")
                and "\\" not in next_page
            ):
                return redirect(next_page)
            return redirect(url_for("admin_dashboard"))
        else:
            flash("Invalid username or password. Please try again.", "danger")

    return render_template("login.html", info=CHAIRMAN_INFO)


@app.route("/logout", methods=["POST"])
@login_required
def logout():
    logout_user()
    flash("You have been successfully logged out.", "info")
    return redirect(url_for("home"))


# --- Admin Portal & Dashboard ---
@app.route("/admin")
@admin_required
def admin_dashboard():
    messages = get_contact_messages()
    news_error = False

    try:
        all_news = load_news_from_database()
    except SQLAlchemyError:
        db.session.rollback()
        app.logger.exception(
            "Admin dashboard could not load news from the database."
        )
        all_news = []
        news_error = True

    unread_count = sum(1 for m in messages if not m.get("is_read", False))

    stats = {
        "total_news": "—" if news_error else len(all_news),
        "total_projects": len(PROJECTS),
        "total_wards": len(WARDS),
        "total_messages": len(messages),
        "unread_messages": unread_count,
    }

    return render_template(
        "admin/dashboard.html",
        info=CHAIRMAN_INFO,
        stats=stats,
        recent_messages=messages[:5],
        news=all_news,
        news_error=news_error,
    )


# --- Media Aide: News Creation Route ---
@app.route("/admin/news/new", methods=["GET", "POST"])
@admin_required
def admin_news_create():
    if request.method == "POST":
        title = request.form.get("title", "").strip()
        category = request.form.get("category", "").strip()
        summary = request.form.get("summary", "").strip()
        content = request.form.get("content", "").strip()
        author = request.form.get("author", "Agatu LGA Media Office").strip()

        if not all([title, category, summary, content, author]):
            flash("Please complete all required news fields.", "danger")
            return redirect(url_for("admin_news_create"))
        if len(title) > 250 or len(category) > 120 or len(author) > 160:
            flash(
                "Title, category, or author exceeds the allowed length.",
                "danger",
            )
            return redirect(url_for("admin_news_create"))

        content = sanitize_news_content(content)

        try:
            image_file = save_news_image(request.files.get("image"))
        except ValueError as error:
            flash(str(error), "danger")
            return redirect(url_for("admin_news_create"))
        if not image_file:
            flash("Please select a photo to upload.", "danger")
            return redirect(url_for("admin_news_create"))

        for article in NewsArticle.query.all():
            article.position += 1

        new_post = NewsArticle(
            id=uuid.uuid4().hex,
            position=0,
            slug=unique_news_slug(title),
            title=title,
            category=category,
            summary=summary,
            content=content,
            image_file=image_file,
            additional_images=[image_file],
            author=author,
            created_at=datetime.now(timezone.utc).strftime("%B %d, %Y"),
            is_published=True,
        )
        db.session.add(new_post)
        db.session.commit()

        flash("Chairman activity post published successfully!", "success")
        return redirect(url_for("news_list"))

    return render_template("admin/news_form.html", info=CHAIRMAN_INFO)


@app.route("/admin/news/<article_id>/edit", methods=["GET", "POST"])
@admin_required
def admin_news_edit(article_id):
    article = db.session.get(NewsArticle, article_id)
    if not article:
        abort(404)

    if request.method == "POST":
        title = request.form.get("title", "").strip()
        category = request.form.get("category", "").strip()
        summary = request.form.get("summary", "").strip()
        content = request.form.get("content", "").strip()
        author = request.form.get("author", "").strip()
        if not all([title, category, summary, content, author]):
            flash("Please complete all required news fields.", "danger")
            return redirect(url_for("admin_news_edit", article_id=article.id))
        if len(title) > 250 or len(category) > 120 or len(author) > 160:
            flash(
                "Title, category, or author exceeds the allowed length.",
                "danger",
            )
            return redirect(url_for("admin_news_edit", article_id=article.id))

        try:
            image_file = save_news_image(request.files.get("image"))
        except ValueError as error:
            flash(str(error), "danger")
            return redirect(url_for("admin_news_edit", article_id=article.id))

        title_changed = title != article.title
        article.title = title
        if title_changed:
            article.slug = unique_news_slug(
                title, exclude_article_id=article.id
            )
        article.category = category
        article.summary = summary
        article.content = sanitize_news_content(content)
        article.author = author
        if image_file:
            article.image_file = image_file
            article.additional_images = [image_file]
        db.session.commit()
        flash("News article updated successfully.", "success")
        return redirect(url_for("admin_dashboard"))

    return render_template(
        "admin/news_edit.html",
        info=CHAIRMAN_INFO,
        article=article,
    )


@app.route("/admin/news/<article_id>/publication", methods=["POST"])
@admin_required
def admin_news_toggle_publication(article_id):
    article = db.session.get(NewsArticle, article_id)
    if not article:
        abort(404)
    article.is_published = not article.is_published
    db.session.commit()
    status = "published" if article.is_published else "unpublished"
    flash(f"News article {status}.", "success")
    return redirect(url_for("admin_dashboard"))


@app.route("/admin/messages")
@admin_required
def admin_messages():
    messages = get_contact_messages()
    return render_template(
        "admin/messages.html",
        info=CHAIRMAN_INFO,
        messages=messages,
    )


@app.route("/admin/messages/<message_id>/read", methods=["POST"])
@admin_required
def admin_message_mark_read(message_id):
    message = db.session.get(ContactMessage, message_id)
    if not message:
        abort(404)
    message.is_read = True
    db.session.commit()
    flash("Contact message marked as read.", "success")
    return redirect(url_for("admin_messages"))


if __name__ == "__main__":
    app.run(debug=False)
