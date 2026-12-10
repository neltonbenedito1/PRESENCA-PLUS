import os, csv, io, json, secrets, hashlib, sqlite3
from pathlib import Path
try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    pass
from datetime import datetime, date, time, timedelta
from functools import wraps
import calendar as pycalendar
from zoneinfo import ZoneInfo
from flask import Flask, render_template, request, redirect, url_for, flash, Response, abort, jsonify, session, send_file, g, has_request_context
from flask_sqlalchemy import SQLAlchemy
from flask_login import LoginManager, UserMixin, login_user, logout_user, login_required, current_user
from flask_wtf import CSRFProtect
from werkzeug.security import generate_password_hash, check_password_hash
from sqlalchemy import text, inspect
from werkzeug.middleware.proxy_fix import ProxyFix

APP_TZ = ZoneInfo(os.getenv("APP_TIMEZONE", "Africa/Maputo"))
CLOUDFLARE_WORKER = os.getenv("PRESENCA_CLOUDFLARE_WORKER", "0") == "1"
PROJECT_ROOT = str(Path(__file__).resolve().parent.parent)
app = Flask(__name__, root_path=PROJECT_ROOT)
APP_ENV = os.getenv("APP_ENV", "development").lower()
SECRET_KEY = os.getenv("SECRET_KEY", "dev-only-change-me")
if APP_ENV == "production" and SECRET_KEY in ("", "dev-only-change-me", "SUBSTITUIR_POR_CHAVE_FORTE") and not CLOUDFLARE_WORKER:
    raise RuntimeError("Defina uma SECRET_KEY forte antes de executar PRESENÇA+ em produção.")
app.config["SECRET_KEY"] = SECRET_KEY
app.config["PRESENCA_CLOUDFLARE_WORKER"] = CLOUDFLARE_WORKER
app.config["SQLALCHEMY_TRACK_MODIFICATIONS"] = False
app.config["SESSION_COOKIE_HTTPONLY"] = True
app.config["SESSION_COOKIE_SAMESITE"] = "Lax"
app.config["SESSION_COOKIE_SECURE"] = os.getenv("COOKIE_SECURE", "1" if APP_ENV == "production" else "0") == "1"

if CLOUDFLARE_WORKER:
    # A ligação ao D1 é injectada pelo Python Worker em cada pedido.
    from cloudflare.d1_runtime import d1_engine_options
    app.config["SQLALCHEMY_DATABASE_URI"] = "cloudflare_d1://"
    app.config["SQLALCHEMY_ENGINE_OPTIONS"] = d1_engine_options()
else:
    # Execução local continua a utilizar SQLite no disco, sem servidor de base de dados.
    Path(app.instance_path).mkdir(parents=True, exist_ok=True)
    database_file = Path(os.getenv("DATABASE_PATH", str(Path(app.instance_path) / "assiduidade.db"))).expanduser()
    if not database_file.is_absolute():
        database_file = Path(app.root_path) / database_file
    database_file.parent.mkdir(parents=True, exist_ok=True)
    app.config["SQLALCHEMY_DATABASE_URI"] = f"sqlite:///{database_file.resolve().as_posix()}"
    app.config["SQLALCHEMY_ENGINE_OPTIONS"] = {"connect_args": {"check_same_thread": False, "timeout": 30}}
    if os.getenv("TRUST_PROXY_HEADERS", "0") == "1":
        app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1)

db = SQLAlchemy(app)
login_manager = LoginManager(app)
login_manager.login_view = "login"
csrf = CSRFProtect(app)

MODULES = {
    "dashboard": "Dashboard", "employees": "Funcionários", "attendance": "Controlo diário",
    "absences": "Faltas e justificações", "departments": "Departamentos", "reports": "Relatórios",
    "notifications": "Notificações", "audit": "Auditoria", "users": "Utilizadores", "settings": "Configurações",
    "shifts": "Turnos", "calendar": "Calendário", "api": "API móvel", "backups": "Backups"
}
DEFAULT_MODULES = ["dashboard", "employees", "attendance", "absences", "reports", "notifications", "calendar"]
DEFAULT_PERMISSIONS = {
    key: {"r": key in DEFAULT_MODULES, "w": key in ["attendance", "absences", "notifications"], "d": False}
    for key in MODULES
}
ALL_MODULES = list(MODULES.keys())


def now():
    # Guarda horas locais de Maputo sem tzinfo para compatibilidade com SQLite legado.
    return datetime.now(APP_TZ).replace(tzinfo=None)

def local_today():
    return datetime.now(APP_TZ).date()


def parse_date(value, default=None):
    try:
        return date.fromisoformat(value) if value else default
    except (TypeError, ValueError):
        return default


def parse_json(value, fallback):
    try:
        return json.loads(value) if value else fallback
    except (TypeError, ValueError):
        return fallback


class User(UserMixin, db.Model):
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(120), nullable=False)
    email = db.Column(db.String(160), unique=True, nullable=False)
    password = db.Column(db.String(255), nullable=False)
    role = db.Column(db.String(20), nullable=False, default="Operador")
    active = db.Column(db.Boolean, default=True, nullable=False)
    modules_access = db.Column(db.Text, default="[]", nullable=False)
    permissions = db.Column(db.Text, default="{}", nullable=False)
    session_token = db.Column(db.String(100), default=lambda: secrets.token_urlsafe(32), nullable=False)

    def module_list(self):
        values = parse_json(self.modules_access, DEFAULT_MODULES)
        return values if isinstance(values, list) else DEFAULT_MODULES

    def permission_map(self):
        values = parse_json(self.permissions, DEFAULT_PERMISSIONS)
        return values if isinstance(values, dict) else DEFAULT_PERMISSIONS

    def can(self, module, action="r"):
        if self.role == "Administrador":
            return True
        if module in ("users", "settings"):
            return False  # gestão de contas e parâmetros globais são exclusivos do Administrador
        if module not in self.module_list():
            return False
        perms = self.permission_map()
        return bool(perms.get(module, {}).get(action, False))




class Department(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(100), unique=True, nullable=False)
    active = db.Column(db.Boolean, default=True, nullable=False)


