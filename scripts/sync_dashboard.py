"""Reconcile an existing Supabase dashboard sample without replacing cloud rows."""
import argparse
import secrets
import sys
from contextlib import closing
from getpass import getpass
from pathlib import Path

import psycopg2
from dotenv import dotenv_values, set_key
from psycopg2 import sql
from psycopg2.extras import Json, RealDictCursor, execute_values

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from app.score_sync import FIELDS, INSERT_SCORE, score_values

ENV = ROOT / "app" / ".env"


def reconcile(source, target):
    source.set_session(readonly=True, isolation_level="REPEATABLE READ")
    with source, target, source.cursor(cursor_factory=RealDictCursor) as local, target.cursor() as cloud:
        cloud.execute("SET LOCAL search_path = public")
        cloud.execute("SET LOCAL lock_timeout = '5s'")
        cloud.execute("SELECT pg_advisory_xact_lock(70439821)")
        cloud.execute("SELECT count(*) FROM transactions")
        baseline = cloud.fetchone()[0]
        for filename in ("auth_schema.sql", "review_schema.sql"):
            cloud.execute((ROOT / "UI" / filename).read_text(encoding="utf8"))
        cloud.execute("SELECT id FROM customers")
        customers = {row[0] for row in cloud}
        local.execute("SELECT id FROM customers ORDER BY id")
        missing = [(r["id"], "Demo", str(r["id"]), f"customer-{r['id']}@example.invalid")
                   for r in local if r["id"] not in customers]
        execute_values(cloud, """INSERT INTO customers (id, first_name, last_name, email)
                       VALUES %s ON CONFLICT (id) DO NOTHING""", missing)
        print("Missing customer IDs prepared:", len(missing))

        cloud.execute("SELECT id, rule_name FROM rules")
        existing = dict(cloud.fetchall())
        names = set(existing.values())
        local.execute("SELECT id, rule_name, description, logic, score_impact, parameters, is_active FROM rules")
        rules = []
        for row in local:
            if row["rule_name"] in names:
                continue
            if row["id"] in existing:
                raise ValueError("A rule ID has a different cloud name. Resolve the conflict before syncing.")
            rules.append((row["id"], row["rule_name"], row["description"], Json(row["logic"]),
                          row["score_impact"], Json(row["parameters"]), row["is_active"]))
        execute_values(cloud, """INSERT INTO rules
            (id, rule_name, description, logic, score_impact, parameters, is_active)
            VALUES %s ON CONFLICT (id) DO NOTHING""", rules)
        print("Missing rules prepared:", len(rules))

        local.execute("SELECT " + ", ".join(FIELDS) +
                      " FROM transaction_scores ORDER BY transaction_date DESC, id LIMIT 2500")
        rows = local.fetchall()
        cloud.execute("SELECT id FROM transaction_scores WHERE id = ANY(%s)", ([r["id"] for r in rows],))
        present = {r[0] for r in cloud}
        scores = [score_values(r) for r in rows if r["id"] not in present]
        execute_values(cloud, INSERT_SCORE, scores)
        print("Missing scores prepared:", len(scores))
        cloud.execute("SELECT count(*) FROM transactions")
        if cloud.fetchone()[0] != baseline:
            raise ValueError("Cloud transaction count changed during import. Retry when stable.")
        print("Historical rows retained:", baseline)


def configure_writer(target, host, project):
    """Give the running scorer insert-only access instead of the owner connection."""
    role = "risknetra_writer_" + secrets.token_hex(5)
    password = secrets.token_hex(32)
    identifier = sql.Identifier(role)
    with target, target.cursor() as cur:
        cur.execute(sql.SQL("CREATE ROLE {} LOGIN PASSWORD %s").format(identifier), (password,))
        cur.execute(sql.SQL("GRANT USAGE ON SCHEMA public TO {}").format(identifier))
        cur.execute(sql.SQL("GRANT INSERT ON public.transaction_scores TO {}").format(identifier))
        cur.execute(sql.SQL("CREATE POLICY {} ON public.transaction_scores FOR INSERT TO {} WITH CHECK (true)")
                    .format(identifier, identifier))
    url = f"postgresql://{role}.{project}:{password}@{host}:5432/postgres?sslmode=require"
    set_key(str(ENV), "SUPABASE_URL", url)
    print("Saved a dedicated score writer in app/.env.")


def setup_account(target):
    """Provision a new analyst without transferring any local password hashes."""
    from sqlalchemy import create_engine, text
    from sqlalchemy.pool import StaticPool
    from UI.dashboard_auth import authenticate, register

    engine = create_engine("postgresql+psycopg2://", creator=lambda: target, poolclass=StaticPool)
    with engine.begin() as conn:
        if conn.scalar(text("SELECT EXISTS (SELECT 1 FROM dashboard_users)")):
            print("Cloud account already exists. Existing credentials preserved.")
            return
    print("Create the first cloud analyst account. Enter a new dashboard password.")
    name = input("Analyst name: ").strip()
    email = input("Analyst email: ").strip()
    password = getpass("New dashboard password (12-256 characters): ")
    if password != getpass("Confirm dashboard password: "):
        raise SystemExit("Passwords differ. Rerun to complete setup.")
    with engine.begin() as conn:
        conn.execute(text("LOCK TABLE dashboard_users IN SHARE ROW EXCLUSIVE MODE"))
        if conn.scalar(text("SELECT EXISTS (SELECT 1 FROM dashboard_users)")):
            raise SystemExit("An account was created during setup. Sign in instead.")
        register(conn, name, email, password, is_analyst=True)
        if not authenticate(conn, email, password):
            raise SystemExit("Account verification failed. Registration rolled back.")
    print("Cloud account created and verified.")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--project", required=True)
    parser.add_argument("--host", required=True)
    parser.add_argument("--enable-writer", action="store_true")
    parser.add_argument("--setup-account", action="store_true")
    args = parser.parse_args()
    if not args.host.endswith(".pooler.supabase.com") or not args.project.isalnum():
        parser.error("Use the Supabase session pooler host and project reference.")
    config = dotenv_values(ENV)
    local_url = config["DATABASE_URL"].replace("postgresql+psycopg2:", "postgresql:")
    password = getpass("Rotated Supabase database password (hidden): ")
    if not password:
        raise SystemExit("Cancelled.")
    with closing(psycopg2.connect(local_url, connect_timeout=5)) as source, closing(
        psycopg2.connect(host=args.host, port=5432, dbname="postgres", user="postgres." + args.project,
                         password=password, sslmode="verify-full", sslrootcert="system", connect_timeout=12)
    ) as target:
        reconcile(source, target)
        print("Cloud reconciliation committed.")
        if args.enable_writer and not config.get("SUPABASE_URL"):
            configure_writer(target, args.host, args.project)
        if args.setup_account:
            setup_account(target)


if __name__ == "__main__":
    try:
        main()
    except ValueError:
        sys.exit("Check the account details and rule IDs. No credentials were printed.")
    except psycopg2.Error as exc:
        sys.exit(f"Database operation failed ({exc.pgcode or type(exc).__name__}). "
                 "Check the session pooler, password, table definitions and privileges.")
