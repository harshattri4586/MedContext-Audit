# MedContext-audit: review corrupted medical QA contexts.
import csv
import difflib
import io
import os
import re
import secrets
import sqlite3
from functools import wraps

from flask import Flask, Response, abort, flash, g, redirect, render_template, request, session, url_for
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
app.config["MAX_CONTENT_LENGTH"] = 2 * 1024 * 1024  # 2 MB upload limit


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
    status = request.args.get("status")

    query = "SELECT * FROM records WHERE user_id = ?"
    values = [session["user_id"]]

    if status in ("pending", "pass", "needs_fix"):
        query += " AND status = ?"
        values.append(status)

    query += " ORDER BY id"
    records = get_db().execute(query, values).fetchall()
    return render_template("index.html", records=records)


def highlight(original, corrupted):
    """Split both texts into words and mark the parts that differ."""
    a, b = original.split(), corrupted.split()
    left, right = [], []
    for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(None, a, b, autojunk=False).get_opcodes():
        changed = tag != "equal"
        if i2 > i1:
            left.append((" ".join(a[i1:i2]), changed))
        if j2 > j1:
            right.append((" ".join(b[j1:j2]), changed))
    return left, right


def check_record(record):
    """Return a list of warnings. These are hints for a human, not verdicts."""
    original = record["original_context"].lower().split()
    corrupted = record["corrupted_context"].lower().split()
    text = " ".join(corrupted)
    answer = " ".join(record["answer"].lower().split())
    flags = []
    if original == corrupted:
        flags.append("Corrupted context is the same as the original.")
    # A bare yes/no/maybe appears in normal sentences, so only search for longer answers
    leaked = answer not in ("yes", "no", "maybe") and re.search(
        r"(?<!\w)" + re.escape(answer) + r"(?!\w)", text)
    if "the answer is" in text or leaked:
        flags.append("Corrupted context may state the answer directly.")
    if record["corruption_type"] == "Evidence Removal" and original != corrupted:
        matcher = difflib.SequenceMatcher(None, original, corrupted, autojunk=False)
        if all(tag in ("equal", "insert") for tag, *_ in matcher.get_opcodes()):
            flags.append("Evidence Removal: no words were removed.")
    if record["corruption_type"] == "Uncertainty":
        unsure = {"may", "might", "unclear", "possibly", "uncertain", "could", "suggests"}
        words = set(re.findall(r"\w+", text))
        if not unsure & words:
            flags.append("Uncertainty: no unsure words found.")
    return flags


@app.route("/dashboard")
@login_required
def dashboard():
    records = get_db().execute("SELECT * FROM records WHERE user_id = ?",
                               (session["user_id"],)).fetchall()
    summary = {t: {"total": 0, "pending": 0, "pass": 0, "needs_fix": 0, "flagged": 0} for t in TYPES}
    for record in records:
        row = summary[record["corruption_type"]]
        row["total"] += 1
        row[record["status"]] += 1
        row["flagged"] += bool(check_record(record))
    return render_template("dashboard.html", summary=summary)


def safe_cell(value):
    """Stop spreadsheet programs from running a cell as a formula."""
    return "'" + value if value.startswith(("=", "+", "-", "@")) else value


@app.route("/export")
@login_required
def export():
    records = get_db().execute("SELECT * FROM records WHERE user_id = ? ORDER BY id",
                               (session["user_id"],)).fetchall()
    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(COLUMNS + ["status", "note", "flags"])
    for record in records:
        values = [record[c] for c in COLUMNS + ["status", "note"]]
        values.append("; ".join(check_record(record)))
        writer.writerow([safe_cell(v) for v in values])
    return Response(output.getvalue(), mimetype="text/csv",
                    headers={"Content-Disposition": "attachment; filename=audit_results.csv"})


@app.route("/review/<int:record_id>", methods=["GET", "POST"])
@login_required
def review(record_id):
    db = get_db()
    # Filtering by user_id stops one user from opening another user's record
    record = db.execute("SELECT * FROM records WHERE id = ? AND user_id = ?",
                        (record_id, session["user_id"])).fetchone()
    if record is None:
        abort(404)
    if request.method == "POST":
        status = request.form.get("status")
        if status not in ("pass", "needs_fix"):
            abort(400)
        db.execute("UPDATE records SET status = ?, note = ? WHERE id = ?",
                   (status, request.form.get("note", "").strip(), record_id))
        db.commit()
        following = db.execute(
            "SELECT id FROM records WHERE user_id = ? AND status = 'pending' AND id > ?"
            " ORDER BY id LIMIT 1", (session["user_id"], record_id)).fetchone()
        if following:
            return redirect(url_for("review", record_id=following["id"]))
        flash("Saved. No pending records after this one.")
        return redirect(url_for("index"))
    left, right = highlight(record["original_context"], record["corrupted_context"])
    return render_template("review.html", record=record, left=left, right=right,
                           flags=check_record(record))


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
