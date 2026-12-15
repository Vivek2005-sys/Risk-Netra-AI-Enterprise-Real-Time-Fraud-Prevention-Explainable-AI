import uuid
from sqlalchemy import CheckConstraint, Index, func
from sqlalchemy import Column, Integer, Float, String, ForeignKey , DateTime ,Date ,Boolean,JSON
from sqlalchemy.orm import relationship
from datetime import datetime, timedelta
from .database import Base

# --- NEW: Helper function to generate IST Time ---
def get_ist_time():
    return datetime.utcnow() + timedelta(hours=5, minutes=30)
# 1. The New Customer Table
class Customer(Base):
    __tablename__ = "customers"
    
    id = Column(Integer, primary_key=True, index=True)
    first_name = Column(String)
    last_name = Column(String)
    email = Column(String, unique=True, index=True)
    phone_number = Column(String)
    date_of_birth = Column(Date)

    # Behavioral Anchors for the ML Model
    city = Column(String)
    state = Column(String)
    account_creation_date = Column(DateTime, default=get_ist_time)

    # This creates a virtual link to see all transactions for a customer
    transactions = relationship("Transaction", back_populates="customer")
    
    
    
# 2. The Transaction Table
class Transaction(Base):
    __tablename__ = "transactions"
    
    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()), index=True)
    customer_id = Column(Integer, ForeignKey("customers.id"), index=True)
    
    amount = Column(Float)
    merchant = Column(String)
    txn_type = Column(String, default="Credit Card")
    merchant_category = Column(String) # e.g., Groceries, Electronics
    transaction_date = Column(DateTime, default=get_ist_time, index=True)
    
    # Fraud tracking features
    is_active_vpn = Column(Boolean, default=False)
    is_international = Column(Boolean, default=False)
    is_fraud = Column(Integer, default=0) # 0 for Normal, 1 for Fraud
    
    customer = relationship("Customer", back_populates="transactions")

# The live transaction table
class TransactionScore(Base):
    __tablename__ = "transaction_scores"

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))

    # Raw Inputs
    customer_id = Column(Integer)
    amount = Column(Float)
    merchant = Column(String)
    txn_type = Column(String, default="Credit Card")
    merchant_category = Column(String)
    transaction_date = Column(DateTime, default=get_ist_time)
    is_active_vpn = Column(Boolean, default=False)
    is_international = Column(Boolean, default=False)
    observations = Column(JSON, default=dict)

    # Consolidated Results (JSON)
    results = Column(JSON, default=dict)
    
    # Internal State used by Rule Engine
    velocity_30m_count = Column(Integer, default=1)

    # Final Unified Score (Max of Rule and ML Score)
    final_score = Column(Float, default=0.0)

    # Workflow Status
    status = Column(String, default="OPEN")

class TransactionReview(Base):
    __tablename__ = "transaction_reviews"
    __table_args__ = (
        CheckConstraint("outcome IN ('CONFIRMED_FRAUD','CONFIRMED_LEGITIMATE','INCONCLUSIVE')"),
        Index("ix_reviews_score_id", "transaction_score_id", "id"),
    )

    id = Column(Integer, primary_key=True)
    transaction_score_id = Column(String, ForeignKey("transaction_scores.id"), nullable=False)
    outcome = Column(String, nullable=False)
    reviewed_by = Column(String, nullable=False)
    reviewed_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now())
    reason = Column(String, nullable=False)


# Rules Table 
class Rule(Base):
    __tablename__ = "rules"

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    rule_name = Column(String, unique=True, index=True)
    description = Column(String)
    logic = Column(JSON, default=dict)
    score_impact = Column(Float, default=0.0)
    parameters = Column(JSON, default=dict)
    is_active = Column(Boolean, default=True)
    created_at = Column(DateTime, default=get_ist_time)

# The artifacts - observations and profiles
class Artifact(Base):
    __tablename__ = "artifacts"
    
    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    name = Column(String, unique=True, index=True)
    description = Column(String)
    lookback_hours = Column(Float)
    aggregation = Column(String) # COUNT, SUM, AVG, MAX
    created_at = Column(DateTime, default=get_ist_time)