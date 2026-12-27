"""Vitória Nail Design: site, API de agendamento e painel administrativo."""
import hashlib
import hmac
import io
import logging
import os
import secrets
import time
import unicodedata
from datetime import datetime, timedelta
from functools import wraps
from pathlib import Path


def load_env(path=Path(__file__).with_name(".env")):
    if path.exists():
        for line in path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                os.environ.setdefault(k.strip(), v.strip().strip('"'))


load_env()

from flask import Flask, Response, abort, jsonify, render_template, request, session  # noqa: E402
from PIL import Image, ImageOps  # noqa: E402
from werkzeug.middleware.proxy_fix import ProxyFix  # noqa: E402
from werkzeug.security import check_password_hash, generate_password_hash  # noqa: E402

import db  # noqa: E402
import scheduling as sch  # noqa: E402
import seed  # noqa: E402
import whatsapp as wa  # noqa: E402

logging.basicConfig(level=logging.INFO)

PRODUCTION = bool(os.environ.get("RENDER")) or os.environ.get("APP_ENV") == "production"
SECRET = os.environ.get("SECRET_KEY", "")
PASSWORD = os.environ.get("ADMIN_PASSWORD", "")
if PRODUCTION:
    if len(SECRET) < 32:
        raise RuntimeError("Defina SECRET_KEY com pelo menos 32 caracteres.")
    if len(PASSWORD) < 10:
        raise RuntimeError("Defina ADMIN_PASSWORD com pelo menos 10 caracteres.")
    if not db.IS_PG:
        raise RuntimeError("Em produção, configure DATABASE_URL (PostgreSQL).")
SECRET = SECRET or secrets.token_hex(32)

app = Flask(__name__)
app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1)
app.config.update(
    SECRET_KEY=SECRET, MAX_CONTENT_LENGTH=8 * 1024 * 1024,
    SESSION_COOKIE_HTTPONLY=True, SESSION_COOKIE_SAMESITE="Strict", SESSION_COOKIE_SECURE=PRODUCTION,
    PERMANENT_SESSION_LIFETIME=timedelta(hours=12),
)

with db.tx(lock=True) as q_:
    db.init_schema(q_)
    seed.run(q_)

STATUS_LABEL = {"pendente": "Pendente", "aguardando": "Aguardando confirmação",
                "confirmado": "Confirmado", "cancelado": "Cancelado", "concluido": "Concluído"}


class ApiError(Exception):
    def __init__(self, message, status=400):
        super().__init__(message)
        self.status = status


@app.errorhandler(ApiError)
def api_error(e):
    return jsonify(error=str(e)), e.status


@app.errorhandler(413)
def too_large(_):
    return jsonify(error="Imagem muito grande (máximo 8 MB)."), 413


@app.after_request
def headers(resp):
    resp.headers["X-Content-Type-Options"] = "nosniff"
    resp.headers["X-Frame-Options"] = "DENY"
    resp.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    resp.headers["Content-Security-Policy"] = (
        "default-src 'self'; img-src 'self' data: blob:; style-src 'self'; script-src 'self'; "
        "frame-ancestors 'none'; base-uri 'none'; form-action 'self'")
    if PRODUCTION:
        resp.headers["Strict-Transport-Security"] = "max-age=31536000"
    if request.path.startswith("/api/"):
        resp.headers["Cache-Control"] = "no-store"
    return resp


# ---------- utilidades ----------

def body():
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        raise ApiError("Dados inválidos.")
    return data


def text(data, key, maximum=200, required=False, label=None):
    value = str(data.get(key) or "").strip()
    if required and not value:
        raise ApiError(f"Preencha o campo {label or key}.")
    if len(value) > maximum:
        raise ApiError(f"O campo {label or key} é longo demais.")
    return value


def integer(data, key, low, high, label):
    try:
        value = int(data.get(key))
    except (TypeError, ValueError):
        raise ApiError(f"Valor inválido: {label}.")
    if not low <= value <= high:
        raise ApiError(f"{label} deve ficar entre {low} e {high}.")
    return value


def valid_date(value):
    try:
        return sch.parse_date(value).isoformat()
    except ValueError:
        raise ApiError("Data inválida.")


def valid_time(value):
    try:
        return sch.to_min(value)
    except ValueError:
        raise ApiError("Horário inválido.")


def phone_digits(value):
    digits = "".join(c for c in str(value or "") if c.isdigit())
    if len(digits) in (12, 13) and digits.startswith("55"):
        digits = digits[2:]
    if len(digits) not in (10, 11):
        raise ApiError("Informe o WhatsApp com DDD, por exemplo (11) 91234-5678.")
    return digits


def rate_limit(key, maximum, seconds):
    key = f"{key}:{request.remote_addr}"
    cutoff = time.time() - seconds
    with db.tx(lock=True) as q:
        q("DELETE FROM attempts WHERE at < %s", (time.time() - 86400,))
        n = q("SELECT COUNT(*) AS n FROM attempts WHERE key=%s AND at > %s", (key, cutoff))[0]["n"]
        if n >= maximum:
            raise ApiError("Muitas tentativas. Aguarde alguns minutos e tente novamente.", 429)
        q("INSERT INTO attempts (key, at) VALUES (%s,%s)", (key, time.time()))


def config(q):
    cfg = dict(seed.DEFAULTS)
    cfg.update({r["key"]: r["value"] for r in q("SELECT key, value FROM settings")})
    return cfg


