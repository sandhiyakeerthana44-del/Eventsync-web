import os
from datetime import datetime, timezone
from functools import wraps

from flask import Flask, render_template, request, redirect, url_for, flash, jsonify, abort
from flask_sqlalchemy import SQLAlchemy
from flask_wtf.csrf import CSRFProtect, generate_csrf
from werkzeug.security import generate_password_hash, check_password_hash

BASE_DIR = os.path.abspath(os.path.dirname(__file__))
app = Flask(__name__)
app.config.update(
    SECRET_KEY=os.environ.get("SECRET_KEY", "change-this-secret-before-deployment"),
    SQLALCHEMY_DATABASE_URI=os.environ.get("DATABASE_URL", "sqlite:///eventsync.db"),
    SQLALCHEMY_TRACK_MODIFICATIONS=False,
)
db = SQLAlchemy(app)
csrf = CSRFProtect(app)


def now_utc():
    return datetime.now(timezone.utc).replace(tzinfo=None)


class User(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(80), unique=True, nullable=False)
    password_hash = db.Column(db.String(255), nullable=False)
    role = db.Column(db.String(20), nullable=False)

    def set_password(self, password):
        self.password_hash = generate_password_hash(password)

    def check_password(self, password):
        return check_password_hash(self.password_hash, password)


class Event(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    title = db.Column(db.String(150), nullable=False)
    description = db.Column(db.Text, default="")
    date = db.Column(db.String(30), nullable=False)
    created_by = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=False)
    sessions = db.relationship("WorkshopSession", backref="event", cascade="all, delete-orphan")


