import os
import io
from fastapi import FastAPI, Depends, HTTPException, Body, Response
from sqlalchemy.orm import Session
from datetime import datetime, timedelta, timezone
import random
from apify_client import ApifyClient
from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.interval import IntervalTrigger
from auth import verifying, hash_password, verify_password, create_access_token
from database import Base, engine, get_db, SessionLocal
from models import User, PlanPurchase, Lead # Lead model is now imported
from schemas import UserCreate, UserLogin, UserOut, TokenResponse, LeadOut
from email_utils import send_verification_email
from config import VERIFICATION_CODE_EXP_MIN, ACCESS_TOKEN_EXPIRE_MIN
from fastapi.middleware.cors import CORSMiddleware
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from reportlab.lib.pagesizes import letter
from reportlab.pdfgen import canvas
import smtplib
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from config import SMTP_EMAIL, SMTP_PASSWORD, SMTP_SERVER, SMTP_PORT
from typing import List

# Create tables (You must run this after changing models.py to apply migration/recreate DB)
Base.metadata.create_all(bind=engine)

app = FastAPI(title="LeadGen Auth API")
auth_scheme = HTTPBearer()

# CORS - open for dev (adjust in production)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

APIFY_KEY = os.getenv("APIFY_KEY")

def generate_code():
    return f"{random.randint(100000, 999999)}"

def delete_unverified_users(db: Session):
    now = datetime.now(timezone.utc)
    users = db.query(User).filter(User.is_verified == False).all()
    for user in users:
        if user.verification_code_sent_at:
            expiry = user.verification_code_sent_at + timedelta(minutes=1)
            if now > expiry:
                db.delete(user)
    db.commit()

@app.on_event("startup")
def start_scheduler():
    scheduler = BackgroundScheduler()
    def job():
        db = SessionLocal()
        try:
            delete_unverified_users(db)
        finally:
            db.close()
    scheduler.add_job(job, IntervalTrigger(seconds=30))
    scheduler.start()

# -------------------------
# Auth endpoints
# -------------------------
@app.post("/signup", response_model=UserOut)
def signup(user_in: UserCreate, db: Session = Depends(get_db)):
    existing = db.query(User).filter(User.email == user_in.email).first()
    if existing:
        raise HTTPException(status_code=400, detail="Email already registered")
    code = generate_code()
    now = datetime.now(timezone.utc)
    new_user = User(
        email=user_in.email,
        hashed_password=hash_password(user_in.password),
        is_verified=False,
        verification_code=code,
        verification_code_sent_at=now,
        credits=0
    )
    db.add(new_user)
    db.commit()
    db.refresh(new_user)
    try:
        send_verification_email(new_user.email, code)
    except Exception as e:
        print("Email send error:", e)
    return new_user

@app.post("/login", response_model=TokenResponse)
def login(credentials: UserLogin, db: Session = Depends(get_db)):
    user = db.query(User).filter(User.email == credentials.email).first()
    if not user:
        raise HTTPException(status_code=401, detail="Invalid credentials")
    if not verify_password(credentials.password, user.hashed_password):
        raise HTTPException(status_code=401, detail="Invalid credentials")
    if not user.is_verified:
        raise HTTPException(status_code=401, detail="Email not verified yet")
    token = create_access_token(user.email)
    return {"access_token": token, "user": user}

@app.post("/verify-email")
def verify_email(email: str = Body(...), code: str = Body(...), db: Session = Depends(get_db)):
    user = db.query(User).filter(User.email == email).first()
    if not user:
        raise HTTPException(status_code=404, detail="User not found")
    if user.verification_code_sent_at:
        expiry = user.verification_code_sent_at + timedelta(minutes=3)
        if datetime.now(timezone.utc) > expiry:
            db.delete(user)
            db.commit()
            raise HTTPException(status_code=400, detail="Verification expired. Signup again.")
    if user.verification_code != code:
        raise HTTPException(status_code=400, detail="Invalid code")
    user.is_verified = True
    user.verification_code = None
    user.verification_code_sent_at = None

    token = create_access_token(email)

    db.commit()
    return {
        "message": "Verified",
        "access_token": token,
        "user": user
    }
