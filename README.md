# Agatu Local Government Area Website

A Flask-based website providing information about Agatu Local Government Area (LGA), Benue State, Nigeria. The project brings together local government information, development projects, ward records, administrative directories, and public news in one accessible platform.

## Overview

The Agatu LGA website is designed to make information about the local government and its activities easier to access.

Built with Python and Flask, the website provides public-facing pages for local information and news, alongside administrative functionality for managing news content.

## Features

- **Homepage:** Introduces the local government and highlights selected projects and recent news.
- **About:** Presents information about Agatu LGA and its leadership.
- **Projects:** Displays development projects and available project photographs.
- **News and announcements:** Publishes articles and supporting photographs, including coverage of the SEMA-led flood assessment visit.
- **News administration:** Provides an interface for creating news articles and uploading images.
- **News management:** Allows administrators to edit articles and publish or unpublish them.
- **Contact message inbox:** Allows authenticated administrators to review contact form submissions.
- **Ward directory:** Lists the ten wards and available polling-unit records.
- **Administration directory:** Presents available information about local government administrations.
- **Departments:** Organises information about local government departments.
- **Contact page:** Provides a public enquiry form interface.
- **Security controls:** Includes environment-based secret-key configuration, CSRF protection, administrative authentication, and image-upload validation.

> **Data accuracy:** Ward, polling-unit, and settlement information should be checked against authoritative sources. Information awaiting confirmation must not be presented as officially verified.

## Technology Stack

| Technology | Purpose |
|---|---|
| Python 3.12 | Application programming language |
| Flask | Web application framework |
| HTML and CSS | Page structure and styling |
| Bootstrap 5 | Responsive interface |
| Flask-Login | User authentication |
| Flask-WTF | Form handling and CSRF protection |
| Flask-SQLAlchemy and Flask-Migrate | Database models and schema migrations |
| PostgreSQL / SQLite | Persistent production data / local development database |
| Bleach | HTML sanitisation |
| Pillow | Image processing and validation |
| JSON | Source format for initial data import and public directory records |
| Gunicorn | Production WSGI server |

## Project Structure

```text
agatu_website/
├── app.py
├── models.py
├── migrations/
├── scripts/
│   └── migrate_json_to_db.py
├── data/
│   ├── news.json
│   ├── wards.py
│   └── settlement_research.py
├── static/
│   └── images/
├── templates/
│   ├── base.html
│   ├── index.html
│   ├── news.html
│   ├── news_detail.html
│   ├── news_list.html
│   └── admin/
├── tests/
│   └── test_routes.py
├── requirements.txt
├── .gitignore
└── README.md
```

This is a simplified overview. Other templates and files may be present in the repository.

## Requirements

- Python 3.12 or a compatible Python version
- Git
- `pip`
- A terminal on Linux, macOS, or a compatible development environment

## Local Installation

### 1. Get the project

If you already have the repository on your computer, open its directory:

```bash
cd ~/agatu_website
```

If you are setting it up on another computer, clone it using the repository's actual GitHub URL, then enter the cloned directory.

### 2. Create a virtual environment

```bash
python3 -m venv venv
source venv/bin/activate
```

### 3. Install dependencies

```bash
python3 -m pip install --upgrade pip
python3 -m pip install -r requirements.txt
```

### 4. Configure the secret key

The application requires the `FLASK_SECRET_KEY` environment variable.

For local development, generate a key with:

```bash
export FLASK_SECRET_KEY="$(python3 -c 'import secrets; print(secrets.token_hex(32))')"
```

This key remains available in the current terminal session. If you open a new terminal, configure it again.

For production, set a strong, persistent secret through your hosting provider's environment settings. Never commit secret keys or private environment files to Git.

### 5. Create the database schema and import existing records

The local development default is SQLite. Apply the schema and import the existing users and news:

```bash
flask --app app db upgrade
python3 -m scripts.migrate_json_to_db
```

The import is safe to rerun; records already present in the database are skipped.

### 6. Create an admin account

Create an admin directly in the configured database:

```bash
python3 -m scripts.create_admin \
  --username admin \
  --email admin@example.com \
  --full-name "Agatu LGA Administrator"
```

Enter and confirm a password of at least 12 characters when prompted. The password itself is never printed or stored in plaintext.

### 7. Run the application

```bash
python3 app.py
```