def fdate(day):
    return sch.parse_date(day).strftime("%d/%m/%Y")


def when(a):
    return f"{fdate(a['date'])} às {sch.hhmm(a['start_min'])}"


def place(a):
    return "Domicílio" if a["location"] == "domicilio" else "Estabelecimento"


def notify(q, kind, title, text_, appointment_id):
    q("INSERT INTO notifications (kind, title, body, appointment_id, created_at) VALUES (%s,%s,%s,%s,%s)",
      (kind, title, text_, appointment_id, sch.now().isoformat()))


def log_history(q, appointment_id, actor, action):
    q("INSERT INTO history (appointment_id, at, actor, action) VALUES (%s,%s,%s,%s)",
      (appointment_id, sch.now().isoformat(), actor, action))


def to_pro(q, cfg, a, template, params):
    phone = "".join(c for c in (os.environ.get("PROFESSIONAL_WHATSAPP") or cfg["whatsapp"]) if c.isdigit())
    return wa.queue(q, a["id"], "profissional", phone, template, params)


def to_client(q, a, template, params=(), code=None):
    return wa.queue(q, a["id"], "cliente", a["phone"], template, params, code)


def get_appt(q, appointment_id):
    rows = q("SELECT * FROM appointments WHERE id=%s", (appointment_id,))
    if not rows:
        raise ApiError("Agendamento não encontrado.", 404)
    return rows[0]


def set_status(q, a, status, actor, note=""):
    q("UPDATE appointments SET status=%s, updated_at=%s WHERE id=%s",
      (status, sch.now().isoformat(), a["id"]))
    log_history(q, a["id"], actor, f"Status: {STATUS_LABEL[status]}" + (f" ({note})" if note else ""))
    a["status"] = status


# ---------- códigos ----------

def code_hash(code):
    return hmac.new(SECRET.encode(), code.encode(), hashlib.sha256).hexdigest()


def new_code(q, cfg, appointment_id):
    """Código de 6 dígitos, nunca repetido, com validade e uso único."""
    q("UPDATE codes SET revoked=1 WHERE appointment_id=%s", (appointment_id,))
    while True:
        code = f"{secrets.randbelow(1_000_000):06d}"
        if not q("SELECT 1 AS x FROM codes WHERE code_hash=%s", (code_hash(code),)):
            break
    expires = sch.now() + timedelta(hours=int(cfg["code_hours"]))
    q("INSERT INTO codes (appointment_id, code_hash, expires_at) VALUES (%s,%s,%s)",
      (appointment_id, code_hash(code), expires.isoformat()))
    return code, expires


def consume_code(q, appointment_ids, code):
    """Devolve o id do agendamento se o código for válido; marca como usado."""
    for appointment_id in appointment_ids:
        rows = q("SELECT * FROM codes WHERE appointment_id=%s AND revoked=0 AND used_at IS NULL", (appointment_id,))
        for row in rows:
            if (hmac.compare_digest(row["code_hash"], code_hash(code))
                    and datetime.fromisoformat(row["expires_at"]) > sch.now()):
                q("UPDATE codes SET used_at=%s WHERE id=%s", (sch.now().isoformat(), row["id"]))
                return appointment_id
    return None


def confirm(q, cfg, appointment_id, actor):
    a = get_appt(q, appointment_id)
    set_status(q, a, "confirmado", actor, "código validado")
    notify(q, "confirmacao", "Agendamento confirmado", f"{a['name']} · {a['service_name']} · {when(a)}", a["id"])
    return a, [
        to_client(q, a, "cliente_confirmado", (a["name"], a["service_name"], when(a))),
        to_pro(q, cfg, a, "pro_confirmado", (a["name"], a["service_name"], when(a))),
    ]


# ---------- páginas ----------

@app.get("/")
def home():
    return render_template("index.html")


@app.get("/admin")
def admin_page():
    return render_template("admin.html")


@app.get("/healthz")
def healthz():
    with db.tx() as q:
        q("SELECT 1 AS ok")
    return "ok"


@app.get("/img/<int:image_id>")
def image(image_id):
    with db.tx() as q:
        rows = q("SELECT mime, data FROM images WHERE id=%s", (image_id,))
    if not rows:
        abort(404)
    resp = Response(bytes(rows[0]["data"]), mimetype=rows[0]["mime"])
    resp.headers["Cache-Control"] = "public, max-age=31536000, immutable"
    return resp


# ---------- contas de clientes ----------

def login_key(first, last):
    """Nome + sobrenome sem acentos, maiúsculas ou espaços repetidos."""
    raw = unicodedata.normalize("NFKD", f"{first} {last}")
    return " ".join("".join(c for c in raw if not unicodedata.combining(c)).lower().split())


def new_password(data, key="password"):
    value = str(data.get(key) or "")
    if not 8 <= len(value) <= 100:
        raise ApiError("A senha precisa ter pelo menos 8 caracteres.")
    return value


def start_client_session(user):
    session.permanent = True
    session.update(uid=user["id"], uv=user["version"])
    session.setdefault("csrf", secrets.token_hex(16))


def me_view(user):
    return {"first_name": user["first_name"], "last_name": user["last_name"], "phone": user["phone"],
            "must_change": bool(user["must_change"]), "csrf": session.get("csrf")}


