import tempfile
from pathlib import Path
import pytest

from app import create_app
from app.extensions import db


@pytest.fixture()
def app(tmp_path):
    application = create_app("testing")
    application.config.update(
        TEMP_STORAGE_DIR=str(tmp_path / "temp_storage"),
        CLEANUP_ON_DELIVERY=True,
    )
    Path(application.config["TEMP_STORAGE_DIR"]).mkdir(parents=True, exist_ok=True)

    with application.app_context():
        db.create_all()
        yield application
        db.session.remove()
        db.drop_all()


@pytest.fixture()
def client(app):
    return app.test_client()
