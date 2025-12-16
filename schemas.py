from datetime import datetime
from pydantic import BaseModel, EmailStr
from typing import Any, Optional

class UserCreate(BaseModel):
    email: EmailStr
    password: str

class UserLogin(BaseModel):
    email: EmailStr
    password: str

class UserOut(BaseModel):
    id: int
    email: EmailStr
    is_verified: bool

class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user: UserOut

class LeadOut(BaseModel):
    id: int
    platform: str
    lead_data: Any
    pitch_status: Optional[str] = "No" # Directly use pitch_status (String)
    created_at: Optional[datetime]
