import random
from faker import Faker
from sqlalchemy import text
# Support direct execution from the repository as well as module imports.
if __name__ == "__main__" and not __package__:
    import sys
    from pathlib import Path
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.database import engine
from app import models


def generate_customers(conn, num_customers=3000):
    random.seed(42)
    fake = Faker()
    fake.seed_instance(42)
    if conn.scalar(text("SELECT EXISTS (SELECT 1 FROM customers)")):
        raise RuntimeError("Customer generation requires an empty customer table.")
    conn.execute(text("""
        CREATE TABLE IF NOT EXISTS generator_profiles (
            customer_id integer PRIMARY KEY REFERENCES customers(id) ON DELETE CASCADE,
            persona_type text NOT NULL, usual_login_device text NOT NULL, is_vpn_user boolean NOT NULL
        )
    """))
    profiles = []
    print(f"Generating {num_customers} highly realistic customers for ML baselines...")
    
    # Our 3 core personas that will expose the rule engine flaws
    personas = ["Student", "Daily Spender", "High Roller"]
    
    # Standard baseline devices
    devices = ["iPhone 13", "iPhone 15", "Samsung Galaxy S23", "Windows PC", "MacBook Air"]
    
    customers_to_insert = []

    for customer_id in range(1, num_customers + 1):
        # 60% Daily Spenders, 30% Students, 10% High Rollers
        assigned_persona = random.choices(personas, weights=[30, 60, 10])[0]
        
        # Determine if this user naturally uses a VPN for everyday browsing (approx 15% of people)
        usually_uses_vpn = random.choices([True, False], weights=[15, 85])[0]
        
        customer_data = {
            "id": customer_id,
            "first_name": fake.first_name(),
            "last_name": fake.last_name(),
            "email": f"customer{customer_id}@example.invalid",
            "phone_number": fake.phone_number(),
            "date_of_birth": fake.date_of_birth(minimum_age=18, maximum_age=80),
            "city": fake.city(),
            "state": fake.state(),
            "account_creation_date": fake.date_time_between(start_date='-4y', end_date='now'),
        }
        profiles.append({
            "customer_id": customer_id,
            "persona_type": assigned_persona,
            "usual_login_device": random.choice(devices),
            "is_vpn_user": usually_uses_vpn
        })
        customers_to_insert.append(customer_data)
    
    conn.execute(models.Customer.__table__.insert(), customers_to_insert)
    conn.execute(text("""
        INSERT INTO generator_profiles VALUES
        (:customer_id, :persona_type, :usual_login_device, :is_vpn_user)
    """), profiles)
    conn.execute(text("SELECT setval(pg_get_serial_sequence('customers','id'), max(id)) FROM customers"))


if __name__ == "__main__":
    with engine.begin() as conn:
        models.Base.metadata.create_all(conn)
        generate_customers(conn)
