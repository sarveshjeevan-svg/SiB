# =========================================================
# LEARNING PORTAL - FLASK APP ENTRY (Cloud Run + Local)
# =========================================================

import os
import json
from datetime import datetime, timedelta, timezone
import random
import string
import time
import sqlite3
import pytz  # add this import at the top if not already
from flask import Flask, render_template, request, redirect, url_for, flash, session, make_response, jsonify
from flask_sqlalchemy import SQLAlchemy
from google.cloud import storage
from werkzeug.security import generate_password_hash, check_password_hash
from werkzeug.utils import secure_filename
from datetime import datetime


# =========================================================
# INITIALIZATION
# =========================================================
app = Flask(__name__)
app.secret_key = os.getenv("SECRET_KEY", "learning_portal_secret")

BASE_DIR = os.path.abspath(os.path.dirname(__file__))
DATA_DIR = os.path.join(BASE_DIR, "data")
os.makedirs(DATA_DIR, exist_ok=True)
# =========================================================
# FILE PATH DEFINITIONS
# =========================================================
ADMIN_FILE = os.path.join(DATA_DIR, "admin_credentials.json")
BACKUP_FILE = os.path.join(DATA_DIR, "users_backup.json")


IS_CLOUD_RUN = os.getenv("K_SERVICE") is not None
BUCKET_NAME = os.getenv("GCS_BUCKET_NAME", "learning-portal-sync")

print(f"☁️ Running on Cloud Run: {IS_CLOUD_RUN}")
print(f"📦 Using bucket: {BUCKET_NAME}")
print(f"🗂 Data directory: {DATA_DIR}")
# =========================================================
# SESSION CONFIGURATION
# =========================================================
SESSION_TIMEOUT_SECONDS = 5 * 60  # 5 minutes inactivity timeout

# =========================================================
# GOOGLE CLOUD STORAGE HELPERS
# =========================================================
def sync_from_gcs(bucket_name=BUCKET_NAME):
    """Download latest JSON files from GCS to local data folder."""
    try:
        client = storage.Client()
        bucket = client.bucket(bucket_name)
        blobs = bucket.list_blobs(prefix="data/")
        for blob in blobs:
            filename = os.path.basename(blob.name)
            if filename:
                dest = os.path.join(DATA_DIR, filename)
                blob.download_to_filename(dest)
                print(f"✅ Synced {filename} from GCS")
        print("✅ All JSON files synced successfully.")
    except Exception as e:
        print("⚠️ sync_from_gcs failed:", e)

def backup_to_gcs(bucket_name=BUCKET_NAME):
    """Upload local JSON files to GCS for backup."""
    try:
        client = storage.Client()
        bucket = client.bucket(bucket_name)
        for f in os.listdir(DATA_DIR):
            if f.endswith(".json"):
                path = os.path.join(DATA_DIR, f)
                blob = bucket.blob(f"data/{f}")
                blob.upload_from_filename(path)
                print(f"☁️ Uploaded {f}")
        print("✅ Backup completed successfully.")
    except Exception as e:
        print("⚠️ backup_to_gcs failed:", e)

# Run once at startup
try:
    sync_from_gcs(BUCKET_NAME)
except Exception as e:
    print("⚠️ Startup sync skipped:", e)

# =========================================================
# DATABASE CONFIGURATION
# =========================================================
BASE_DIR = os.path.abspath(os.path.dirname(__file__))
IS_CLOUD_RUN = os.environ.get("K_SERVICE") is not None
DB_DIR = os.path.join("/tmp", "db") if IS_CLOUD_RUN else os.path.join(BASE_DIR, "db")
os.makedirs(DB_DIR, exist_ok=True)
DB_PATH = os.path.join(DB_DIR, "learning_portal.db")

app.config["SQLALCHEMY_DATABASE_URI"] = f"sqlite:///{DB_PATH}"
app.config["SQLALCHEMY_TRACK_MODIFICATIONS"] = False
app.config["SECRET_KEY"] = "dev-secret-key"

db = SQLAlchemy(app)

print(f"🗂 Database path in use: {DB_PATH}")


