"""Startup seeding: database tables, demo users, planning rules and demo SAP data.

Demo users are seeded only outside production. In production the first administrator can be
bootstrapped from ADMIN_EMAIL and ADMIN_PASSWORD. Synthetic demo orders/records are seeded
in production only when SEED_DEMO_DATA=true; they stay labelled as SAP Demo Mode data.
"""
import logging

from sqlalchemy import select

from . import models
from .config import DEFAULT_SECRET_KEY, settings
from .database import Base, SessionLocal, engine
from .sap.sap_connection import get_sap_status
from .security import hash_password
from .services.planner_service import RULES_KEY, get_rules, seed_demo_orders, seed_demo_records
from .services.planning_engine import merge_rules

DEMO_USERS = [
    ("admin@demo.local", "Demo Admin", "Demo@1234", "admin"),
    ("planner@demo.local", "Demo Planner", "Planner@1234", "planner"),
]

logger = logging.getLogger(__name__)


def seed_all() -> dict:
    if settings.is_production and (not settings.secret_key or settings.secret_key == DEFAULT_SECRET_KEY or len(settings.secret_key) < 32):
        raise RuntimeError("SECRET_KEY must be set to a strong random value of at least 32 characters when APP_ENV=production.")
    settings.ensure_dirs()
    Base.metadata.create_all(bind=engine)
    is_production = settings.is_production
    db = SessionLocal()
    try:
        created_users = 0
        if not is_production:
            for email, name, password, role in DEMO_USERS:
                if not db.scalars(select(models.User).where(models.User.email == email)).first():
                    db.add(models.User(email=email, full_name=name, password_hash=hash_password(password), role=role))
                    created_users += 1
        elif settings.admin_email and settings.admin_password:
            if len(settings.admin_password) < 8:
                raise RuntimeError("ADMIN_PASSWORD must be at least 8 characters long.")
            email = settings.admin_email.strip().lower()
            if not db.scalars(select(models.User).where(models.User.email == email)).first():
                db.add(models.User(email=email, full_name="Administrator", password_hash=hash_password(settings.admin_password), role="admin"))
                created_users += 1
        elif not db.scalars(select(models.User).limit(1)).first():
            logger.warning("APP_ENV=production and no users exist. Set ADMIN_EMAIL and ADMIN_PASSWORD to create the first administrator.")
        db.commit()

        if db.get(models.AppSetting, RULES_KEY) is None:
            db.add(models.AppSetting(key=RULES_KEY, value_json=merge_rules(None), updated_by="system"))
            db.commit()

        seeded = {"orders": 0, "operations": 0, "records": 0}
        should_seed_demo = (not is_production) or settings.seed_demo_data
        if should_seed_demo and settings.sap_mode != "live":
            has_orders = db.scalars(select(models.ProductionOrder).limit(1)).first() is not None
            if not has_orders:
                seeded = seed_demo_orders(db)
                seeded["records"] = seed_demo_records(db)
            # Make sure daily output exists for the dashboard trend; never creates duplicates.
            if not db.scalars(select(models.ProductionRecord).limit(1)).first():
                seeded["records"] = seed_demo_records(db)
        get_sap_status(db)
        return {"created_users": created_users, "seeded": seeded}
    finally:
        db.close()
