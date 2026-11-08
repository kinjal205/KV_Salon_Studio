import os, re, smtplib
from email.message import EmailMessage
from urllib.parse import quote
from datetime import datetime, date
from functools import wraps
import click, requests
from dotenv import load_dotenv
from flask import Flask, abort, flash, redirect, render_template, request, url_for, session
from flask_limiter import Limiter
from flask_limiter.util import get_remote_address
from flask_sqlalchemy import SQLAlchemy
from flask_wtf.csrf import CSRFProtect
from werkzeug.security import check_password_hash, generate_password_hash

load_dotenv()
app = Flask(__name__)
app.config.update(
    SECRET_KEY=os.environ.get("SECRET_KEY", "development-only-change-me"),
    SQLALCHEMY_DATABASE_URI=os.environ.get("DATABASE_URL", "sqlite:///salon.db"),
    SQLALCHEMY_TRACK_MODIFICATIONS=False,
    SESSION_COOKIE_HTTPONLY=True, SESSION_COOKIE_SAMESITE="Lax",
    SESSION_COOKIE_SECURE=os.environ.get("COOKIE_SECURE", "0") == "1",
    PERMANENT_SESSION_LIFETIME=1800, MAX_CONTENT_LENGTH=2 * 1024 * 1024,
)
db = SQLAlchemy(app)
csrf = CSRFProtect(app)
limiter = Limiter(get_remote_address, app=app, default_limits=["300 per day", "80 per hour"])
PHONE_RE = re.compile(r"^[6-9]\d{9}$")
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def send_email(to_email, subject, body):
    """Send email using SMTP credentials stored in .env."""
    host = os.environ.get("SMTP_HOST")
    port = int(os.environ.get("SMTP_PORT", "587"))
    username = os.environ.get("SMTP_USERNAME")
    password = os.environ.get("SMTP_PASSWORD")
    sender = os.environ.get("MAIL_FROM") or username
    if not all([host, username, password, sender, to_email]):
        app.logger.warning("Email skipped: SMTP or recipient is not configured.")
        return False
    msg = EmailMessage()
    msg["Subject"], msg["From"], msg["To"] = subject, sender, to_email
    msg.set_content(body)
    try:
        if os.environ.get("SMTP_USE_SSL", "0") == "1":
            with smtplib.SMTP_SSL(host, port, timeout=15) as server:
                server.login(username, password)
                server.send_message(msg)
        else:
            with smtplib.SMTP(host, port, timeout=15) as server:
                server.ehlo()
                if os.environ.get("SMTP_USE_TLS", "1") == "1":
                    server.starttls()
                    server.ehlo()
                server.login(username, password)
                server.send_message(msg)
        return True
    except Exception:
        app.logger.exception("Email delivery failed")
        return False


def salon_email():
    return os.environ.get("SALON_NOTIFICATION_EMAIL", "").strip()


def booking_email_text(booking, heading):
    return (
        f"{heading}\n\nCustomer: {booking.customer_name}\n"
        f"Mobile: {booking.mobile}\nEmail: {booking.email or 'Not provided'}\n"
        f"Service: {booking.service.name}\n"
        f"Date: {booking.appointment_date.strftime('%d %b %Y')}\n"
        f"Time: {booking.appointment_time.strftime('%I:%M %p')}\n"
        f"Status: {booking.status}\nNotes: {booking.notes or 'None'}\n\n"
        "This is a request and is not confirmed until the salon confirms it."
    )

class Admin(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(80), unique=True, nullable=False)
    password_hash = db.Column(db.String(255), nullable=False)

class Service(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(120), nullable=False)
    category = db.Column(db.String(80), nullable=False, default="General")
    description = db.Column(db.String(500), nullable=False, default="")
    price = db.Column(db.Integer, nullable=False, default=0)
    duration_minutes = db.Column(db.Integer, nullable=False, default=60)
    active = db.Column(db.Boolean, nullable=False, default=True)