# =========================================================
# DATABASE MODELS
# =========================================================
class User(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(120), nullable=False)
    mobile = db.Column(db.String(20))
    email = db.Column(db.String(120))
    username = db.Column(db.String(50), unique=True, nullable=False)
    password_hash = db.Column(db.String(255), nullable=False)  # 👈 secure password storage
    role = db.Column(db.String(20), default="user")            # "user" or "admin"
    session_token = db.Column(db.String(255))
    last_active = db.Column(db.Float, default=0)

    # ✅ Set password safely
    def set_password(self, password):
        self.password_hash = generate_password_hash(password)

    # ✅ Check password during login
    def check_password(self, password):
        return check_password_hash(self.password_hash, password)


class QuizAttempt(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=False)
    section = db.Column(db.String(100), nullable=False)
    score = db.Column(db.Integer, nullable=False)
    total = db.Column(db.Integer, nullable=False)
    timestamp = db.Column(db.DateTime, default=datetime.utcnow)
#=================User session Class - Log Model========================
class UserSessionLog(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("user.id"))
    login_time = db.Column(db.DateTime, default=datetime.utcnow)
    logout_time = db.Column(db.DateTime, nullable=True)

#============end of user session class===================

# =========================================================
# INITIALIZATION / BACKUP / RESTORE
# =========================================================
def ensure_admin_from_file():
    if not os.path.exists(ADMIN_FILE):
        creds = {
            "username": "admin",
            "password": "Admin@123",
            "name": "Administrator",
            "mobile": "9999999999",
            "email": "admin@example.com"
        }
        with open(ADMIN_FILE, "w") as f:
            json.dump(creds, f, indent=4)

    with open(ADMIN_FILE) as f:
        creds = json.load(f)

    admin = User.query.filter_by(username=creds["username"]).first()
    if admin:
        return
    admin = User(
        name=creds["name"],
        mobile=creds["mobile"],
        email=creds["email"],
        username=creds["username"],
        role="admin"
    )
    admin.set_password(creds["password"])
    db.session.add(admin)
    db.session.commit()
    print("Admin created from admin_credentials.json.")

def backup_users():
    users = User.query.filter(User.role != "admin").all()
    data = [{
        "name": u.name,
        "mobile": u.mobile,
        "email": u.email,
        "username": u.username,
        "password_hash": u.password_hash,
        "role": u.role
    } for u in users]
    with open(BACKUP_FILE, "w") as f:
        json.dump(data, f, indent=4)
    print("Users backed up.")
    backup_to_gcs()


def restore_users():
    """
    Restore user accounts from local users_backup.json.
    Skips duplicates and merges safely without aborting.
    """
    if not os.path.exists(BACKUP_FILE) or os.path.getsize(BACKUP_FILE) == 0:
        print("⚠️ users_backup.json missing or empty; skipping restore.")
        return

    try:
        with open(BACKUP_FILE) as f:
            data = json.load(f)
    except Exception as e:
        print("⚠️ Failed to read users_backup.json:", e)
        return

    if not data:
        print("⚠️ No user data found in backup.")
        return

    added_count = 0
    skipped_count = 0

    for u in data:
        username = u.get("username")
        mobile = u.get("mobile")

        # Skip if username or mobile already exists
        existing = User.query.filter(
            (User.username == username) | (User.mobile == mobile)
        ).first()
        if existing:
            skipped_count += 1
            continue

        try:
            new_user = User(
                name=u.get("name"),
                mobile=u.get("mobile"),
                email=u.get("email"),
                username=username,
                role=u.get("role", "user"),
                password_hash=u.get("password_hash"),
            )
            db.session.add(new_user)
            added_count += 1
        except Exception as e:
            print(f"⚠️ Skipped problematic user ({username}):", e)
            db.session.rollback()
            continue

    try:
        db.session.commit()
        print(f"✅ Added {added_count} new users, skipped {skipped_count} duplicates.")
    except Exception as e:
        db.session.rollback()
        print("⚠️ Final commit failed:", e)


def clear_all_sessions():
    """Force logout for all users and admins when the app starts or when requested."""
    with app.app_context():
        try:
            for u in User.query.all():
                u.session_token = None
                u.last_active = 0
            db.session.commit()
            print("🧹 Cleared all user/admin sessions.")
        except Exception as e:
            print("⚠️ Could not clear sessions:", e)

