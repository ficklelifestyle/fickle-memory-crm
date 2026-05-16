# Fickle Memory Lab CRM

A lightweight web-based CRM for Fickle Memory Lab.

## What it tracks
- Customers
- Memory capsules / future letters / breakup museum items / chapter boxes
- Storage codes and pigeonhole/drawer/archive locations
- Open dates and reminder dates
- Monthly storage plan and payment status
- Notes, status updates, exports

## Quick start

```bash
cd fickle_memory_crm
python -m venv .venv
source .venv/bin/activate  # Mac/Linux
# Windows: .venv\Scripts\activate
pip install -r requirements.txt
uvicorn app:app --reload
```

Open:

```text
http://127.0.0.1:8000
```

Default login:

```text
username: admin
password: fickle2026
```

Change the password before real use:

```bash
export CRM_ADMIN_PASSWORD="your-new-password"
export CRM_SECRET_KEY="a-long-random-secret-key"
```

## Database
The app creates a local SQLite database automatically:

```text
fickle_crm.db
```

Back up this file daily.

## Deployment suggestion
For real operations, run this on a small cloud server or internal computer with automatic backup. Later upgrades can include LINE reminders, QR code check-in, customer portal, and multi-user permissions.

## Android install option (PWA)

This version can be installed on Android as a Progressive Web App after the server is running on HTTPS or on a local trusted network.

### Test on the same computer
Open: `http://127.0.0.1:8000`

### Use from Android on the same Wi-Fi
1. Start the server with network access:
   `uvicorn app:app --host 0.0.0.0 --port 8000`
2. Find the computer's local IP address, for example `192.168.1.50`.
3. On Android Chrome, open `http://192.168.1.50:8000`.
4. Tap Chrome menu `⋮` > `Add to Home screen` or `Install app`.

### For real business use
Deploy to a cloud server with HTTPS, then staff can install it from Chrome as an app icon on Android. This is recommended over installing only on one Android device because your data stays centralised and all staff can access the same records.