# -------------------------
# Buy Plan endpoint (saves purchase and credits user)
# -------------------------
@app.post("/api/buy-plan")
def buy_plan(data: dict,
             token: HTTPAuthorizationCredentials = Depends(auth_scheme),
             db: Session = Depends(get_db)):

    try:
        payload = verifying(token.credentials)
    except Exception:
        raise HTTPException(status_code=401, detail="Invalid or expired token")

    token_email = payload.get("sub")
    if not token_email:
        raise HTTPException(status_code=401, detail="Invalid token")

    user = db.query(User).filter(User.email == token_email).first()
    if not user:
        raise HTTPException(status_code=401, detail="User not found")
    if not user.is_verified:
        raise HTTPException(status_code=403, detail="Please verify your email first!")

    name = data.get("name")
    contact_email = data.get("contactEmail")
    phone = data.get("phone")
    message = data.get("message", "")
    plan = data.get("plan")

    if not contact_email or not plan:
        raise HTTPException(status_code=400, detail="Contact email and plan required")

    purchase = PlanPurchase(
        name=name,
        email=token_email,
        contact_email=contact_email,
        phone=phone,
        message=message,
        plan=plan,
        user_id=user.id
    )
    
    # We use token_email for the 'To' address as the user requested the plan
    to_email = token_email 

    subject = f"LeadGen — User Requested For Package: {plan}"
    # simple HTML
    html = f"""
    <html>
      <body style="font-family: Arial, sans-serif; color: #111;">
        <div style="max-width:600px; margin:0 auto; padding:20px;">
          <h2 style="color:#3730A3;">LeadGen — Plan Request</h2>
          <p>User requested for package: {plan}</p>
          <div style="font-size:16px; font-weight:700; color:#111; background:#eef2ff; padding:12px 18px; display:inline-block; border-radius:8px;">
            <p>UserName is: {name}</p>
            <p>UserEmail is: {token_email}</p>
            <p>UserContactEmail is: {contact_email}</p>
            <p>User Phone is: {phone}</p>
            <p>User Message is (Optional): {message}</p>
          </div>
          <p style="color:#6b7280; margin-top:18px;">
            If you didn't request this, you can safely ignore this email.
          </p>
        </div>
      </body>
    </html>
    """

    msg = MIMEMultipart("alternative")
    msg["Subject"] = subject
    msg["From"] = SMTP_EMAIL
    msg["To"] = to_email
    part = MIMEText(html, "html")
    msg.attach(part)

    try:
        server = smtplib.SMTP(SMTP_SERVER, SMTP_PORT, timeout=10)
        server.starttls()
        server.login(SMTP_EMAIL, SMTP_PASSWORD)
        server.sendmail(SMTP_EMAIL, to_email, msg.as_string()) # Send to the user who requested
        server.quit()
    except Exception as e:
        # For production, log this properly
        print("Failed to send email:", e)
        # We don't raise here, we allow the purchase to go through but log the email failure.
        pass 

    db.add(purchase)
    db.commit()

    return {"message": "Thank you! We will contact you soon.", "credits": user.credits}

# -------------------------
# Helper: run Apify actor
# -------------------------
def run_apify_actor(actor_id: str, input_payload: dict):
    if not APIFY_KEY:
        raise RuntimeError("APIFY_KEY not configured")
    client = ApifyClient(APIFY_KEY)
    run = client.actor(actor_id).call(run_input=input_payload)
    dataset_id = run.get("defaultDatasetId")
    results = []
    if dataset_id:
        for item in client.dataset(dataset_id).iterate_items():
            results.append(item)
    return results

# -------------------------
# Helper: Verify user and token
# -------------------------
def verify_and_get_user(token_cred: HTTPAuthorizationCredentials, db: Session):
    try:
        payload = verifying(token_cred.credentials)
    except Exception as e:
        raise HTTPException(status_code=401, detail="Invalid or expired token")
    email = payload.get("sub")
    if not email:
        raise HTTPException(status_code=401, detail="Invalid token")
    user = db.query(User).filter(User.email == email).first()
    if not user:
        raise HTTPException(status_code=401, detail="User not found")
    return user