def init_database():
    with app.app_context():
        db.create_all()
        # migrate columns if missing
        conn = sqlite3.connect(DB_PATH)
        cursor = conn.cursor()
        try:
            cursor.execute("ALTER TABLE user ADD COLUMN session_token TEXT;")
        except sqlite3.OperationalError:
            pass
        try:
            cursor.execute("ALTER TABLE user ADD COLUMN last_active FLOAT DEFAULT 0;")
        except sqlite3.OperationalError:
            pass
        conn.commit()
        conn.close()

        # If Cloud Run, try pulling backup first
        if IS_CLOUD_RUN:
            try:
                sync_from_gcs()
            except Exception as e:
                print("⚠️ Could not sync from GCS at init:", e)

        ensure_admin_from_file()
        restore_users()
        print("✅ Database initialized successfully.")

# =========================================================
# HELPERS
# =========================================================
def gen_pw(n=8):
    return "".join(random.choice(string.ascii_letters + string.digits) for _ in range(n))

def gen_token(n=48):
    return "".join(random.choice(string.ascii_letters + string.digits) for _ in range(n))

# load questions and format options correctly (avoids 0.5 -> 0.5 problems)
def load_questions_from_excel(fp="static/data/questions.xlsx"):
    try:
        import pandas as pd
    except Exception:
        print("Pandas not available.")
        return []

    if not os.path.exists(fp):
        print("questions.xlsx not found:", fp)
        return []

    try:
        df = pd.read_excel(fp)
    except Exception as e:
        print("Failed to read excel:", e)
        return []

    def format_option(val):
        try:
            if pd.isna(val):
                return ""
        except Exception:
            pass
        # numeric handling
        try:
            if isinstance(val, (int, float)):
                if 0 < val < 1:
                    return f"{val * 100:.0f}%"
                # if integer-valued floats or ints, show without .0
                v = float(val)
                if v.is_integer():
                    return str(int(v))
                return str(val)
        except Exception:
            pass
        return str(val).strip()

    questions = []
    for _, r in df.iterrows():
        section = str(r.get("section", "")).strip()
        question = str(r.get("question", "")).strip()
        if not section or not question:
            continue

        # Load options normally
        options = [format_option(r.get(f"option{i}", "")) for i in range(1, 5)]
    
        # Load answer normally
        answer = str(r.get("answer", "")).strip()

        # ⭐ NEW — Load image column if present
        image = ""
        if "image" in df.columns:
            image = str(r.get("image", "")).strip()
        elif "images" in df.columns:
            image = str(r.get("images", "")).strip()

        questions.append({
            "section": section,
            "question": question,
            "options": options,
            "answer": answer,
            "image": image   # <-- THIS LINE IS THE KEY
        })

    print(f"✅ Loaded {len(questions)} questions from Excel.")
    return questions

# =========================================================
# ROUTES
# =========================================================
@app.route("/")
def home():
    return render_template("index.html")

# =========================================================
# 🧑‍💼 ADMIN LOGIN ROUTE
# =========================================================
@app.route("/admin-login", methods=["GET", "POST"])
def admin_login():
    # 1️⃣ If already logged in, go to dashboard
    if session.get("admin_username"):
        flash("Admin already logged in.", "info")
        return redirect(url_for("admin_dashboard"))

    if request.method == "POST":
        username = request.form["username"].strip()
        password = request.form["password"].strip()

        admin = User.query.filter_by(username=username, role="admin").first()

        # 2️⃣ Invalid credentials
        if not admin or not admin.check_password(password):
            flash("Invalid admin credentials.", "error")
            return redirect(url_for("admin_login"))

        # 3️⃣ Clear any previous stale token (no blocking)
        if admin.session_token:
            admin.session_token = None
            admin.last_active = 0
            db.session.commit()
            print("⚙️ Cleared stale admin token before new login.")

        # 4️⃣ Create new session token
        token = "".join(random.choice(string.ascii_letters + string.digits) for _ in range(16))
        admin.session_token = token
        admin.last_active = time.time()
        db.session.commit()

        # 5️⃣ Store session data
        session["admin_username"] = admin.username
        session["admin_token"] = token

        flash(f"Welcome, {admin.name}!", "info")
        print("👉 redirecting to:", url_for("admin_dashboard"))
        return redirect(url_for("admin_dashboard"))  # ✅ correct target

    # 6️⃣ GET request → show login form
    return render_template("admin_login.html")



