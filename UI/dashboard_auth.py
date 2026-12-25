"""Dashboard account registration and password authentication."""
import hashlib
import hmac
import os
import re
import uuid
from pathlib import Path

import streamlit as st
from sqlalchemy import create_engine, text
from sqlalchemy.exc import SQLAlchemyError


class RegistrationError(ValueError):
    """A validation message safe to show in the account form."""


@st.cache_resource
def account_engine():
    url = os.getenv("DATABASE_URL") or st.secrets["DATABASE_URL"]
    engine = create_engine(url, pool_pre_ping=True)
    with engine.begin() as conn:
        conn.execute(text("SELECT pg_advisory_xact_lock(70439821)"))
        if conn.scalar(text("SELECT to_regclass('dashboard_users')")) is None:
            conn.exec_driver_sql(Path(__file__).with_name("auth_schema.sql").read_text())
    return engine


def derive(password, salt):
    return hashlib.scrypt(password.encode(), salt=salt, n=32768, r=8, p=1, maxmem=67108864).hex()


def register(conn, name, email, password):
    email = email.strip().lower()
    if not name.strip() or len(name.strip()) > 120:
        raise RegistrationError("Enter a name of up to 120 characters.")
    if len(email) > 254 or not re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", email):
        raise RegistrationError("Enter a valid email address.")
    if not 12 <= len(password) <= 256:
        raise RegistrationError("Use a password between 12 and 256 characters.")
    salt = os.urandom(16)
    conn.execute(text("""
        INSERT INTO dashboard_users (id, name, email, password_hash)
        VALUES (:id, :name, :email, :digest) ON CONFLICT (email) DO NOTHING
    """), dict(id=str(uuid.uuid4()), name=name.strip(), email=email,
               digest=salt.hex() + ":" + derive(password, salt)))


def authenticate(conn, email, password):
    row = conn.execute(text("""
        SELECT id, name, email, password_hash, blocked_until > now() AS blocked
        FROM dashboard_users WHERE email=:email FOR UPDATE
    """), {"email": email.strip().lower()}).mappings().first()
    if len(password) > 256 or (row and row["blocked"]):
        return None
    salt, expected = row["password_hash"].split(":") if row else ("00" * 16, "00" * 64)
    valid = hmac.compare_digest(derive(password, bytes.fromhex(salt)), expected)
    if not row:
        return None
    if not valid:
        conn.execute(text("""
            UPDATE dashboard_users SET failed_attempts=(failed_attempts+1)%5,
                blocked_until=CASE WHEN failed_attempts>=4 THEN now()+interval '5 minutes' END
            WHERE id=:id
        """), {"id": row["id"]})
        return None
    conn.execute(text("UPDATE dashboard_users SET failed_attempts=0, blocked_until=NULL WHERE id=:id"),
                 {"id": row["id"]})
    return {key: str(row[key]) for key in ("id", "name", "email")}


def provision_first_account(conn, name, email, password, code, expected):
    if len(expected) < 32 or not hmac.compare_digest(code.encode(), expected.encode()):
        raise RegistrationError("Invalid setup code.")
    conn.execute(text("LOCK TABLE dashboard_users IN SHARE ROW EXCLUSIVE MODE"))
    if conn.scalar(text("SELECT EXISTS (SELECT 1 FROM dashboard_users)")):
        raise RegistrationError("An analyst account already exists. Sign in instead.")
    register(conn, name, email, password)


def login_page():
    st.title("Risk Netra AI")
    try:
        engine = account_engine()
        with engine.connect() as conn:
            has_accounts = conn.scalar(text("SELECT EXISTS (SELECT 1 FROM dashboard_users)"))
    except (SQLAlchemyError, KeyError, FileNotFoundError, ValueError):
        st.error("Cannot initialize dashboard_users. Check the dashboard database connection and table permissions.")
        return

    mode = "Sign in"
    setup_code = os.getenv("DASHBOARD_SETUP_CODE", "")
    if os.getenv("RISK_NETRA_MODE") == "analyst":
        mode = st.radio("Account access", ["Sign in", "Create account"], horizontal=True)
    elif not has_accounts and len(setup_code) >= 32:
        mode = st.radio("Account access", ["Sign in", "Set up first account"], horizontal=True)
    elif not has_accounts:
        st.info("No analyst account is configured for this dashboard. Contact the dashboard owner.")
        return
    with st.form("login" if mode == "Sign in" else "registration", clear_on_submit=True):
        if mode != "Sign in":
            name = st.text_input("Name")
        if mode == "Set up first account":
            code = st.text_input("Private setup code", type="password")
        email = st.text_input("Email")
        password = st.text_input("Password", type="password")
        if mode != "Sign in":
            st.caption("Use 12 to 256 characters.")
        submitted = st.form_submit_button(mode)
    if not submitted:
        return
    try:
        with engine.begin() as conn:
            if mode == "Set up first account":
                provision_first_account(conn, name, email, password, code, setup_code)
            elif mode == "Create account":
                register(conn, name, email, password)
            else:
                account = authenticate(conn, email, password)
    except RegistrationError as exc:
        st.error(str(exc))
        return
    except (SQLAlchemyError, KeyError, FileNotFoundError, ValueError):
        st.error("Account database unavailable. Check DATABASE_URL and the dashboard_users table permissions.")
        return
    if mode != "Sign in":
        st.success("Sign in with your email and password to continue.")
    elif account:
        st.session_state["account"] = account
        st.rerun()
    else:
        st.error("Sign-in unsuccessful. Check your credentials or try again later.")
