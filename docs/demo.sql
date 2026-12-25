-- Run once as the owner in a dedicated demo database.
BEGIN;
CREATE SCHEMA demo;
REVOKE ALL ON SCHEMA demo FROM PUBLIC;
CREATE TABLE demo.payments (
    customer_id integer NOT NULL,
    amount double precision NOT NULL CHECK (amount >= 0),
    merchant text NOT NULL,
    txn_type text NOT NULL,
    merchant_category text NOT NULL,
    is_active_vpn boolean NOT NULL,
    is_international boolean NOT NULL,
    transaction_date timestamp NOT NULL,
    PRIMARY KEY (customer_id, transaction_date)
);
REVOKE ALL ON demo.payments FROM PUBLIC;
CREATE ROLE demo_reader NOLOGIN;
GRANT USAGE ON SCHEMA demo TO demo_reader;
GRANT SELECT ON demo.payments TO demo_reader;
COMMIT;