# -------------------------
# Generate endpoints
# -------------------------
@app.post("/generate-google")
def generate_google(data: dict, token: HTTPAuthorizationCredentials = Depends(auth_scheme), db: Session = Depends(get_db)):
    user = verify_and_get_user(token, db)
    if user.credits <= 0:
        raise HTTPException(status_code=400, detail="You have 0 credits. Please buy a plan to generate leads.")
    # Deduct 1 credit up-front (refund on error)
    user.credits -= 1
    db.commit()

    query = data.get("query")
    location = data.get("country")
    if location:
        setlocation = location["name"]
    else:
        setlocation = ""
    if not query:
        user.credits += 1
        db.commit()
        raise HTTPException(status_code=400, detail="Search query missing")

    run_input = {
        "searchStringsArray": [query],
        "locationQuery": setlocation,
        "maxCrawledPlacesPerSearch": 20,
        "language": "en",
        "searchMatching": "all",
        "website": "allPlaces",
        "searchMatching": "all",
        "skipClosedPlaces": False
    }
    try:
        leads = run_apify_actor("WnMxbsRLNbPeYL6ge", run_input)
    except Exception as e:
        user.credits += 1
        db.commit()
        raise HTTPException(status_code=500, detail=f"Apify error: {str(e)}")

    # Save leads to DB
    for item in leads:
        # Use pitch_status="No" (String)
        new_lead = Lead(user_id=user.id, platform="google", lead_data=item, pitch_status="No") 
        db.add(new_lead)
    db.commit()

    return {"message": "Google leads generated", "credits_left": user.credits, "data": leads}

@app.post("/generate-facebook")
def generate_facebook(data: dict, token: HTTPAuthorizationCredentials = Depends(auth_scheme), db: Session = Depends(get_db)):
    user = verify_and_get_user(token, db)
    if user.credits <= 0:
        raise HTTPException(status_code=400, detail="You have 0 credits. Please buy a plan to generate leads.")
    user.credits -= 1
    db.commit()

    keyword = data.get("query", "")
    country = data.get("country", "")
    if country:
        setcountry = f"{country['name']} ({country['dial']})"
    else:
        setcountry = ""
    if not query:
        user.credits += 1
        db.commit()
        raise HTTPException(status_code=400, detail="Search query missing")

    run_input = {
    "KEYWORD": keyword,
    "COUNTRY": setcountry,
    "LOCATION": "",
    "MAX_ITEMS": 20,
}

    try:
        leads = run_apify_actor("LFDwBbfFTEjHKXBUC", run_input)
    except Exception as e:
        user.credits += 1
        db.commit()
        raise HTTPException(status_code=500, detail=f"Apify error: {str(e)}")

    for item in leads:
        # Use pitch_status="No" (String)
        new_lead = Lead(user_id=user.id, platform="facebook", lead_data=item, pitch_status="No") 
        db.add(new_lead)
    db.commit()

    return {"message": "Facebook posts generated", "credits_left": user.credits, "data": leads}

@app.post("/generate-twitter")
def generate_twitter(data: dict, token: HTTPAuthorizationCredentials = Depends(auth_scheme), db: Session = Depends(get_db)):
    user = verify_and_get_user(token, db)
    if user.credits <= 0:
        raise HTTPException(status_code=400, detail="You have 0 credits. Please buy a plan to generate leads.")
    user.credits -= 1
    db.commit()

    keyword = data.get("query", "")
    country = data.get("country", "")
    if country:
        setcountry = f"{country['iso']}"
    else:
        setcountry = ""
    if not keyword:
        user.credits += 1
        db.commit()
        raise HTTPException(status_code=400, detail="Search query missing")
    run_input = {
    "keyword": keyword,
    "location": setcountry,
    "platforms": ["TWITTER"],
    "max_results": 20,
}


    try:
        leads = run_apify_actor("VFMCBOcd2yE5YpuXZ", run_input)
    except Exception as e:
        user.credits += 1
        db.commit()
        raise HTTPException(status_code=500, detail=f"Apify error: {str(e)}")

    for item in leads:
        # Use pitch_status="No" (String)
        new_lead = Lead(user_id=user.id, platform="twitter", lead_data=item, pitch_status="No") 
        db.add(new_lead)
    db.commit()

    return {"message": "Facebook posts generated", "credits_left": user.credits, "data": leads}