class Employee(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    code = db.Column(db.String(40), unique=True, nullable=False)
    name = db.Column(db.String(140), nullable=False)
    department_id = db.Column(db.Integer, db.ForeignKey("department.id"))
    position = db.Column(db.String(100))
    phone = db.Column(db.String(40))
    email = db.Column(db.String(160))
    admission_date = db.Column(db.Date)
    status = db.Column(db.String(20), default="Ativo")
    start_time = db.Column(db.Time, default=time(8, 0))
    end_time = db.Column(db.Time, default=time(17, 0))
    tolerance = db.Column(db.Integer, default=10)
    department = db.relationship("Department")


class Attendance(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    employee_id = db.Column(db.Integer, db.ForeignKey("employee.id"), nullable=False)
    work_date = db.Column(db.Date, nullable=False, index=True)
    check_in = db.Column(db.DateTime)
    check_out = db.Column(db.DateTime)
    operator_in = db.Column(db.Integer, db.ForeignKey("user.id"))
    operator_out = db.Column(db.Integer, db.ForeignKey("user.id"))
    status = db.Column(db.String(30), default="Presente")
    note = db.Column(db.String(500))
    employee = db.relationship("Employee")
    __table_args__ = (db.UniqueConstraint("employee_id", "work_date", name="unique_employee_day"),)


class Absence(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    employee_id = db.Column(db.Integer, db.ForeignKey("employee.id"), nullable=False)
    start_date = db.Column(db.Date, nullable=False)
    end_date = db.Column(db.Date, nullable=False)
    reason = db.Column(db.String(500), nullable=False)
    status = db.Column(db.String(30), default="Pendente")
    reviewer_id = db.Column(db.Integer, db.ForeignKey("user.id"))
    reviewed_at = db.Column(db.DateTime)
    employee = db.relationship("Employee")


class Audit(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("user.id"))
    action = db.Column(db.String(120), nullable=False)
    details = db.Column(db.String(500))
    created_at = db.Column(db.DateTime, default=now)
    user = db.relationship("User")


class AttendanceSettings(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    work_start = db.Column(db.Time, nullable=False, default=time(8, 0))
    work_end = db.Column(db.Time, nullable=False, default=time(17, 0))
    tolerance_minutes = db.Column(db.Integer, nullable=False, default=10)
    same_day_justification_late = db.Column(db.Boolean, nullable=False, default=True)
    push_late_enabled = db.Column(db.Boolean, nullable=False, default=True)


class Notification(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=False, index=True)
    employee_id = db.Column(db.Integer, db.ForeignKey("employee.id"))
    title = db.Column(db.String(160), nullable=False)
    message = db.Column(db.String(500), nullable=False)
    category = db.Column(db.String(40), default="info")
    created_at = db.Column(db.DateTime, default=now, nullable=False)
    read_at = db.Column(db.DateTime)
    employee = db.relationship("Employee")


class PushSubscription(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=False, index=True)
    endpoint = db.Column(db.Text, unique=True, nullable=False)
    p256dh = db.Column(db.String(255), nullable=False)
    auth = db.Column(db.String(255), nullable=False)


class LateAlert(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    employee_id = db.Column(db.Integer, db.ForeignKey("employee.id"), nullable=False)
    work_date = db.Column(db.Date, nullable=False)
    created_at = db.Column(db.DateTime, default=now)
    __table_args__ = (db.UniqueConstraint("employee_id", "work_date", name="unique_late_alert_employee_day"),)


class Shift(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(100), unique=True, nullable=False)
    start_time = db.Column(db.Time, nullable=False)
    end_time = db.Column(db.Time, nullable=False)
    break_minutes = db.Column(db.Integer, nullable=False, default=0)
    active = db.Column(db.Boolean, nullable=False, default=True)


class ShiftAssignment(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    employee_id = db.Column(db.Integer, db.ForeignKey("employee.id"), nullable=False, index=True)
    shift_id = db.Column(db.Integer, db.ForeignKey("shift.id"), nullable=False)
    start_date = db.Column(db.Date, nullable=False)
    end_date = db.Column(db.Date)
    weekdays = db.Column(db.String(30), nullable=False, default="0,1,2,3,4,5,6")
    employee = db.relationship("Employee")
    shift = db.relationship("Shift")


class ApiToken(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=False, index=True)
    name = db.Column(db.String(100), nullable=False)
    token_hash = db.Column(db.String(64), unique=True, nullable=False)
    created_at = db.Column(db.DateTime, default=now, nullable=False)
    last_used_at = db.Column(db.DateTime)
    revoked_at = db.Column(db.DateTime)
    user = db.relationship("User")


def audit(action, details=""):
    actor_id = None
    if has_request_context():
        api_actor = getattr(g, "api_user", None)
        if api_actor is not None:
            actor_id = api_actor.id
        elif current_user.is_authenticated:
            actor_id = current_user.id
    db.session.add(Audit(user_id=actor_id, action=action, details=str(details)[:500]))


def admin_required(fn):
    @wraps(fn)
    @login_required
    def wrapped(*args, **kwargs):
        if current_user.role != "Administrador":
            abort(403)
        return fn(*args, **kwargs)
    return wrapped


def permission_required(module, action="r"):
    def deco(fn):
        @wraps(fn)
        @login_required
        def wrapped(*args, **kwargs):
            if not current_user.can(module, action):
                abort(403)
            return fn(*args, **kwargs)
        return wrapped
    return deco


@login_manager.user_loader
def load_user(uid):
    try:
        u = db.session.get(User, int(uid))
    except (TypeError, ValueError):
        return None
    if not u or not u.active or session.get("auth_token") != u.session_token:
        return None
    return u


def get_settings():
    s = db.session.get(AttendanceSettings, 1)
    if s is None:
        s = AttendanceSettings(id=1)
        db.session.add(s)
        db.session.commit()
    return s


def employee_schedule(employee, work_day):
    """Resolve o horário aplicável, incluindo escalas rotativas por dia da semana."""
    assignments = ShiftAssignment.query.filter(
        ShiftAssignment.employee_id == employee.id,
        ShiftAssignment.start_date <= work_day,
        db.or_(ShiftAssignment.end_date.is_(None), ShiftAssignment.end_date >= work_day)
    ).order_by(ShiftAssignment.start_date.desc()).all()
    weekday = str(work_day.weekday())
    for assignment in assignments:
        if weekday in (assignment.weekdays or "").split(",") and assignment.shift:
            return assignment.shift.start_time, assignment.shift.end_time
    settings = get_settings()
    return employee.start_time or settings.work_start, employee.end_time or settings.work_end


def resolve_work_date(employee, moment):
    """Para turnos nocturnos, associa as horas após a meia-noite ao dia de início."""
    today = moment.date()
    for candidate in (today, today - timedelta(days=1)):
        start, end = employee_schedule(employee, candidate)
        if end < start:
            start_dt = datetime.combine(candidate, start)
            end_dt = datetime.combine(candidate + timedelta(days=1), end)
            if start_dt <= moment <= end_dt:
                return candidate
    return today


def work_period_contains(employee, moment):
    for work_day in (moment.date(), moment.date() - timedelta(days=1)):
        start, end = employee_schedule(employee, work_day)
        start_dt = datetime.combine(work_day, start)
        end_day = work_day + timedelta(days=1) if end <= start else work_day
        end_dt = datetime.combine(end_day, end)
        if start_dt <= moment <= end_dt:
            return True
    return False


def push_to_user(sub, payload):
    private_key = os.getenv("VAPID_PRIVATE_KEY", "")
    if not private_key:
        return
    try:
        from pywebpush import webpush, WebPushException
        webpush(subscription_info={"endpoint": sub.endpoint,
                                  "keys": {"p256dh": sub.p256dh, "auth": sub.auth}},
                data=json.dumps(payload, ensure_ascii=False), vapid_private_key=private_key,
                vapid_claims={"sub": os.getenv("VAPID_SUBJECT", "mailto:admin@example.com")})
    except Exception as exc:
        status = getattr(getattr(exc, "response", None), "status_code", None)
        if status in (404, 410):
            db.session.delete(sub)


def create_late_alert(employee, work_day, description):
    settings = get_settings()
    if not settings.push_late_enabled:
        return
    existing = LateAlert.query.filter_by(employee_id=employee.id, work_date=work_day).first()
    if existing:
        return
    db.session.add(LateAlert(employee_id=employee.id, work_date=work_day))
    users = User.query.filter_by(active=True).all()
    payload = {"title": "Funcionário atrasado", "body": f"{employee.name} ({employee.code}) ultrapassou a tolerância. {description}", "url": "/attendance?day=" + work_day.isoformat()}
    for u in users:
        if u.can("notifications", "r"):
            db.session.add(Notification(user_id=u.id, employee_id=employee.id, title=payload["title"], message=payload["body"], category="late"))
            for sub in PushSubscription.query.filter_by(user_id=u.id).all():
                push_to_user(sub, payload)
    audit("LATE_ALERT", f"{employee.code}: {description}")


def check_late_employees():
    """Marca atrasos após a tolerância e emite alerta apenas uma vez por funcionário/dia."""
    with app.app_context():
        try:
            settings = get_settings()
            today = local_today()
            current = now()
            for e in Employee.query.filter_by(status="Ativo").all():
                work_day = resolve_work_date(e, current)
                planned, shift_end = employee_schedule(e, work_day)
                tolerance = settings.tolerance_minutes
                threshold = datetime.combine(work_day, planned) + timedelta(minutes=max(0, tolerance or 0))
                if current <= threshold:
                    continue
                approved_absence = Absence.query.filter_by(employee_id=e.id, status="Aprovada").filter(Absence.start_date <= work_day, Absence.end_date >= work_day).first()
                approved_during_work = False
                if approved_absence:
                    approved_during_work = bool(settings.same_day_justification_late and approved_absence.reviewed_at
                                                and approved_absence.reviewed_at.date() == today
                                                and work_period_contains(e, approved_absence.reviewed_at))
                    if not approved_during_work:
                        continue
                record = Attendance.query.filter_by(employee_id=e.id, work_date=work_day).first()
                if record and record.check_in:
                    late = record.check_in > threshold or approved_during_work
                    if approved_during_work:
                        record.status = "Atrasado"
                        note = "Falta justificada e aprovada no próprio dia durante o período laboral; estado actualizado para Atrasado."
                        record.note = (record.note + " " + note) if record.note and note not in record.note else (record.note or note)
                else:
                    late = True
                    if not record:
                        record = Attendance(employee_id=e.id, work_date=work_day, status="Atrasado")
                        db.session.add(record)
                    else:
                        # Uma justificação aprovada no próprio dia e durante o expediente
                        # deve resultar em Atrasado, não manter o estado de Falta justificada.
                        if approved_during_work or record.status not in ("Atrasado", "Falta justificada"):
                            record.status = "Atrasado"
                    if not record.note:
                        record.note = ("Falta justificada e aprovada no próprio dia durante o período laboral." if approved_during_work
                                       else "Sem entrada registada após o limite de tolerância.")
                if late:
                    create_late_alert(e, work_day, f"Limite: {threshold.strftime('%H:%M')}; verificação: {current.strftime('%H:%M')}.")
            db.session.commit()
        except Exception:
            db.session.rollback()
            app.logger.exception("Falha na verificação automática de atrasos")


@app.context_processor
def inject_globals():
    if current_user.is_authenticated:
        modules = current_user.module_list()
        unread = Notification.query.filter_by(user_id=current_user.id, read_at=None).count()
    else:
        modules, unread = [], 0
    return {"today": local_today(), "roles": ["Utilizador", "Operador", "Supervisor"], "module_labels": MODULES,
            "nav_modules": modules, "unread_notifications": unread,
            "vapid_public_key": os.getenv("VAPID_PUBLIC_KEY", ""),
            "can_access": lambda module, action="r": current_user.is_authenticated and current_user.can(module, action)}


@app.route("/setup", methods=["GET", "POST"])
def setup():
    if User.query.first():
        return redirect(url_for("login"))
    if request.method == "POST":
        name = request.form["name"].strip()
        email = request.form["email"].strip().lower()
        pw = request.form["password"]
        if not password_is_strong(pw):
            flash("Use pelo menos 12 caracteres, com maiúscula, minúscula, número e símbolo.", "danger")
        elif not name or not email:
            flash("Preencha o nome e o e-mail.", "danger")
        else:
            u = User(name=name, email=email, password=generate_password_hash(pw), role="Administrador",
                     modules_access=json.dumps(ALL_MODULES), permissions=json.dumps({m:{"r":True,"w":True,"d":True} for m in MODULES}))
            db.session.add(u)
            try:
                db.session.commit()
                flash("Administrador inicial criado. Inicie sessão.", "success")
                return redirect(url_for("login"))
            except Exception:
                db.session.rollback()
                flash("Não foi possível criar a conta. Verifique se o e-mail já existe.", "danger")
    return render_template("setup.html")


def password_is_strong(pw):
    return len(pw) >= 12 and any(c.isupper() for c in pw) and any(c.islower() for c in pw) and any(c.isdigit() for c in pw) and any(not c.isalnum() for c in pw)


@app.route("/login", methods=["GET", "POST"])
def login():
    if User.query.first() is None:
        return redirect(url_for("setup"))
    if request.method == "POST":
        u = User.query.filter_by(email=request.form["email"].strip().lower(), active=True).first()
        if u and check_password_hash(u.password, request.form["password"]):
            session["auth_token"] = u.session_token
            login_user(u)
            audit("LOGIN", "Sessão iniciada")
            db.session.commit()
            return redirect(url_for("dashboard"))
        flash("Credenciais inválidas.", "danger")
    return render_template("login.html")


@app.route("/logout")
@login_required
def logout():
    audit("LOGOUT", "Sessão terminada")
    db.session.commit()
    logout_user()
    session.clear()
    return redirect(url_for("login"))


@app.route("/")
@permission_required("dashboard", "r")
def dashboard():
    d = parse_date(request.args.get("day"), local_today())
    dept_id = request.args.get("department_id", type=int)
    q = request.args.get("q", "").strip()
    emq = Employee.query.filter_by(status="Ativo")
    if dept_id:
        emq = emq.filter_by(department_id=dept_id)
    if q:
        emq = emq.filter(db.or_(Employee.name.ilike(f"%{q}%"), Employee.code.ilike(f"%{q}%")))
    employee_ids = [e.id for e in emq.all()]
    records = Attendance.query.filter(Attendance.work_date == d, Attendance.employee_id.in_(employee_ids)).all() if employee_ids else []
    present = sum(1 for r in records if r.check_in)
    late = sum(1 for r in records if r.status == "Atrasado")
    open_sessions = sum(1 for r in records if r.check_in and not r.check_out)
    recent = Attendance.query.join(Employee).filter(Attendance.employee_id.in_(employee_ids), Attendance.work_date == d).order_by(Attendance.id.desc()).limit(12).all() if employee_ids else []
    return render_template("dashboard.html", total=len(employee_ids), present=present, absent=max(0, len(employee_ids)-present), late=late,
                           open_sessions=open_sessions, recent=recent, departments=Department.query.filter_by(active=True).all(), day=d)


@app.route("/employees")
@permission_required("employees", "r")
def employees():
    q = request.args.get("q", "").strip()
    status = request.args.get("status", "Ativo")
    dept_id = request.args.get("department_id", type=int)
    query = Employee.query
    if status in ("Ativo", "Arquivado"):
        query = query.filter_by(status=status)
    if dept_id:
        query = query.filter_by(department_id=dept_id)
    if q:
        query = query.filter(db.or_(Employee.name.ilike(f"%{q}%"), Employee.code.ilike(f"%{q}%"), Employee.email.ilike(f"%{q}%")))
    return render_template("employees.html", employees=query.order_by(Employee.name).all(),
                           departments=Department.query.filter_by(active=True).order_by(Department.name).all(),
                           status_filter=status)


@app.route("/employees/new", methods=["POST"])
@permission_required("employees", "w")
def employee_new():
    try:
        e = Employee(code=request.form["code"].strip(), name=request.form["name"].strip(),
            department_id=int(request.form["department_id"]) if request.form.get("department_id") else None,
            position=request.form.get("position", ""), phone=request.form.get("phone", ""), email=request.form.get("email", ""),
            admission_date=parse_date(request.form.get("admission_date")),
            start_time=time.fromisoformat(request.form["start_time"]) if request.form.get("start_time") else get_settings().work_start,
            end_time=time.fromisoformat(request.form["end_time"]) if request.form.get("end_time") else get_settings().work_end,
            tolerance=get_settings().tolerance_minutes)
        db.session.add(e); audit("EMPLOYEE_CREATE", e.code + " " + e.name); db.session.commit()
        flash("Funcionário criado.", "success")
    except Exception:
        db.session.rollback(); flash("Não foi possível criar. Verifique código único e campos.", "danger")
    return redirect(url_for("employees"))


@app.route("/employees/<int:eid>/edit", methods=["GET", "POST"])
@permission_required("employees", "w")
def employee_edit(eid):
    e = db.get_or_404(Employee, eid)
    if request.method == "POST":
        try:
            e.code = request.form["code"].strip(); e.name = request.form["name"].strip()
            e.department_id = int(request.form["department_id"]) if request.form.get("department_id") else None
            e.position = request.form.get("position", ""); e.phone = request.form.get("phone", ""); e.email = request.form.get("email", "")
            e.admission_date = parse_date(request.form.get("admission_date"))
            e.start_time = time.fromisoformat(request.form["start_time"]) if request.form.get("start_time") else get_settings().work_start; e.end_time = time.fromisoformat(request.form["end_time"]) if request.form.get("end_time") else get_settings().work_end
            e.tolerance = get_settings().tolerance_minutes
            audit("EMPLOYEE_UPDATE", f"{e.code} {e.name}"); db.session.commit(); flash("Funcionário actualizado.", "success")
            return redirect(url_for("employees"))
        except Exception:
            db.session.rollback(); flash("Não foi possível actualizar os dados.", "danger")
    return render_template("employee_edit.html", employee=e, departments=Department.query.order_by(Department.name).all())


@app.route("/employees/<int:eid>/archive", methods=["POST"])
@permission_required("employees", "w")
def employee_archive(eid):
    e = db.get_or_404(Employee, eid)
    e.status = "Arquivado" if e.status == "Ativo" else "Ativo"
    audit("EMPLOYEE_ARCHIVE" if e.status == "Arquivado" else "EMPLOYEE_RESTORE", f"{e.code}: {e.status}")
    db.session.commit(); flash("Estado do funcionário actualizado. O registo foi preservado.", "success")
    return redirect(url_for("employees", status=e.status))


@app.route("/departments", methods=["GET", "POST"])
@permission_required("departments", "r")
def departments():
    if request.method == "POST":
        if not current_user.can("departments", "w"): abort(403)
        name = request.form.get("name", "").strip()
        if name:
            db.session.add(Department(name=name)); audit("DEPARTMENT_CREATE", name)
            try: db.session.commit(); flash("Departamento criado.", "success")
            except Exception: db.session.rollback(); flash("Departamento já existe ou os dados são inválidos.", "danger")
    q = request.args.get("q", "").strip(); status = request.args.get("status", "Ativo")
    query = Department.query
    if status in ("Ativo", "Arquivado"): query = query.filter_by(active=(status == "Ativo"))
    if q: query = query.filter(Department.name.ilike(f"%{q}%"))
    return render_template("departments.html", departments=query.order_by(Department.name).all(), status_filter=status)


@app.route("/departments/<int:did>/edit", methods=["GET", "POST"])
@permission_required("departments", "w")
def department_edit(did):
    d = db.get_or_404(Department, did)
    if request.method == "POST":
        d.name = request.form["name"].strip(); audit("DEPARTMENT_UPDATE", d.name)
        try: db.session.commit(); flash("Departamento actualizado.", "success"); return redirect(url_for("departments"))
        except Exception: db.session.rollback(); flash("Nome já existente ou inválido.", "danger")
    return render_template("department_edit.html", department=d)


@app.route("/departments/<int:did>/status", methods=["POST"])
@permission_required("departments", "w")
def department_status(did):
    d = db.get_or_404(Department, did)
    d.active = not d.active
    audit("DEPARTMENT_ARCHIVE" if not d.active else "DEPARTMENT_RESTORE", d.name)
    db.session.commit()
    flash("Estado do departamento actualizado.", "success")
    return redirect(url_for("departments", status="Ativo" if d.active else "Arquivado"))


@app.route("/departments/<int:did>/delete", methods=["POST"])
@permission_required("departments", "d")
def department_delete(did):
    d = db.get_or_404(Department, did)
    if Employee.query.filter_by(department_id=d.id).first():
        flash("Não é possível eliminar: existem funcionários associados. Arquive o departamento ou transfira os funcionários.", "danger")
    else:
        name = d.name; db.session.delete(d); audit("DEPARTMENT_DELETE", name); db.session.commit(); flash("Departamento eliminado.", "success")
    return redirect(url_for("departments"))


@app.route("/attendance")
@permission_required("attendance", "r")
def attendance():
    d = parse_date(request.args.get("day"), local_today())
    dept_id = request.args.get("department_id", type=int); status = request.args.get("status", "")
    q = request.args.get("q", "").strip()
    empq = Employee.query.filter_by(status="Ativo")
    if dept_id: empq = empq.filter_by(department_id=dept_id)
    if q: empq = empq.filter(db.or_(Employee.name.ilike(f"%{q}%"), Employee.code.ilike(f"%{q}%")))
    employees_list = empq.order_by(Employee.name).all(); ids = [e.id for e in employees_list]
    query = Attendance.query.filter_by(work_date=d)
    if ids: query = query.filter(Attendance.employee_id.in_(ids))
    else: query = query.filter(Attendance.id == -1)
    if status: query = query.filter_by(status=status)
    records = query.all(); rows = {r.employee_id: r for r in records}
    if status:
        employees_list = [e for e in employees_list if e.id in rows]
    return render_template("attendance.html", employees=employees_list, rows=rows, day=d,
                           departments=Department.query.filter_by(active=True).all(), status_filter=status)


@app.route("/attendance/<int:eid>/<action>", methods=["POST"])
@permission_required("attendance", "w")
def mark_attendance(eid, action):
    e = db.get_or_404(Employee, eid)
    if e.status != "Ativo": abort(409)
    d = resolve_work_date(e, now()); r = Attendance.query.filter_by(employee_id=e.id, work_date=d).first()
    if action == "in":
        if r and r.check_in: flash("Entrada já registada para hoje.", "warning")
        else:
            if not r: r = Attendance(employee_id=e.id, work_date=d); db.session.add(r)
            r.check_in = now(); r.operator_in = current_user.id
            settings = get_settings(); scheduled_start, scheduled_end = employee_schedule(e, d)
            planned = datetime.combine(d, scheduled_start)
            tolerance = settings.tolerance_minutes
            threshold = planned + timedelta(minutes=max(0, tolerance or 0))
            approved_absence = Absence.query.filter_by(employee_id=e.id, status="Aprovada").filter(Absence.start_date <= d, Absence.end_date >= d).first()
            justified_today = bool(settings.same_day_justification_late and approved_absence and approved_absence.reviewed_at
                                   and approved_absence.reviewed_at.date() in (d, local_today()) and work_period_contains(e, approved_absence.reviewed_at))
            is_late = r.check_in > threshold or justified_today
            r.status = "Atrasado" if is_late else "Pontual"
            audit("CHECK_IN", f"{e.code} {r.check_in.isoformat()}")
            if is_late: create_late_alert(e, d, f"Entrada registada às {r.check_in.strftime('%H:%M')}; limite {threshold.strftime('%H:%M')}.")
            db.session.commit(); flash("Entrada registada.", "success")
    elif action == "out":
        if not r or not r.check_in: flash("Não existe entrada correspondente.", "danger")
        elif r.check_out: flash("Saída já registada.", "warning")
        else:
            r.check_out = now(); r.operator_out = current_user.id; audit("CHECK_OUT", f"{e.code} {r.check_out.isoformat()}")
            db.session.commit(); flash("Saída registada.", "success")
    else: abort(404)
    return redirect(url_for("attendance", day=d.isoformat()))


@app.route("/attendance/<int:rid>/edit", methods=["GET", "POST"])
@permission_required("attendance", "w")
def attendance_edit(rid):
    r = db.get_or_404(Attendance, rid)
    if request.method == "POST":
        try:
            r.work_date = date.fromisoformat(request.form["work_date"])
            r.check_in = datetime.fromisoformat(request.form["check_in"]) if request.form.get("check_in") else None
            r.check_out = datetime.fromisoformat(request.form["check_out"]) if request.form.get("check_out") else None
            r.status = request.form["status"]; r.note = request.form.get("note", "")
            audit("ATTENDANCE_UPDATE", f"Registo {r.id} · {r.employee.name}"); db.session.commit()
            flash("Registo actualizado.", "success"); return redirect(url_for("attendance", day=r.work_date.isoformat()))
        except Exception:
            db.session.rollback(); flash("Não foi possível actualizar o registo.", "danger")
    return render_template("attendance_edit.html", record=r)


@app.route("/attendance/<int:rid>/delete", methods=["POST"])
@permission_required("attendance", "d")
def attendance_delete(rid):
    r = db.get_or_404(Attendance, rid); details = f"{r.employee.name} · {r.work_date}"
    db.session.delete(r); audit("ATTENDANCE_DELETE", details); db.session.commit(); flash("Registo de assiduidade eliminado.", "success")
    return redirect(url_for("attendance"))


@app.route("/absences", methods=["GET", "POST"])
@permission_required("absences", "r")
def absences():
    if request.method == "POST":
        if not current_user.can("absences", "w"): abort(403)
        a = Absence(employee_id=int(request.form["employee_id"]), start_date=date.fromisoformat(request.form["start_date"]),
                    end_date=date.fromisoformat(request.form["end_date"]), reason=request.form["reason"].strip())
        if a.end_date < a.start_date:
            flash("A data final não pode ser anterior à data inicial.", "danger")
        else:
            db.session.add(a); audit("ABSENCE_CREATE", a.reason); db.session.commit(); flash("Justificação submetida para aprovação.", "success")
    q = request.args.get("q", "").strip(); status = request.args.get("status", ""); start = parse_date(request.args.get("start")); end = parse_date(request.args.get("end")); dept_id = request.args.get("department_id", type=int)
    query = Absence.query.join(Employee)
    if status: query = query.filter(Absence.status == status)
    if start: query = query.filter(Absence.end_date >= start)
    if end: query = query.filter(Absence.start_date <= end)
    if q: query = query.filter(db.or_(Employee.name.ilike(f"%{q}%"), Employee.code.ilike(f"%{q}%"), Absence.reason.ilike(f"%{q}%")))
    if dept_id: query = query.filter(Employee.department_id == dept_id)
    return render_template("absences.html", absences=query.order_by(Absence.id.desc()).all(), employees=Employee.query.filter_by(status="Ativo").all(), departments=Department.query.filter_by(active=True).all())


@app.route("/absences/<int:aid>/edit", methods=["GET", "POST"])
@permission_required("absences", "w")
def absence_edit(aid):
    a = db.get_or_404(Absence, aid)
    if request.method == "POST":
        try:
            a.employee_id = int(request.form["employee_id"]); a.start_date = date.fromisoformat(request.form["start_date"])
            a.end_date = date.fromisoformat(request.form["end_date"]); a.reason = request.form["reason"].strip()
            if a.end_date < a.start_date: raise ValueError("intervalo inválido")
            audit("ABSENCE_UPDATE", str(a.id)); db.session.commit(); flash("Justificação actualizada.", "success"); return redirect(url_for("absences"))
        except Exception: db.session.rollback(); flash("Dados inválidos para actualizar a justificação.", "danger")
    return render_template("absence_edit.html", absence=a, employees=Employee.query.order_by(Employee.name).all())


@app.route("/absences/<int:aid>/<decision>", methods=["POST"])
@permission_required("absences", "w")
def absence_decide(aid, decision):
    if decision not in ("approve", "reject"): abort(404)
    a = db.get_or_404(Absence, aid); a.status = "Aprovada" if decision == "approve" else "Rejeitada"; a.reviewer_id = current_user.id
    moment = now(); d = resolve_work_date(a.employee, moment); a.reviewed_at = moment; settings = get_settings()
    if decision == "approve" and settings.same_day_justification_late and a.start_date <= d <= a.end_date and work_period_contains(a.employee, moment):
        r = Attendance.query.filter_by(employee_id=a.employee_id, work_date=d).first()
        if not r:
            r = Attendance(employee_id=a.employee_id, work_date=d, status="Atrasado")
            db.session.add(r)
        else:
            r.status = "Atrasado"
        note = "Falta justificada no próprio dia durante o período laboral; estado actualizado para Atrasado."
        r.note = (r.note + " " + note) if r.note else note
        create_late_alert(a.employee, d, "Falta justificada e aprovada no próprio dia durante o período laboral.")
        audit("SAME_DAY_JUSTIFICATION_LATE", f"{a.employee.code}: {d}")
    audit("ABSENCE_" + decision.upper(), str(a.id)); db.session.commit()
    return redirect(url_for("absences"))


@app.route("/absences/<int:aid>/delete", methods=["POST"])
@permission_required("absences", "d")
def absence_delete(aid):
    a = db.get_or_404(Absence, aid); audit("ABSENCE_DELETE", f"{a.employee.name} · {a.start_date}")
    db.session.delete(a); db.session.commit(); flash("Justificação eliminada.", "success"); return redirect(url_for("absences"))


@app.route("/reports")
@permission_required("reports", "r")
def reports():
    start = parse_date(request.args.get("start"), local_today().replace(day=1)); end = parse_date(request.args.get("end"), local_today())
    q = request.args.get("q", "").strip(); dept_id = request.args.get("department_id", type=int); status = request.args.get("status", "")
    query = Attendance.query.join(Employee).filter(Attendance.work_date >= start, Attendance.work_date <= end)
    if q: query = query.filter(db.or_(Employee.name.ilike(f"%{q}%"), Employee.code.ilike(f"%{q}%")))
    if dept_id: query = query.filter(Employee.department_id == dept_id)
    if status: query = query.filter(Attendance.status == status)
    rows = query.order_by(Attendance.work_date.desc()).all()
    return render_template("reports.html", rows=rows, start=start, end=end, departments=Department.query.filter_by(active=True).all(), status_filter=status)


@app.route("/reports.csv")
@permission_required("reports", "r")
def reports_csv():
    start = parse_date(request.args.get("start"), local_today().replace(day=1)); end = parse_date(request.args.get("end"), local_today())
    q = request.args.get("q", "").strip(); dept_id = request.args.get("department_id", type=int); status = request.args.get("status", "")
    query = Attendance.query.join(Employee).filter(Attendance.work_date >= start, Attendance.work_date <= end)
    if q: query = query.filter(db.or_(Employee.name.ilike(f"%{q}%"), Employee.code.ilike(f"%{q}%")))
    if dept_id: query = query.filter(Employee.department_id == dept_id)
    if status: query = query.filter(Attendance.status == status)
    out = io.StringIO(); w = csv.writer(out); w.writerow(["Data", "Código", "Funcionário", "Entrada", "Saída", "Estado", "Horas"])
    for r in query.order_by(Attendance.work_date.desc()).all():
        hours = ((r.check_out - r.check_in).total_seconds() / 3600) if r.check_out and r.check_in else 0
        w.writerow([r.work_date, r.employee.code, r.employee.name, r.check_in or "", r.check_out or "", r.status, round(hours, 2)])
    return Response("\ufeff" + out.getvalue(), mimetype="text/csv", headers={"Content-Disposition": "attachment; filename=relatorio_assiduidade.csv"})


def filtered_attendance_query():
    start = parse_date(request.args.get("start"), local_today().replace(day=1))
    end = parse_date(request.args.get("end"), local_today())
    q = request.args.get("q", "").strip()
    dept_id = request.args.get("department_id", type=int)
    status = request.args.get("status", "")
    query = Attendance.query.join(Employee).filter(Attendance.work_date >= start, Attendance.work_date <= end)
    if q:
        query = query.filter(db.or_(Employee.name.ilike(f"%{q}%"), Employee.code.ilike(f"%{q}%")))
    if dept_id: query = query.filter(Employee.department_id == dept_id)
    if status: query = query.filter(Attendance.status == status)
    return query.order_by(Attendance.work_date.desc(), Employee.name), start, end


@app.route("/reports.xlsx")
@permission_required("reports", "r")
def reports_xlsx():
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill, Alignment
    query, start, end = filtered_attendance_query()
    wb = Workbook(); ws = wb.active; ws.title = "Assiduidade"
    ws.append(["Data", "Código", "Funcionário", "Departamento", "Entrada", "Saída", "Estado", "Horas"])
    for cell in ws[1]:
        cell.font = Font(bold=True, color="FFFFFF"); cell.fill = PatternFill("solid", fgColor="14213D")
    for r in query.all():
        hours = round((r.check_out-r.check_in).total_seconds()/3600, 2) if r.check_out and r.check_in else 0
        ws.append([r.work_date.isoformat(), r.employee.code, r.employee.name, r.employee.department.name if r.employee.department else "",
                   r.check_in.strftime("%H:%M:%S") if r.check_in else "", r.check_out.strftime("%H:%M:%S") if r.check_out else "", r.status, hours])
    ws.freeze_panes = "A2"; ws.auto_filter.ref = ws.dimensions
    for col, width in {"A":14,"B":16,"C":30,"D":24,"E":14,"F":14,"G":20,"H":12}.items(): ws.column_dimensions[col].width = width
    out = io.BytesIO(); wb.save(out); out.seek(0)
    return send_file(out, as_attachment=True, download_name=f"assiduidade_{start}_{end}.xlsx", mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")


def _pdf_literal(value):
    raw = str(value).encode("cp1252", "replace")
    output = []
    for byte in raw:
        if byte in (40, 41, 92):
            output.append("\\\\" + chr(byte))
        elif byte < 32 or byte > 126:
            output.append("\\%03o" % byte)
        else:
            output.append(chr(byte))
    return "".join(output)


def _make_simple_pdf(lines):
    # PDF simples com fonte standard WinAnsi: dispensa dependências C/Pillow no Python Worker.
    wrapped = []
    for line in lines:
        line = str(line)
        while len(line) > 125:
            wrapped.append(line[:125])
            line = line[125:]
        wrapped.append(line)
    page_lines = [wrapped[i:i + 42] for i in range(0, len(wrapped), 42)] or [[]]
    objects = {}
    page_ids = []
    next_id = 4
    for page in page_lines:
        page_id, stream_id = next_id, next_id + 1
        next_id += 2
        page_ids.append(page_id)
        commands = ["BT", "/F1 8 Tf", "28 565 Td"]
        for line in page:
            commands.append("(" + _pdf_literal(line) + ") Tj")
            commands.append("0 -12 Td")
        commands.append("ET")
        stream = ("\n".join(commands)).encode("ascii")
        objects[stream_id] = b"<< /Length " + str(len(stream)).encode("ascii") + b" >>\nstream\n" + stream + b"\nendstream"
        objects[page_id] = (
            f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 842 595] "
            f"/Resources << /Font << /F1 3 0 R >> >> /Contents {stream_id} 0 R >>"
        ).encode("ascii")
    kids = " ".join(f"{pid} 0 R" for pid in page_ids)
    objects[1] = b"<< /Type /Catalog /Pages 2 0 R >>"
    objects[2] = f"<< /Type /Pages /Kids [{kids}] /Count {len(page_ids)} >>".encode("ascii")
    objects[3] = b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>"
    total = max(objects)
    output = bytearray(b"%PDF-1.4\n%\\xe2\\xe3\\xcf\\xd3\n")
    offsets = [0] * (total + 1)
    for object_id in range(1, total + 1):
        offsets[object_id] = len(output)
        output.extend(f"{object_id} 0 obj\n".encode("ascii"))
        output.extend(objects[object_id])
        output.extend(b"\nendobj\n")
    xref_offset = len(output)
    output.extend(f"xref\n0 {total + 1}\n".encode("ascii"))
    output.extend(b"0000000000 65535 f \n")
    for object_id in range(1, total + 1):
        output.extend(f"{offsets[object_id]:010d} 00000 n \n".encode("ascii"))
    output.extend(
        f"trailer\n<< /Size {total + 1} /Root 1 0 R >>\nstartxref\n{xref_offset}\n%%EOF".encode("ascii")
    )
    return bytes(output)


@app.route("/reports.pdf")
@permission_required("reports", "r")
def reports_pdf():
    query, start, end = filtered_attendance_query()
    if CLOUDFLARE_WORKER:
        lines = [
            "RELATORIO DE ASSIDUIDADE - PRESENCA+",
            f"Periodo: {start:%d/%m/%Y} a {end:%d/%m/%Y}",
            "",
            "Data | Codigo | Funcionario | Departamento | Entrada | Saida | Estado | Horas",
            "-" * 120,
        ]
        for r in query.all():
            hours = round((r.check_out-r.check_in).total_seconds()/3600, 2) if r.check_out and r.check_in else 0
            lines.append(" | ".join([
                r.work_date.strftime("%d/%m/%Y"), r.employee.code, r.employee.name,
                r.employee.department.name if r.employee.department else "-",
                r.check_in.strftime("%H:%M") if r.check_in else "-",
                r.check_out.strftime("%H:%M") if r.check_out else "-",
                r.status, str(hours)
            ]))
        out = io.BytesIO(_make_simple_pdf(lines))
        return send_file(out, as_attachment=True, download_name=f"assiduidade_{start}_{end}.pdf", mimetype="application/pdf")

    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4, landscape
    from reportlab.lib.styles import getSampleStyleSheet
    from reportlab.platypus import SimpleDocTemplate, Table, TableStyle, Paragraph, Spacer
    from reportlab.lib.units import mm
    out = io.BytesIO(); doc = SimpleDocTemplate(out, pagesize=landscape(A4), rightMargin=12*mm, leftMargin=12*mm, topMargin=12*mm, bottomMargin=12*mm)
    styles = getSampleStyleSheet(); story = [Paragraph("Relatório de Assiduidade — PRESENÇA+", styles["Title"]), Paragraph(f"Período: {start:%d/%m/%Y} a {end:%d/%m/%Y}", styles["Normal"]), Spacer(1, 6*mm)]
    data = [["Data", "Código", "Funcionário", "Departamento", "Entrada", "Saída", "Estado", "Horas"]]
    for r in query.all():
        hours = round((r.check_out-r.check_in).total_seconds()/3600, 2) if r.check_out and r.check_in else 0
        data.append([r.work_date.strftime("%d/%m/%Y"), r.employee.code, r.employee.name,
                     r.employee.department.name if r.employee.department else "—",
                     r.check_in.strftime("%H:%M") if r.check_in else "—", r.check_out.strftime("%H:%M") if r.check_out else "—", r.status, str(hours)])
    table = Table(data, repeatRows=1, colWidths=[23*mm,22*mm,48*mm,40*mm,20*mm,20*mm,30*mm,15*mm])
    table.setStyle(TableStyle([("BACKGROUND",(0,0),(-1,0),colors.HexColor("#14213d")),("TEXTCOLOR",(0,0),(-1,0),colors.white),("FONTNAME",(0,0),(-1,0),"Helvetica-Bold"),("GRID",(0,0),(-1,-1),0.25,colors.HexColor("#D6DCE5")),("FONTSIZE",(0,0),(-1,-1),8),("VALIGN",(0,0),(-1,-1),"MIDDLE"),("ROWBACKGROUNDS",(0,1),(-1,-1),[colors.white,colors.HexColor("#F4F6FA")])]))
    story.append(table); doc.build(story); out.seek(0)
    return send_file(out, as_attachment=True, download_name=f"assiduidade_{start}_{end}.pdf", mimetype="application/pdf")

@app.route("/audit")
@permission_required("audit", "r")
def audit_log():
    q = request.args.get("q", "").strip(); action = request.args.get("action", "")
    start = parse_date(request.args.get("start")); end = parse_date(request.args.get("end"))
    query = Audit.query.outerjoin(User)
    if q: query = query.filter(db.or_(Audit.details.ilike(f"%{q}%"), Audit.action.ilike(f"%{q}%"), User.name.ilike(f"%{q}%")))
    if action: query = query.filter(Audit.action == action)
    if start: query = query.filter(db.func.date(Audit.created_at) >= start.isoformat())
    if end: query = query.filter(db.func.date(Audit.created_at) <= end.isoformat())
    logs = query.order_by(Audit.created_at.desc()).limit(500).all()
    return render_template("audit.html", logs=logs)


def form_permissions(form):
    modules = [m for m in MODULES if form.get(f"module_{m}") == "on"]
    perms = {}
    for m in MODULES:
        perms[m] = {a: (form.get(f"perm_{m}_{a}") == "on") for a in ("r", "w", "d")}
    perms.setdefault("employees", {})["d"] = False  # funcionários são sempre arquivados, nunca eliminados
    for restricted in ("users", "settings"):
        if restricted in modules: modules.remove(restricted)
        perms[restricted] = {"r": False, "w": False, "d": False}
    return modules, perms


@app.route("/users", methods=["GET", "POST"])
@admin_required
def users():
    if request.method == "POST":
        pw = request.form["password"]
        if not password_is_strong(pw):
            flash("A palavra-passe deve ter pelo menos 12 caracteres, maiúscula, minúscula, número e símbolo.", "danger")
        else:
            modules, perms = form_permissions(request.form)
            role = request.form.get("role", "Utilizador")
            if role not in ("Utilizador", "Operador", "Supervisor"): role = "Utilizador"
            u = User(name=request.form["name"].strip(), email=request.form["email"].strip().lower(),
                     password=generate_password_hash(pw), role=role, modules_access=json.dumps(modules), permissions=json.dumps(perms))
            db.session.add(u); audit("USER_CREATE", u.email)
            try: db.session.commit(); flash("Utilizador criado.", "success")
            except Exception: db.session.rollback(); flash("Não foi possível criar. Verifique se o e-mail já existe.", "danger")
    q = request.args.get("q", "").strip(); role_filter = request.args.get("role", ""); active_filter = request.args.get("active", "")
    query = User.query
    if q: query = query.filter(db.or_(User.name.ilike(f"%{q}%"), User.email.ilike(f"%{q}%")))
    if role_filter: query = query.filter_by(role=role_filter)
    if active_filter in ("0", "1"): query = query.filter_by(active=(active_filter == "1"))
    return render_template("users.html", users=query.order_by(User.name).all())


@app.route("/users/<int:uid>/edit", methods=["GET", "POST"])
@admin_required
def user_edit(uid):
    u = db.get_or_404(User, uid)
    if u.role == "Administrador": abort(403)
    if request.method == "POST":
        u.name = request.form["name"].strip(); u.email = request.form["email"].strip().lower()
        requested_role = request.form.get("role", "Utilizador")
        if request.form.get("password"):
            if not password_is_strong(request.form["password"]): flash("A nova palavra-passe não cumpre os requisitos.", "danger"); return render_template("user_edit.html", user=u)
            u.password = generate_password_hash(request.form["password"]); u.session_token = secrets.token_urlsafe(32)
        u.active = request.form.get("active") == "on"
        modules, perms = form_permissions(request.form); u.modules_access = json.dumps(modules); u.permissions = json.dumps(perms)
        if requested_role == "Administrador":
            if not u.active:
                flash("A conta tem de estar activa para receber a administração.", "danger")
                return render_template("user_edit.html", user=u)
            current_admin = db.session.get(User, current_user.id)
            administrators = User.query.filter_by(role="Administrador").all()
            if len(administrators) != 1 or administrators[0].id != current_admin.id: abort(409)
            try:
                current_admin.role = "Utilizador"
                current_admin.modules_access = json.dumps(DEFAULT_MODULES)
                current_admin.permissions = json.dumps(DEFAULT_PERMISSIONS)
                current_admin.session_token = secrets.token_urlsafe(32)
                ApiToken.query.filter(ApiToken.user_id.in_([current_admin.id, u.id]), ApiToken.revoked_at.is_(None)).update({ApiToken.revoked_at: now()}, synchronize_session=False)
                db.session.flush()  # liberta primeiro a restrição de Administrador único dentro da mesma transacção
                u.role = "Administrador"
                u.modules_access = json.dumps(ALL_MODULES)
                u.permissions = json.dumps({m: {"r": True, "w": True, "d": True} for m in MODULES})
                u.session_token = secrets.token_urlsafe(32)  # força novo login com os privilégios recebidos
                audit("ADMIN_TRANSFER", f"Admin anterior: {current_admin.email}; novo Administrador: {u.email}")
                db.session.commit()
            except Exception:
                db.session.rollback(); flash("A transferência falhou; o Administrador actual foi mantido. Verifique os dados e tente novamente.", "danger")
                return redirect(url_for("users"))
            logout_user(); session.clear(); flash("Administração transferida. A sua conta passou a Utilizador comum; inicie sessão novamente.", "success")
            return redirect(url_for("login"))
        u.role = requested_role if requested_role in ("Utilizador", "Operador", "Supervisor") else "Utilizador"
        u.session_token = secrets.token_urlsafe(32)  # invalida sessões ao alterar conta/permissões
        audit("USER_UPDATE", u.email)
        try: db.session.commit(); flash("Utilizador actualizado.", "success"); return redirect(url_for("users"))
        except Exception: db.session.rollback(); flash("Não foi possível actualizar. Verifique o e-mail.", "danger")
    return render_template("user_edit.html", user=u)


@app.route("/users/<int:uid>/delete", methods=["POST"])
@admin_required
def user_delete(uid):
    u = db.get_or_404(User, uid)
    if u.id == current_user.id or u.role == "Administrador":
        flash("Não pode eliminar a própria conta nem a conta do Administrador actual.", "danger")
        return redirect(url_for("users"))
    for rec in Attendance.query.filter(db.or_(Attendance.operator_in == uid, Attendance.operator_out == uid)).all():
        if rec.operator_in == uid: rec.operator_in = None
        if rec.operator_out == uid: rec.operator_out = None
    for a in Absence.query.filter_by(reviewer_id=uid).all(): a.reviewer_id = None
    Notification.query.filter_by(user_id=uid).delete()
    PushSubscription.query.filter_by(user_id=uid).delete()
    ApiToken.query.filter_by(user_id=uid).delete()
    Audit.query.filter_by(user_id=uid).update({Audit.user_id: None})
    email = u.email; db.session.delete(u); audit("USER_DELETE", email); db.session.commit()
    flash("Utilizador eliminado.", "success"); return redirect(url_for("users"))


@app.route("/settings", methods=["GET", "POST"])
@admin_required
def settings_page():
    s = get_settings()
    if request.method == "POST":
        try:
            old_start, old_end = s.work_start, s.work_end
            new_start = time.fromisoformat(request.form["work_start"]); new_end = time.fromisoformat(request.form["work_end"])
            Employee.query.filter(Employee.start_time == old_start, Employee.end_time == old_end).update({Employee.start_time: new_start, Employee.end_time: new_end}, synchronize_session=False)
            s.work_start = new_start; s.work_end = new_end
            s.tolerance_minutes = max(0, int(request.form["tolerance_minutes"]))
            s.same_day_justification_late = request.form.get("same_day_justification_late") == "on"
            s.push_late_enabled = request.form.get("push_late_enabled") == "on"
            Employee.query.update({Employee.tolerance: s.tolerance_minutes})
            audit("SETTINGS_UPDATE", "Parâmetros de assiduidade actualizados")
            db.session.commit(); flash("Configurações guardadas.", "success")
        except Exception: db.session.rollback(); flash("Verifique os valores introduzidos.", "danger")
    return render_template("settings.html", settings=s)


@app.route("/notifications")
@permission_required("notifications", "r")
def notifications():
    state = request.args.get("state", "unread")
    query = Notification.query.filter_by(user_id=current_user.id)
    if state == "unread": query = query.filter_by(read_at=None)
    elif state == "read": query = query.filter(Notification.read_at.isnot(None))
    start = parse_date(request.args.get("start")); end = parse_date(request.args.get("end")); q = request.args.get("q", "").strip(); category = request.args.get("category", "")
    if start: query = query.filter(db.func.date(Notification.created_at) >= start.isoformat())
    if end: query = query.filter(db.func.date(Notification.created_at) <= end.isoformat())
    if q: query = query.filter(db.or_(Notification.title.ilike(f"%{q}%"), Notification.message.ilike(f"%{q}%")))
    if category: query = query.filter_by(category=category)
    return render_template("notifications.html", notifications=query.order_by(Notification.created_at.desc()).limit(300).all(), state=state)


@app.route("/notifications/<int:nid>/read", methods=["POST"])
@permission_required("notifications", "w")
def notification_read(nid):
    n = db.get_or_404(Notification, nid)
    if n.user_id != current_user.id: abort(403)
    n.read_at = now(); db.session.commit(); return redirect(url_for("notifications"))


@app.route("/notifications/read-all", methods=["POST"])
@permission_required("notifications", "w")
def notifications_read_all():
    Notification.query.filter_by(user_id=current_user.id, read_at=None).update({Notification.read_at: now()})
    db.session.commit(); return redirect(url_for("notifications"))


@app.route("/push/subscribe", methods=["POST"])
@login_required
def push_subscribe():
    body = request.get_json(silent=True) or {}; endpoint = body.get("endpoint"); keys = body.get("keys") or {}
    if not endpoint or not keys.get("p256dh") or not keys.get("auth"):
        return jsonify(ok=False, error="Subscrição inválida."), 400
    sub = PushSubscription.query.filter_by(endpoint=endpoint).first()
    if sub is None: sub = PushSubscription(endpoint=endpoint, user_id=current_user.id, p256dh=keys["p256dh"], auth=keys["auth"]); db.session.add(sub)
    else: sub.user_id = current_user.id; sub.p256dh = keys["p256dh"]; sub.auth = keys["auth"]
    db.session.commit(); return jsonify(ok=True)


@app.route("/push/unsubscribe", methods=["POST"])
@login_required
def push_unsubscribe():
    body = request.get_json(silent=True) or {}; endpoint = body.get("endpoint")
    if endpoint: PushSubscription.query.filter_by(endpoint=endpoint, user_id=current_user.id).delete(); db.session.commit()
    return jsonify(ok=True)


@app.route("/service-worker.js")
def service_worker():
    return Response("""self.addEventListener('push', event => { let data = {}; try { data = event.data.json(); } catch(e) { data = {title:'PRESENÇA+', body:event.data ? event.data.text() : 'Nova notificação'}; } event.waitUntil(self.registration.showNotification(data.title || 'PRESENÇA+', {body:data.body || '', icon:'/static/icon.svg', data:{url:data.url || '/'}})); }); self.addEventListener('notificationclick', event => { event.notification.close(); event.waitUntil(clients.openWindow(event.notification.data.url || '/')); });""", mimetype="application/javascript", headers={"Service-Worker-Allowed": "/"})


@app.route("/shifts", methods=["GET", "POST"])
@permission_required("shifts", "r")
def shifts():
    if request.method == "POST":
        if not current_user.can("shifts", "w"): abort(403)
        try:
            start_time = time.fromisoformat(request.form["start_time"]); end_time = time.fromisoformat(request.form["end_time"])
            if start_time == end_time: raise ValueError("o início e o fim não podem ser iguais")
            item = Shift(name=request.form["name"].strip(), start_time=start_time,
                         end_time=end_time, break_minutes=max(0, int(request.form.get("break_minutes", 0))))
            db.session.add(item); audit("SHIFT_CREATE", item.name); db.session.commit(); flash("Turno criado.", "success")
        except Exception:
            db.session.rollback(); flash("Não foi possível criar o turno. Verifique o nome e os horários.", "danger")
    q = request.args.get("q", "").strip(); active = request.args.get("active", "1")
    query = Shift.query
    if q: query = query.filter(Shift.name.ilike(f"%{q}%"))
    if active in ("0", "1"): query = query.filter_by(active=(active == "1"))
    aq = request.args.get("assignment_q", "").strip(); aid = request.args.get("assignment_shift", type=int)
    assignment_query = ShiftAssignment.query.join(Employee).join(Shift)
    if aq: assignment_query = assignment_query.filter(db.or_(Employee.name.ilike(f"%{aq}%"), Employee.code.ilike(f"%{aq}%")))
    if aid: assignment_query = assignment_query.filter(ShiftAssignment.shift_id == aid)
    return render_template("shifts.html", shifts=query.order_by(Shift.name).all(), employees=Employee.query.filter_by(status="Ativo").order_by(Employee.name).all(), assignments=assignment_query.order_by(ShiftAssignment.start_date.desc()).limit(300).all(), active_filter=active)


@app.route("/shifts/<int:sid>/edit", methods=["GET", "POST"])
@permission_required("shifts", "w")
def shift_edit(sid):
    item = db.get_or_404(Shift, sid)
    if request.method == "POST":
        try:
            item.name = request.form["name"].strip(); item.start_time = time.fromisoformat(request.form["start_time"])
            item.end_time = time.fromisoformat(request.form["end_time"])
            if item.start_time == item.end_time: raise ValueError("o início e o fim não podem ser iguais")
            item.break_minutes = max(0, int(request.form.get("break_minutes", 0)))
            audit("SHIFT_UPDATE", item.name); db.session.commit(); flash("Turno actualizado.", "success"); return redirect(url_for("shifts"))
        except Exception:
            db.session.rollback(); flash("Dados inválidos ou nome já utilizado.", "danger")
    return render_template("shift_edit.html", shift=item)


@app.route("/shifts/<int:sid>/status", methods=["POST"])
@permission_required("shifts", "w")
def shift_status(sid):
    item = db.get_or_404(Shift, sid); item.active = not item.active
    audit("SHIFT_STATUS", f"{item.name}: {item.active}"); db.session.commit(); return redirect(url_for("shifts", active="1" if item.active else "0"))


@app.route("/shifts/<int:sid>/delete", methods=["POST"])
@permission_required("shifts", "d")
def shift_delete(sid):
    item = db.get_or_404(Shift, sid)
    if ShiftAssignment.query.filter_by(shift_id=sid).first():
        flash("Este turno tem atribuições. Desactive-o ou remova as atribuições primeiro.", "danger")
    else:
        name=item.name; db.session.delete(item); audit("SHIFT_DELETE", name); db.session.commit(); flash("Turno eliminado.", "success")
    return redirect(url_for("shifts"))


@app.route("/shifts/assign", methods=["POST"])
@permission_required("shifts", "w")
def shift_assign():
    try:
        weekdays = sorted(set(int(x) for x in request.form.getlist("weekdays") if x.isdigit() and 0 <= int(x) <= 6))
        assignment = ShiftAssignment(employee_id=int(request.form["employee_id"]), shift_id=int(request.form["shift_id"]),
            start_date=date.fromisoformat(request.form["start_date"]), end_date=parse_date(request.form.get("end_date")),
            weekdays=",".join(map(str, weekdays)) if weekdays else "0,1,2,3,4,5,6")
        if assignment.end_date and assignment.end_date < assignment.start_date: raise ValueError("intervalo inválido")
        shift = db.get_or_404(Shift, assignment.shift_id)
        if not shift.active: raise ValueError("não pode atribuir um turno inactivo")
        existing = ShiftAssignment.query.filter_by(employee_id=assignment.employee_id).all()
        new_days = set(weekdays or range(7))
        for previous in existing:
            date_overlap = previous.start_date <= (assignment.end_date or date.max) and (previous.end_date or date.max) >= assignment.start_date
            previous_days = {int(x) for x in (previous.weekdays or "0,1,2,3,4,5,6").split(",") if x.isdigit()}
            if date_overlap and new_days.intersection(previous_days):
                raise ValueError("já existe uma atribuição que se cruza neste período e nos mesmos dias")
        db.session.add(assignment); audit("SHIFT_ASSIGN", f"employee={assignment.employee_id}; shift={assignment.shift_id}"); db.session.commit(); flash("Turno atribuído.", "success")
    except Exception:
        db.session.rollback(); flash("Não foi possível atribuir o turno. Verifique os dados.", "danger")
    return redirect(url_for("shifts"))


@app.route("/shifts/assignment/<int:aid>/delete", methods=["POST"])
@permission_required("shifts", "d")
def shift_assignment_delete(aid):
    item=db.get_or_404(ShiftAssignment, aid); db.session.delete(item); audit("SHIFT_ASSIGNMENT_DELETE", str(aid)); db.session.commit(); return redirect(url_for("shifts"))


@app.route("/calendar")
@permission_required("calendar", "r")
def calendar_view():
    year=request.args.get("year", type=int) or local_today().year; month=request.args.get("month", type=int) or local_today().month
    if month < 1 or month > 12: month=local_today().month
    if year < 2000 or year > 2100: year=local_today().year
    first=date(year, month, 1); last=date(year, month, pycalendar.monthrange(year,month)[1])
    q=request.args.get("q", "").strip(); dept_id=request.args.get("department_id", type=int)
    empq=Employee.query
    if q: empq=empq.filter(db.or_(Employee.name.ilike(f"%{q}%"), Employee.code.ilike(f"%{q}%")))
    if dept_id: empq=empq.filter_by(department_id=dept_id)
    employee_ids=[e.id for e in empq.all()]
    attendances=Attendance.query.filter(Attendance.work_date>=first, Attendance.work_date<=last, Attendance.employee_id.in_(employee_ids)).all() if employee_ids else []
    absences_list=Absence.query.filter(Absence.start_date<=last, Absence.end_date>=first, Absence.employee_id.in_(employee_ids)).all() if employee_ids else []
    days={}
    for a in attendances: days.setdefault(a.work_date.isoformat(), []).append({"kind":"attendance", "label":f"{a.employee.name}: {a.status}"})
    for a in absences_list:
        d=max(first,a.start_date)
        while d<=min(last,a.end_date):
            days.setdefault(d.isoformat(), []).append({"kind":"absence", "label":f"{a.employee.name}: {a.status}"}); d+=timedelta(days=1)
    weeks=pycalendar.Calendar(firstweekday=0).monthdatescalendar(year,month)
    month_names = ["", "Janeiro", "Fevereiro", "Março", "Abril", "Maio", "Junho", "Julho", "Agosto", "Setembro", "Outubro", "Novembro", "Dezembro"]
    return render_template("calendar.html", year=year, month=month, month_name=month_names[month], weeks=weeks, events=days, departments=Department.query.filter_by(active=True).all())


def api_token_required(fn):
    @wraps(fn)
    def wrapped(*args, **kwargs):
        header=request.headers.get("Authorization", "")
        if not header.startswith("Bearer "): return jsonify(error="Token Bearer em falta."), 401
        raw=header[7:].strip(); digest=hashlib.sha256(raw.encode()).hexdigest()
        token=ApiToken.query.filter_by(token_hash=digest, revoked_at=None).first()
        if not token or not token.user.active: return jsonify(error="Token inválido ou revogado."), 401
        if not token.user.can("api", "r"): return jsonify(error="Acesso à API não autorizado para este utilizador."), 403
        token.last_used_at=now(); db.session.commit(); g.api_user=token.user
        return fn(*args, **kwargs)
    return wrapped


@app.route("/api-token", methods=["GET", "POST"])
@permission_required("api", "r")
def api_token_page():
    if request.method == "POST":
        if not current_user.can("api", "w"): abort(403)
        name=request.form.get("name", "Aplicação móvel").strip()[:100] or "Aplicação móvel"
        raw=secrets.token_urlsafe(48); token=ApiToken(user_id=current_user.id, name=name, token_hash=hashlib.sha256(raw.encode()).hexdigest())
        db.session.add(token); audit("API_TOKEN_CREATE", name); db.session.commit()
        flash("Copie o token agora; por segurança ele não será apresentado novamente: " + raw, "success")
        return redirect(url_for("api_token_page"))
    q=request.args.get("q", "").strip(); state=request.args.get("state", "all")
    query=ApiToken.query.filter_by(user_id=current_user.id)
    if q: query=query.filter(ApiToken.name.ilike(f"%{q}%"))
    if state == "active": query=query.filter(ApiToken.revoked_at.is_(None))
    elif state == "revoked": query=query.filter(ApiToken.revoked_at.isnot(None))
    tokens=query.order_by(ApiToken.created_at.desc()).all()
    return render_template("api_token.html", tokens=tokens, state=state)


@app.route("/api-token/<int:tid>/revoke", methods=["POST"])
@permission_required("api", "w")
def api_token_revoke(tid):
    token=db.get_or_404(ApiToken, tid)
    if token.user_id != current_user.id and current_user.role != "Administrador": abort(403)
    token.revoked_at=now(); audit("API_TOKEN_REVOKE", token.name); db.session.commit(); return redirect(url_for("api_token_page"))


@app.route("/api/v1/me")
@api_token_required
def api_me():
    u=g.api_user
    return jsonify(id=u.id, name=u.name, email=u.email, role=u.role, modules=u.module_list(), permissions=u.permission_map())


@app.route("/api/v1/employees")
@api_token_required
def api_employees():
    u=g.api_user
    if not u.can("employees", "r"): return jsonify(error="Sem permissão."), 403
    query=Employee.query.filter_by(status="Ativo")
    q=request.args.get("q", "").strip(); dept_id=request.args.get("department_id", type=int)
    if q: query=query.filter(db.or_(Employee.name.ilike(f"%{q}%"), Employee.code.ilike(f"%{q}%")))
    if dept_id: query=query.filter_by(department_id=dept_id)
    return jsonify(items=[{"id":e.id,"code":e.code,"name":e.name,"department":e.department.name if e.department else None,"position":e.position} for e in query.order_by(Employee.name).limit(500).all()])


@app.route("/api/v1/attendance")
@api_token_required
def api_attendance():
    u=g.api_user
    if not u.can("attendance", "r"): return jsonify(error="Sem permissão."), 403
    day=parse_date(request.args.get("day"), local_today())
    query=Attendance.query.join(Employee).filter(Attendance.work_date==day)
    q=request.args.get("q", "").strip()
    if q: query=query.filter(db.or_(Employee.name.ilike(f"%{q}%"), Employee.code.ilike(f"%{q}%")))
    return jsonify(items=[{"id":r.id,"employee_id":r.employee_id,"employee":r.employee.name,"date":r.work_date.isoformat(),"check_in":r.check_in.isoformat() if r.check_in else None,"check_out":r.check_out.isoformat() if r.check_out else None,"status":r.status} for r in query.all()])


@app.route("/api/v1/attendance/<int:eid>/check-in", methods=["POST"])
@csrf.exempt
@api_token_required
def api_check_in(eid):
    u=g.api_user
    if not u.can("attendance", "w"): return jsonify(error="Sem permissão de escrita."), 403
    e=db.get_or_404(Employee,eid)
    if e.status != "Ativo": return jsonify(error="Funcionário arquivado."), 409
    moment=now(); d=resolve_work_date(e,moment); r=Attendance.query.filter_by(employee_id=e.id,work_date=d).first()
    if r and r.check_in: return jsonify(error="Entrada já registada."), 409
    if not r: r=Attendance(employee_id=e.id,work_date=d); db.session.add(r)
    settings=get_settings(); start,_=employee_schedule(e,d); threshold=datetime.combine(d,start)+timedelta(minutes=max(0,settings.tolerance_minutes))
    approved_absence=Absence.query.filter_by(employee_id=e.id,status="Aprovada").filter(Absence.start_date<=d,Absence.end_date>=d).first()
    justified_today=bool(settings.same_day_justification_late and approved_absence and approved_absence.reviewed_at
                         and approved_absence.reviewed_at.date() in (d,local_today()) and work_period_contains(e,approved_absence.reviewed_at))
    r.check_in=moment; r.operator_in=u.id; r.status="Atrasado" if (moment>threshold or justified_today) else "Pontual"
    if r.status=="Atrasado": create_late_alert(e,d,f"Entrada via API às {moment:%H:%M}; limite {threshold:%H:%M}.")
    audit("API_CHECK_IN", f"{e.code} via API"); db.session.commit()
    return jsonify(ok=True, date=d.isoformat(), status=r.status, check_in=moment.isoformat()), 201


@app.route("/api/v1/attendance/<int:eid>/check-out", methods=["POST"])
@csrf.exempt
@api_token_required
def api_check_out(eid):
    u=g.api_user
    if not u.can("attendance", "w"): return jsonify(error="Sem permissão de escrita."), 403
    e=db.get_or_404(Employee,eid)
    if e.status != "Ativo": return jsonify(error="Funcionário arquivado."), 409
    moment=now(); d=resolve_work_date(e,moment)
    r=Attendance.query.filter_by(employee_id=e.id,work_date=d).first()
    if not r or not r.check_in: return jsonify(error="Não existe entrada registada."), 404
    if r.check_out: return jsonify(error="Saída já registada."), 409
    r.check_out=moment; r.operator_out=u.id; audit("API_CHECK_OUT", f"{e.code} via API"); db.session.commit()
    return jsonify(ok=True, check_out=moment.isoformat())


def _cloudflare_backup_models():
    return [User, Department, Employee, Attendance, Absence, Audit, AttendanceSettings,
            Notification, PushSubscription, LateAlert, Shift, ShiftAssignment, ApiToken]


def _backup_value(value):
    if isinstance(value, (datetime, date, time)):
        return value.isoformat()
    if isinstance(value, bytes):
        import base64
        return {"__base64__": base64.b64encode(value).decode("ascii")}
    return value


def _js_to_python(value):
    if hasattr(value, "to_py"):
        return value.to_py()
    return value


def backup_directory():
    configured = (os.getenv("BACKUP_DIR") or os.path.join(app.instance_path, "backups")).strip()
    path = Path(configured).expanduser()
    if not path.is_absolute():
        path = Path(app.root_path) / path
    path.mkdir(parents=True, exist_ok=True)
    return str(path)


def create_backup():
    """Cria backup nativo: JSON no R2 quando corre no Worker, SQLite no modo local."""
    with app.app_context():
        if CLOUDFLARE_WORKER:
            from pyodide.ffi import run_sync
            from cloudflare.d1_runtime import get_worker_env
            env = get_worker_env()
            if env is None or not getattr(env, "BACKUPS", None):
                raise RuntimeError("O binding R2 BACKUPS não está disponível.")
            tables = {}
            for model in _cloudflare_backup_models():
                records = []
                for item in model.query.all():
                    records.append({
                        column.name: _backup_value(getattr(item, column.name))
                        for column in model.__table__.columns
                    })
                tables[model.__tablename__] = records
            payload = json.dumps({
                "format": "PRESENCA_PLUS_D1_BACKUP",
                "version": 1,
                "created_at": now().isoformat(),
                "tables": tables,
            }, ensure_ascii=False, separators=(",", ":"))
            filename = f"assiduidade_{now():%Y%m%d_%H%M%S}.json"
            run_sync(env.BACKUPS.put(filename, payload))
            return filename

        if db.engine.dialect.name != "sqlite":
            raise RuntimeError("O backup local suporta exclusivamente SQLite.")
        database = db.engine.url.database
        if not database or database == ":memory:":
            raise RuntimeError("Base SQLite em memória não pode ser arquivada por este módulo.")
        source = db.engine.raw_connection()
        filename = f"assiduidade_{now():%Y%m%d_%H%M%S}.db"
        target_path = os.path.join(backup_directory(), filename)
        try:
            with sqlite3.connect(target_path) as target:
                source.driver_connection.backup(target)
        finally:
            source.close()
        retention = max(1, int(os.getenv("BACKUP_RETENTION_DAYS", "30")))
        cutoff = datetime.now().timestamp() - retention * 86400
        for item in os.scandir(backup_directory()):
            if item.is_file() and item.name.startswith("assiduidade_") and item.name.endswith(".db") and item.stat().st_mtime < cutoff:
                try:
                    os.remove(item.path)
                except OSError:
                    app.logger.exception("Não foi possível remover backup expirado")
        return target_path


@app.route("/backups", methods=["GET", "POST"])
@permission_required("backups", "r")
def backups():
    if request.method == "POST":
        if not current_user.can("backups", "w"):
            abort(403)
        try:
            filename = create_backup()
            audit("BACKUP_CREATE", os.path.basename(filename))
            db.session.commit()
            flash("Backup criado: " + os.path.basename(filename), "success")
        except Exception as exc:
            db.session.rollback()
            flash("Falha ao criar backup: " + str(exc), "danger")
    q = request.args.get("q", "").strip()
    files = []
    if CLOUDFLARE_WORKER:
        from pyodide.ffi import run_sync
        from cloudflare.d1_runtime import get_worker_env
        result = _js_to_python(run_sync(get_worker_env().BACKUPS.list()))
        objects = result.get("objects", []) if isinstance(result, dict) else getattr(result, "objects", [])
        objects = _js_to_python(objects) or []
        for item in objects:
            item = _js_to_python(item)
            if not isinstance(item, dict):
                item = {"key": getattr(item, "key", ""), "size": getattr(item, "size", 0), "uploaded": getattr(item, "uploaded", "")}
            name = str(item.get("key", ""))
            if name.startswith("assiduidade_") and name.endswith(".json") and (not q or q.lower() in name.lower()):
                files.append({"name": name, "size": int(item.get("size", 0) or 0), "modified": str(item.get("uploaded", ""))})
    else:
        for item in os.scandir(backup_directory()):
            if item.is_file() and item.name.endswith(".db") and (not q or q.lower() in item.name.lower()):
                files.append({"name": item.name, "size": item.stat().st_size, "modified": datetime.fromtimestamp(item.stat().st_mtime)})
        files.sort(key=lambda x: x["modified"], reverse=True)
    return render_template("backups.html", backups=files)


@app.route("/backups/<path:filename>/download")
@permission_required("backups", "r")
def backup_download(filename):
    safe = os.path.basename(filename)
    if safe != filename or not safe.startswith("assiduidade_"):
        abort(404)
    if CLOUDFLARE_WORKER:
        if not safe.endswith(".json"):
            abort(404)
        from pyodide.ffi import run_sync
        from cloudflare.d1_runtime import get_worker_env
        obj = run_sync(get_worker_env().BACKUPS.get(safe))
        if obj is None:
            abort(404)
        data = str(run_sync(obj.text()))
        return Response(data, mimetype="application/json", headers={"Content-Disposition": f'attachment; filename="{safe}"', "Cache-Control": "private, no-store"})
    if not safe.endswith(".db"):
        abort(404)
    path = os.path.join(backup_directory(), safe)
    if not os.path.isfile(path):
        abort(404)
    return send_file(path, as_attachment=True, download_name=safe)


@app.route("/backups/<path:filename>/delete", methods=["POST"])
@permission_required("backups", "d")
def backup_delete(filename):
    safe = os.path.basename(filename)
    if safe != filename or not safe.startswith("assiduidade_"):
        abort(404)
    if CLOUDFLARE_WORKER:
        if not safe.endswith(".json"):
            abort(404)
        from pyodide.ffi import run_sync
        from cloudflare.d1_runtime import get_worker_env
        run_sync(get_worker_env().BACKUPS.delete(safe))
        audit("BACKUP_DELETE", safe)
        db.session.commit()
        return redirect(url_for("backups"))
    if not safe.endswith(".db"):
        abort(404)
    path = os.path.join(backup_directory(), safe)
    if os.path.isfile(path):
        os.remove(path)
        audit("BACKUP_DELETE", safe)
        db.session.commit()
    return redirect(url_for("backups"))

def migrate_sqlite():
    """Aplica migrações incrementais exclusivamente na base SQLite local."""
    dialect = db.engine.dialect.name
    if dialect != "sqlite":
        raise RuntimeError("PRESENÇA+ foi configurado para utilizar exclusivamente SQLite local.")
    inspector = inspect(db.engine)
    added_modules_access = False
    if "user" in inspector.get_table_names():
        cols = {c["name"] for c in inspector.get_columns("user")}
        table = '"user"'
        random_token = "lower(hex(randomblob(16)))"
        boolean_default = "1"
        with db.engine.begin() as conn:
            if "modules_access" not in cols:
                conn.execute(text(f"ALTER TABLE {table} ADD COLUMN modules_access TEXT NOT NULL DEFAULT '[]'"))
                added_modules_access = True
            if "permissions" not in cols:
                conn.execute(text(f"ALTER TABLE {table} ADD COLUMN permissions TEXT NOT NULL DEFAULT '{{}}'"))
            if "session_token" not in cols:
                conn.execute(text(f"ALTER TABLE {table} ADD COLUMN session_token VARCHAR(100)"))
            conn.execute(text(f"UPDATE {table} SET session_token = {random_token} WHERE session_token IS NULL OR session_token = ''"))
    if "absence" in inspector.get_table_names():
        cols = {c["name"] for c in inspector.get_columns("absence")}
        if "reviewed_at" not in cols:
            with db.engine.begin() as conn:
                conn.execute(text("ALTER TABLE absence ADD COLUMN reviewed_at DATETIME"))
    if "department" in inspector.get_table_names():
        cols = {c["name"] for c in inspector.get_columns("department")}
        if "active" not in cols:
            with db.engine.begin() as conn:
                conn.execute(text("ALTER TABLE department ADD COLUMN active BOOLEAN NOT NULL DEFAULT " + boolean_default))
    # Corrige qualquer legado inconsistente antes de aplicar a restrição de Administrador único.
    admins = User.query.filter_by(role="Administrador").order_by(User.id.asc()).all()
    if len(admins) > 1:
        for u in admins[1:]:
            u.role = "Utilizador"
        db.session.commit()
    if added_modules_access:
        for u in User.query.all():
            u.modules_access = json.dumps(ALL_MODULES if u.role == "Administrador" else DEFAULT_MODULES)
        db.session.commit()
    with db.engine.begin() as conn:
        conn.execute(text("CREATE UNIQUE INDEX IF NOT EXISTS uq_single_administrator ON \"user\"(role) WHERE role = 'Administrador'"))


def initialize_local_database():
    with app.app_context():
        db.create_all()
        migrate_sqlite()
        get_settings()
        # Converte utilizadores antigos para permissões explícitas por utilizador.
        for u in User.query.all():
            if not u.modules_access:
                u.modules_access = json.dumps(ALL_MODULES if u.role == "Administrador" else DEFAULT_MODULES)
            if not u.permissions or u.permissions == "{}":
                u.permissions = json.dumps({m: {"r": True, "w": True, "d": True} for m in ALL_MODULES} if u.role == "Administrador" else DEFAULT_PERMISSIONS)
            if not u.session_token:
                u.session_token = secrets.token_urlsafe(32)
        db.session.commit()


def initialize_cloudflare_database():
    """Cria o esquema inicial no D1 persistente; executado uma vez pelo Worker."""
    with app.app_context():
        db.create_all()
        db.session.execute(text('CREATE UNIQUE INDEX IF NOT EXISTS "uq_single_administrator" ON "user"(role) WHERE role = \'Administrador\''))
        get_settings()
        for u in User.query.all():
            if not u.modules_access:
                u.modules_access = json.dumps(ALL_MODULES if u.role == "Administrador" else DEFAULT_MODULES)
            if not u.permissions or u.permissions == "{}":
                u.permissions = json.dumps({m: {"r": True, "w": True, "d": True} for m in MODULES} if u.role == "Administrador" else DEFAULT_PERMISSIONS)
            if not u.session_token:
                u.session_token = secrets.token_urlsafe(32)
        db.session.commit()


if not CLOUDFLARE_WORKER:
    initialize_local_database()

# No Worker não existe processo persistente; os atrasos e backups são executados por Cron Triggers.
if not CLOUDFLARE_WORKER and os.getenv("ENABLE_LATE_SCHEDULER", "1") == "1":
    try:
        from apscheduler.schedulers.background import BackgroundScheduler
        scheduler = BackgroundScheduler(timezone=str(APP_TZ))
        if not (app.debug and os.getenv("WERKZEUG_RUN_MAIN") != "true"):
            scheduler.add_job(check_late_employees, "interval", minutes=1, id="late-check", replace_existing=True, max_instances=1)
            if os.getenv("ENABLE_BACKUP_SCHEDULER", "0") == "1":
                try:
                    backup_hour, backup_minute = [int(x) for x in os.getenv("BACKUP_TIME", "02:00").split(":", 1)]
                    scheduler.add_job(create_backup, "cron", hour=backup_hour, minute=backup_minute, id="daily-backup", replace_existing=True, max_instances=1)
                except Exception:
                    app.logger.exception("Configuração de backup automático inválida")
            scheduler.start()
    except ImportError:
        app.logger.warning("APScheduler não instalado; verificação automática de atrasos indisponível.")


if __name__ == "__main__":
    app.run(debug=os.getenv("FLASK_DEBUG", "0") == "1")
