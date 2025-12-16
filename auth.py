# auth.py
from passlib.context import CryptContext
from datetime import datetime, timedelta
from jose import jwt, JWTError
from fastapi import Depends, HTTPException, status
from sqlalchemy.orm import Session
from config import JWT_SECRET, JWT_ALGORITHM, ACCESS_TOKEN_EXPIRE_MIN
from database import get_db
from models import User

pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")

def hash_password(password: str) -> str:
    return pwd_context.hash(password)

def verify_password(plain_password: str, hashed_password: str) -> bool:
    return pwd_context.verify(plain_password, hashed_password)

def create_access_token(subject: str, expires_minutes: int = ACCESS_TOKEN_EXPIRE_MIN) -> str:
    expire = datetime.utcnow() + timedelta(minutes=expires_minutes)
    print(f"Expire Time: {expire}")
    payload = {"sub": subject, "exp": expire}
    token = jwt.encode(payload, JWT_SECRET, algorithm=JWT_ALGORITHM)
    return token

def verifying(token: str) -> dict:
    try:
        tokenofdecode = jwt.decode(token, JWT_SECRET, algorithms=[JWT_ALGORITHM])
        print(f"Succesful: {tokenofdecode}")
        return tokenofdecode
    except JWTError as e:
        print(f"Error Agaya: {e}")
        raise HTTPException(status_code=401, detail="Invalid token")