@app.post("/generate-linkedin")
def generate_linkedin(data: dict, token: HTTPAuthorizationCredentials = Depends(auth_scheme), db: Session = Depends(get_db)):
    user = verify_and_get_user(token, db)
    if user.credits <= 0:
        raise HTTPException(status_code=400, detail="You have 0 credits. Please buy a plan to generate leads.")
    user.credits -= 1
    db.commit()

    queries = data.get("query")
    country = data.get("country")
    if country:
        setcountry = f"{country['name']} ({country['dial']})"
    else:
        setcountry = ""
    if not queries:
        user.credits += 1
        db.commit()
        raise HTTPException(status_code=400, detail="Search query missing")

    run_input = {
    "keywords": [
      queries
    ],
    "platform": "Linkedin",
    "country": setcountry,
    "maxPhoneNumbers": 20,
    "engine": "cost-effective",
}
    try:
        leads = run_apify_actor("42ZETPAS3UV21tAjv", run_input)
    except Exception as e:
        user.credits += 1
        db.commit()
        raise HTTPException(status_code=500, detail=f"Apify error: {str(e)}")

    for item in leads:
        # Use pitch_status="No" (String)
        new_lead = Lead(user_id=user.id, platform="linkedin", lead_data=item, pitch_status="No") 
        db.add(new_lead)
    db.commit()

    return {"message": "LinkedIn posts generated", "credits_left": user.credits, "data": leads}


# -------------------------
# New: Update Pitch Status endpoint
# -------------------------
@app.post("/update-pitch-status")
def update_pitch_status(
    data: dict = Body(...),
    token: HTTPAuthorizationCredentials = Depends(auth_scheme),
    db: Session = Depends(get_db)
):
    user = verify_and_get_user(token, db)
    lead_id = data.get("lead_id")
    # Status should be 'Yes' or 'No' (String)
    new_status = data.get("status") 

    lead = db.query(Lead).filter(Lead.id == lead_id, Lead.user_id == user.id).first()

    if not lead:
        # Added user_id check in query above, but keeping error explicit
        raise HTTPException(status_code=404, detail="Lead not found or does not belong to user")
    
    # Ensure status is valid
    if new_status not in ["Yes", "No"]:
        raise HTTPException(status_code=400, detail="Invalid status. Must be 'Yes' or 'No'.")

    # Directly setting the string value to the 'pitch_status' column
    lead.pitch_status = new_status
    db.commit()

    return {"message": "Pitch status updated successfully", "lead_id": lead_id, "new_status": new_status}


# -------------------------
# My leads (paginated optional)
# -------------------------
@app.get("/my-leads", response_model=List[LeadOut])
def my_leads(token: HTTPAuthorizationCredentials = Depends(auth_scheme), db: Session = Depends(get_db), skip: int = 0, limit: int = 50):
    user = verify_and_get_user(token, db)
    # The query now fetches the correct string column 'pitch_status'
    q = db.query(Lead).filter(Lead.user_id == user.id).all()
    return q

# -------------------------
# Download single lead to PDF
# -------------------------
@app.post("/download-pdf")
def download_pdf(payload: dict, token: HTTPAuthorizationCredentials = Depends(auth_scheme)):
    try:
        verifying(token.credentials)
    except Exception:
        raise HTTPException(status_code=401, detail="Invalid or expired token")

    lead = payload.get("lead")
    if not lead:
        raise HTTPException(status_code=400, detail="lead required")

    buffer = io.BytesIO()
    p = canvas.Canvas(buffer, pagesize=letter)
    p.setFont("Helvetica-Bold", 14)
    p.drawString(40, 750, lead.get("title", "Lead"))
    p.setFont("Helvetica", 11)
    y = 730
    for k in ("address", "street", "city", "state", "postalCode", "phone", "website", "text", "content"):
        v = lead.get(k)
        if v:
            p.drawString(40, y, f"{k}: {v}")
            y -= 16
            if y < 80:
                p.showPage()
                y = 750
    p.showPage()
    p.save()
    buffer.seek(0)
    return Response(content=buffer.read(), media_type="application/pdf", headers={
        "Content-Disposition": f'attachment; filename="{lead.get("title","lead")}.pdf"'
    })

