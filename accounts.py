"""User and rider accounts, kept on the server so they are unique on every device.

The mobile number is the primary key and the email is unique. Log in needs both to match one row.
Database: PostgreSQL when DATABASE_URL is set, otherwise a local SQLite file (for your own computer).
"""
import json, os, re, secrets, sqlite3, threading, time, urllib.request, urllib.error
from contextlib import contextmanager

ROOT = os.path.dirname(os.path.abspath(__file__))
DATABASE_URL = os.environ.get("DATABASE_URL", "").strip()
# Kept outside the website folder so the database can never be downloaded from the site.
SQLITE_PATH = os.environ.get("BINLY_DB") or os.path.join(os.path.expanduser("~"), ".binly", "accounts.db")
ADMIN_KEY = os.environ.get("ADMIN_KEY", "").strip()
PRIVATE_KEY = os.environ.get("EMAILJS_PRIVATE_KEY", "").strip()
ROLES = ("household", "organisation", "collector")
COLS = ("id", "phone", "email", "name", "role", "vehicle", "vehicle_no")
OTP_LIFE, RESEND_WAIT, MAX_TRIES = 300, 30, 5

pending, last_sent, lock = {}, {}, threading.Lock()


class Refused(Exception):
    pass


@contextmanager
def db():
    if DATABASE_URL:
        import psycopg
        con = psycopg.connect(DATABASE_URL, connect_timeout=15)
    else:
        os.makedirs(os.path.dirname(SQLITE_PATH), exist_ok=True)
        con = sqlite3.connect(SQLITE_PATH, timeout=15)

    def run(sql, args=()):
        return con.execute(sql.replace("?", "%s") if DATABASE_URL else sql, args)

    try:
        yield run
        con.commit()
    finally:
        con.close()


def init():
    with db() as run:
        run("""CREATE TABLE IF NOT EXISTS accounts (
            phone TEXT PRIMARY KEY,
            email TEXT NOT NULL UNIQUE,
            id TEXT NOT NULL UNIQUE,
            name TEXT NOT NULL,
            role TEXT NOT NULL,
            vehicle TEXT NOT NULL DEFAULT '',
            vehicle_no TEXT NOT NULL DEFAULT ''
        )""")


def find(where, args):
    with db() as run:
        row = run("SELECT %s FROM accounts WHERE %s" % (", ".join(COLS), where), args).fetchone()
    return dict(zip(COLS, row)) if row else None


def check_free(phone, email):
    if find("phone = ?", (phone,)):
        raise Refused("That mobile number is already registered. Try logging in.")
    if find("email = ?", (email,)):
        raise Refused("That email is already registered. Use a different email or log in.")


def email_settings():
    with open(os.path.join(ROOT, "js", "email-config.js"), encoding="utf-8") as f:
        text = f.read()
    return {k: re.search(k + r':\s*"([^"]*)"', text).group(1) for k in ("serviceId", "templateId", "publicKey")}


def send_email(email, code):
    if not PRIVATE_KEY:
        raise Refused("Email sending is not set up on the server. Set EMAILJS_PRIVATE_KEY (see README.md).")
    k = email_settings()
    expires = time.strftime("%I:%M %p", time.gmtime(time.time() + 19800 + OTP_LIFE))  # India time
    body = {"service_id": k["serviceId"], "template_id": k["templateId"], "user_id": k["publicKey"],
            "accessToken": PRIVATE_KEY,
            "template_params": {"to_email": email, "email": email, "otp": code, "passcode": code, "time": expires}}
    req = urllib.request.Request("https://api.emailjs.com/api/v1.0/email/send", data=json.dumps(body).encode(),
                                 headers={"content-type": "application/json", "user-agent": "Binly"})
    try:
        urllib.request.urlopen(req, timeout=20).close()
    except urllib.error.HTTPError as e:
        print("EmailJS error %s: %s" % (e.code, e.read().decode("utf-8", "replace")[:200]))
        raise Refused("Could not send the email. Please try again.")
    except OSError as e:
        print("EmailJS not reachable: %r" % (e,))
        raise Refused("Could not send the email. Please try again.")