def current_user(q):
    """Conta logada; a troca ou redefinição de senha derruba as sessões antigas."""
    if session.get("uid"):
        rows = q("SELECT * FROM users WHERE id=%s", (session["uid"],))
        if rows and rows[0]["version"] == session.get("uv"):
            return rows[0]
    return None


def check_csrf():
    if not hmac.compare_digest(request.headers.get("X-CSRF-Token", ""), session.get("csrf", "")):
        raise ApiError("Sessão inválida. Recarregue a página.", 403)


def client(fn):
    @wraps(fn)
    def wrapper(*args, **kwargs):
        with db.tx() as q:
            user = current_user(q)
        if not user:
            raise ApiError("Entre na sua conta para continuar.", 401)
        if request.method != "GET":
            check_csrf()
        if user["must_change"] and request.method != "GET" and request.endpoint != "change_password":
            raise ApiError("Crie sua nova senha para continuar.", 403)
        return fn(user, *args, **kwargs)
    return wrapper


@app.post("/api/account/register")
def register():
    data = body()
    rate_limit("register", int(os.environ.get("REGISTER_LIMIT", "6")), 3600)
    first = " ".join(text(data, "first_name", 40, True, "nome").split())
    last = " ".join(text(data, "last_name", 60, True, "sobrenome").split())
    password = new_password(data)
    key = login_key(first, last)
    with db.tx(lock=True) as q:
        if q("SELECT 1 AS x FROM users WHERE login_key=%s", (key,)):
            raise ApiError("Já existe uma conta com esse nome. Se for sua, entre; se não, inclua mais um sobrenome.", 409)
        user = q("INSERT INTO users (first_name, last_name, login_key, password_hash, created_at) "
                 "VALUES (%s,%s,%s,%s,%s) RETURNING *",
                 (first, last, key, generate_password_hash(password), sch.now().isoformat()))[0]
    start_client_session(user)
    return jsonify(me_view(user)), 201


@app.post("/api/account/login")
def client_login():
    data = body()
    rate_limit("client-login", 10, 900)
    key = login_key(text(data, "first_name", 40, True, "nome"), text(data, "last_name", 60, True, "sobrenome"))
    with db.tx() as q:
        rows = q("SELECT * FROM users WHERE login_key=%s", (key,))
    if not rows or not check_password_hash(rows[0]["password_hash"], str(data.get("password") or "")[:100]):
        raise ApiError("Nome, sobrenome ou senha incorretos.", 401)
    start_client_session(rows[0])
    return jsonify(me_view(rows[0]))


@app.get("/api/account")
def account():
    with db.tx() as q:
        user = current_user(q)
    return jsonify(user=me_view(user) if user else None)


@app.post("/api/account/logout")
def client_logout():
    for key in ("uid", "uv"):
        session.pop(key, None)
    return jsonify(ok=True)


@app.post("/api/account/password")
@client
def change_password(user):
    data = body()
    rate_limit("password", 8, 900)
    if not check_password_hash(user["password_hash"], str(data.get("current") or "")[:100]):
        raise ApiError("Senha atual incorreta.")
    password = new_password(data)
    with db.tx() as q:
        user = q("UPDATE users SET password_hash=%s, must_change=0, version=version+1 WHERE id=%s RETURNING *",
                 (generate_password_hash(password), user["id"]))[0]
    start_client_session(user)
    return jsonify(me_view(user))


# ---------- API pública ----------

PUBLIC_KEYS = ("whatsapp", "instagram", "pinterest", "studio_address", "studio_info", "studio_maps",
               "home_info", "about", "guide_extension", "guide_techniques", "guide_maintenance",
               "guide_care", "studio_enabled", "home_enabled", "home_fee_cents", "max_days")


@app.get("/api/public")
def public_data():
    with db.tx() as q:
        cfg = config(q)
        services = q("SELECT * FROM services WHERE active=1 ORDER BY sort, id")
        gallery = q("SELECT * FROM gallery ORDER BY sort, id")
        open_days = sorted({r["weekday"] for r in q("SELECT weekday FROM hours")})
        special = [r["date"] for r in q("SELECT DISTINCT date FROM day_hours WHERE date >= %s",
                                        (sch.now().date().isoformat(),))]
    return jsonify(settings={k: cfg[k] for k in PUBLIC_KEYS}, services=services, gallery=gallery,
                   open_weekdays=open_days, special_dates=special, today=sch.now().date().isoformat())


def active_service(q, service_id):
    rows = q("SELECT * FROM services WHERE id=%s AND active=1", (service_id,))
    if not rows:
        raise ApiError("Serviço indisponível.", 404)
    return rows[0]


def check_location(cfg, service, location):
    if location not in ("estudio", "domicilio"):
        raise ApiError("Escolha o tipo de atendimento.")
    if cfg["home_enabled" if location == "domicilio" else "studio_enabled"] != "1":
        raise ApiError("Esse tipo de atendimento não está disponível no momento.")
    if location == "domicilio" and not service["home_ok"]:
        raise ApiError("Este serviço é feito somente no estabelecimento.")


@app.get("/api/availability")
def availability():
    day = valid_date(request.args.get("date"))
    location = request.args.get("location", "")
    with db.tx() as q:
        cfg = config(q)
        service = active_service(q, integer(request.args, "service_id", 1, 10**9, "serviço"))
        check_location(cfg, service, location)
        found = sch.slots(q, cfg, day, service["duration_min"], location)
    return jsonify(slots=[sch.hhmm(m) for m in found])


