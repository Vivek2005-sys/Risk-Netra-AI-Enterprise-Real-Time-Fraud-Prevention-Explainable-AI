"""
Kafka Transaction Producer Service.
Streams real-time raw transaction events into the 'transactions.raw' topic.
"""
import json
import os
import time
import uuid
import datetime
import pandas as pd
from kafka import KafkaProducer
from kafka.errors import KafkaError

BOOTSTRAP_SERVERS = os.getenv("KAFKA_BOOTSTRAP_SERVERS", "kafka:29092")
TOPIC_NAME = "transactions.raw"

class TransactionProducer:
    def __init__(self, bootstrap_servers=BOOTSTRAP_SERVERS):
        print(f"[INIT] Connecting KafkaProducer to {bootstrap_servers}...")
        self.producer = KafkaProducer(
            bootstrap_servers=bootstrap_servers,
            # Serialize string keys to UTF-8 bytes
            key_serializer=lambda k: str(k).encode("utf-8"),
            # Serialize JSON dictionaries to UTF-8 bytes
            value_serializer=lambda v: json.dumps(v, default=str).encode("utf-8"),
            # Ensure message durability
            acks=1,
            # Client identifier for broker metrics
            client_id="fraud_txn_producer",
            # Retry up to 3 times on transient network blips
            retries=3
        )
        print("[INIT] KafkaProducer connected successfully!")

    def send_transaction(self, txn_dict):
        """
        Sends a single transaction event to Kafka.
        Partition key = customer_id (enforcing chronological order per customer).
        """
        customer_id = txn_dict.get("customer_id")
        if not customer_id:
            raise ValueError("Transaction missing 'customer_id'")

        # Asynchronously send message
        future = self.producer.send(
            topic=TOPIC_NAME,
            key=customer_id,
            value=txn_dict
        )

        # Wait for broker acknowledgement (sync callback)
        try:
            record_metadata = future.get(timeout=10)
            return record_metadata
        except KafkaError as e:
            print(f"[ERROR] Failed to send transaction {txn_dict.get('transaction_id')}: {e}")
            return None

    def stream_from_csv(self, csv_path, max_records=10, delay_seconds=0.5):
        """
        Streams records from a CSV file with a simulated delay between transactions.
        """
        print(f"\n[STREAM] Loading records from {csv_path}...")
        df = pd.read_csv(csv_path, nrows=max_records)
        records = df.to_dict(orient="records")

        print(f"[STREAM] Starting live stream of {len(records)} transactions to topic '{TOPIC_NAME}'...\n")
        
        for idx, txn in enumerate(records, start=1):
            # Ensure proper timestamp if missing or stale
            if "transaction_date" not in txn or pd.isna(txn["transaction_date"]):
                txn["transaction_date"] = datetime.datetime.now().isoformat()
            
            # Ensure unique transaction_id
            if "transaction_id" not in txn or pd.isna(txn["transaction_id"]):
                txn["transaction_id"] = str(uuid.uuid4())

            metadata = self.send_transaction(txn)
            
            if metadata:
                print(
                    f"[{idx:02d}/{len(records)}] Sent Txn: {txn.get('transaction_id')[:8]}... | "
                    f"Customer #{txn.get('customer_id')} | "
                    f"Amount: Rs {float(txn.get('amount', 0)):>8.2f} | "
                    f"-> [Partition: {metadata.partition} | Offset: {metadata.offset}]"
                )
            
            time.sleep(delay_seconds)

        self.producer.flush()
        print(f"\n[DONE] Streamed {len(records)} transactions successfully!")

    def close(self):
        self.producer.close()
        print("[CLOSED] KafkaProducer closed.")

if __name__ == "__main__":
    sample_csv = os.path.join("ml_features", "sample data", "sample-10k-trxn.csv")
    
    if not os.path.isfile(sample_csv):
        sample_csv = os.path.join("test_data", "live_demo_sequence.csv")
    producer = TransactionProducer()
    try:
        # Stream 10 sample transactions with a 0.5s pause to watch partition routing live
        producer.stream_from_csv(csv_path=sample_csv, max_records=10, delay_seconds=0.5)
    finally:
        producer.close()