class WorkshopSession(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    event_id = db.Column(db.Integer, db.ForeignKey("event.id"), nullable=False)
    title = db.Column(db.String(150), nullable=False)
    start_time = db.Column(db.String(30), nullable=False)
    capacity = db.Column(db.Integer, nullable=False)
    checked_in_count = db.Column(db.Integer, default=0, nullable=False)
    active = db.Column(db.Boolean, default=True, nullable=False)


class Participant(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    code = db.Column(db.String(24), unique=True, nullable=False, index=True)
    name = db.Column(db.String(120), nullable=False)
    email = db.Column(db.String(160), nullable=False)
    created_at = db.Column(db.DateTime, default=now_utc, nullable=False)
    linked_user_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=True, unique=True)


class Checkin(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    session_id = db.Column(db.Integer, db.ForeignKey("workshop_session.id"), nullable=False)
    participant_id = db.Column(db.Integer, db.ForeignKey("participant.id"), nullable=False)
    checked_by = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=False)
    checked_at = db.Column(db.DateTime, default=now_utc, nullable=False)
    __table_args__ = (db.UniqueConstraint("session_id", "participant_id", name="uq_session_participant"),)
    session = db.relationship("WorkshopSession")
    participant = db.relationship("Participant")
    checker = db.relationship("User")


class AuditEntry(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=True)
    action = db.Column(db.String(80), nullable=False)
    entity = db.Column(db.String(80), nullable=False)
    entity_id = db.Column(db.Integer, nullable=True)
    old_state = db.Column(db.Text, nullable=True)
    new_state = db.Column(db.Text, nullable=True)
    result = db.Column(db.String(30), nullable=False)
    created_at = db.Column(db.DateTime, default=now_utc, nullable=False)
    user = db.relationship("User")


def audit(action, entity, entity_id=None, old_state=None, new_state=None, result="accepted"):
    db.session.add(AuditEntry(user_id=session_user_id(), action=action, entity=entity,
                              entity_id=entity_id, old_state=old_state, new_state=new_state,
                              result=result))


def session_user_id():
    from flask import session
    return session.get("user_id")


def current_user():
    uid = session_user_id()
    return db.session.get(User, uid) if uid else None


def login_required(fn):
    @wraps(fn)
    def wrapper(*args, **kwargs):
        if not current_user():
            flash("Please log in to continue.", "warning")
            return redirect(url_for("login"))
        return fn(*args, **kwargs)
    return wrapper


def roles_required(*roles):
    def decorator(fn):
        @wraps(fn)
        @login_required
        def wrapper(*args, **kwargs):
            user = current_user()
            if user.role not in roles:
                abort(403)
            return fn(*args, **kwargs)
        return wrapper
    return decorator


@app.context_processor
def inject_globals():
    return {"current_user": current_user(), "csrf_token": generate_csrf}


@app.route("/")
def index():
    if current_user():
        return redirect(url_for("dashboard"))
    return redirect(url_for("login"))


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        user = User.query.filter_by(username=username).first()
        if user and user.check_password(password):
            from flask import session
            session.clear()
            session["user_id"] = user.id
            audit("login", "user", user.id)
            db.session.commit()
            flash(f"Welcome, {user.username}!", "success")
            return redirect(url_for("dashboard"))
        audit("login_failed", "user", None, result="rejected")
        db.session.commit()
        flash("Invalid username or password.", "danger")
    return render_template("login.html")


@app.route("/logout", methods=["POST"])
@login_required
def logout():
    from flask import session
    audit("logout", "user", current_user().id)
    db.session.commit()
    session.clear()
    return redirect(url_for("login"))


@app.route("/dashboard")
@login_required
def dashboard():
    events = Event.query.order_by(Event.id.desc()).all()
    sessions = WorkshopSession.query.filter_by(active=True).order_by(WorkshopSession.id.desc()).all()
    total_participants = Participant.query.count()
    total_checkins = Checkin.query.count()
    recent = Checkin.query.order_by(Checkin.checked_at.desc()).limit(8).all()
    return render_template("dashboard.html", events=events, sessions=sessions,
                           total_participants=total_participants, total_checkins=total_checkins,
                           recent=recent)


@app.route("/register", methods=["GET", "POST"])
@roles_required("organizer")
def register_participant():
    if request.method == "POST":
        name = request.form.get("name", "").strip()
        email = request.form.get("email", "").strip().lower()
        if not name or "@" not in email or len(name) > 120:
            flash("Enter a valid name and email address.", "danger")
        else:
            import secrets
            code = "EVT-" + secrets.token_hex(4).upper()
            while Participant.query.filter_by(code=code).first():
                code = "EVT-" + secrets.token_hex(4).upper()
            person = Participant(code=code, name=name, email=email)
            db.session.add(person)
            db.session.flush()
            audit("participant_registered", "participant", person.id, new_state=code)
            db.session.commit()
            flash(f"Participant registered. Check-in code: {code}", "success")
            return redirect(url_for("register_participant"))
    participants = Participant.query.order_by(Participant.created_at.desc()).limit(20).all()
    return render_template("register.html", participants=participants)


@app.route("/my-registration", methods=["GET", "POST"])
@roles_required("participant")
def my_registration():
    person = Participant.query.filter_by(linked_user_id=current_user().id).first()
    if request.method == "POST":
        name = request.form.get("name", "").strip()
        email = request.form.get("email", "").strip().lower()
        if not name or "@" not in email:
            flash("Enter a valid name and email address.", "danger")
        elif person:
            person.name, person.email = name, email
            audit("participant_profile_updated", "participant", person.id)
            db.session.commit()
            flash("Your registration details were updated.", "success")
            return redirect(url_for("my_registration"))
        else:
            import secrets
            code = "EVT-" + secrets.token_hex(4).upper()
            while Participant.query.filter_by(code=code).first():
                code = "EVT-" + secrets.token_hex(4).upper()
            person = Participant(code=code, name=name, email=email, linked_user_id=current_user().id)
            db.session.add(person)
            db.session.flush()
            audit("participant_self_registered", "participant", person.id, new_state=code)
            db.session.commit()
            flash(f"Registration complete. Your participant code is {code}.", "success")
            return redirect(url_for("my_registration"))
    events = Event.query.order_by(Event.id.desc()).all()
    return render_template("my_registration.html", person=person, events=events)


@app.route("/events/create", methods=["GET", "POST"])
@roles_required("organizer")
def create_event():
    if request.method == "POST":
        title = request.form.get("title", "").strip()
        date = request.form.get("date", "").strip()
        description = request.form.get("description", "").strip()
        if not title or not date:
            flash("Event title and date are required.", "danger")
        else:
            event = Event(title=title, date=date, description=description, created_by=current_user().id)
            db.session.add(event)
            db.session.flush()
            audit("event_created", "event", event.id, new_state=title)
            db.session.commit()
            flash("Event created successfully.", "success")
            return redirect(url_for("create_session", event_id=event.id))
    return render_template("event_create.html")


@app.route("/events/<int:event_id>/sessions/create", methods=["GET", "POST"])
@roles_required("organizer")
def create_session(event_id):
    event = db.get_or_404(Event, event_id)
    if request.method == "POST":
        title = request.form.get("title", "").strip()
        start_time = request.form.get("start_time", "").strip()
        try:
            capacity = int(request.form.get("capacity", "0"))
        except ValueError:
            capacity = 0
        if not title or not start_time or capacity < 1:
            flash("Enter a session name, start time and capacity greater than zero.", "danger")
        else:
            item = WorkshopSession(event_id=event.id, title=title, start_time=start_time, capacity=capacity)
            db.session.add(item)
            db.session.flush()
            audit("session_created", "session", item.id, new_state=f"{title}; capacity={capacity}")
            db.session.commit()
            flash("Session created successfully.", "success")
            return redirect(url_for("dashboard"))
    return render_template("session_create.html", event=event)


@app.route("/checkin")
@roles_required("volunteer", "organizer")
def checkin_page():
    sessions = WorkshopSession.query.filter_by(active=True).order_by(WorkshopSession.id.desc()).all()
    return render_template("checkin.html", sessions=sessions)


@app.route("/api/checkin", methods=["POST"])
@roles_required("volunteer", "organizer")
def api_checkin():
    data = request.get_json(silent=True) or request.form
    code = str(data.get("code", "")).strip().upper()
    try:
        session_id = int(data.get("session_id", 0))
    except (TypeError, ValueError):
        session_id = 0
    workshop = db.session.get(WorkshopSession, session_id)
    person = Participant.query.filter_by(code=code).first() if code else None
    if not workshop or not workshop.active:
        audit("checkin", "session", session_id or None, result="rejected")
        db.session.commit()
        return jsonify(ok=False, message="Session is invalid or inactive."), 400
    if not person:
        audit("checkin", "participant", None, new_state=code, result="rejected")
        db.session.commit()
        return jsonify(ok=False, message="Participant code was not found."), 404
    existing = Checkin.query.filter_by(session_id=workshop.id, participant_id=person.id).first()
    if existing:
        audit("duplicate_checkin", "checkin", existing.id, result="rejected")
        db.session.commit()
        return jsonify(ok=False, message="This participant is already checked in for this session."), 409
    count = Checkin.query.filter_by(session_id=workshop.id).count()
    try:
        # Atomic conditional update: concurrent browsers cannot overbook the session.
        reserved = db.session.query(WorkshopSession).filter(
            WorkshopSession.id == workshop.id,
            WorkshopSession.active.is_(True),
            WorkshopSession.checked_in_count < WorkshopSession.capacity,
        ).update({WorkshopSession.checked_in_count: WorkshopSession.checked_in_count + 1}, synchronize_session=False)
        if reserved != 1:
            db.session.rollback()
            audit("checkin_capacity_reached", "session", workshop.id, result="rejected")
            db.session.commit()
            return jsonify(ok=False, message="This session has reached its seat capacity."), 409
        entry = Checkin(session_id=workshop.id, participant_id=person.id, checked_by=current_user().id)
        db.session.add(entry)
        db.session.flush()
        audit("participant_checked_in", "checkin", entry.id,
              new_state=f"participant={person.code}; session={workshop.id}")
        db.session.commit()
    except Exception:
        db.session.rollback()
        audit("checkin_conflict", "session", workshop.id, result="rejected")
        db.session.commit()
        return jsonify(ok=False, message="The check-in could not be saved. Refresh and retry."), 409
    return jsonify(ok=True, message=f"{person.name} checked in successfully.",
                   checked_in=count + 1, capacity=workshop.capacity,
                   remaining=max(0, workshop.capacity - count - 1))


@app.route("/api/sessions/<int:session_id>/summary")
@login_required
def session_summary(session_id):
    workshop = db.get_or_404(WorkshopSession, session_id)
    count = Checkin.query.filter_by(session_id=workshop.id).count()
    latest = Checkin.query.filter_by(session_id=workshop.id).order_by(Checkin.checked_at.desc()).first()
    return jsonify(session_id=workshop.id, title=workshop.title, checked_in=count,
                   capacity=workshop.capacity, remaining=max(0, workshop.capacity-count),
                   last_update=latest.checked_at.isoformat(timespec="seconds") + " UTC" if latest else "No check-ins yet")


@app.route("/audit")
@roles_required("organizer")
def audit_log():
    entries = AuditEntry.query.order_by(AuditEntry.created_at.desc()).limit(200).all()
    return render_template("audit.html", entries=entries)


@app.errorhandler(403)
def forbidden(_error):
    return render_template("error.html", code=403, message="You do not have permission to access this page."), 403


@app.errorhandler(404)
def not_found(_error):
    return render_template("error.html", code=404, message="The requested page or record was not found."), 404


def seed_demo():
    db.create_all()
    accounts = [
        ("organizer", "organizer123", "organizer"),
        ("volunteer", "volunteer123", "volunteer"),
        ("participant", "participant123", "participant"),
    ]
    for username, password, role in accounts:
        user = User.query.filter_by(username=username).first()
        if not user:
            user = User(username=username, role=role)
            user.set_password(password)
            db.session.add(user)
    db.session.commit()
    if Event.query.count() == 0:
        event = Event(title="Tech Innovation Workshop", description="A sample live workshop.",
                      date="2026-12-20", created_by=User.query.filter_by(username="organizer").first().id)
        db.session.add(event)
        db.session.flush()
        db.session.add_all([
            WorkshopSession(event_id=event.id, title="Opening Session", start_time="10:00", capacity=30),
            WorkshopSession(event_id=event.id, title="Hands-on Session", start_time="11:30", capacity=20),
        ])
        db.session.commit()
    if Participant.query.count() == 0:
        db.session.add_all([
            Participant(code="EVT-DEMO001", name="Arun Kumar", email="arun@example.com"),
            Participant(code="EVT-DEMO002", name="Priya S", email="priya@example.com"),
            Participant(code="EVT-DEMO003", name="Rahul M", email="rahul@example.com"),
        ])
        db.session.commit()


@app.cli.command("init-db")
def init_db_command():
    seed_demo()
    print("Database initialized. Demo accounts and sample data are ready.")


if __name__ == "__main__":
    with app.app_context():
        seed_demo()
    app.run(debug=True)