@app.post("/api/appointments")
@client
def create_appointment(user):
    data = body()
    if text(data, "website"):  # campo-isca contra robôs
        raise ApiError("Solicitação recusada.")
    rate_limit("booking", int(os.environ.get("BOOKING_LIMIT", "8")), 3600)
    name = f"{user['first_name']} {user['last_name']}"
    phone = phone_digits(data.get("phone"))
    location = text(data, "location")
    day = valid_date(data.get("date"))
    start = valid_time(data.get("time"))
    if data.get("consent") is not True:
        raise ApiError("Autorize o contato por WhatsApp para continuar.")
    home_fields = {"address": "", "district": "", "city": "", "reference": ""}
    if location == "domicilio":
        for key, label, required in (("address", "endereço completo", True), ("district", "bairro", True),
                                     ("city", "cidade", True), ("reference", "ponto de referência", False)):
            home_fields[key] = text(data, key, 200, required, label)
    notes = text(data, "notes", 500)

    with db.tx(lock=True) as q:
        cfg = config(q)
        service = active_service(q, integer(data, "service_id", 1, 10**9, "serviço"))
        check_location(cfg, service, location)
        open_count = q("SELECT COUNT(*) AS n FROM appointments WHERE user_id=%s AND status IN ('pendente','aguardando') "
                       "AND date >= %s", (user["id"], sch.now().date().isoformat()))[0]["n"]
        if open_count >= 3:
            raise ApiError("Você já tem solicitações em análise. Aguarde a resposta da profissional.", 429)
        duration = service["duration_min"]
        if start not in sch.slots(q, cfg, day, duration, location):
            raise ApiError("Esse horário acabou de ficar indisponível. Escolha outro.", 409)
        before, after = sch.buffers(cfg, location)
        stamp = sch.now().isoformat()
        q("UPDATE users SET phone=%s WHERE id=%s", (phone, user["id"]))
        protocol = "".join(secrets.choice("ABCDEFGHJKMNPQRSTUVWXYZ23456789") for _ in range(8))
        fee = int(cfg["home_fee_cents"]) if location == "domicilio" else 0
        a = q("INSERT INTO appointments (protocol, user_id, name, phone, service_id, service_name, price_cents, "
              "fee_cents, duration_min, date, start_min, location, address, district, city, reference, notes, status, "
              "before_min, after_min, abs_start, abs_end, created_at, updated_at) "
              "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,'pendente',%s,%s,%s,%s,%s,%s) RETURNING *",
              (protocol, user["id"], name, phone, service["id"], service["name"], service["price_cents"], fee,
               duration, day, start, location, home_fields["address"], home_fields["district"], home_fields["city"],
               home_fields["reference"], notes, before, after,
               sch.absolute(day, start) - before, sch.absolute(day, start) + duration + after, stamp, stamp))[0]
        log_history(q, a["id"], "cliente", "Solicitação enviada")
        summary = f"{name} · {service['name']} · {when(a)} · {place(a)}"
        notify(q, "novo", "Novo agendamento", summary, a["id"])
        if location == "domicilio":
            notify(q, "domicilio", "Pedido de atendimento em domicílio",
                   f"{name} · {home_fields['district']}, {home_fields['city']}", a["id"])
        jobs = [
            to_client(q, a, "cliente_recebido", (name, protocol)),
            to_pro(q, cfg, a, "pro_novo_agendamento",
                   (name, service["name"], fdate(day), sch.hhmm(start), place(a), phone)),
        ]
    wa.dispatch(jobs)
    return jsonify(protocol=protocol, status="pendente"), 201


def own_appointment(q, user, appointment_id):
    rows = q("SELECT * FROM appointments WHERE id=%s AND user_id=%s", (appointment_id, user["id"]))
    if not rows:
        raise ApiError("Agendamento não encontrado.", 404)
    return rows[0]


def public_view(a):
    return {"id": a["id"], "protocol": a["protocol"], "service": a["service_name"], "service_id": a["service_id"],
            "location": a["location"], "date": a["date"], "time": sch.hhmm(a["start_min"]),
            "status": a["status"], "status_label": STATUS_LABEL[a["status"]], "request": a["req_type"]}


@app.get("/api/account/appointments")
@client
def my_appointments(user):
    with db.tx() as q:
        rows = q("SELECT * FROM appointments WHERE user_id=%s ORDER BY date DESC, start_min DESC LIMIT 50", (user["id"],))
    return jsonify([public_view(a) for a in rows])


