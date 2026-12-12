"""EduTrack - Student Assignment Tracker.

Run locally:
    pip install -r requirements.txt
    python app.py
Then open http://127.0.0.1:5000
"""

import calendar as calmod
import os
import re
from datetime import date, datetime
from functools import wraps

from flask import (Flask, abort, flash, redirect, render_template, request,
                   session, url_for)
from werkzeug.security import check_password_hash, generate_password_hash

from database import close_db, execute, init_db, query_all, query_one

EMAIL_RE = re.compile(r"^[^\s@]+@[^\s@]+\.[^\s@]+$")
STATUSES = ("Pending", "In Progress", "Completed")
PRIORITIES = ("Low", "Medium", "High")


# --------------------------------------------------------------------------
# Shared helpers
# --------------------------------------------------------------------------
def login_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if not session.get("user_id"):
            flash("Please log in to continue.", "warning")
            return redirect(url_for("login"))
        return view(*args, **kwargs)

    return wrapped


def current_user():
    if not session.get("user_id"):
        return None
    return query_one(
        "SELECT id, name, email, created_at FROM users WHERE id = ?",
        (session["user_id"],),
    )


def parse_date(value):
    try:
        return datetime.strptime(value or "", "%Y-%m-%d").date()
    except (TypeError, ValueError):
        return None


def decorate(row):
    """Add computed deadline fields to an assignment row."""
    item = dict(row)
    due = parse_date(item.get("due_date"))
    item["due_obj"] = due
    item["days_left"] = (due - date.today()).days if due else 0
    completed = item.get("status") == "Completed"
    item["is_overdue"] = not completed and item["days_left"] < 0
    item["is_today"] = not completed and item["days_left"] == 0
    item["is_soon"] = not completed and 0 <= item["days_left"] <= 3
    return item


def get_reminders(user_id):
    rows = query_all(
        "SELECT * FROM assignments WHERE user_id = ? AND status != 'Completed' "
        "ORDER BY due_date ASC",
        (user_id,),
    )
    return [a for a in (decorate(r) for r in rows) if a["days_left"] <= 3]


def safe_next(default):
    target = request.form.get("next") or request.args.get("next")
    if target and target.startswith("/") and not target.startswith("//"):
        return target
    return default


def validate_registration(form):
    values = {
        "name": form.get("name", "").strip(),
        "email": form.get("email", "").strip().lower(),
        "password": form.get("password", ""),
        "confirm": form.get("confirm", ""),
    }
    errors = []
    if len(values["name"]) < 2 or len(values["name"]) > 80:
        errors.append("Name must be between 2 and 80 characters.")
    if not EMAIL_RE.match(values["email"]):
        errors.append("Enter a valid email address.")
    if len(values["password"]) < 6:
        errors.append("Password must be at least 6 characters.")
    if values["password"] != values["confirm"]:
        errors.append("Passwords do not match.")
    return values, errors


def validate_assignment(form):
    data = {
        "title": form.get("title", "").strip(),
        "subject": form.get("subject", "").strip(),
        "description": form.get("description", "").strip(),
        "faculty": form.get("faculty", "").strip(),
        "assigned_date": form.get("assigned_date", "").strip(),
        "due_date": form.get("due_date", "").strip(),
        "priority": form.get("priority", "Medium").strip(),
        "status": form.get("status", "Pending").strip(),
        "submission_notes": form.get("submission_notes", "").strip(),
    }
    errors = []
    if not data["title"]:
        errors.append("Assignment title is required.")
    elif len(data["title"]) > 150:
        errors.append("Title is too long (150 characters maximum).")
    if not data["subject"]:
        errors.append("Subject or course is required.")
    elif len(data["subject"]) > 100:
        errors.append("Subject is too long (100 characters maximum).")
    if len(data["description"]) > 2000:
        errors.append("Description is too long (2000 characters maximum).")

    due = parse_date(data["due_date"])
    if not data["due_date"]:
        errors.append("Due date is required.")
    elif due is None:
        errors.append("Due date is invalid.")

    if data["assigned_date"]:
        assigned = parse_date(data["assigned_date"])
        if assigned is None:
            errors.append("Assigned date is invalid.")
        elif due and assigned > due:
            errors.append("Assigned date cannot be after the due date.")

    if data["priority"] not in PRIORITIES:
        errors.append("Choose a valid priority.")
    if data["status"] not in STATUSES:
        errors.append("Choose a valid status.")
    return data, errors


