from pathlib import Path
from secrets import token_hex

from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from flask_migrate import Migrate, stamp, upgrade
from sqlalchemy import inspect

from flask import Flask, abort, request, session
from flask_wtf.csrf import CSRFProtect

from models import db
from routes import web
from seed import seed_reference_data


def create_app(config=None):
    application = Flask(__name__)
    database_path = Path(application.root_path) / "database" / "career_gps.db"
    application.config.from_mapping(
        SECRET_KEY=token_hex(32),
        SQLALCHEMY_DATABASE_URI=f"sqlite:///{database_path.as_posix()}",
        MAX_CONTENT_LENGTH=5 * 1024 * 1024,
        SESSION_COOKIE_SAMESITE="Lax",
        DEMO_ENABLED=False,
    )
    application.config.from_prefixed_env(prefix="CAREER_GPS")
    if config:
        application.config.update(config)
    db.init_app(application)
    Migrate(application, db, directory=str(Path(application.root_path) / "migrations"))
    CSRFProtect(application)
    application.register_blueprint(web)

    @application.before_request
    def block_legacy_uploads():
        if request.endpoint == "static":
            filename = request.view_args["filename"]
            if filename not in {"css/style.css", "js/main.js"}:
                abort(404)

    @application.after_request
    def protect_candidate_pages(response):
        response.headers["X-Content-Type-Options"] = "nosniff"
        if session or request.endpoint != "static":
            response.headers["Cache-Control"] = "no-store"
        return response

    @application.cli.command("init-db")
    def init_db_command():
        initialize_database()
        print("Career GPS database initialized.")

    return application


def initialize_database():
    with db.engine.connect() as connection:
        tables = inspect(connection).get_table_names()
        adopt_existing = tables and "alembic_version" not in tables
        if adopt_existing:
            context = MigrationContext.configure(connection)
            if compare_metadata(context, db.metadata):
                raise RuntimeError("Existing schema differs from the baseline. Back up and migrate it before starting.")
    if adopt_existing:
        stamp(revision="career_gps_baseline")
    upgrade()
    seed_reference_data()


app = create_app()


if __name__ == "__main__":
    with app.app_context():
        initialize_database()
    app.run(host="127.0.0.1", port=5000)