@app.post("/api/account/appointments/<int:appointment_id>/request-change")
@client
def request_change(user, appointment_id):
    data = body()
    rate_limit("change", 10, 3600)
    kind = text(data, "type")
    reason = text(data, "reason", 300)
    if kind not in ("cancelamento", "alteracao"):
        raise ApiError("Pedido inválido.")
    with db.tx(lock=True) as q:
        cfg = config(q)
        a = own_appointment(q, user, appointment_id)
        if a["status"] not in ("pendente", "aguardando", "confirmado"):
            raise ApiError("Este agendamento não pode mais ser alterado.")
        if a["req_type"]:
            raise ApiError("Já existe um pedido em análise para este agendamento.")
        new_date, new_start = None, None
        if kind == "alteracao":
            new_date, new_start = valid_date(data.get("date")), valid_time(data.get("time"))
            if new_start not in sch.slots(q, cfg, new_date, a["duration_min"], a["location"], a["id"]):
                raise ApiError("Esse horário não está disponível.", 409)
        q("UPDATE appointments SET req_type=%s, req_date=%s, req_start=%s, req_reason=%s WHERE id=%s",
          (kind, new_date, new_start, reason, a["id"]))
        label = "Solicitação de cancelamento" if kind == "cancelamento" else "Pedido de alteração de horário"
        extra = f" → {fdate(new_date)} às {sch.hhmm(new_start)}" if new_date else ""
        notify(q, kind, label, f"{a['name']} · {a['service_name']} · {when(a)}{extra}", a["id"])
        log_history(q, a["id"], "cliente", label + extra)
        jobs = [to_pro(q, cfg, a, "pro_solicitacao", (label.lower(), a["name"], a["service_name"], when(a) + extra))]
    wa.dispatch(jobs)
    return jsonify(ok=True)


@app.post("/api/account/appointments/<int:appointment_id>/confirm")
@client
def confirm_code(user, appointment_id):
    data = body()
    rate_limit("code", 10, 900)
    code = text(data, "code", 6, True, "código")
    jobs, result = [], None
    with db.tx(lock=True) as q:
        cfg = config(q)
        a = own_appointment(q, user, appointment_id)
        if a["status"] != "aguardando":
            raise ApiError("Este agendamento não está aguardando confirmação.", 409)
        if consume_code(q, [a["id"]], code):
            a, jobs = confirm(q, cfg, a["id"], "cliente")
            result = public_view(a)
        else:  # após 5 erros o código é invalidado
            q("UPDATE codes SET attempts=attempts+1 WHERE appointment_id=%s AND revoked=0", (a["id"],))
            q("UPDATE codes SET revoked=1 WHERE appointment_id=%s AND attempts >= 5", (a["id"],))
    if not result:  # fora da transação, para a contagem de erros ser gravada
        raise ApiError("Código inválido ou expirado. Confira a mensagem ou peça um novo código.")
    wa.dispatch(jobs)
    return jsonify(result)


# ---------- webhook do WhatsApp (status de entrega) ----------

@app.get("/webhooks/whatsapp")
def webhook_verify():
    token = os.environ.get("WHATSAPP_VERIFY_TOKEN", "")
    if token and request.args.get("hub.verify_token") == token:
        return Response(request.args.get("hub.challenge", ""), mimetype="text/plain")
    abort(403)


@app.post("/webhooks/whatsapp")
def webhook_status():
    app_secret = os.environ.get("WHATSAPP_APP_SECRET", "")
    expected = "sha256=" + hmac.new(app_secret.encode(), request.get_data(), hashlib.sha256).hexdigest()
    if not app_secret or not hmac.compare_digest(expected, request.headers.get("X-Hub-Signature-256", "")):
        abort(403)
    labels = {"sent": "enviado", "delivered": "entregue", "read": "lido", "failed": "falhou"}
    with db.tx() as q:
        for entry in (request.get_json(silent=True) or {}).get("entry", []):
            for change in entry.get("changes", []):
                for st in change.get("value", {}).get("statuses", []):
                    if st.get("status") in labels:
                        errors = st.get("errors") or [{}]
                        q("UPDATE messages SET status=%s, error=%s WHERE wa_id=%s",
                          (labels[st["status"]], str(errors[0].get("title", ""))[:300], st.get("id")))
    return "ok"


# ---------- painel ----------

def admin(fn):
    @wraps(fn)
    def wrapper(*args, **kwargs):
        if not session.get("admin"):
            raise ApiError("Faça login para continuar.", 401)
        if request.method != "GET":
            check_csrf()
        return fn(*args, **kwargs)
    return wrapper


@app.post("/api/admin/login")
def login():
    data = body()
    rate_limit("login", 8, 900)
    if not PASSWORD:
        raise ApiError("ADMIN_PASSWORD não foi configurada no servidor.", 503)
    if not hmac.compare_digest(str(data.get("password", "")).encode(), PASSWORD.encode()):
        raise ApiError("Senha incorreta.", 401)
    session.permanent = True
    session.update(admin=True, csrf=session.get("csrf") or secrets.token_hex(16))
    return jsonify(csrf=session["csrf"])


@app.get("/api/admin/session")
@admin
def current_session():
    return jsonify(csrf=session["csrf"], whatsapp_configured=wa.configured(), today=sch.now().date().isoformat())


@app.post("/api/admin/logout")
@admin
def logout():
    session.pop("admin", None)
    return jsonify(ok=True)


def admin_view(q, a):
    code = q("SELECT expires_at FROM codes WHERE appointment_id=%s AND revoked=0 AND used_at IS NULL", (a["id"],))
    a.update(time=sch.hhmm(a["start_min"]), end=sch.hhmm(min(1440, a["start_min"] + a["duration_min"])),
             status_label=STATUS_LABEL[a["status"]],
             req_time=sch.hhmm(a["req_start"]) if a["req_start"] is not None else None,
             code_expires=code[0]["expires_at"] if code else None,
             code_expired=bool(code) and datetime.fromisoformat(code[0]["expires_at"]) <= sch.now())
    return a


