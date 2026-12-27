# MedContext-audit: review corrupted medical QA contexts.

import csv
import io
import os
import secrets
import sqlite3
from functools import wraps

from flask import (
    Flask, abort, flash, g, redirect, render_template, request, session, url_for)
from werkzeug.security import check_password_hash, generate_password_hash

BASE = os.path.dirname(os.path.abspath(__file__))
COLUMNS = ["question", "answer", "original_context", "corrupted_context", "corruption_type"]
TYPES = [
    "Population Mismatch",
    "Intervention Mismatch",
    "Uncertainty",
    "Evidence Removal",
    "Contradictory Evidence",
]

app = Flask(__name__)
# A new random key on each start logs everyone out, which is fine for local use
app.config["SECRET_KEY"] = os.environ.get("SECRET_KEY") or secrets.token_hex(32)
app.config["DATABASE"] = os.path.join(BASE, "audit.db")
app.config["MAX_CONTENT_LENGTH"] = 2 * 1024 * 1024  


def get_db():
    """Open one database connection per request."""
    if "db" not in g:
        g.db = sqlite3.connect(app.config["DATABASE"])
        g.db.row_factory = sqlite3.Row
        g.db.execute("PRAGMA foreign_keys = ON")
    return g.db


@app.teardown_appcontext
def close_db(error):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def init_db():
    with app.app_context():
        with open(os.path.join(BASE, "schema.sql"), encoding="utf-8") as f:
            get_db().executescript(f.read())


@app.before_request
def check_csrf():
    """Reject form posts that did not come from our own pages."""
    if request.method == "POST":
        token = session.get("csrf")
        if not token or token != request.form.get("csrf"):
            abort(400)


@app.context_processor
def add_csrf():
    if "csrf" not in session:
        session["csrf"] = secrets.token_hex(16)
    return {"csrf": session["csrf"]}


def login_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if "user_id" not in session:
            return redirect(url_for("login"))
        return view(*args, **kwargs)
    return wrapped


@app.route("/register", methods=["GET", "POST"])
def register():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        if not username or len(password) < 8:
            flash("Enter a username and a password of at least 8 characters.")
            return render_template("auth.html", title="Register"), 400
        db = get_db()
        try:
            db.execute("INSERT INTO users (username, hash) VALUES (?, ?)",
                       (username, generate_password_hash(password)))
            db.commit()
        except sqlite3.IntegrityError:
            flash("That username is taken.")
            return render_template("auth.html", title="Register"), 400
        flash("Account created. Please log in.")
        return redirect(url_for("login"))
    return render_template("auth.html", title="Register")


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        user = get_db().execute("SELECT * FROM users WHERE username = ?",
                                (request.form.get("username", "").strip(),)).fetchone()
        if user is None or not check_password_hash(user["hash"], request.form.get("password", "")):
            flash("Wrong username or password.")
            return render_template("auth.html", title="Log in"), 403
        session.clear()
        session["user_id"] = user["id"]
        return redirect(url_for("index"))
    return render_template("auth.html", title="Log in")


@app.route("/logout", methods=["POST"])
def logout():
    session.clear()
    return redirect(url_for("login"))


@app.route("/")
@login_required
def index():
    records = get_db().execute(
        "SELECT * FROM records WHERE user_id = ? ORDER BY id", (session["user_id"],)
    ).fetchall()
    return render_template("index.html", records=records)


def parse_csv(data):
    """Return a list of clean rows, or raise ValueError with a readable message."""
    reader = csv.DictReader(io.StringIO(data.decode("utf-8-sig")))
    missing = [c for c in COLUMNS if c not in (reader.fieldnames or [])]
    if missing:
        raise ValueError("Missing columns: " + ", ".join(missing))
    rows = []
    for number, row in enumerate(reader, start=1):
        clean = {c: (row[c] or "").strip() for c in COLUMNS}
        # corrupted_context may be empty: removing all evidence can leave nothing
        empty = [c for c in COLUMNS if c != "corrupted_context" and not clean[c]]
        if empty:
            raise ValueError(f"Record {number} has empty: " + ", ".join(empty))
        if clean["corruption_type"] not in TYPES:
            raise ValueError(f"Record {number} has unknown type: {clean['corruption_type']}")
        rows.append(clean)
    if not rows:
        raise ValueError("The file has no records.")
    return rows


@app.route("/upload", methods=["GET", "POST"])
@login_required
def upload():
    if request.method == "POST":
        file = request.files.get("file")
        if not file or not file.filename:
            flash("Choose a CSV file.")
            return render_template("upload.html", types=TYPES, columns=COLUMNS), 400
        try:
            rows = parse_csv(file.read())
        except (ValueError, csv.Error) as error:
            flash(str(error))
            return render_template("upload.html", types=TYPES, columns=COLUMNS), 400
        db = get_db()
        db.executemany(
            "INSERT INTO records (user_id, question, answer, original_context,"
            " corrupted_context, corruption_type) VALUES (?, ?, ?, ?, ?, ?)",
            [(session["user_id"], *(row[c] for c in COLUMNS)) for row in rows],
        )
        db.commit()
        flash(f"Uploaded {len(rows)} records.")
        return redirect(url_for("index"))
    return render_template("upload.html", types=TYPES, columns=COLUMNS)


init_db()
