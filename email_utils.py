# email_utils.py
import smtplib
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from config import SMTP_EMAIL, SMTP_PASSWORD, SMTP_SERVER, SMTP_PORT

def send_verification_email(to_email: str, code: str):
    subject = "LeadGen — Your email verification code"
    # simple HTML
    html = f"""
    <html>
      <body style="font-family: Arial, sans-serif; color: #111;">
        <div style="max-width:600px; margin:0 auto; padding:20px;">
          <h2 style="color:#3730A3;">LeadGen — Email Verification</h2>
          <p>Your verification code is:</p>
          <div style="font-size:28px; font-weight:700; color:#111; background:#eef2ff; padding:12px 18px; display:inline-block; border-radius:8px;">
            {code}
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
        server.sendmail(SMTP_EMAIL, to_email, msg.as_string())
        server.quit()
    except Exception as e:
        # For production, log this properly
        print("Failed to send email:", e)
        raise