# --------------------------------------------------------------------------
# Application factory
# --------------------------------------------------------------------------
def create_app():
    app = Flask(__name__, instance_relative_config=True)
    app.config.from_mapping(
        SECRET_KEY=os.environ.get("EDUTRACK_SECRET_KEY", "edutrack-local-dev-key"),
        DATABASE=os.path.join(app.instance_path, "edutrack.db"),
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        MAX_CONTENT_LENGTH=2 * 1024 * 1024,
    )

    init_db(app)
    app.teardown_appcontext(close_db)

    @app.context_processor
    def inject_globals():
        context = {"user": None, "pending_reminders": 0}
        uid = session.get("user_id")
        if uid:
            user = current_user()
            if user is None:
                session.clear()
            else:
                context["user"] = user
                context["pending_reminders"] = len(get_reminders(uid))
        return context

    # ------------------------------------------------------------------
    # Authentication (Stage 2)
    # ------------------------------------------------------------------
    @app.route("/register", methods=["GET", "POST"])
    def register():
        if session.get("user_id"):
            return redirect(url_for("dashboard"))
        values = {"name": "", "email": ""}
        errors = []
        if request.method == "POST":
            values, errors = validate_registration(request.form)
            exists = query_one("SELECT id FROM users WHERE email = ?", (values["email"],))
            if exists:
                errors.append("An account with this email already exists.")
            if not errors:
                execute(
                    "INSERT INTO users (name, email, password_hash) VALUES (?, ?, ?)",
                    (values["name"], values["email"],
                     generate_password_hash(values["password"])),
                )
                flash("Account created successfully. Please log in.", "success")
                return redirect(url_for("login"))
        return render_template("register.html", values=values, errors=errors)

    @app.route("/login", methods=["GET", "POST"])
    def login():
        if session.get("user_id"):
            return redirect(url_for("dashboard"))
        errors = []
        email = ""
        if request.method == "POST":
            email = request.form.get("email", "").strip().lower()
            user = query_one("SELECT * FROM users WHERE email = ?", (email,))
            password = request.form.get("password", "")
            if not user or not check_password_hash(user["password_hash"], password):
                errors.append("Invalid email or password.")
            else:
                session.clear()
                session["user_id"] = user["id"]
                session["name"] = user["name"]
                session["email"] = user["email"]
                flash("Welcome back, {}!".format(user["name"].split()[0]), "success")
                return redirect(url_for("dashboard"))
        return render_template("login.html", email=email, errors=errors)

    @app.route("/logout")
    def logout():
        session.clear()
        flash("You have been logged out.", "success")
        return redirect(url_for("login"))

    # ------------------------------------------------------------------
    # Dashboard (Stage 3)
    # ------------------------------------------------------------------
    @app.route("/")
    @app.route("/dashboard")
    @login_required
    def dashboard():
        uid = session["user_id"]
        rows = [decorate(r) for r in query_all(
            "SELECT * FROM assignments WHERE user_id = ? ORDER BY due_date ASC", (uid,)
        )]
        total = len(rows)
        completed = sum(1 for a in rows if a["status"] == "Completed")
        pending = sum(1 for a in rows if a["status"] == "Pending")
        in_progress = sum(1 for a in rows if a["status"] == "In Progress")
        overdue = sum(1 for a in rows if a["is_overdue"])
        percent = round(completed * 100 / total) if total else 0

        upcoming = [a for a in rows if a["status"] != "Completed" and a["days_left"] >= 0][:5]
        recent = sorted(rows, key=lambda a: (a["created_at"], a["id"]), reverse=True)[:5]
        status_counts = {"Pending": pending, "In Progress": in_progress, "Completed": completed}
        priority_counts = {p: sum(1 for a in rows if a["priority"] == p) for p in PRIORITIES}

        return render_template(
            "dashboard.html",
            stats={"total": total, "pending": pending, "completed": completed,
                   "in_progress": in_progress, "overdue": overdue, "percent": percent},
            upcoming=upcoming,
            recent=recent,
            reminders=get_reminders(uid),
            status_labels=list(status_counts.keys()),
            status_values=list(status_counts.values()),
            priority_labels=list(priority_counts.keys()),
            priority_values=list(priority_counts.values()),
        )

    # ------------------------------------------------------------------
    # Assignment CRUD (Stage 4)
    # ------------------------------------------------------------------
    @app.route("/assignments")
    @login_required
    def assignments():
        uid = session["user_id"]
        status_filter = request.args.get("status", "")
        priority_filter = request.args.get("priority", "")
        query = request.args.get("q", "").strip()
        sort = request.args.get("sort", "due")

        clauses = ["user_id = ?"]
        params = [uid]
        if status_filter in STATUSES:
            clauses.append("status = ?")
            params.append(status_filter)
        if priority_filter in PRIORITIES:
            clauses.append("priority = ?")
            params.append(priority_filter)
        if query:
            clauses.append("(title LIKE ? OR subject LIKE ? OR description LIKE ?)")
            params.extend(["%" + query + "%"] * 3)

        order_map = {
            "due": "due_date ASC", "due_desc": "due_date DESC",
            "title": "title ASC", "created": "created_at DESC",
        }
        order = order_map.get(sort, "due_date ASC")
        rows = query_all(
            "SELECT * FROM assignments WHERE {} ORDER BY {}".format(" AND ".join(clauses), order),
            tuple(params),
        )
        return render_template(
            "assignments.html",
            assignments=[decorate(r) for r in rows],
            filters={"status": status_filter, "priority": priority_filter,
                     "q": query, "sort": sort},
            statuses=STATUSES, priorities=PRIORITIES,
        )

    @app.route("/assignments/add", methods=["GET", "POST"])
    @login_required
    def add_assignment():
        defaults = {
            "title": "", "subject": "", "description": "", "faculty": "",
            "assigned_date": date.today().isoformat(), "due_date": "",
            "priority": "Medium", "status": "Pending", "submission_notes": "",
        }
        errors = []
        if request.method == "POST":
            data, errors = validate_assignment(request.form)
            if not errors:
                execute(
                    """INSERT INTO assignments
                       (user_id, title, subject, description, faculty, assigned_date,
                        due_date, priority, status, submission_notes)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                    (session["user_id"], data["title"], data["subject"],
                     data["description"], data["faculty"], data["assigned_date"] or None,
                     data["due_date"], data["priority"], data["status"],
                     data["submission_notes"]),
                )
                flash("Assignment added successfully.", "success")
                return redirect(url_for("assignments"))
        else:
            data = defaults
        return render_template(
            "add_assignment.html", form_data=data, errors=errors,
            action=url_for("add_assignment"), submit_label="Create Assignment",
            cancel_url=url_for("assignments"), priorities=PRIORITIES, statuses=STATUSES,
        )

    def owned_assignment(assignment_id):
        row = query_one(
            "SELECT * FROM assignments WHERE id = ? AND user_id = ?",
            (assignment_id, session["user_id"]),
        )
        if row is None:
            abort(404)
        return row

    @app.route("/assignments/<int:assignment_id>")
    @login_required
    def assignment_detail(assignment_id):
        return render_template("assignment_detail.html", assignment=decorate(owned_assignment(assignment_id)))

    @app.route("/assignments/<int:assignment_id>/edit", methods=["GET", "POST"])
    @login_required
    def edit_assignment(assignment_id):
        row = owned_assignment(assignment_id)
        errors = []
        if request.method == "POST":
            data, errors = validate_assignment(request.form)
            if not errors:
                execute(
                    """UPDATE assignments SET title = ?, subject = ?, description = ?,
                       faculty = ?, assigned_date = ?, due_date = ?, priority = ?,
                       status = ?, submission_notes = ?, updated_at = CURRENT_TIMESTAMP
                       WHERE id = ? AND user_id = ?""",
                    (data["title"], data["subject"], data["description"],
                     data["faculty"], data["assigned_date"] or None, data["due_date"],
                     data["priority"], data["status"], data["submission_notes"],
                     assignment_id, session["user_id"]),
                )
                flash("Assignment updated successfully.", "success")
                return redirect(url_for("assignment_detail", assignment_id=assignment_id))
        else:
            fields = ("title", "subject", "description", "faculty", "assigned_date",
                      "due_date", "priority", "status", "submission_notes")
            data = {field: (row[field] or "") for field in fields}
        return render_template(
            "edit_assignment.html", form_data=data, errors=errors,
            assignment=decorate(row), action=url_for("edit_assignment", assignment_id=assignment_id),
            submit_label="Save Changes",
            cancel_url=url_for("assignment_detail", assignment_id=assignment_id),
            priorities=PRIORITIES, statuses=STATUSES,
        )

    @app.route("/assignments/<int:assignment_id>/delete", methods=["POST"])
    @login_required
    def delete_assignment(assignment_id):
        owned_assignment(assignment_id)
        execute(
            "DELETE FROM assignments WHERE id = ? AND user_id = ?",
            (assignment_id, session["user_id"]),
        )
        flash("Assignment deleted.", "success")
        return redirect(url_for("assignments"))

    @app.route("/assignments/<int:assignment_id>/status", methods=["POST"])
    @login_required
    def update_status(assignment_id):
        status = request.form.get("status", "")
        if status in STATUSES:
            execute(
                "UPDATE assignments SET status = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ? AND user_id = ?",
                (status, assignment_id, session["user_id"]),
            )
            flash("Status updated.", "success")
        else:
            flash("Invalid status.", "danger")
        return redirect(safe_next(url_for("assignment_detail", assignment_id=assignment_id)))

    @app.route("/assignments/<int:assignment_id>/complete", methods=["POST"])
    @login_required
    def complete_assignment(assignment_id):
        execute(
            "UPDATE assignments SET status = 'Completed', updated_at = CURRENT_TIMESTAMP WHERE id = ? AND user_id = ?",
            (assignment_id, session["user_id"]),
        )
        flash("Assignment marked as completed. Nice work!", "success")
        return redirect(safe_next(url_for("assignments")))

    # ------------------------------------------------------------------
    # Calendar (Stage 6)
    # ------------------------------------------------------------------
    @app.route("/calendar")
    @login_required
    def calendar():
        today = date.today()
        try:
            year = int(request.args.get("year", today.year))
            month = int(request.args.get("month", today.month))
            if not (1 <= month <= 12 and 1900 <= year <= 2100):
                raise ValueError
        except (TypeError, ValueError):
            year, month = today.year, today.month

        rows = [decorate(r) for r in query_all(
            "SELECT * FROM assignments WHERE user_id = ? ORDER BY due_date ASC",
            (session["user_id"],),
        )]
        by_date = {}
        for item in rows:
            if item["due_obj"]:
                by_date.setdefault(item["due_obj"].isoformat(), []).append(item)

        weeks = []
        for week in calmod.monthcalendar(year, month):
            cells = []
            for day in week:
                if day == 0:
                    cells.append({"day": 0})
                    continue
                current = date(year, month, day)
                iso = current.isoformat()
                items = by_date.get(iso, [])
                cells.append({
                    "day": day, "iso": iso, "deadlines": items, "count": len(items),
                    "is_today": current == today,
                    "has_overdue": any(i["is_overdue"] for i in items),
                })
            weeks.append(cells)

        selected = request.args.get("date", "")
        selected_items = by_date.get(selected, []) if re.fullmatch(r"\d{4}-\d{2}-\d{2}", selected) else []
        prev_year, prev_month = (year - 1, 12) if month == 1 else (year, month - 1)
        next_year, next_month = (year + 1, 1) if month == 12 else (year, month + 1)

        return render_template(
            "calendar.html", year=year, month=month, month_name=calmod.month_name[month],
            weeks=weeks, weekdays=["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"],
            selected=selected, selected_items=selected_items, deadline_dates=len(by_date),
            prev_year=prev_year, prev_month=prev_month,
            next_year=next_year, next_month=next_month,
        )

    # ------------------------------------------------------------------
    # Reminders (Stage 5)
    # ------------------------------------------------------------------
    @app.route("/reminders")
    @login_required
    def reminders():
        rows = [decorate(r) for r in query_all(
            "SELECT * FROM assignments WHERE user_id = ? AND status != 'Completed' ORDER BY due_date ASC",
            (session["user_id"],),
        )]
        return render_template(
            "reminders.html",
            overdue=[a for a in rows if a["is_overdue"]],
            today=[a for a in rows if a["is_today"]],
            soon=[a for a in rows if a["is_soon"] and not a["is_today"]],
            later=[a for a in rows if a["days_left"] > 3],
        )

    # ------------------------------------------------------------------
    # Profile (Stage 7)
    # ------------------------------------------------------------------
    @app.route("/profile", methods=["GET", "POST"])
    @login_required
    def profile():
        user = current_user()
        errors = []
        if request.method == "POST":
            name = request.form.get("name", "").strip()
            email = request.form.get("email", "").strip().lower()
            if len(name) < 2 or len(name) > 80:
                errors.append("Name must be between 2 and 80 characters.")
            if not EMAIL_RE.match(email):
                errors.append("Enter a valid email address.")
            if query_one("SELECT id FROM users WHERE email = ? AND id != ?", (email, user["id"])):
                errors.append("That email is already used by another account.")
            if not errors:
                execute("UPDATE users SET name = ?, email = ? WHERE id = ?", (name, email, user["id"]))
                session["name"] = name
                session["email"] = email
                flash("Profile updated successfully.", "success")
                return redirect(url_for("profile"))
        return render_template("profile.html", user=user, errors=errors)

    @app.route("/profile/password", methods=["POST"])
    @login_required
    def change_password():
        row = query_one("SELECT password_hash FROM users WHERE id = ?", (session["user_id"],))
        current = request.form.get("current_password", "")
        new = request.form.get("new_password", "")
        confirm = request.form.get("confirm_password", "")
        errors = []
        if not check_password_hash(row["password_hash"], current):
            errors.append("Current password is incorrect.")
        if len(new) < 6:
            errors.append("New password must be at least 6 characters.")
        if new != confirm:
            errors.append("New passwords do not match.")
        if errors:
            for error in errors:
                flash(error, "danger")
        else:
            execute("UPDATE users SET password_hash = ? WHERE id = ?",
                    (generate_password_hash(new), session["user_id"]))
            flash("Password changed successfully.", "success")
        return redirect(url_for("profile"))

    # ------------------------------------------------------------------
    # Friendly errors (Stage 8)
    # ------------------------------------------------------------------
    @app.errorhandler(404)
    def not_found(error):
        return render_template("error.html", code=404,
                               message="That page or assignment could not be found."), 404

    @app.errorhandler(500)
    def server_error(error):
        return render_template("error.html", code=500,
                               message="Something went wrong. Please try again."), 500

    return app


app = create_app()

if __name__ == "__main__":
    app.run(debug=True)
