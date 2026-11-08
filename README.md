# KV Salon Studio

Flask salon website. Existing visual pages and styling are retained. Added persistent contact enquiries and optional SMTP email notifications for appointment requests, confirmations, and contact enquiries.

## Run locally on Windows

Open the `KV_Salon_Studio` folder in VS Code. In the VS Code terminal:

```powershell
py -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
```

Copy `.env.example` to `.env`. Set a unique `SECRET_KEY` (long random value). To enable email, fill the SMTP settings described below. Do not share `.env` or commit it to GitHub.

Create the first admin account:

```powershell
flask --app app create-admin
```

Choose a username and a strong password of at least 12 characters. Then run:

```powershell
flask --app app run
```

Open `http://127.0.0.1:5000`; admin login is `http://127.0.0.1:5000/admin/login`.

## Email notifications

Email is sent only when SMTP settings are configured:
- `SMTP_HOST=smtp.gmail.com`
- `SMTP_PORT=587`
- `SMTP_USE_TLS=1`
- `SMTP_USERNAME=your Gmail address`
- `SMTP_PASSWORD=your Google App Password` (not your normal Gmail password)
- `MAIL_FROM=your Gmail address`
- `SALON_NOTIFICATION_EMAIL=address where salon owner receives notifications`

For Gmail, enable 2-Step Verification and create an App Password in Google Account security settings. If App Passwords are not available for the account, use another SMTP email provider. Keep credentials private.

Behaviour:
- New appointment: owner notification email; customer acknowledgement email if customer entered an email address.
- Admin changes booking to Confirmed: customer confirmation email if an email address was provided.
- New contact form: enquiry saved in database and owner notification email sent.
- Email delivery needs internet and valid SMTP credentials. A booking is saved even if email delivery fails; check the terminal logs and SMTP settings.

## WhatsApp

The dashboard provides click-to-chat links with pre-filled booking/enquiry messages. These open WhatsApp for the admin to review and manually send. A personal WhatsApp account cannot be used by this website to send messages silently/automatically. Automated WhatsApp notifications require a properly configured Meta WhatsApp Business Platform account, phone number setup and approved templates. The existing marketing-offer sender remains optional and only targets customers who explicitly opted in.

## Database

SQLite file `salon.db` is created automatically in Flask's instance folder on first run. Appointments, services, offers, and contact enquiries are stored there. Back up this file regularly. The new contact-enquiry table is created automatically. For production, use persistent hosting storage or managed PostgreSQL and test backups/restores.

## Important before public launch

- Set a strong `SECRET_KEY`; never use the development fallback.
- Use HTTPS and set `COOKIE_SECURE=1` only after HTTPS is configured.
- Do not commit `.env`, database files, passwords, or API tokens.
- Use a production WSGI server/hosting platform; localhost is not publicly accessible.
- Test with your own email address before accepting real bookings.
- This is an application starter, not a security audit or guarantee of production readiness.
