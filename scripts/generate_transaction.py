import csv
from io import StringIO
import random
import uuid
from datetime import datetime, timedelta

from sqlalchemy import text
# Support direct execution from the repository as well as module imports.
if __name__ == "__main__" and not __package__:
    import sys
    from pathlib import Path
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.database import engine


def write_batch(conn, rows):
    stream = StringIO()
    writer = csv.writer(stream)
    for row in rows:
        writer.writerow([row["id"], row["customer_id"], row["amount"], row["merchant"],
                         row["merchant_category"], row["transaction_date"], row["is_active_vpn"],
                         row["is_international"], row["is_fraud"], "Credit Card"])
    stream.seek(0)
    with conn.connection.cursor() as cursor:
        cursor.copy_expert("""
            COPY transactions (id, customer_id, amount, merchant, merchant_category,
                transaction_date, is_active_vpn, is_international, is_fraud, txn_type)
            FROM STDIN WITH CSV
        """, stream)


def random_date(start, end):
    delta = end - start
    int_delta = (delta.days * 24 * 60 * 60) + delta.seconds
    random_second = random.randrange(int_delta)
    return start + timedelta(seconds=random_second)

def generate_transactions(conn):
    if conn.scalar(text("SELECT EXISTS (SELECT 1 FROM transactions)")):
        raise RuntimeError("Transaction generation requires an empty transaction table.")
    customers = conn.execute(text("""
        SELECT customer_id AS id, persona_type, is_vpn_user
        FROM generator_profiles ORDER BY customer_id
    """)).all()
    if not customers:
        raise RuntimeError("Generate customer profiles first.")
    random.seed(42)
    random.getrandbits(128)  # Preserve the original generator's random sequence.
    end_date = datetime.now()
    start_date = end_date - timedelta(days=365) 
    
    transactions_batch = []
    total_inserted = 0

    print(f"Generating 1 year of transactions for {len(customers)} customers...")

    for customer in customers:
        if customer.persona_type == "Student":
            annual_count = random.randint(600, 900)
            avg_amt, amt_variance = 15.0, 10.0
            categories = ["Food Delivery", "Streaming", "Transport", "Gaming"]
        elif customer.persona_type == "Daily Spender":
            annual_count = random.randint(300, 600)
            avg_amt, amt_variance = 80.0, 50.0
            categories = ["Groceries", "Fuel", "Retail", "Utilities"]
        else: 
            annual_count = random.randint(50, 150)
            avg_amt, amt_variance = 5000.0, 3000.0
            categories = ["Airlines", "Luxury Goods", "Hotels", "Fine Dining"]

        # Define minimum realistic amounts (in Rupees) for each category
        CATEGORY_MIN_AMOUNTS = {
            "Fuel": 100.0,
            "Utilities": 200.0,
            "Groceries": 50.0,
            "Food Delivery": 100.0,
            "Streaming": 99.0,
            "Transport": 40.0,
            "Gaming": 20.0,
            "Retail": 100.0,
            "Airlines": 2500.0,
            "Luxury Goods": 5000.0,
            "Hotels": 1500.0,
            "Fine Dining": 800.0
        }

        # --- 2. GENERATE NORMAL BASELINE (97%) ---
        customer_txns = []
        for _ in range(annual_count):
            txn_date = random_date(start_date, end_date)
            category = random.choice(categories)
            
            # Look up the realistic minimum for this category (fallback to 50 if missing)
            min_allowed = CATEGORY_MIN_AMOUNTS.get(category, 50.0)
            
            # Generate amount, ensuring it never drops below the realistic minimum
            amount = max(min_allowed, random.gauss(max(avg_amt, min_allowed + 20), amt_variance))
            
            customer_txns.append({
                "id": str(uuid.uuid4()),
                "customer_id": customer.id,
                "amount": round(amount, 2),
                "merchant": f"Merchant_{random.randint(1, 100)}",
                "merchant_category": category,
                "transaction_date": txn_date,
                "is_active_vpn": customer.is_vpn_user, 
                "is_international": random.choices([True, False], weights=[5, 95])[0],
                "is_fraud": 0
            })

        # --- 3. INJECT TARGETED FRAUD (Boosted for ML Training) ---
        if random.random() < 0.40:
            num_attacks = random.randint(3, 7)
            for _ in range(num_attacks):
                attack_time = random_date(start_date, end_date)
            
                if customer.persona_type == "Daily Spender" and random.random() < 0.5:
                    hypothetical_limits = [1500.0, 3000.0, 4800.0] 
                    target_limit = random.choice(hypothetical_limits)
                    evasion_amount = target_limit - random.randint(10, 50) 
                    
                    hypothetical_time_windows = [15, 30, 60] 
                    target_window = random.choice(hypothetical_time_windows)
                    evasion_delay = target_window + random.randint(1, 5) 
                    
                    txn1 = {
                        "id": str(uuid.uuid4()), "customer_id": customer.id, "amount": evasion_amount,
                        "merchant": "Standard Retail", "merchant_category": "Retail", 
                        "transaction_date": attack_time, "is_active_vpn": customer.is_vpn_user,
                        "is_international": False, "is_fraud": 1
                    }
                    txn2 = txn1.copy()
                    txn2["id"] = str(uuid.uuid4())
                    txn2["transaction_date"] = attack_time + timedelta(minutes=evasion_delay) 
                    
                    customer_txns.extend([txn1, txn2])

                elif customer.persona_type == "High Roller":
                    # 50% Chance: Blunt Force Attack (Will get caught by rules)
                    if random.random() < 0.5:
                        customer_txns.append({
                            "id": str(uuid.uuid4()), "customer_id": customer.id, "amount": 49000.0,
                            "merchant": "Offshore Wire", "merchant_category": "Financial Services",
                            "transaction_date": attack_time, 
                            "is_active_vpn": not customer.is_vpn_user, # Trips VPN rule
                            "is_international": True, "is_fraud": 1
                        })
                    # 50% Chance: Evasive Domestic Transfer (Will be missed by rules)
                    else:
                        customer_txns.append({
                            "id": str(uuid.uuid4()), "customer_id": customer.id, 
                            "amount": random.choice([3500.0, 4200.0, 4800.0]), # Stays under $5,000 limit
                            "merchant": "Domestic Transfer", "merchant_category": "Financial Services",
                            "transaction_date": attack_time, 
                            "is_active_vpn": customer.is_vpn_user, # Looks like normal login
                            "is_international": False, # Bypasses GEO_001 rule
                            "is_fraud": 1
                        })

                elif customer.persona_type == "Student":
                    customer_txns.append({
                        "id": str(uuid.uuid4()), "customer_id": customer.id, "amount": 150000.0,
                        "merchant": "Luxury Auto", "merchant_category": "Automotive",
                        "transaction_date": attack_time, "is_active_vpn": True,
                        "is_international": False, "is_fraud": 1
                    })

        # THIS IS THE FIX: Completely outside the IF block!
        transactions_batch.extend(customer_txns)

        # --- 4. BATCH INSERT (Protects RAM) ---
        if len(transactions_batch) >= 10000:
            write_batch(conn, transactions_batch)
            total_inserted += len(transactions_batch)
            print(f"Inserted {total_inserted} transactions...")
            transactions_batch = [] 

    if transactions_batch:
        write_batch(conn, transactions_batch)
        total_inserted += len(transactions_batch)
        
    print(f"✅ SUCCESS! Generated and inserted {total_inserted} historical transactions.")

if __name__ == "__main__":
    with engine.begin() as conn:
        generate_transactions(conn)