@app.get("/api/admin/appointments")
@admin
def list_appointments():
    where, params = [], []
    if request.args.get("from"):
        where.append("date >= %s")
        params.append(valid_date(request.args["from"]))
    if request.args.get("to"):
        where.append("date <= %s")
        params.append(valid_date(request.args["to"]))
    status = request.args.get("status")
    if status in STATUS_LABEL:
        where.append("status=%s")
        params.append(status)
    if request.args.get("open_requests"):
        where.append("(status='pendente' OR req_type IS NOT NULL)")
    search = request.args.get("search", "").strip().lower()[:60]
    if search:
        where.append("(LOWER(name) LIKE %s OR phone LIKE %s OR LOWER(protocol) LIKE %s)")
        params += [f"%{search}%"] * 3
    sql = "SELECT * FROM appointments" + (" WHERE " + " AND ".join(where) if where else "")
    with db.tx() as q:
        rows = q(sql + " ORDER BY date, start_min LIMIT 500", params)
        return jsonify([admin_view(q, a) for a in rows])


@app.get("/api/admin/appointments/<int:appointment_id>")
@admin
def appointment_detail(appointment_id):
    with db.tx() as q:
        a = admin_view(q, get_appt(q, appointment_id))
        a["history"] = q("SELECT at, actor, action FROM history WHERE appointment_id=%s ORDER BY id", (a["id"],))
        a["messages"] = q("SELECT at, recipient, phone, preview, status, error FROM messages "
                          "WHERE appointment_id=%s ORDER BY id", (a["id"],))
    return jsonify(a)


def release_request(q, a):
    q("UPDATE appointments SET req_type=NULL, req_date=NULL, req_start=NULL, req_reason='' WHERE id=%s", (a["id"],))


def cancel(q, a, reason):
    set_status(q, a, "cancelado", "profissional", reason)
    q("UPDATE appointments SET cancel_reason=%s WHERE id=%s", (reason, a["id"]))
    q("UPDATE codes SET revoked=1 WHERE appointment_id=%s", (a["id"],))
    release_request(q, a)
    return [to_client(q, a, "cliente_cancelado", (a["name"], a["service_name"], when(a), reason))]


def move(q, cfg, a, day, start):
    """Muda o horário. A profissional pode sair do expediente, mas nunca sobrepor."""
    before, after, duration = a["before_min"], a["after_min"], a["duration_min"]
    if not sch.free(sch.busy(q, day, a["id"]), start - before, start + duration + after):
        raise ApiError("Conflito: há outro atendimento ou bloqueio nesse período.", 409)
    base = sch.absolute(day, start)
    q("UPDATE appointments SET date=%s, start_min=%s, abs_start=%s, abs_end=%s, updated_at=%s WHERE id=%s",
      (day, start, base - before, base + duration + after, sch.now().isoformat(), a["id"]))
    old = when(a)
    a.update(date=day, start_min=start)
    release_request(q, a)
    log_history(q, a["id"], "profissional", f"Horário alterado de {old} para {when(a)}")
    notify(q, "alteracao", "Horário alterado", f"{a['name']} · {old} → {when(a)}", a["id"])
    return [to_client(q, a, "cliente_alterado", (a["name"], a["service_name"], when(a))),
            to_pro(q, cfg, a, "pro_solicitacao", ("alteração de horário", a["name"], a["service_name"], when(a)))]


@app.post("/api/admin/appointments/<int:appointment_id>/<action>")
@admin
def appointment_action(appointment_id, action):
    data = body()
    jobs, extra, error = [], {}, None
    with db.tx(lock=True) as q:
        cfg = config(q)
        a = get_appt(q, appointment_id)

        def need(*statuses):
            if a["status"] not in statuses:
                raise ApiError(f"Ação não permitida para o status {STATUS_LABEL[a['status']]}.", 409)

        if action in ("approve", "code"):
            need("pendente") if action == "approve" else need("aguardando")
            code, expires = new_code(q, cfg, a["id"])
            if action == "approve":
                set_status(q, a, "aguardando", "profissional", "aprovado")
                site = os.environ.get("PUBLIC_URL", request.host_url).rstrip("/") + "/#meu-horario"
                jobs.append(to_client(q, a, "cliente_aprovado", (a["name"], a["service_name"], when(a), site)))
            else:
                log_history(q, a["id"], "profissional", "Novo código gerado")
                site = os.environ.get("PUBLIC_URL", request.host_url).rstrip("/") + "/#meu-horario"
            jobs.append(to_client(q, a, None, code=code))
            extra = {"code": code, "expires_at": expires.isoformat(), "sent": wa.configured(),
                     "manual_phone": wa.international(a["phone"]),
                     "manual_message": f"Olá, {a['name']}! Seu agendamento foi aprovado!\n\nCódigo de confirmação: {code}\n\n"
                                       f"Acesse {site} e informe seu código para confirmar seu horário ({when(a)})."}
        elif action == "validate":
            need("aguardando")
            if consume_code(q, [a["id"]], text(data, "code", 6, True, "código")):
                _, jobs = confirm(q, cfg, a["id"], "profissional")
            else:
                error = "Código inválido ou expirado."
        elif action == "reject":
            need("pendente", "aguardando")
            jobs = cancel(q, a, text(data, "reason", 200) or "Horário não disponível")
        elif action == "cancel":
            need("pendente", "aguardando", "confirmado")
            jobs = cancel(q, a, text(data, "reason", 200) or "Cancelado pela profissional")
        elif action == "complete":
            need("confirmado")
            if sch.parse_date(a["date"]) > sch.now().date():
                raise ApiError("Só é possível concluir a partir do dia do atendimento.", 409)
            release_request(q, a)
            set_status(q, a, "concluido", "profissional")
        elif action == "reschedule":
            need("pendente", "aguardando", "confirmado")
            jobs = move(q, cfg, a, valid_date(data.get("date")), valid_time(data.get("time")))
        elif action == "resolve-request":
            need("pendente", "aguardando", "confirmado")
            if not a["req_type"]:
                raise ApiError("Não há pedido em aberto.", 409)
            if data.get("accept") is not True:
                log_history(q, a["id"], "profissional", f"Pedido de {a['req_type']} recusado")
                release_request(q, a)
            elif a["req_type"] == "cancelamento":
                jobs = cancel(q, a, "Cancelado a pedido da cliente")
            else:
                jobs = move(q, cfg, a, a["req_date"], a["req_start"])
        else:
            raise ApiError("Ação desconhecida.", 404)
    if error:
        raise ApiError(error)
    wa.dispatch(jobs)
    return jsonify(ok=True, **extra)


