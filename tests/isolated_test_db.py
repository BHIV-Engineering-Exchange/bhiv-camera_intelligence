"""
Isolated PostgreSQL Test Database Harness
Guarantees automated test suites NEVER connect to or delete records from the
development/production database configured in server/.env.
"""

import os
import sys
from pathlib import Path

from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session, sessionmaker

SERVER_ROOT = Path(__file__).resolve().parents[1] / "server"
if str(SERVER_ROOT) not in sys.path:
    sys.path.insert(0, str(SERVER_ROOT))

from app.core.config import settings
from app.core.security import get_password_hash
from app.database.session import Base, get_db
import app.models  # noqa: F401 - register all SQLAlchemy models on Base.metadata
from app.models.employee import Employee
from app.models.employee_face_embedding import EmployeeFaceEmbedding
from app.models.location import Location
from app.models.user import User, user_locations

DEV_DB_URL = make_url(settings.DATABASE_URL)
DEV_DB_NAME = DEV_DB_URL.database or ""

_override_url_str = os.getenv("TEST_DATABASE_URL")
if _override_url_str:
    TEST_DB_URL = make_url(_override_url_str)
else:
    TEST_DB_URL = DEV_DB_URL.set(database=f"{DEV_DB_NAME}_test")

TEST_DB_NAME = TEST_DB_URL.database or ""

if not TEST_DB_NAME or TEST_DB_NAME == DEV_DB_NAME:
    raise RuntimeError(
        f"Refusing to run isolated tests: test database '{TEST_DB_NAME}' "
        f"must be distinct from development database '{DEV_DB_NAME}'."
    )

test_engine = create_engine(TEST_DB_URL, pool_pre_ping=True)
TestSessionLocal = sessionmaker(
    bind=test_engine,
    autoflush=False,
    autocommit=False,
)

_SCHEMA_READY = False


def ensure_isolated_test_database() -> None:
    """Create the isolated test PostgreSQL database and schema if not present."""
    global _SCHEMA_READY
    if _SCHEMA_READY:
        return

    admin_url = TEST_DB_URL.set(database="postgres")
    admin_engine = create_engine(admin_url, isolation_level="AUTOCOMMIT")
    try:
        with admin_engine.connect() as conn:
            exists = conn.execute(
                text("SELECT 1 FROM pg_database WHERE datname = :dbname"),
                {"dbname": TEST_DB_NAME},
            ).scalar()
            if not exists:
                safe_ident = TEST_DB_NAME.replace('"', '""')
                conn.execute(text(f'CREATE DATABASE "{safe_ident}"'))
    finally:
        admin_engine.dispose()

    Base.metadata.create_all(bind=test_engine)
    _SCHEMA_READY = True


def get_isolated_test_session() -> Session:
    """Create an isolated SQLAlchemy session bound strictly to the test database."""
    ensure_isolated_test_database()
    db = TestSessionLocal()
    assert_isolated_session(db)
    return db


def assert_isolated_session(db: Session) -> None:
    """Fail fast if a session is connected to the development database."""
    bind = db.get_bind()
    db_name = getattr(getattr(bind, "url", None), "database", None)
    if not db_name or db_name == DEV_DB_NAME or db_name != TEST_DB_NAME:
        raise RuntimeError(
            f"Safety guard triggered: session database '{db_name}' is not "
            f"isolated test database '{TEST_DB_NAME}' (dev='{DEV_DB_NAME}')."
        )


def ensure_test_super_admin(
    db: Session,
    email: str = "admin@cameraintelligence.com",
) -> User:
    """Ensure a super_admin fixture exists in the isolated test database."""
    assert_isolated_session(db)
    user = db.query(User).filter(User.email == email).first()
    if user is None:
        user = User(
            email=email,
            full_name="Test Super Admin",
            password_hash=get_password_hash("TestSuperAdmin2026!"),
            system_role="super_admin",
            is_active=True,
        )
        db.add(user)
        db.commit()
        db.refresh(user)
    return user


def override_app_db(fastapi_app) -> None:
    """Route FastAPI get_db() dependencies to the isolated test database."""
    ensure_isolated_test_database()

    def _get_test_db():
        db = TestSessionLocal()
        try:
            assert_isolated_session(db)
            yield db
        except Exception:
            db.rollback()
            raise
        finally:
            db.close()

    fastapi_app.dependency_overrides[get_db] = _get_test_db


def restore_app_db(fastapi_app) -> None:
    """Remove isolated test database dependency override."""
    fastapi_app.dependency_overrides.pop(get_db, None)


def cleanup_test_face_enrollment_records(
    db: Session,
    *,
    employee_ids: list[int] | None = None,
    user_ids: list[int] | None = None,
    location_ids: list[int] | None = None,
) -> None:
    """
    Safely delete ONLY test-owned face-enrollment records in reverse dependency order.
    Never performs unfiltered table-wide DELETE operations.
    """
    assert_isolated_session(db)

    if employee_ids:
        db.query(EmployeeFaceEmbedding).filter(
            EmployeeFaceEmbedding.employee_id.in_(employee_ids)
        ).delete(synchronize_session=False)
        db.query(Employee).filter(Employee.id.in_(employee_ids)).delete(
            synchronize_session=False
        )

    if user_ids:
        db.execute(user_locations.delete().where(user_locations.c.user_id.in_(user_ids)))
        db.query(User).filter(User.id.in_(user_ids)).delete(synchronize_session=False)

    if location_ids:
        db.query(Location).filter(Location.id.in_(location_ids)).delete(
            synchronize_session=False
        )

    db.commit()