#==============end of admin login route========================
#=================admin dashboard starts=========================
@app.route("/admin-dashboard")
def admin_dashboard():
    a = session.get("admin_username")
    token = session.get("admin_token")      # ✅ matches login route

    if not a:
        flash("Please log in to access admin dashboard.", "error")
        return redirect(url_for("admin_login"))

    admin = User.query.filter_by(username=a, role="admin").first()

    # ✅ session-token validation
    if not admin or admin.session_token != session.get("admin_token"):
        session.clear()
        flash("Admin session invalid or expired. Please log in again.", "error")
        return redirect(url_for("admin_login"))

    # update last active
    admin.last_active = time.time()
    db.session.commit()
    print("Session token:", session.get("admin_token"))
    print("DB token:", admin.session_token)

    users = User.query.filter(User.role != "admin").all()
    return render_template("admin_dashboard.html", users=users, SESSION_TIMEOUT_SECONDS=SESSION_TIMEOUT_SECONDS)



#======end of admin dashboard========================================
#=======================Admin logout start =============================
@app.route("/admin-logout")
def admin_logout():
    if "admin_username" in session:
        admin = User.query.filter_by(username=session["admin_username"], role="admin").first()
        if admin:
            admin.session_token = None
            admin.last_active = 0
            db.session.commit()

    session.clear()
    flash("Admin logged out successfully.", "info")
    return redirect(url_for("home"))


#================end of admin logout ===============================
# Small admin helper route to clear all sessions (admin only)
@app.route("/clear-all-sessions", methods=["POST"])
def route_clear_all_sessions():
    if "admin_username" not in session:
        abort(403)
    admin = User.query.filter_by(username=session.get("admin_username"), role="admin").first()
    if not admin or admin.session_token != session.get("session_token"):
        session.clear(); abort(403)
    clear_all_sessions()
    flash("All sessions cleared successfully.", "success")
    return redirect(url_for("admin_dashboard"))

# ===============================USER LOGIN===============================
@app.route("/login", methods=["GET", "POST"])
def login():
    from datetime import datetime  # ensure import for session tracking

    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "").strip()

        user = User.query.filter_by(username=username, role="user").first()
        if not user or not user.check_password(password):
            flash("Invalid username or password.", "error")
            return redirect(url_for("login"))

        now = time.time()
        # check if another session exists and still active
        if user.session_token:
            inactivity = now - (user.last_active or 0)
            if inactivity < SESSION_TIMEOUT_SECONDS:
                # active elsewhere
                flash(
                    f"User already logged in. If you closed the browser earlier, click below to force login.",
                    "error",
                )
                session["pending_force_user"] = username
                return redirect(url_for("login"))
            else:
                # stale -> clear
                user.session_token = None
                user.last_active = 0
                db.session.commit()

        token = gen_token()
        user.session_token = token
        user.last_active = now
        db.session.commit()

        # ✅ TRACK SESSION START
        try:
            new_session = UserSessionLog(user_id=user.id, login_time=datetime.utcnow())
            db.session.add(new_session)
            db.session.commit()
        except Exception as e:
            print("⚠️ Could not record user session start:", e)

        session.clear()
        session["username"] = user.username
        session["session_token"] = token
        session["last_active"] = now

        flash(f"Welcome {user.name or 'User'}!", "success")
        return redirect(url_for("user_dashboard", username=user.username))

    # Clear stale flash on GET
    session.pop("_flashes", None)
    msg = request.args.get("msg")
    return render_template("login.html", message=msg)


#===========End of user Login Route =========================================
@app.route('/register')
def register():
    return render_template('register.html')

# =========================================================
# 🧩 FORCE LOGIN ROUTE  (user clears previous session)
# =========================================================
@app.route("/force_login/<username>")
def force_login(username):
    user = User.query.filter_by(username=username, role="user").first()
    if not user:
        flash("User not found.", "error")
        return redirect(url_for("login"))

    # Invalidate all previous sessions by generating a new unique invalid token
    old_token = user.session_token
    user.session_token = "INVALIDATED_" + gen_token(12)
    user.last_active = 0
    db.session.commit()

    # Also clear any Flask session on the server side (if still exists)
    session.clear()

    print(f"⚙️ Force login used: Cleared previous session for user '{username}' (old token: {old_token})")

    flash("Previous session cleared. You can now log in again.", "info")
    return redirect(url_for("login"))


