"""Shared extension singletons: SQLAlchemy engine/session, login manager, CSRF."""
from sqlalchemy import create_engine
from sqlalchemy.orm import DeclarativeBase, scoped_session, sessionmaker
from flask_login import LoginManager
from flask_wtf import CSRFProtect


class Base(DeclarativeBase):
    """Declarative base for all models."""
    pass


# Initialised in app.create_app() via init_engine()
engine = None
SessionFactory = sessionmaker()
db_session = scoped_session(SessionFactory)

login_manager = LoginManager()
csrf = CSRFProtect()


def init_engine(uri, engine_options):
    """Create the engine and bind the scoped session to it."""
    global engine
    engine = create_engine(uri, **engine_options)
    SessionFactory.configure(bind=engine)
    return engine
