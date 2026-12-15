import json
import tempfile
import unittest
from pathlib import Path

from app import app
from models import AdminUser, ContactMessage, NewsArticle, db
from scripts.migrate_json_to_db import load_records, migrate_records


class MigrationTestCase(unittest.TestCase):

    def setUp(self):
        app.config["TESTING"] = True
        app.config["SQLALCHEMY_DATABASE_URI"] = "sqlite://"

        self.temp_dir = tempfile.TemporaryDirectory()
        self.data_dir = Path(self.temp_dir.name)

        with app.app_context():
            db.session.remove()
            db.drop_all()
            db.create_all()

    def tearDown(self):
        with app.app_context():
            db.session.remove()
            db.drop_all()

        self.temp_dir.cleanup()

    def write_json(self, filename, records):
        path = self.data_dir / filename
        path.write_text(
            json.dumps(records),
            encoding="utf-8",
        )

    def sample_user(self):
        return {
            "id": "legacy-admin",
            "username": "legacyadmin",
            "email": "legacy@example.com",
            "password_hash": "existing-password-hash",
            "role": "admin",
            "full_name": "Legacy Administrator",
        }

    def sample_news(self):
        return {
            "id": 101,
            "slug": "legacy-community-project",
            "title": "Community Project Update",
            "category": "Development",
            "summary": "An update on a community project.",
            "content": "Details of the community project.",
            "created_at": "December 10, 2026",
            "author": "Agatu LGA Media Office",
            "image_file": "default_news.jpg",
            "additional_images": [],
            "is_published": False,
        }

    def sample_message(self):
        return {
            "name": "Test Resident",
            "email": "resident@example.com",
            "subject": "Community enquiry",
            "category": "General Inquiry",
            "message": "Please provide information about a community meeting.",
            "submitted_at": "2026-12-10 10:30:00 UTC",
            "is_read": False,
        }

    def test_missing_json_files_are_treated_as_empty(self):
        result = migrate_records(data_dir=self.data_dir)
        self.assertEqual(result, (0, 0, 0))

    def test_imports_users_news_and_messages(self):
        self.write_json("users.json", [self.sample_user()])
        self.write_json("news.json", [self.sample_news()])
        self.write_json("messages.json", [self.sample_message()])

        result = migrate_records(data_dir=self.data_dir)

        self.assertEqual(result, (1, 1, 1))

        with app.app_context():
            user = db.session.get(AdminUser, "legacy-admin")
            article = db.session.get(NewsArticle, "101")
            message = ContactMessage.query.one()

            self.assertIsNotNone(user)
            self.assertEqual(user.password_hash, "existing-password-hash")
            self.assertIsNotNone(article)
            self.assertFalse(article.is_published)
            self.assertEqual(article.slug, "legacy-community-project")
            self.assertEqual(
                message.email,
                "resident@example.com",
            )

    def test_repeated_import_does_not_create_duplicates(self):
        self.write_json("users.json", [self.sample_user()])
        self.write_json("news.json", [self.sample_news()])
        self.write_json("messages.json", [self.sample_message()])

        first_result = migrate_records(data_dir=self.data_dir)
        second_result = migrate_records(data_dir=self.data_dir)

        self.assertEqual(first_result, (1, 1, 1))
        self.assertEqual(second_result, (0, 0, 0))

        with app.app_context():
            self.assertEqual(AdminUser.query.count(), 1)
            self.assertEqual(NewsArticle.query.count(), 1)
            self.assertEqual(ContactMessage.query.count(), 1)

    def test_message_without_id_gets_stable_id(self):
        self.write_json("messages.json", [self.sample_message()])

        first_result = migrate_records(data_dir=self.data_dir)
        second_result = migrate_records(data_dir=self.data_dir)

        self.assertEqual(first_result, (0, 0, 1))
        self.assertEqual(second_result, (0, 0, 0))

        with app.app_context():
            self.assertEqual(ContactMessage.query.count(), 1)

    def test_invalid_timestamp_rolls_back_entire_import(self):
        message = self.sample_message()
        message["submitted_at"] = "not-a-valid-date"

        self.write_json("users.json", [self.sample_user()])
        self.write_json("news.json", [self.sample_news()])
        self.write_json("messages.json", [message])

        with self.assertRaises(ValueError):
            migrate_records(data_dir=self.data_dir)

        with app.app_context():
            self.assertEqual(AdminUser.query.count(), 0)
            self.assertEqual(NewsArticle.query.count(), 0)
            self.assertEqual(ContactMessage.query.count(), 0)

    def test_loader_rejects_non_object_records(self):
        self.write_json("users.json", ["invalid record"])

        with self.assertRaises(ValueError):
            load_records("users.json", self.data_dir)

    def test_loader_rejects_missing_required_fields(self):
        self.write_json("users.json", [{"id": "legacy-admin"}])

        with self.assertRaises(ValueError):
            load_records("users.json", self.data_dir)


    def test_existing_admin_identity_conflict_is_not_overwritten(self):
        with app.app_context():
            db.session.add(
                AdminUser(
                    id="existing-admin",
                    username="legacyadmin",
                    email="existing@example.com",
                    password_hash="existing-hash",
                    role="admin",
                    full_name="Existing Administrator",
                )
            )
            db.session.commit()

        self.write_json("users.json", [self.sample_user()])
        result = migrate_records(data_dir=self.data_dir)

        self.assertEqual(result, (0, 0, 0))

        with app.app_context():
            self.assertEqual(AdminUser.query.count(), 1)
            user = db.session.get(AdminUser, "existing-admin")
            self.assertEqual(user.email, "existing@example.com")
            self.assertEqual(user.password_hash, "existing-hash")

    def test_existing_news_slug_prevents_duplicate_import(self):
        with app.app_context():
            db.session.add(
                NewsArticle(
                    id="existing-article",
                    position=0,
                    slug="legacy-community-project",
                    title="Existing Article",
                    category="Development",
                    summary="Existing summary",
                    content="Existing content",
                    image_file="default_news.jpg",
                    additional_images=[],
                    author="Agatu LGA Media Office",
                    created_at="December 1, 2026",
                    is_published=True,
                )
            )
            db.session.commit()

        self.write_json("news.json", [self.sample_news()])
        result = migrate_records(data_dir=self.data_dir)

        self.assertEqual(result, (0, 0, 0))

        with app.app_context():
            self.assertEqual(NewsArticle.query.count(), 1)
            article = db.session.get(NewsArticle, "existing-article")
            self.assertEqual(article.title, "Existing Article")

    def test_imported_news_preserves_json_order(self):
        first = self.sample_news()
        second = self.sample_news()
        first.update(
            id=201,
            slug="first-legacy-article",
            title="First Legacy Article",
        )
        second.update(
            id=202,
            slug="second-legacy-article",
            title="Second Legacy Article",
        )

        self.write_json("news.json", [first, second])
        result = migrate_records(data_dir=self.data_dir)

        self.assertEqual(result, (0, 2, 0))

        with app.app_context():
            articles = NewsArticle.query.order_by(
                NewsArticle.position.asc()
            ).all()
            self.assertEqual(
                [article.title for article in articles],
                ["First Legacy Article", "Second Legacy Article"],
            )


if __name__ == "__main__":
    unittest.main()