#====================Start of user dashboard ================================
@app.route("/user-dashboard/<username>")
def user_dashboard(username):
    user = User.query.filter_by(username=username).first_or_404()
    if (
        "username" not in session
        or session["username"] != username
        or session.get("session_token") != user.session_token
    ):
        flash("Session invalid or logged in elsewhere.", "error")
        return redirect(url_for("login"))
    attempts = QuizAttempt.query.filter_by(user_id=user.id).order_by(QuizAttempt.timestamp.desc()).limit(10).all()
    return render_template("user_dashboard.html", user=user, attempts=attempts, SESSION_TIMEOUT_SECONDS=SESSION_TIMEOUT_SECONDS)


@app.route("/quiz/<username>")
def quiz_home(username):
    user = User.query.filter_by(username=username).first_or_404()
    if (
        "username" not in session
        or session["username"] != username
        or session.get("session_token") != user.session_token
    ):
        flash("Session invalid or logged in elsewhere.", "error")
        return redirect(url_for("login"))
    sections = [
        "Master Credit Policy",
        "Credit Monitoring Policy",
        "Financial Statement",
        "CBI Products",
        "Recovery Policy",
        "RBI Guidelines",
        "Financial Awareness",
        "Other Policy Matters",
    ]
    return render_template("quiz_home.html", sections=sections, username=user.username, name=user.name)

# NOTE: quiz route expects username and section (keeps your URL structure)
@app.route("/quiz/<username>/<section>")
def quiz_section(username, section):
    user = User.query.filter_by(username=username).first_or_404()
    if (
        "username" not in session
        or session["username"] != username
        or session.get("session_token") != user.session_token
    ):
        flash("Session invalid or logged in elsewhere.", "error")
        return redirect(url_for("login"))

    questions = load_questions_from_excel()
    if questions is None:
        questions = []

    filtered = [q for q in questions if q["section"].strip().lower() == section.strip().lower()]

    if not filtered:
        flash(f"No questions found for {section}.", "error")
        return render_template("no_questions.html", section=section, username=username)

    # send filtered to template; client will shuffle options per question
    return render_template("quiz.html", questions=filtered, section=section, username=username, name=user.name)

@app.route("/save_quiz_result", methods=["POST"])
def save_quiz_result():
    data = request.get_json() or {}
    username = data.get("username")
    section = data.get("section")
    score = int(data.get("score", 0))
    total = int(data.get("total", 0))
    user = User.query.filter_by(username=username).first()
    if not user:
        return jsonify({"ok": False, "error": "user not found"}), 404
    attempt = QuizAttempt(user_id=user.id, section=section, score=score, total=total)
    db.session.add(attempt)
    db.session.commit()
    return jsonify({"ok": True})
#==================User session  - Week activity Summary=========
from datetime import datetime, timedelta, timezone
import pytz  # ✅ make sure this is imported at the top

@app.route("/user_sessions")
def user_sessions():
    if "admin_username" not in session:
        flash("Unauthorized access", "error")
        return redirect(url_for("admin_login"))

    # Define IST timezone
    ist = pytz.timezone("Asia/Kolkata")

    one_week_ago = datetime.now(timezone.utc) - timedelta(days=7)
    users = User.query.filter(User.role == "user").all()

    data = []
    for u in users:
        sessions = UserSessionLog.query.filter(
            UserSessionLog.user_id == u.id,
            UserSessionLog.login_time >= one_week_ago
        ).all()

        total_seconds = sum(
            ((s.logout_time or datetime.now(timezone.utc)) - s.login_time).total_seconds()
            for s in sessions
        )
        total_hours = total_seconds / 3600

        # Safely get last login time and convert to IST
        last_login_utc = max([s.login_time for s in sessions], default=None)
        if last_login_utc:
            last_login_ist = last_login_utc.astimezone(ist)
            last_login_str = last_login_ist.strftime("%d-%b-%Y %I:%M %p")
        else:
            last_login_str = "—"

        data.append({
            "name": u.name,
            "username": u.username,
            "last_login": last_login_str,
            "total_hours": round(total_hours, 2)
        })

    return render_template("user_sessions.html", users=data)


#======================end of user session route ================
#==============User Log Out module==================================

