from sqlalchemy import Column, Integer, String, Boolean, DateTime,ForeignKey, JSON
from sqlalchemy.orm import relationship
from sqlalchemy.sql import func
from datetime import datetime
from database import Base

class User(Base):
    __tablename__ = "users"

    id = Column(Integer, primary_key=True, index=True)
    email = Column(String, unique=True, index=True, nullable=False)
    hashed_password = Column(String, nullable=False)
    is_verified = Column(Boolean, default=False)
    verification_code = Column(String, nullable=True)
    verification_code_sent_at = Column(DateTime(timezone=True), server_default=func.now())
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    resend_count = Column(Integer, default=0)
    credits = Column(Integer, default=0)

class PlanPurchase(Base):
    __tablename__ = "plan_purchases"

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer)
    name = Column(String)
    email = Column(String)  # email from token
    contact_email = Column(String)  # email typed by user
    phone = Column(String)
    message = Column(String)
    plan = Column(String)
    status = Column(String, default="pending")
    created_at = Column(DateTime, default=datetime.utcnow)

class Lead(Base):
    __tablename__ = "leads"

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id"))
    platform = Column(String, nullable=False)
    lead_data = Column(JSON, nullable=False)
    pitch_status = Column(String, default="No") 
    created_at = Column(DateTime(timezone=True), server_default=func.now())

    user = relationship("User")