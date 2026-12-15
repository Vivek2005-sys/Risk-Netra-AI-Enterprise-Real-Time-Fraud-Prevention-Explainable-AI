"""
Service script to manage and initialize all Kafka topics for the Fraud Detection System.

Topics:
  - transactions.raw     : Raw incoming transactions from the producer (3 partitions for parallelism)
  - transactions.scored  : Every transaction after ML + Rule scoring (1 partition)
  - transactions.alerts  : Only HIGH/MEDIUM risk transactions - BLOCK and REVIEW (1 partition)
"""
import os
from kafka.admin import KafkaAdminClient, NewTopic
from kafka.errors import TopicAlreadyExistsError

BOOTSTRAP_SERVERS = os.getenv("KAFKA_BOOTSTRAP_SERVERS", "kafka:29092")

# Topic definitions: (name, num_partitions, replication_factor)
# transactions.raw has 3 partitions because:
#   - Multiple producers can write in parallel
#   - Multiple consumer instances can read in parallel (one per partition)
# transactions.scored and transactions.alerts have 1 partition each because:
#   - Only 1 consumer (scoring consumer) writes to them
#   - Downstream consumers (dashboard, alerts) don't need high parallelism yet
TOPICS_CONFIG = [
    ("transactions.raw",     3, 1),
    ("transactions.scored",  1, 1),
    ("transactions.alerts",  1, 1),
]

def create_kafka_topics():
    print(f"Connecting to Kafka broker at {BOOTSTRAP_SERVERS}...")
    try:
        admin_client = KafkaAdminClient(
            bootstrap_servers=BOOTSTRAP_SERVERS,
            client_id="fraud_admin_setup"
        )

        # Fetch already existing topics
        existing_topics = admin_client.list_topics()
        print(f"Existing topics found: {list(existing_topics)}\n")

        topics_to_create = []
        for topic_name, partitions, replication in TOPICS_CONFIG:
            if topic_name in existing_topics:
                print(f"[SKIP]   '{topic_name}' already exists ({partitions} partitions)")
            else:
                print(f"[CREATE] '{topic_name}' - {partitions} partition(s), replication={replication}")
                topics_to_create.append(
                    NewTopic(
                        name=topic_name,
                        num_partitions=partitions,
                        replication_factor=replication
                    )
                )

        if topics_to_create:
            print(f"\nCreating {len(topics_to_create)} new topic(s)...")
            admin_client.create_topics(new_topics=topics_to_create, validate_only=False)
            print("[SUCCESS] Topics created successfully!")
        else:
            print("\n[INFO] All topics already exist. Nothing to create.")

        # Final verification — print all topics
        print("\n--- Current Topics in Broker ---")
        for topic in sorted(admin_client.list_topics()):
            print(f"  {topic}")
        print("--------------------------------")

    except TopicAlreadyExistsError:
        print("[INFO] One or more topics already exist (race condition). That is fine.")
    except Exception as e:
        print(f"[ERROR] Error creating topics: {e}")
    finally:
        try:
            admin_client.close()
        except:
            pass


if __name__ == "__main__":
    create_kafka_topics()