@app.get("/api/admin/notifications")
@admin
def notifications():
    with db.tx() as q:
        items = q("SELECT * FROM notifications ORDER BY id DESC LIMIT 60")
        unread = q("SELECT COUNT(*) AS n FROM notifications WHERE seen=0")[0]["n"]
    return jsonify(items=items, unread=unread)


@app.post("/api/admin/notifications/read")
@admin
def notifications_read():
    data = body()
    with db.tx() as q:
        if data.get("id"):
            q("UPDATE notifications SET seen=1 WHERE id=%s", (integer(data, "id", 1, 10**12, "id"),))
        else:
            q("UPDATE notifications SET seen=1")
    return jsonify(ok=True)


@app.get("/api/admin/clients")
@admin
def clients():
    with db.tx() as q:
        rows = q("SELECT u.id, u.first_name, u.last_name, u.phone, u.must_change, COUNT(a.id) AS total, "
                 "SUM(CASE WHEN a.status='concluido' THEN 1 ELSE 0 END) AS done, MAX(a.date) AS last_date "
                 "FROM users u LEFT JOIN appointments a ON a.user_id=u.id "
                 "GROUP BY u.id, u.first_name, u.last_name, u.phone, u.must_change ORDER BY u.first_name, u.last_name")
    return jsonify(rows)


@app.get("/api/admin/clients/<int:client_id>")
@admin
def client_history(client_id):
    with db.tx() as q:
        rows = q("SELECT * FROM appointments WHERE user_id=%s ORDER BY date DESC, start_min DESC", (client_id,))
        return jsonify([admin_view(q, a) for a in rows])


@app.post("/api/admin/clients/<int:client_id>/password")
@admin
def reset_password(client_id):
    """Gera uma senha provisória (exibida uma única vez) e encerra as sessões da cliente."""
    temporary = "".join(secrets.choice("abcdefghjkmnpqrstuvwxyz23456789") for _ in range(10))
    with db.tx() as q:
        rows = q("UPDATE users SET password_hash=%s, must_change=1, version=version+1 WHERE id=%s RETURNING id",
                 (generate_password_hash(temporary), client_id))
    if not rows:
        raise ApiError("Cliente não encontrada.", 404)
    return jsonify(password=temporary)


# --- serviços, catálogo e imagens ---

def save_image(q, raw):
    try:
        img = Image.open(io.BytesIO(raw))
        if img.width * img.height > 40_000_000:
            raise ApiError("Imagem com resolução grande demais.")
        img = ImageOps.exif_transpose(img).convert("RGB")
    except ApiError:
        raise
    except Exception:
        raise ApiError("Arquivo não é uma imagem válida (use JPG, PNG ou WebP).")
    img.thumbnail((1400, 1400))
    out = io.BytesIO()
    img.save(out, "WEBP", quality=82)  # regravar também remove localização e metadados
    return q("INSERT INTO images (mime, data) VALUES ('image/webp', %s) RETURNING id", (out.getvalue(),))[0]["id"]


@app.post("/api/admin/images")
@admin
def upload_image():
    file = request.files.get("file")
    if not file:
        raise ApiError("Selecione uma imagem.")
    raw = file.read()
    with db.tx() as q:
        return jsonify(id=save_image(q, raw)), 201


@app.get("/api/admin/services")
@admin
def admin_services():
    with db.tx() as q:
        return jsonify(q("SELECT * FROM services ORDER BY sort, id"))


@app.post("/api/admin/services")
@admin
def save_service():
    data = body()
    price = data.get("price_cents")
    values = (
        text(data, "name", 80, True, "nome"), text(data, "category", 40), text(data, "short", 200),
        text(data, "details", 2000), None if price in (None, "") else integer(data, "price_cents", 0, 10**7, "preço"),
        integer(data, "duration_min", 5, 720, "duração"),
        integer(data, "image_id", 1, 10**9, "imagem") if data.get("image_id") else None,
        1 if data.get("active") else 0, 1 if data.get("home_ok") else 0,
        integer(data, "sort", 0, 9999, "ordem"))
    cols = ("name", "category", "short", "details", "price_cents", "duration_min", "image_id", "active",
            "home_ok", "sort")
    with db.tx() as q:
        if data.get("id"):
            service_id = integer(data, "id", 1, 10**9, "id")
            q(f"UPDATE services SET {', '.join(c + '=%s' for c in cols)} WHERE id=%s", (*values, service_id))
        else:
            service_id = q(f"INSERT INTO services ({', '.join(cols)}) VALUES ({','.join(['%s'] * len(cols))}) "
                           "RETURNING id", values)[0]["id"]
    return jsonify(id=service_id)


