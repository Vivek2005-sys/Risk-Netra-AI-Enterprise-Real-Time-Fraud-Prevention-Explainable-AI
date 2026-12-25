"""Create private configuration for a fresh local Compose installation."""
from pathlib import Path
from secrets import token_hex


def main():
    root = Path(__file__).resolve().parents[1]
    compose = root / ".env"
    application = root / "app" / ".env"
    if compose.exists() or application.exists():
        raise SystemExit("Existing configuration detected. Follow the README upgrade steps.")

    password = token_hex(24)
    template = (root / "app" / ".env.example").read_text(encoding="utf-8")
    with compose.open("x", encoding="utf-8") as config:
        config.write(f"POSTGRES_PASSWORD={password}\nAIRFLOW_SECRET_KEY={token_hex(32)}\n")
    with application.open("x", encoding="utf-8") as config:
        config.write(f"DATABASE_URL=postgresql://fraud_user:{password}@localhost:5433/fraud_db\n")
        config.write(template)
    print("Created .env and app/.env for local development.")


if __name__ == "__main__":
    main()