@app.route("/logout", methods=["GET", "POST"])
def logout():
    from datetime import datetime  # ensure import for session tracking

    username = session.get("username")
    if username:
        user = User.query.filter_by(username=username).first()
        if user:
            # ✅ TRACK SESSION END
            try:
                active_session = (
                    UserSessionLog.query.filter_by(user_id=user.id, logout_time=None)
                    .order_by(UserSessionLog.login_time.desc())
                    .first()
                )
                if active_session:
                    active_session.logout_time = datetime.utcnow()
                    db.session.commit()
            except Exception as e:
                print("⚠️ Could not record user session end:", e)

            # Clear session tokens as before
            user.session_token = None
            user.last_active = 0
            db.session.commit()

    session.clear()

    if request.method == "POST":
        return ("", 204)

    flash("You have been logged out successfully.", "info")
    return redirect(url_for("home"))


# ---------------- ADMIN USER MANAGEMENT ----------------
@app.route("/create_user", methods=["POST"])
def create_user():
    admin_username = session.get("admin_username")
    if not admin_username:
        flash("Unauthorized access. Please log in as admin.", "error")
        return redirect(url_for("admin_login"))

    n = request.form["name"].strip()
    m = request.form["mobile"].strip()
    e = request.form.get("email", "").strip()

    if User.query.filter_by(mobile=m).first():
        flash("Mobile number already exists.", "error")
        return redirect(url_for("admin_dashboard"))

    un = "user" + str(random.randint(1000, 9999))
    pw = gen_pw()
    u = User(name=n, mobile=m, email=e, username=un, role="user")
    u.set_password(pw)
    db.session.add(u)
    db.session.commit()

    backup_users()
    try:
        sync_to_gcs()
    except Exception as ex:
        print("GCS sync skipped or failed:", ex)

    flash(f"User created successfully! Username: {un}, Password: {pw}", "success")
    return redirect(url_for("admin_dashboard"))

@app.route("/reset_password/<int:id>")
def reset_password(id):
    u = User.query.get(id)
    if u:
        pw = gen_pw()
        u.set_password(pw)
        db.session.commit()
        backup_users()
        sync_to_gcs()
        flash(f"Password reset for {u.username}. New Password: {pw}", "success")
    return redirect(url_for("admin_dashboard"))

@app.route("/delete_user/<int:id>")
def delete_user(id):
    u = User.query.get(id)
    if u:
        db.session.delete(u)
        db.session.commit()
        backup_users()
        sync_to_gcs()
        flash("User deleted successfully.", "info")
    return redirect(url_for("admin_dashboard"))

@app.route("/edit_user/<id>", methods=["POST"])
def edit_user(id):
    user = User.query.get(id)
    if not user:
        flash("User not found.", "error")
        return redirect(url_for("admin_dashboard"))

    # Update basic info
    user.name = request.form["name"].strip()
    user.mobile = request.form["mobile"].strip()
    user.email = request.form["email"].strip()

    # ✅ Update username
    new_username = request.form["username"].strip()
    if new_username and new_username != user.username:
        existing = User.query.filter_by(username=new_username).first()
        if existing:
            flash("Username already taken. Choose another.", "error")
            return redirect(url_for("admin_dashboard"))
        user.username = new_username

    # ✅ Update password (only if new one entered)
    new_password = request.form["password"].strip()
    if new_password:
        user.set_password(new_password)  # use your model’s password setter

    try:
        db.session.commit()
        flash("User details updated successfully.", "info")
    except Exception as e:
        db.session.rollback()
        print("Error updating user:", e)
        flash("Error while updating user.", "error")

    return redirect(url_for("admin_dashboard"))


    u.name = new_name
    u.mobile = new_mobile
    u.email = new_email
    db.session.commit()

    backup_users()
    sync_to_gcs()
    flash(f"Details updated for {u.username}.", "success")
    return redirect(url_for("admin_dashboard"))

@app.route("/download_users")
def download_users():
    users = User.query.filter(User.role != "admin").all()

    # CSV header
    output = "Name,Mobile,Email,Username,Password (hidden)\n"

    for u in users:
        # Don't show actual passwords; use placeholder
        output += f"{u.name},{u.mobile},{u.email},{u.username},[hidden]\n"

    r = make_response(output)
    r.headers["Content-Disposition"] = "attachment; filename=users.csv"
    r.headers["Content-Type"] = "text/csv"
    return r


@app.route("/manual_backup")
def manual_backup():
    admin_username = session.get("admin_username")
    if not admin_username:
        flash("Unauthorized.", "error")
        return redirect(url_for("admin_login"))
    backup_users()
    flash("Users backed up successfully!", "success")
    return redirect(url_for("admin_dashboard"))