def text(body, key, limit=100):
    return str(body.get(key) or "").strip()[:limit]


def otp_send(body):
    mode, role = body.get("mode"), body.get("role")
    phone, email = text(body, "phone"), text(body, "email").lower()
    if mode not in ("signup", "login") or role not in ROLES:
        raise Refused("That request is not valid.")
    if not re.fullmatch(r"[6-9][0-9]{9}", phone):
        raise Refused("Enter a valid 10-digit mobile number.")
    if not re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", email):
        raise Refused("Enter a valid email address.")
    new = None
    if mode == "signup":
        check_free(phone, email)
        new = {"id": secrets.token_hex(8), "phone": phone, "email": email, "name": text(body, "name"), "role": role,
               "vehicle": text(body, "vehicle", 40), "vehicle_no": text(body, "vehicleNo", 20).upper()}
        if len(new["name"]) < 2:
            raise Refused("Enter your name.")
        if role == "collector" and len(new["vehicle_no"]) < 4:
            raise Refused("Enter your vehicle number.")
    elif not find("phone = ? AND email = ? AND role = ?", (phone, email, role)):
        raise Refused("That mobile number and email don’t match any account. Check both or register first.")

    now = time.time()
    with lock:
        for t in [t for t, p in pending.items() if now > p["expires"]]:
            del pending[t]
        if now - last_sent.get(email, 0) < RESEND_WAIT:
            raise Refused("Please wait 30 seconds before asking for another OTP.")
        last_sent[email] = now
    code = "%06d" % (100000 + secrets.randbelow(900000))
    try:
        send_email(email, code)
    except Refused:
        with lock:
            last_sent.pop(email, None)
        raise
    token = secrets.token_urlsafe(24)
    with lock:
        pending[token] = {"code": code, "expires": now + OTP_LIFE, "tries": 0, "new": new, "phone": phone}
    return {"token": token}


def otp_verify(body):
    token, otp = text(body, "token"), text(body, "otp", 6)
    with lock:
        p = pending.get(token)
        if not p or time.time() > p["expires"]:
            raise Refused("That OTP has expired. Tap Resend OTP.")
        p["tries"] += 1
        if p["tries"] > MAX_TRIES:
            del pending[token]
            raise Refused("Too many wrong tries. Tap Resend OTP.")
        if not secrets.compare_digest(p["code"].encode(), otp.encode()):
            raise Refused("That OTP is not correct.")
        del pending[token]
    new = p["new"]
    if new:
        try:
            with db() as run:
                run("INSERT INTO accounts (%s) VALUES (%s)" % (", ".join(COLS), ", ".join("?" * len(COLS))),
                    tuple(new[c] for c in COLS))
        except Exception:
            check_free(new["phone"], new["email"])  # someone else registered it in the meantime
            raise
    user = find("phone = ?", (p["phone"],))
    if not user:
        raise Refused("That account no longer exists.")
    return {"user": user}


def check_admin(body):
    if not ADMIN_KEY:
        raise Refused("Set ADMIN_KEY on the server first (see README.md).")
    if not secrets.compare_digest(ADMIN_KEY.encode(), text(body, "key", 200).encode()):
        time.sleep(1)  # slows down guessing
        raise Refused("Wrong admin key.")


def admin_list(body):
    check_admin(body)
    with db() as run:
        rows = run("SELECT %s FROM accounts ORDER BY name" % ", ".join(COLS)).fetchall()
    return {"accounts": [dict(zip(COLS, r)) for r in rows]}


def admin_remove(body):
    check_admin(body)
    with db() as run:
        run("DELETE FROM accounts WHERE phone = ?", (text(body, "phone"),))
    return {"ok": True}


ROUTES = {"/api/otp/send": otp_send, "/api/otp/verify": otp_verify,
          "/api/accounts/list": admin_list, "/api/accounts/remove": admin_remove}