Open the local address shown in your terminal. By default, Flask commonly uses:

`http://127.0.0.1:5000`

Stop the development server with `Ctrl+C`.

**Important:** Flask's built-in development server is for local development, not production hosting.

## Render Deployment

1. Create a Render PostgreSQL database and connect it to the web service using its internal connection URL in the `DATABASE_URL` environment variable.
2. Set `FLASK_SECRET_KEY` to a generated, persistent secret and set `REQUIRE_PERSISTENT_STORAGE=true` to prevent accidental fallback to local SQLite or non-persistent uploads.
3. Add a persistent disk to the web service, mounted at `/var/data`, and set `UPLOAD_FOLDER` to `/var/data/news-images`.
4. Configure the pre-deploy command as `flask --app app db upgrade && python -m scripts.migrate_json_to_db`. The JSON import is idempotent.
5. Keep the start command as the Gunicorn command in `Procfile`.
6. Set `SESSION_COOKIE_SECURE=true` so authentication cookies are sent only over HTTPS.
7. Set the Render health check path to `/health`.

The original news photographs remain in `static/images`; new uploaded photographs are stored on the persistent disk and served by the application.
Before retiring an existing Render instance, export any live `news.json`, `users.json`, `messages.json`, and uploaded images that are not present in this repository. The import command reads files from the deployed repository only; it cannot retrieve data from the old instance automatically.

## Main Routes

| Route | Purpose |
|---|---|
| `/` | Homepage |
| `/about` | About the local government |
| `/projects` | Development projects |
| `/wards` | Ward directory |
| `/administrations` | Administration records |
| `/departments` | Department information |
| `/contact` | Contact form |
| `/news` | News articles |

Individual news and project pages may be available through their detail routes.

## Testing

Activate the virtual environment and configure `FLASK_SECRET_KEY` before running the tests.

Run the route tests:

```bash
python3 -m unittest discover -s tests -v
```

Check Python syntax:

```bash
python3 -m compileall -q app.py models.py data scripts tests
```

Validate the news JSON file:

```bash
python3 -m json.tool data/news.json > /dev/null
```

Check unstaged changes for whitespace errors:

```bash
git diff --check
```

To check staged changes instead, run:

```bash
git diff --cached --check
```

## Security and Data Handling

The application includes several security-related measures:

- Secret-key configuration through an environment variable.
- CSRF protection for supported form submissions.
- Authentication for protected administrative functionality.
- Image-upload size and file validation.
- Generated filenames for uploaded images.
- Database transactions and schema migrations for news, users, and contact messages.

These controls should be tested as the application evolves. In particular, authentication, permissions, upload handling, and error responses should be covered by automated tests.

PostgreSQL stores administrator accounts, news articles, and contact messages in production. SQLite is used by default for local development. Ward, school, health-facility, and other reference directories remain JSON-backed.

## Known Limitations

- **Contact messages:** Valid submissions are stored in the configured database and can be reviewed from the admin dashboard. They are not emailed.
- **Public records:** Ward, polling-unit, settlement, and administration records should be checked against reliable sources and labelled appropriately when verification is incomplete.
- **Automated testing:** The suite covers public routes, directory filtering, contact submissions, CSRF, admin authorization, news publishing/editing/visibility, upload validation, and sanitization. Production-provider failure modes still need deployment-level testing.
- **Production storage:** Contact messages and news articles use PostgreSQL. Uploaded images require a mounted persistent disk on Render; configure backups for both the database and disk.
- **Production readiness:** Persistent secret management, file permissions, backups, monitoring, and secure transport must be reviewed for the chosen hosting environment.

## Development Guidelines

When making changes:

1. Inspect the existing implementation before editing.
2. Keep changes focused and preserve working functionality.
3. Run the relevant tests and validation commands.
4. Review the Git diff before committing.
5. Never commit secrets, private user data, or local backup files.
6. Clearly identify public information that has not been officially verified.

## Maintainer

**Antenyi Joseph Ochohepo**

- GitHub: [antenyijoseph20-glitch](https://github.com/antenyijoseph20-glitch)
- Portfolio: [Software development portfolio](https://antenyijoseph20-glitch.github.io/portfolio/)

## Licence

No licence has currently been specified. Until a licence is added to the repository, reuse and redistribution are subject to applicable copyright law.