#===================MANUAL SYNC==============================
@app.route("/manual_sync")
def manual_sync():
    admin_username = session.get("admin_username")
    if not admin_username:
        flash("Unauthorized access. Please log in as admin.", "error")
        return redirect(url_for("admin_login"))
    
    try:
        # Step 1: Pull latest backup + questions from GCS
        sync_from_gcs()
        print("✅ Synced latest data files from GCS.")

        # Step 2: Restore users into DB
        restore_users()
        flash("Users restored successfully from backup.", "success")
        print("✅ Users restored from backup.")
    except Exception as e:
        print("⚠️ Manual sync failed:", e)
        flash("Sync failed. Check logs for details.", "error")

    return redirect(url_for("admin_dashboard"))

#==========End of Manual Sync===================================

#==========SYNC CONTENT=========================================
from datetime import datetime
import pytz
import os

@app.route("/sync_content")
def sync_content():
    """Smart sync: upload (local) or download (Cloud Run) content files."""
    admin_username = session.get("admin_username")
    if not admin_username:
        flash("Unauthorized access. Please log in as admin.", "error")
        return redirect(url_for("admin_login"))

    uploaded_or_downloaded = []
    try:
        client = storage.Client()
        bucket = client.bucket(BUCKET_NAME)
        ist = pytz.timezone("Asia/Kolkata")
        now_str = datetime.now(ist).strftime("%d-%b-%Y %H:%M IST")

        # Check environment: Local or Cloud Run
        if not IS_CLOUD_RUN:
            # 🖥 LOCAL — Upload local static/data to GCS
            static_data_dir = os.path.join(BASE_DIR, "static", "data")
            for f in os.listdir(static_data_dir):
                file_path = os.path.join(static_data_dir, f)
                if not os.path.isfile(file_path):
                    continue
                blob = bucket.blob(f"data/{f}")
                blob.upload_from_filename(file_path)
                size_kb = os.path.getsize(file_path) / 1024
                uploaded_or_downloaded.append(f"{f} ({size_kb:.1f} KB)")
                print(f"☁️ Uploaded {f} to GCS (from static/data)")
            direction = "Uploaded"

        else:
            # ☁️ CLOUD RUN — Download from GCS to /tmp/data
            blobs = bucket.list_blobs(prefix="data/")
            os.makedirs("/tmp/data", exist_ok=True)
            for blob in blobs:
                filename = os.path.basename(blob.name)
                if not filename:
                    continue
                local_path = os.path.join("/tmp/data", filename)
                blob.download_to_filename(local_path)
                size_kb = os.path.getsize(local_path) / 1024
                uploaded_or_downloaded.append(f"{filename} ({size_kb:.1f} KB)")
                print(f"☁️ Downloaded {filename} from GCS to /tmp/data")
            direction = "Downloaded"

        if uploaded_or_downloaded:
            details_text = ", ".join(uploaded_or_downloaded)
            flash(f"CONTENT_SYNC_SUCCESS|{direction}: {details_text}|{now_str}", "success")
        else:
            flash("No data files found to sync.", "info")

    except Exception as e:
        print("⚠️ sync_content failed:", e)
        flash("⚠️ Content sync failed. Check logs for details.", "error")

    return redirect(url_for("admin_dashboard"))


#===========End of Sync Content ==================================

# =========================================================
# 🧠 Admin: Upload / Update Questions File
# =========================================================
@app.route("/upload_questions", methods=["POST"])
def upload_questions():
    admin_username = session.get("admin_username")
    if not admin_username:
        flash("Unauthorized access. Please log in as admin.", "error")
        return redirect(url_for("admin_login"))

    file = request.files.get("questions_file")
    if not file or file.filename == "":
        flash("No file selected.", "error")
        return redirect(url_for("admin_dashboard"))

    filename = secure_filename(file.filename)
    if not filename.lower().endswith(".xlsx"):
        flash("Invalid file type. Please upload an Excel (.xlsx) file.", "error")
        return redirect(url_for("admin_dashboard"))

    # Save locally
    local_path = os.path.join("static", "data", "questions.xlsx")
    file.save(local_path)
    print(f"✅ New questions.xlsx uploaded locally: {local_path}")

    # Upload to GCS
    try:
        client = storage.Client()
        bucket = client.bucket(BUCKET_NAME)
        blob = bucket.blob("data/questions.xlsx")
        blob.upload_from_filename(local_path)
        print("☁️ Uploaded updated questions.xlsx to GCS")
        flash("Questions file updated successfully!", "success")
    except Exception as e:
        print("⚠️ Failed to upload to GCS:", e)
        flash("File saved locally but upload to GCS failed.", "warning")

    return redirect(url_for("admin_dashboard"))