@app.get("/api/admin/gallery")
@admin
def admin_gallery():
    with db.tx() as q:
        return jsonify(q("SELECT * FROM gallery ORDER BY sort, id"))


@app.post("/api/admin/gallery")
@admin
def add_gallery():
    data = body()
    with db.tx() as q:
        row = q("INSERT INTO gallery (image_id, title, category, home, sort) VALUES (%s,%s,%s,%s,%s) RETURNING id",
                (integer(data, "image_id", 1, 10**9, "imagem"), text(data, "title", 80), text(data, "category", 40),
                 1 if data.get("home") else 0, integer({"sort": data.get("sort") or 0}, "sort", 0, 9999, "ordem")))[0]
    return jsonify(id=row["id"]), 201


@app.delete("/api/admin/gallery/<int:item_id>")
@admin
def delete_gallery(item_id):
    with db.tx() as q:
        q("DELETE FROM gallery WHERE id=%s", (item_id,))
    return jsonify(ok=True)


# --- horários, bloqueios e configurações ---

@app.get("/api/admin/schedule")
@admin
def get_schedule():
    today = sch.now().date().isoformat()
    with db.tx() as q:
        return jsonify(
            hours=q("SELECT * FROM hours ORDER BY weekday, start_min"),
            day_hours=q("SELECT * FROM day_hours WHERE date >= %s ORDER BY date, start_min", (today,)),
            blocks=q("SELECT * FROM blocks WHERE date >= %s ORDER BY date, start_min", (today,)))


def period(data):
    start, end = valid_time(data.get("start")), valid_time(data.get("end"))
    if end <= start:
        raise ApiError("O horário final deve ser depois do inicial.")
    return start, end


@app.post("/api/admin/schedule/<kind>")
@admin
def add_schedule(kind):
    data = body()
    start, end = period(data)
    with db.tx(lock=True) as q:
        if kind == "hours":
            q("INSERT INTO hours (weekday, start_min, end_min) VALUES (%s,%s,%s)",
              (integer(data, "weekday", 0, 6, "dia da semana"), start, end))
        elif kind == "day_hours":
            q("INSERT INTO day_hours (date, start_min, end_min) VALUES (%s,%s,%s)",
              (valid_date(data.get("date")), start, end))
        elif kind == "blocks":
            first = sch.parse_date(valid_date(data.get("date")))
            last = sch.parse_date(valid_date(data.get("date_end") or data.get("date")))
            if not 0 <= (last - first).days <= 120:
                raise ApiError("Período de bloqueio inválido.")
            clashes = []
            for i in range((last - first).days + 1):
                day = (first + timedelta(days=i)).isoformat()
                clashes += q("SELECT name, date, start_min FROM appointments WHERE date=%s AND status IN "
                             "('pendente','aguardando','confirmado') AND start_min < %s AND start_min+duration_min > %s",
                             (day, end, start))
                q("INSERT INTO blocks (date, start_min, end_min, reason) VALUES (%s,%s,%s,%s)",
                  (day, start, end, text(data, "reason", 100)))
            return jsonify(ok=True, clashes=[f"{c['name']} ({when(c)})" for c in clashes])
        else:
            raise ApiError("Tipo inválido.", 404)
    return jsonify(ok=True)


@app.delete("/api/admin/schedule/<kind>/<int:item_id>")
@admin
def delete_schedule(kind, item_id):
    if kind not in ("hours", "day_hours", "blocks"):
        abort(404)
    with db.tx() as q:
        q(f"DELETE FROM {kind} WHERE id=%s", (item_id,))
    return jsonify(ok=True)


NUMERIC = {"slot_step": (5, 240), "lead_min": (0, 10080), "max_days": (1, 365), "travel_min": (0, 240),
           "cleanup_min": (0, 120), "code_hours": (1, 168), "home_fee_cents": (0, 10**6),
           "studio_enabled": (0, 1), "home_enabled": (0, 1)}


@app.route("/api/admin/settings", methods=["GET", "POST"])
@admin
def settings():
    if request.method == "GET":
        with db.tx() as q:
            return jsonify(config(q))
    data = body()
    with db.tx() as q:
        for key in seed.DEFAULTS:
            if key not in data:
                continue
            value = text(data, key, 3000)
            if key in NUMERIC:
                value = str(integer(data, key, *NUMERIC[key], seed.LABELS.get(key, key)))
            elif key in ("instagram", "pinterest", "studio_maps") and value and not value.startswith("https://"):
                raise ApiError("Os links precisam começar com https://")
            elif key == "whatsapp":
                value = "55" + phone_digits(value)
            q("INSERT INTO settings (key, value) VALUES (%s,%s) ON CONFLICT (key) DO UPDATE SET value=excluded.value",
              (key, value))
    return jsonify(ok=True)


if __name__ == "__main__":
    app.run(host="127.0.0.1", port=int(os.environ.get("PORT", "5000")), threaded=True)