@app.get("/download-platform-leads")
def download_platform_leads(
    platform: str,
    token: HTTPAuthorizationCredentials = Depends(auth_scheme),
    db: Session = Depends(get_db)
):
    user = verify_and_get_user(token, db)

    # Filter platform leads only
    user_leads = (
        db.query(Lead)
        .filter(Lead.user_id == user.id, Lead.platform == platform)
        .order_by(Lead.id.desc())
        .all()
    )

    if not user_leads:
        raise HTTPException(status_code=404, detail="No leads for this platform")

    buffer = io.BytesIO()
    p = canvas.Canvas(buffer, pagesize=letter)

    y = 750
    for lead in user_leads:
        data = lead.lead_data or {}
        # Fetching the correct pitch_status string
        pitch_status = lead.pitch_status or "No" 

        title = (
            data.get("title")
            or data.get("text")
            or data.get("content")
            or f"{platform.capitalize()} Lead"
        )

        p.setFont("Helvetica-Bold", 14)
        p.drawString(40, y, f"{title}")
        y -= 20
        
        # Add Pitch Status to PDF
        p.setFont("Helvetica-Bold", 10)
        p.setFillColorRGB(0.2, 0.4, 0.8) # Blue color for status
        p.drawString(400, y+5, f"Pitch Status: {pitch_status}")
        p.setFillColorRGB(0, 0, 0) # Back to black
        y -= 5

        p.setFont("Helvetica", 11)
        for k, v in data.items():
            if isinstance(v, (str, int, float)):
                p.drawString(40, y, f"{k}: {v}")
                y -= 14

                if y < 80:
                    p.showPage()
                    y = 750

        p.drawString(40, y, f"---")
        y -= 14
        
        if y < 80:
            p.showPage()
            y = 750
            
    p.showPage()
    p.save()
    buffer.seek(0)

    return Response(
        content=buffer.read(),
        media_type="application/pdf",
        headers={
            "Content-Disposition": f'attachment; filename="{platform}_leads.pdf"'
        }
    )


# -------------------------
# Protected /me
# -------------------------
@app.get("/me")
def get_me(token: HTTPAuthorizationCredentials = Depends(auth_scheme), db: Session = Depends(get_db)):
    try:
        payload = verifying(token.credentials)
    except Exception:
        raise HTTPException(status_code=401, detail="Invalid or expired token")
    email = payload.get("sub")
    if not email:
        raise HTTPException(status_code=401, detail="Invalid token payload")
    user = db.query(User).filter(User.email == email).first()
    if not user:
        raise HTTPException(status_code=401, detail="User not found")
    return user


@app.get("/admin/get-all-users")
def get_all_users(db: Session = Depends(get_db)):
    users = db.query(User).all()
    result = []
    for u in users:
        result.append({
            "email": u.email,
            "credits": u.credits
        })
    return result


# ADMIN: Add credits
@app.post("/admin/add-credits")
def add_credits(data: dict, db: Session = Depends(get_db)):
    email = data.get("email")
    credits = data.get("credits", 0)

    user = db.query(User).filter(User.email == email).first()
    if not user:
        raise HTTPException(status_code=404, detail="User not found")

    user.credits += credits
    db.commit()

    return {"message": "Credits added", "credits": user.credits}


@app.get("/admin/get-plan-requests")
def get_plan_requests(db: Session = Depends(get_db)):
    purchases = db.query(PlanPurchase).order_by(PlanPurchase.id.desc()).all()

    result = []
    for p in purchases:
        result.append({
            "id": p.id,
            "name": p.name,
            "email": p.email,
            "contact_email": p.contact_email,
            "phone": p.phone,
            "message": p.message,
            "plan": p.plan,
            "status": p.status,
            "created_at": p.created_at
        })

    return result

@app.post("/admin/update-plan-status")
def update_plan_status(data: dict, db: Session = Depends(get_db)):
    req_id = data.get("id")
    status = data.get("status")

    purchase = db.query(PlanPurchase).filter(PlanPurchase.id == req_id).first()
    if not purchase:
        raise HTTPException(status_code=404, detail="Request not found")

    purchase.status = status
    db.commit()

    return {"message": "Status updated"}