#=====End of Admin Update questions======================

# =========================================================
# SESSION VALIDATION (before_request)
# =========================================================
@app.before_request
def enforce_session_rules():
    endpoint = request.endpoint
    # routes allowed without session
    exempt_routes = {
        "static", "home", "login", "admin_login",
        "admin_logout", "manual_backup", "download_users",
        "sync_from_gcs", "sync_to_gcs", "register"
    }
    if not endpoint or endpoint in exempt_routes:
        return

    now = time.time()

    # lightweight cleanup: expire tokens older than timeout
    try:
        expiry_cutoff = now - SESSION_TIMEOUT_SECONDS
        stale_users = User.query.filter(
            User.last_active < expiry_cutoff, User.session_token.isnot(None)
        ).all()
        for u in stale_users:
            u.session_token = None
        if stale_users:
            db.session.commit()
    except Exception:
        pass

    # user session check
    if "username" in session:
        user = User.query.filter_by(username=session["username"]).first()
        if not user or user.session_token != session.get("session_token"):
            session.clear()
            flash("Session invalid or logged in elsewhere.", "error")
            return redirect(url_for("login"))
        if now - user.last_active > SESSION_TIMEOUT_SECONDS:
            user.session_token = None
            db.session.commit()
            session.clear()
            flash("You have been logged out due to inactivity.", "info")
            return redirect(url_for("login"))
        user.last_active = now
        db.session.commit()
        session["last_active"] = now
        return  # ✅ keep this indented inside the function

    # admin session check
    if "admin_username" in session:
        admin = User.query.filter_by(
            username=session["admin_username"], role="admin"
        ).first()
        if not admin or admin.session_token != session.get("admin_token"):
            session.clear()
            flash("Admin session invalid or logged in elsewhere.", "error")
            return redirect(url_for("admin_login"))

        # 🕐 auto logout for admin inactivity
        if now - admin.last_active > SESSION_TIMEOUT_SECONDS:
            admin.session_token = None
            db.session.commit()
            session.clear()
            flash("Admin logged out due to inactivity.", "info")
            return redirect(url_for("admin_login"))

        admin.last_active = now
        db.session.commit()
        session["last_active"] = now
        return  # ✅ must stay indented within enforce_session_rules()

    # fallback: no session
    flash("Please log in to continue.", "error")
    return redirect(url_for("home"))


# =========================================================
# INITIALIZATION
# =========================================================
with app.app_context():
    try:
        os.makedirs(DB_DIR, exist_ok=True)
        print(f"🗂 Using database at: {DB_PATH}")

        # pull backups first (if Cloud Run)
        try:
            sync_from_gcs()
        except Exception as e:
            print("Initial sync_from_gcs failed (non-fatal):", e)

        db.create_all()
        init_database()
        # clear sessions on startup to prevent stale tokens blocking logins
        clear_all_sessions()
        print("✅ Database initialized successfully.")
    except Exception as e:
        print("⚠️ Database initialization failed:", e)

#=================dedicated lightweight /beacon-logout endpoint==============
@app.route("/beacon-logout", methods=["POST"])
def beacon_logout():
    """
    Fast lightweight endpoint for sendBeacon calls during tab close.
    Clears session_token for logged-in user or admin immediately.
    """
    try:
        if session.get("username"):
            u = User.query.filter_by(username=session["username"]).first()
            if u:
                u.session_token = None
                u.last_active = 0
                db.session.commit()
        elif session.get("admin_username"):
            a = User.query.filter_by(username=session["admin_username"], role="admin").first()
            if a:
                a.session_token = None
                a.last_active = 0
                db.session.commit()
        session.clear()
    except Exception as e:
        db.session.rollback()
        print("⚠️ beacon-logout error:", e)
    return ("", 204)
#=============end=======================================


# =========================================================
# LOCAL DEVELOPMENT SERVER
# =========================================================
if __name__ == "__main__":
    port = int(os.environ.get("PORT", 8080))
    print(f"Starting Learning Portal server on 0.0.0.0:{port}")
    app.run(host="0.0.0.0", port=port, debug=False)


