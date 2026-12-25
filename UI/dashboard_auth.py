"""Dashboard account registration and password authentication."""
import hashlib
import hmac
import os
import re
import uuid
from pathlib import Path

import streamlit as st
from sqlalchemy import create_engine, text


@st.cache_resource
def account_engine():
    engine = create_engine(os.getenv("DATABASE_URL") or st.secrets["DATABASE_URL"], pool_pre_ping=True)
    with engine.begin() as conn:
        conn.execute(text("SELECT pg_advisory_xact_lock(70439821)"))
        conn.exec_driver_sql(Path(__file__).with_name("auth_schema.sql").read_text())
    return engine


def derive(password, salt):
    return hashlib.scrypt(password.encode(), salt=salt, n=32768, r=8, p=1, maxmem=67108864).hex()


def register(conn, name, email, password):
    email = email.strip().lower()
    if not name.strip() or len(name.strip()) > 120:
        raise ValueError("Enter a name of up to 120 characters.")
    if len(email) > 254 or not re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", email):
        raise ValueError("Enter a valid email address.")
    if not 12 <= len(password) <= 256:
        raise ValueError("Use a password between 12 and 256 characters.")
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


def login_page():
    st.title("Risk Netra AI")
    mode = "Sign in"
    if os.getenv("RISK_NETRA_MODE") == "analyst":
        mode = st.radio("Account access", ["Sign in", "Create account"], horizontal=True)
    with st.form("login" if mode == "Sign in" else "registration", clear_on_submit=True):
        name = st.text_input("Name") if mode == "Create account" else ""
        email = st.text_input("Email")
        password = st.text_input("Password", type="password")
        if mode == "Create account":
            st.caption("Use 12 to 256 characters.")
        submitted = st.form_submit_button(mode)
    if not submitted:
        return
    with account_engine().begin() as conn:
        if mode == "Create account":
            try:
                register(conn, name, email, password)
            except ValueError as exc:
                st.error(str(exc))
                return
        else:
            account = authenticate(conn, email, password)
    if mode == "Create account":
        st.success("Sign in with your email and password to continue.")
    elif account:
        st.session_state["account"] = account
        st.rerun()
    else:
        st.error("Sign-in unsuccessful. Check your credentials or try again later.")