class Appointment(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    customer_name = db.Column(db.String(100), nullable=False)
    mobile = db.Column(db.String(10), nullable=False, index=True)
    email = db.Column(db.String(150))
    service_id = db.Column(db.Integer, db.ForeignKey("service.id"), nullable=False)
    appointment_date = db.Column(db.Date, nullable=False, index=True)
    appointment_time = db.Column(db.Time, nullable=False)
    notes = db.Column(db.String(500))
    marketing_consent = db.Column(db.Boolean, nullable=False, default=False)
    status = db.Column(db.String(20), nullable=False, default="Pending")
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)
    service = db.relationship("Service")

class ContactEnquiry(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(100), nullable=False)
    mobile = db.Column(db.String(10), nullable=False, index=True)
    message = db.Column(db.String(1000), nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)


class Offer(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    title = db.Column(db.String(120), nullable=False)
    message = db.Column(db.String(500), nullable=False)
    active = db.Column(db.Boolean, nullable=False, default=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)

@app.context_processor
def template_globals():
    return {"today": date.today().isoformat(), "now_year": date.today().year, "quote": quote}

def admin_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if not session.get("admin_id"):
            flash("Please sign in to access the admin area.", "warning")
            return redirect(url_for("admin_login", next=request.path))
        return view(*args, **kwargs)
    return wrapped

@app.after_request
def security_headers(response):
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    response.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
    response.headers["Content-Security-Policy"] = (
        "default-src 'self'; img-src 'self' data: https:; "
        "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; "
        "font-src 'self' https://fonts.gstatic.com; script-src 'self'; "
        "connect-src 'self'; frame-ancestors 'none'; base-uri 'self'; form-action 'self'"
    )
    if request.is_secure:
        response.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
    return response

@app.cli.command("create-admin")
@click.option("--username", prompt=True)
@click.password_option()
def create_admin(username, password):
    """Create or reset the salon administrator."""
    if len(username.strip()) < 3 or len(password) < 12:
        raise click.ClickException("Username must be 3+ characters and password 12+ characters.")
    admin = Admin.query.filter_by(username=username.strip()).first()
    if admin is None:
        admin = Admin(username=username.strip(), password_hash=generate_password_hash(password))
        db.session.add(admin)
    else:
        admin.password_hash = generate_password_hash(password)
    db.session.commit()
    click.echo("Admin account is ready.")

@app.route("/")
def home():
    services = Service.query.filter_by(active=True).order_by(Service.category, Service.name).limit(6).all()
    offers = Offer.query.filter_by(active=True).order_by(Offer.created_at.desc()).limit(3).all()
    return render_template("index.html", services=services, offers=offers)

@app.route("/about")
def about():
    return render_template("about.html")

@app.route("/services")
def services():
    items = Service.query.filter_by(active=True).order_by(Service.category, Service.name).all()
    return render_template("services.html", services=items)

@app.route("/appointment", methods=["GET", "POST"])
@limiter.limit("10 per hour", methods=["POST"])
def appointment():
    available = Service.query.filter_by(active=True).order_by(Service.name).all()
    if request.method == "POST":
        name = request.form.get("customer_name", "").strip()
        mobile = request.form.get("mobile", "").strip()
        email = request.form.get("email", "").strip().lower()
        service_id = request.form.get("service_id", type=int)
        try:
            chosen_date = datetime.strptime(request.form.get("appointment_date", ""), "%Y-%m-%d").date()
            chosen_time = datetime.strptime(request.form.get("appointment_time", ""), "%H:%M").time()
        except ValueError:
            flash("Choose a valid appointment date and time.", "danger")
            return render_template("appointment.html", services=available, form=request.form), 400
        service = db.session.get(Service, service_id) if service_id else None
        if not name or len(name) > 100 or not PHONE_RE.fullmatch(mobile):
            flash("Enter your name and a valid 10-digit Indian mobile number.", "danger")
            return render_template("appointment.html", services=available, form=request.form), 400
        if email and (len(email) > 150 or not EMAIL_RE.fullmatch(email)):
            flash("Enter a valid email address.", "danger")
            return render_template("appointment.html", services=available, form=request.form), 400
        if not service or not service.active or chosen_date < date.today():
            flash("Choose an available service and a date that is not in the past.", "danger")
            return render_template("appointment.html", services=available, form=request.form), 400
        taken = Appointment.query.filter_by(service_id=service.id, appointment_date=chosen_date,
                 appointment_time=chosen_time).filter(Appointment.status.in_(["Pending", "Confirmed"])).first()
        if taken:
            flash("That service slot is already requested. Choose another time.", "warning")
            return render_template("appointment.html", services=available, form=request.form), 409
        booking = Appointment(customer_name=name, mobile=mobile, email=email or None,
            service_id=service.id, appointment_date=chosen_date, appointment_time=chosen_time,
            notes=request.form.get("notes", "").strip()[:500],
            marketing_consent=request.form.get("marketing_consent") == "yes")
        db.session.add(booking)
        db.session.commit()
        owner_mail_ok = send_email(salon_email(), f"New salon appointment request #{booking.id}",
                                   booking_email_text(booking, "New appointment request received")) if salon_email() else False
        customer_mail_ok = send_email(booking.email, "We received your KV Salon Studio appointment request",
                                      booking_email_text(booking, "Thank you. Your appointment request has been received")) if booking.email else None
        if owner_mail_ok:
            flash("Appointment saved. Salon notification email sent.", "success")
        else:
            app.logger.warning("Booking #%s saved, but owner notification email was not sent. Check SMTP configuration.", booking.id)
            flash("Appointment saved, but salon email could not be sent. Please check SMTP settings in .env.", "warning")
        if booking.email and not customer_mail_ok:
            flash("Customer acknowledgement email could not be sent. Check SMTP settings.", "warning")
        return redirect(url_for("appointment"))
    return render_template("appointment.html", services=available, form={})

@app.route("/contact", methods=["GET", "POST"])
@limiter.limit("8 per hour", methods=["POST"])
def contact():
    if request.method == "POST":
        name = request.form.get("name", "").strip()
        mobile = request.form.get("mobile", "").strip()
        message = request.form.get("message", "").strip()
        if not name or len(name) > 100 or not PHONE_RE.fullmatch(mobile) or not message or len(message) > 1000:
            flash("Complete the form with a valid mobile number and message.", "danger")
            return render_template("contact.html"), 400
        enquiry = ContactEnquiry(name=name, mobile=mobile, message=message)
        db.session.add(enquiry)
        db.session.commit()
        mail_ok = send_email(salon_email(), f"New KV Salon Studio enquiry #{enquiry.id}",
                             f"New contact enquiry received\n\nName: {name}\nMobile: {mobile}\nMessage: {message}") if salon_email() else False
        flash("Thank you. Your enquiry has been received." if mail_ok else
              "Your enquiry was saved, but the salon email could not be sent. Please check SMTP settings.",
              "success" if mail_ok else "warning")
        return redirect(url_for("contact"))
    return render_template("contact.html")

@app.route("/admin/login", methods=["GET", "POST"])
@limiter.limit("5 per minute", methods=["POST"])
def admin_login():
    if session.get("admin_id"):
        return redirect(url_for("admin_dashboard"))
    if request.method == "POST":
        admin = Admin.query.filter_by(username=request.form.get("username", "").strip()).first()
        if admin and check_password_hash(admin.password_hash, request.form.get("password", "")):
            session.clear()
            session["admin_id"] = admin.id
            session["admin_username"] = admin.username
            session.permanent = True
            destination = request.args.get("next", "")
            if not destination.startswith("/") or destination.startswith("//"):
                destination = url_for("admin_dashboard")
            return redirect(destination)
        flash("Invalid username or password.", "danger")
    return render_template("admin_login.html")

@app.route("/admin/logout", methods=["POST"])
@admin_required
def admin_logout():
    session.clear()
    flash("You have been signed out.", "success")
    return redirect(url_for("home"))

@app.route("/admin/test-email", methods=["POST"])
@admin_required
def admin_test_email():
    recipient = salon_email()
    if not recipient:
        flash("SALON_NOTIFICATION_EMAIL is blank in .env. Add the salon owner's email and restart Flask.", "danger")
    else:
        ok = send_email(recipient, "KV Salon Studio - SMTP test", 
                        "This is a test email from KV Salon Studio. Your SMTP settings are working.")
        flash("Test email sent. Check Inbox and Spam." if ok else
              "Test email failed. Check the Flask terminal for the SMTP error and verify Gmail App Password.",
              "success" if ok else "danger")
    return redirect(url_for("admin_dashboard"))

@app.route("/admin")
@admin_required
def admin_dashboard():
    bookings = Appointment.query.order_by(Appointment.created_at.desc()).all()
    return render_template("admin_dashboard.html", bookings=bookings,
        total=Appointment.query.count(), pending=Appointment.query.filter_by(status="Pending").count(),
        today_count=Appointment.query.filter_by(appointment_date=date.today()).count(),
        services=Service.query.order_by(Service.name).all(),
        offers=Offer.query.order_by(Offer.created_at.desc()).all(),
        enquiries=ContactEnquiry.query.order_by(ContactEnquiry.created_at.desc()).all(),
        enquiry_total=ContactEnquiry.query.count())

@app.route("/admin/booking/<int:booking_id>/status", methods=["POST"])
@admin_required
def update_booking(booking_id):
    booking = db.get_or_404(Appointment, booking_id)
    status = request.form.get("status")
    if status not in {"Pending", "Confirmed", "Cancelled", "Completed"}:
        abort(400)
    previous_status = booking.status
    booking.status = status
    db.session.commit()
    confirmation_ok = None
    if status == "Confirmed" and previous_status != "Confirmed" and booking.email:
        confirmation_ok = send_email(booking.email, "Your KV Salon Studio appointment is confirmed",
                   f"Hello {booking.customer_name},\n\nYour appointment is confirmed.\n\n"
                   f"Service: {booking.service.name}\n"
                   f"Date: {booking.appointment_date.strftime('%d %b %Y')}\n"
                   f"Time: {booking.appointment_time.strftime('%I:%M %p')}\n\n"
                   "Thank you for choosing KV Salon Studio.")
    if confirmation_ok is False:
        flash("Status updated, but customer confirmation email failed. Check SMTP settings.", "warning")
    else:
        flash("Appointment status updated.", "success")
    return redirect(url_for("admin_dashboard"))

@app.route("/admin/services", methods=["POST"])
@admin_required
def add_service():
    name, category = request.form.get("name", "").strip(), request.form.get("category", "").strip()
    try:
        price = int(request.form.get("price", "0"))
        duration = int(request.form.get("duration_minutes", "60"))
    except ValueError:
        flash("Price and duration must be numbers.", "danger")
        return redirect(url_for("admin_dashboard"))
    if not name or not category or len(name) > 120 or price < 0 or not 10 <= duration <= 600:
        flash("Check the service details.", "danger")
        return redirect(url_for("admin_dashboard"))
    db.session.add(Service(name=name, category=category[:80], description=request.form.get("description", "").strip()[:500], price=price, duration_minutes=duration))
    db.session.commit()
    flash("Service added.", "success")
    return redirect(url_for("admin_dashboard"))

@app.route("/admin/services/<int:service_id>/toggle", methods=["POST"])
@admin_required
def toggle_service(service_id):
    item = db.get_or_404(Service, service_id)
    item.active = not item.active
    db.session.commit()
    flash("Service visibility updated.", "success")
    return redirect(url_for("admin_dashboard"))

@app.route("/admin/offers", methods=["POST"])
@admin_required
def add_offer():
    title, message = request.form.get("title", "").strip(), request.form.get("message", "").strip()
    if not title or not message or len(title) > 120 or len(message) > 500:
        flash("Enter a valid offer title and message.", "danger")
        return redirect(url_for("admin_dashboard"))
    db.session.add(Offer(title=title, message=message))
    db.session.commit()
    flash("Offer created. It has not been sent yet.", "success")
    return redirect(url_for("admin_dashboard"))

@app.route("/admin/offers/<int:offer_id>/toggle", methods=["POST"])
@admin_required
def toggle_offer(offer_id):
    offer = db.get_or_404(Offer, offer_id)
    offer.active = not offer.active
    db.session.commit()
    flash("Offer status updated.", "success")
    return redirect(url_for("admin_dashboard"))

@app.route("/admin/offers/<int:offer_id>/send", methods=["POST"])
@admin_required
@limiter.limit("2 per hour")
def send_offer(offer_id):
    offer = db.get_or_404(Offer, offer_id)
    token, phone_id = os.environ.get("WHATSAPP_ACCESS_TOKEN"), os.environ.get("WHATSAPP_PHONE_NUMBER_ID")
    template, language = os.environ.get("WHATSAPP_TEMPLATE_NAME"), os.environ.get("WHATSAPP_TEMPLATE_LANGUAGE", "en")
    if not all([token, phone_id, template]):
        flash("WhatsApp API is not configured. Add Meta API credentials and an approved template in server environment variables.", "warning")
        return redirect(url_for("admin_dashboard"))
    recipients = db.session.query(Appointment.mobile).filter(Appointment.marketing_consent.is_(True)).distinct().all()
    sent = failed = 0
    endpoint = f"https://graph.facebook.com/v21.0/{phone_id}/messages"
    headers = {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}
    for (mobile,) in recipients:
        payload = {"messaging_product": "whatsapp", "to": "91" + mobile, "type": "template",
            "template": {"name": template, "language": {"code": language}, "components": [{"type": "body",
            "parameters": [{"type": "text", "text": offer.title}, {"type": "text", "text": offer.message}]}]}}
        try:
            response = requests.post(endpoint, headers=headers, json=payload, timeout=12)
            if response.ok: sent += 1
            else: failed += 1
        except requests.RequestException:
            failed += 1
    flash(f"WhatsApp send completed. API accepted: {sent}; failed: {failed}.", "success" if not failed else "warning")
    return redirect(url_for("admin_dashboard"))

@app.errorhandler(404)
def not_found(_error):
    return render_template("error.html", code=404, message="The page could not be found."), 404

@app.errorhandler(500)
def server_error(_error):
    db.session.rollback()
    return render_template("error.html", code=500, message="Something went wrong. Please try again later."), 500

with app.app_context():
    db.create_all()
    if Service.query.count() == 0:
        db.session.add_all([
            Service(name="Hair Cut & Styling", category="Hair", description="A tailored cut and finish for your style.", price=500, duration_minutes=45),
            Service(name="Hair Spa", category="Hair", description="A relaxing nourishing hair treatment.", price=1200, duration_minutes=60),
            Service(name="Skin Facial", category="Skin", description="A refreshing facial selected for your skin needs.", price=1500, duration_minutes=75),
            Service(name="Bridal Makeup", category="Makeup", description="Makeup consultation and bridal-ready styling.", price=7500, duration_minutes=180),
            Service(name="Manicure & Nail Art", category="Nails", description="Nail care with a polished finish.", price=800, duration_minutes=60),
        ])
        db.session.commit()

if __name__ == "__main__":
    app.run(debug=os.environ.get("FLASK_DEBUG", "0") == "1")
