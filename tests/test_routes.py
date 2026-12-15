import contextlib
import io
import os
import sys
import tempfile
import unittest
from io import BytesIO
from datetime import datetime, timezone
from unittest.mock import patch

from app import User, app, login_manager
from models import AdminUser, ContactMessage, NewsArticle, db
from PIL import Image
from scripts import create_admin
from werkzeug.security import check_password_hash, generate_password_hash

class AgatuWebsiteTestCase(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        app.config["SQLALCHEMY_DATABASE_URI"] = "sqlite://"
        with app.app_context():
            db.create_all()

    def setUp(self):
        """Set up test client and set application to testing mode."""
        app.config['TESTING'] = True
        app.config['WTF_CSRF_ENABLED'] = False
        with app.app_context():
            db.session.remove()
            db.drop_all()
            db.create_all()
        self.client = app.test_client()

    def test_home_route(self):
        response = self.client.get('/')
        self.assertEqual(response.status_code, 200)

    def test_health_check_confirms_database_is_available(self):
        response = self.client.get("/health")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json, {"status": "ok"})

    def test_about_route(self):
        response = self.client.get('/about')
        self.assertEqual(response.status_code, 200)

    def test_administrations_route(self):
        response = self.client.get('/administrations')
        self.assertEqual(response.status_code, 200)

    def test_wards_route(self):
        response = self.client.get('/wards')
        self.assertEqual(response.status_code, 200)

    def test_projects_route(self):
        response = self.client.get('/projects')
        self.assertEqual(response.status_code, 200)

    def test_contact_route(self):
        response = self.client.get('/contact')
        self.assertEqual(response.status_code, 200)
        self.assertIn(b'name="email"', response.data)
        self.assertIn(b'name="subject"', response.data)
        self.assertIn(b'name="category"', response.data)

    def test_contact_form_saves_valid_submission(self):
        response = self.client.post(
            "/contact",
            data={
                "name": "Ada Agatu",
                "email": "ada@example.com",
                "subject": "Community meeting",
                "category": "General Inquiry",
                "message": "Please share details of the next community meeting.",
            },
        )
        self.assertEqual(response.status_code, 302)
        with app.app_context():
            messages = ContactMessage.query.all()
        self.assertEqual(len(messages), 1)
        self.assertEqual(messages[0].email, "ada@example.com")
        self.assertEqual(messages[0].subject, "Community meeting")

    def test_contact_form_rejects_invalid_submission(self):
        response = self.client.post(
            "/contact",
            data={
                "name": "Ada",
                "email": "not-an-email",
                "subject": "",
                "category": "General Inquiry",
                "message": "Short",
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertIn(b"Please enter a valid email address.", response.data)
        self.assertIn(b"Please enter a subject.", response.data)

    def test_contact_rejects_missing_csrf_token(self):
        csrf_enabled = app.config["WTF_CSRF_ENABLED"]
        app.config["WTF_CSRF_ENABLED"] = True
        try:
            response = self.client.post("/contact", data={"name": "Ada"})
        finally:
            app.config["WTF_CSRF_ENABLED"] = csrf_enabled

        self.assertEqual(response.status_code, 400)

    def test_admin_can_view_contact_messages(self):
        admin = User(
            {
                "id": "test-admin",
                "username": "admin",
                "email": "admin@example.com",
                "role": "admin",
                "full_name": "Test Admin",
            }
        )
        with patch.object(login_manager, "_user_callback", return_value=admin):
            with patch(
                "app.get_contact_messages",
                return_value=[
                    {
                        "name": "Ada Agatu",
                        "email": "ada@example.com",
                        "subject": "Community meeting",
                        "category": "General Inquiry",
                        "message": "Please share details of the next community meeting.",
                        "submitted_at": "2026-01-02 03:04:05 UTC",
                    }
                ],
            ):
                with self.client.session_transaction() as session:
                    session["_user_id"] = "test-admin"
                    session["_fresh"] = True
                response = self.client.get("/admin/messages")

        self.assertEqual(response.status_code, 200)
        self.assertIn(b"Community meeting", response.data)
        self.assertIn(b"ada@example.com", response.data)

    def test_admin_can_mark_contact_message_read(self):
        admin = User(
            {
                "id": "test-admin",
                "username": "admin",
                "email": "admin@example.com",
                "role": "admin",
                "full_name": "Test Admin",
            }
        )
        with app.app_context():
            db.session.add(
                ContactMessage(
                    id="message-1",
                    name="Ada Agatu",
                    email="ada@example.com",
                    subject="Community meeting",
                    category="General Inquiry",
                    message="Please share the meeting details.",
                    submitted_at=datetime(2026, 1, 2, tzinfo=timezone.utc),
                    is_read=False,
                )
            )
            db.session.commit()

        with patch.object(login_manager, "_user_callback", return_value=admin):
            with self.client.session_transaction() as session:
                session["_user_id"] = "test-admin"
                session["_fresh"] = True
            response = self.client.post("/admin/messages/message-1/read")

        self.assertEqual(response.status_code, 302)
        with app.app_context():
            message = db.session.get(ContactMessage, "message-1")
        self.assertTrue(message.is_read)

    def test_admin_can_open_news_form_with_csrf_token(self):
        admin = User(
            {
                "id": "test-admin",
                "username": "admin",
                "email": "admin@example.com",
                "role": "admin",
                "full_name": "Test Admin",
            }
        )
        with patch.object(login_manager, "_user_callback", return_value=admin):
            with self.client.session_transaction() as session:
                session["_user_id"] = "test-admin"
                session["_fresh"] = True
            response = self.client.get("/admin/news/new")

        self.assertEqual(response.status_code, 200)
        self.assertIn(b'name="csrf_token"', response.data)

    def test_admin_can_publish_news_and_persist_its_image(self):
        admin = User(
            {
                "id": "test-admin",
                "username": "admin",
                "email": "admin@example.com",
                "role": "admin",
                "full_name": "Test Admin",
            }
        )
        image_buffer = BytesIO()
        Image.new("RGB", (4, 4), color="green").save(image_buffer, format="JPEG")
        image_buffer.seek(0)
        upload_folder = app.config["UPLOAD_FOLDER"]

        with tempfile.TemporaryDirectory() as temp_dir:
            app.config["UPLOAD_FOLDER"] = temp_dir
            with patch.object(login_manager, "_user_callback", return_value=admin):
                with self.client.session_transaction() as session:
                    session["_user_id"] = "test-admin"
                    session["_fresh"] = True
                try:
                    response = self.client.post(
                        "/admin/news/new",
                        data={
                            "title": "Community Health Update",
                            "category": "Executive Brief",
                            "summary": "A health update for Agatu residents.",
                            "content": "<p>Community update</p><script>bad()</script>",
                            "author": "Agatu LGA",
                            "image": (image_buffer, "activity.jpg"),
                        },
                        content_type="multipart/form-data",
                    )
                finally:
                    app.config["UPLOAD_FOLDER"] = upload_folder
            with app.app_context():
                article = NewsArticle.query.one()
                saved_image = os.path.isfile(
                    os.path.join(temp_dir, article.image_file)
                )
                article_slug = article.slug
                article_content = article.content

        self.assertEqual(response.status_code, 302)
        self.assertEqual(article_slug, "community-health-update")
        self.assertEqual(article_content, "<p>Community update</p>bad()")
        self.assertTrue(saved_image)

    def test_admin_can_edit_news_article(self):
        admin = User(
            {
                "id": "test-admin",
                "username": "admin",
                "email": "admin@example.com",
                "role": "admin",
                "full_name": "Test Admin",
            }
        )
        with app.app_context():
            db.session.add(
                NewsArticle(
                    id="article-1",
                    position=0,
                    slug="old-headline",
                    title="Old headline",
                    category="Executive Brief",
                    summary="Old summary",
                    content="<p>Old content</p>",
                    image_file="default_news.jpg",
                    additional_images=[],
                    author="Agatu LGA",
                    created_at="January 02, 2026",
                    is_published=True,
                )
            )
            db.session.commit()

        with patch.object(login_manager, "_user_callback", return_value=admin):
            with self.client.session_transaction() as session:
                session["_user_id"] = "test-admin"
                session["_fresh"] = True
            response = self.client.post(
                "/admin/news/article-1/edit",
                data={
                    "title": "Updated headline",
                    "category": "Executive Brief",
                    "summary": "Updated summary",
                    "content": "<p>Updated content</p><script>bad()</script>",
                    "author": "Agatu LGA",
                },
            )

        self.assertEqual(response.status_code, 302)
        with app.app_context():
            article = db.session.get(NewsArticle, "article-1")
        self.assertEqual(article.title, "Updated headline")
        self.assertEqual(article.slug, "updated-headline")
        self.assertEqual(article.content, "<p>Updated content</p>bad()")

    def test_admin_can_unpublish_news_article(self):
        admin = User(
            {
                "id": "test-admin",
                "username": "admin",
                "email": "admin@example.com",
                "role": "admin",
                "full_name": "Test Admin",
            }
        )
        with app.app_context():
            db.session.add(
                NewsArticle(
                    id="article-1",
                    position=0,
                    slug="news-to-unpublish",
                    title="News to unpublish",
                    category="Executive Brief",
                    summary="Summary",
                    content="<p>Content</p>",
                    image_file="default_news.jpg",
                    additional_images=[],
                    author="Agatu LGA",
                    created_at="January 02, 2026",
                    is_published=True,
                )
            )
            db.session.commit()

        with patch.object(login_manager, "_user_callback", return_value=admin):
            with self.client.session_transaction() as session:
                session["_user_id"] = "test-admin"
                session["_fresh"] = True
            response = self.client.post(
                "/admin/news/article-1/publication"
            )

        self.assertEqual(response.status_code, 302)
        self.assertNotIn(b"News to unpublish", self.client.get("/news").data)
        with app.app_context():
            article = db.session.get(NewsArticle, "article-1")
        self.assertFalse(article.is_published)

    def test_non_admin_cannot_access_admin_routes(self):
        viewer = User(
            {
                "id": "viewer",
                "username": "viewer",
                "email": "viewer@example.com",
                "role": "viewer",
                "full_name": "Test Viewer",
            }
        )
        with patch.object(login_manager, "_user_callback", return_value=viewer):
            with self.client.session_transaction() as session:
                session["_user_id"] = "viewer"
                session["_fresh"] = True
            response = self.client.get("/admin")

        self.assertEqual(response.status_code, 403)
        self.assertIn(b"Access denied", response.data)

    def test_news_creation_rejects_invalid_image(self):
        admin = User(
            {
                "id": "test-admin",
                "username": "admin",
                "email": "admin@example.com",
                "role": "admin",
                "full_name": "Test Admin",
            }
        )
        with patch.object(login_manager, "_user_callback", return_value=admin):
            with self.client.session_transaction() as session:
                session["_user_id"] = "test-admin"
                session["_fresh"] = True
            response = self.client.post(
                "/admin/news/new",
                data={
                    "title": "Invalid Image Test",
                    "category": "Executive Brief",
                    "summary": "A test summary.",
                    "content": "Test content.",
                    "author": "Agatu LGA",
                    "image": (BytesIO(b"not an image"), "invalid.jpg"),
                },
                content_type="multipart/form-data",
            )

        self.assertEqual(response.status_code, 302)
        with app.app_context():
            self.assertEqual(
                NewsArticle.query.filter_by(title="Invalid Image Test").count(),
                0,
            )

    def test_public_news_uses_json_fallback_when_news_table_is_missing(self):
        with app.app_context():
            NewsArticle.__table__.drop(db.engine)

        try:
            home_response = self.client.get("/")
            news_response = self.client.get("/news")
        finally:
            with app.app_context():
                db.session.remove()
                NewsArticle.__table__.create(db.engine)

        self.assertEqual(home_response.status_code, 200)
        self.assertEqual(news_response.status_code, 200)

        news_page = news_response.get_data(as_text=True)

        self.assertIn(
            "Agatu Chairman Leads Delegation to Commiserate with NSCDC",
            news_page,
        )
        self.assertNotIn(
            "Benue Government and CRS Launch RAPID Humanitarian Project",
            news_page,
        )

    def test_empty_database_does_not_restore_old_json_news(self):
        response = self.client.get("/news")

        self.assertEqual(response.status_code, 200)
        self.assertNotIn(
            b"Agatu Chairman Leads Delegation to Commiserate with NSCDC",
            response.data,
        )

    def test_news_detail_sanitizes_legacy_content(self):
        with patch(
            "app.load_news",
            return_value=[
                {
                    "slug": "safe-news",
                    "title": "Safe news",
                    "content": '<p>Welcome</p><script>alert("bad")</script>',
                    "created_at": "January 02, 2026",
                    "author": "Agatu LGA",
                    "category": "News",
                    "image_file": "default_news.jpg",
                    "is_published": True,
                }
            ],
        ):
            response = self.client.get("/news/safe-news")

        self.assertEqual(response.status_code, 200)
        self.assertIn(b"<p>Welcome</p>", response.data)
        self.assertNotIn(b"<script>", response.data)

    def test_news_image_uses_configured_upload_storage(self):
        upload_folder = app.config["UPLOAD_FOLDER"]
        with tempfile.TemporaryDirectory() as temp_dir:
            app.config["UPLOAD_FOLDER"] = temp_dir
            image_path = os.path.join(temp_dir, "uploaded.jpg")
            with open(image_path, "wb") as image_file:
                image_file.write(b"test image bytes")
            try:
                response = self.client.get("/news-images/uploaded.jpg")
                response_data = response.get_data()
                response.close()
            finally:
                app.config["UPLOAD_FOLDER"] = upload_folder

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response_data, b"test image bytes")

    def test_admin_creation_stores_only_a_password_hash(self):
        password = "test-password-long-enough"
        output = io.StringIO()
        arguments = [
            "create_admin.py",
            "--username",
            "new-admin",
            "--email",
            "new-admin@example.com",
            "--full-name",
            "New Admin",
        ]
        with patch.object(sys, "argv", arguments):
            with patch.object(
                create_admin, "getpass", side_effect=[password, password]
            ):
                with contextlib.redirect_stdout(output):
                    create_admin.main()

        with app.app_context():
            user = AdminUser.query.filter_by(username="new-admin").one()
        self.assertNotEqual(user.password_hash, password)
        self.assertTrue(check_password_hash(user.password_hash, password))
        self.assertNotIn(password, output.getvalue())

    def test_logout_requires_post(self):
        response = self.client.get("/logout")
        self.assertEqual(response.status_code, 405)

    def test_login_preserves_password_whitespace_and_rejects_external_next(self):
        password = "  correct horse battery  "
        with app.app_context():
            db.session.add(
                AdminUser(
                    id="test-user",
                    username="admin",
                    email="admin@example.com",
                    password_hash=generate_password_hash(password),
                    role="admin",
                    full_name="Test Admin",
                )
            )
            db.session.commit()

        response = self.client.post(
            "/login",
            query_string={"next": "https://evil.example/"},
            data={"username": "admin", "password": password},
        )

        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.headers["Location"], "/admin")

    def test_departments_route(self):
        response = self.client.get('/departments')
        self.assertEqual(response.status_code, 200)
        self.assertIn(b'Secretariat Administrative Departments', response.data)
        self.assertIn(b'Local Government Education Authority', response.data)

    def test_404_page(self):
        response = self.client.get('/non-existent-route-12345')
        self.assertEqual(response.status_code, 404)
        self.assertIn(b"Page not found", response.data)

    def test_large_request_shows_upload_error_page(self):
        max_content_length = app.config["MAX_CONTENT_LENGTH"]
        app.config["MAX_CONTENT_LENGTH"] = 1
        try:
            response = self.client.post("/contact", data={"message": "too large"})
        finally:
            app.config["MAX_CONTENT_LENGTH"] = max_content_length

        self.assertEqual(response.status_code, 413)
        self.assertIn(b"Upload too large", response.data)


    def test_admin_dashboard_does_not_use_json_news_fallback(self):
        admin = User(
            {
                "id": "test-admin",
                "username": "admin",
                "email": "admin@example.com",
                "role": "admin",
                "full_name": "Test Admin",
            }
        )

        with app.app_context():
            NewsArticle.__table__.drop(db.engine)

        try:
            with patch.object(
                login_manager, "_user_callback", return_value=admin
            ):
                with self.client.session_transaction() as session:
                    session["_user_id"] = "test-admin"
                    session["_fresh"] = True

                response = self.client.get("/admin")

            self.assertEqual(response.status_code, 200)
            self.assertIn(
                b"News data temporarily unavailable",
                response.data,
            )
            self.assertNotIn(
                b"Benue Government and CRS Launch RAPID Humanitarian Project",
                response.data,
            )

        finally:
            with app.app_context():
                db.session.remove()
                NewsArticle.__table__.create(db.engine, checkfirst=True)


if __name__ == '__main__':
    unittest.main()
