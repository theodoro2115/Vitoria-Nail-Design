"""Testes automáticos. Rodar: python -m unittest discover tests -v
Usa um SQLite temporário, ou o banco de TEST_DATABASE_URL (APAGA os dados dele)."""
import json
import os
import sys
import tempfile
import threading
import time
import unittest
from datetime import timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

SENT = []


class FakeMeta(BaseHTTPRequestHandler):
    """Servidor local que recebe as chamadas no lugar da Meta, só nos testes."""

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        SENT.append((self.path, self.headers["Authorization"], body))
        self.send_response(200)
        self.end_headers()
        self.wfile.write(json.dumps({"messages": [{"id": f"wamid.{len(SENT)}"}]}).encode())

    def log_message(self, *args):
        pass


server = ThreadingHTTPServer(("127.0.0.1", 0), FakeMeta)
threading.Thread(target=server.serve_forever, daemon=True).start()
os.environ.update(
    DATABASE_URL=os.environ.get("TEST_DATABASE_URL", ""), SQLITE_PATH=str(Path(tempfile.mkdtemp()) / "t.db"),
    SECRET_KEY="x" * 40, ADMIN_PASSWORD="senha-de-teste-123", WHATSAPP_TOKEN="token-teste",
    WHATSAPP_PHONE_NUMBER_ID="123", WHATSAPP_API_BASE=f"http://127.0.0.1:{server.server_port}",
    WHATSAPP_APP_SECRET="app-secret", BOOKING_LIMIT="1000", REGISTER_LIMIT="1000", RENDER="", APP_ENV="")
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import app as site  # noqa: E402
import db  # noqa: E402
import scheduling as sch  # noqa: E402

TABLES = ("history", "messages", "notifications", "codes", "appointments", "users", "attempts",
          "blocks", "day_hours", "hours", "gallery", "services", "images", "settings")


class Base(unittest.TestCase):
    def setUp(self):
        with db.tx(lock=True) as q:
            for t in TABLES:
                q(f"DELETE FROM {t}")
            site.seed.run(q)
        SENT.clear()
        self.admin = site.app.test_client()
        r = self.admin.post("/api/admin/login", json={"password": "senha-de-teste-123"})
        self.ah = {"X-CSRF-Token": r.json["csrf"]}
        d = sch.now().date() + timedelta(days=7)
        while d.weekday() != 0:
            d += timedelta(days=1)
        self.day = d.isoformat()
        with db.tx() as q:
            self.services = {r["name"]: r for r in q("SELECT * FROM services")}

    def user(self, first="Ana", last="Silva", password="segredo123"):
        c = site.app.test_client()
        r = c.post("/api/account/register", json={"first_name": first, "last_name": last, "password": password})
        self.assertEqual(r.status_code, 201, r.json)
        return c, {"X-CSRF-Token": r.json["csrf"]}

    def book(self, c, h, service="Manicure", time_="09:00", day=None, location="estudio", **extra):
        data = dict(service_id=self.services[service]["id"], phone="(11) 91234-5678", location=location,
                    date=day or self.day, time=time_, consent=True, **extra)
        return c.post("/api/appointments", json=data, headers=h)

    def slots(self, service, location="estudio", day=None):
        return self.admin.get(f"/api/availability?service_id={self.services[service]['id']}"
                              f"&location={location}&date={day or self.day}").json["slots"]

    def appts(self):
        return self.admin.get("/api/admin/appointments").json

    def act(self, appointment_id, action, **data):
        return self.admin.post(f"/api/admin/appointments/{appointment_id}/{action}", json=data, headers=self.ah)

    def wait_messages(self, n):
        for _ in range(100):
            if len(SENT) >= n:
                return
            time.sleep(0.05)
        self.fail(f"esperava {n} mensagens, chegaram {len(SENT)}")


class Schedule(Base):
    def test_duration_blocks_the_whole_period(self):
        c, h = self.user()
        self.assertEqual(self.book(c, h, "Alongamento de unhas", "09:00").status_code, 201)  # até 11:30
        free = self.slots("Esmaltação")
        for taken in ("09:00", "10:30", "11:00"):
            self.assertNotIn(taken, free)
        self.assertIn("11:30", free)
        self.assertEqual(self.book(c, h, "Esmaltação", "10:00").status_code, 409)

    def test_service_must_fit_before_closing(self):
        self.assertEqual(self.slots("Alongamento de unhas"), ["09:00", "09:30", "14:00", "14:30", "15:00", "15:30"])

    def test_home_visit_reserves_travel_time(self):
        c, h = self.user()
        self.assertEqual(self.book(c, h, "Manicure", "14:00", location="domicilio").status_code, 400)
        r = self.book(c, h, "Manicure", "15:00", location="domicilio", address="Rua A, 1", district="Centro", city="SP")
        self.assertEqual(r.status_code, 201, r.json)
        free = self.slots("Esmaltação")
        self.assertIn("14:00", free)
        self.assertNotIn("14:30", free)  # deslocamento começa 14:30
        self.assertNotIn("16:00", free)  # volta termina 16:15
        self.assertIn("16:30", free)
        kinds = {n["kind"] for n in self.admin.get("/api/admin/notifications").json["items"]}
        self.assertEqual(kinds, {"novo", "domicilio"})

    def test_simultaneous_requests_get_one_slot(self):
        users = [self.user("Cliente", f"Numero{i}") for i in range(8)]
        barrier, codes = threading.Barrier(8), []

        def go(c, h):
            barrier.wait()
            codes.append(self.book(c, h).status_code)

        threads = [threading.Thread(target=go, args=u) for u in users]
        [t.start() for t in threads]
        [t.join() for t in threads]
        self.assertEqual(sorted(codes), [201] + [409] * 7)
        self.assertEqual(len(self.appts()), 1)

    def test_blocks_past_and_closed_days(self):
        r = self.admin.post("/api/admin/schedule/blocks", headers=self.ah,
                            json={"date": self.day, "start": "00:00", "end": "23:59", "reason": "folga"})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(self.slots("Manicure"), [])
        sunday = (sch.parse_date(self.day) + timedelta(days=6)).isoformat()
        self.assertEqual(self.slots("Manicure", day=sunday), [])
        self.assertEqual(self.slots("Manicure", day="2020-01-06"), [])
        self.admin.post("/api/admin/schedule/day_hours", headers=self.ah, json={"date": sunday, "start": "10:00", "end": "11:00"})
        self.assertEqual(self.slots("Manicure", day=sunday), ["10:00"])


class Confirmation(Base):
    def test_full_flow_with_code(self):
        c, h = self.user()
        self.assertEqual(self.book(c, h).status_code, 201)
        self.wait_messages(2)
        a = self.appts()[0]
        self.assertEqual(a["status"], "pendente")
        code = self.act(a["id"], "approve").json["code"]
        self.assertEqual(self.appts()[0]["status"], "aguardando")
        self.wait_messages(4)
        path, token, auth = next(m for m in SENT if m[2]["template"]["name"] == "codigo_confirmacao")
        self.assertEqual(auth["to"], "5511912345678")
        self.assertEqual(auth["template"]["name"], "codigo_confirmacao")
        self.assertEqual(auth["template"]["components"][1]["parameters"][0]["text"], code)
        self.assertEqual(path, "/v23.0/123/messages")
        self.assertEqual(token, "Bearer token-teste")
        url = f"/api/account/appointments/{a['id']}/confirm"
        wrong = "000000" if code != "000000" else "111111"
        self.assertEqual(c.post(url, json={"code": wrong}, headers=h).status_code, 400)
        self.assertEqual(self.appts()[0]["status"], "aguardando")
        other, oh = self.user("Bia", "Souza")
        self.assertEqual(other.post(url, json={"code": code}, headers=oh).status_code, 404)
        self.assertEqual(c.post(url, json={"code": code}, headers=h).json["status"], "confirmado")
        self.assertEqual(c.post(url, json={"code": code}, headers=h).status_code, 409)  # uso único
        self.wait_messages(6)
        detail = self.admin.get(f"/api/admin/appointments/{a['id']}").json
        self.assertNotIn(code, json.dumps(detail))  # o código não fica legível no banco

    def test_code_expires_is_replaced_and_locks_after_five_errors(self):
        c, h = self.user()
        self.book(c, h)
        aid = self.appts()[0]["id"]
        old = self.act(aid, "approve").json["code"]
        with db.tx() as q:
            q("UPDATE codes SET expires_at=%s", ((sch.now() - timedelta(minutes=1)).isoformat(),))
        url = f"/api/account/appointments/{aid}/confirm"
        self.assertEqual(c.post(url, json={"code": old}, headers=h).status_code, 400)
        new = self.act(aid, "code").json["code"]
        self.assertNotEqual(old, new)
        for _ in range(5):
            c.post(url, json={"code": "abcdef"}, headers=h)
        self.assertEqual(c.post(url, json={"code": new}, headers=h).status_code, 400)
        newest = self.act(aid, "code").json["code"]
        self.assertEqual(self.act(aid, "validate", code=newest).status_code, 200)
        self.assertEqual(self.appts()[0]["status"], "confirmado")

    def test_status_rules(self):
        c, h = self.user()
        self.book(c, h)
        aid = self.appts()[0]["id"]
        self.assertEqual(self.act(aid, "complete").status_code, 409)
        self.assertEqual(self.act(aid, "validate", code="123456").status_code, 409)
        self.assertEqual(self.act(aid, "reject", reason="sem agenda").status_code, 200)
        self.assertEqual(self.appts()[0]["status"], "cancelado")
        self.assertIn("09:00", self.slots("Manicure"))

    def test_cancel_and_reschedule_requests(self):
        c, h = self.user()
        self.book(c, h)
        self.book(c, h, time_="10:00")
        first, second = self.appts()
        base = f"/api/account/appointments/{first['id']}/request-change"
        self.assertEqual(c.post(base, json={"type": "alteracao", "date": self.day, "time": "10:00"}, headers=h).status_code, 409)
        self.assertEqual(c.post(base, json={"type": "alteracao", "date": self.day, "time": "15:00"}, headers=h).status_code, 200)
        self.assertEqual(self.act(first["id"], "resolve-request", accept=True).status_code, 200)
        self.assertEqual(self.appts()[1]["time"], "15:00")
        c.post(f"/api/account/appointments/{second['id']}/request-change", json={"type": "cancelamento"}, headers=h)
        self.act(second["id"], "resolve-request", accept=True)
        self.assertEqual(self.admin.get("/api/admin/appointments?status=cancelado").json[0]["id"], second["id"])
        self.assertEqual(self.act(first["id"], "reschedule", date=self.day, time="07:00").status_code, 200)
        kinds = {n["kind"] for n in self.admin.get("/api/admin/notifications").json["items"]}
        self.assertTrue({"novo", "cancelamento", "alteracao"} <= kinds)


class Security(Base):
    def test_admin_is_protected(self):
        anon = site.app.test_client()
        for url in ("appointments", "clients", "notifications", "settings", "schedule", "services", "gallery"):
            self.assertEqual(anon.get("/api/admin/" + url).status_code, 401, url)
        self.assertEqual(self.admin.post("/api/admin/notifications/read", json={}).status_code, 403)  # sem CSRF
        self.assertEqual(anon.post("/api/admin/login", json={"password": "15112024"}).status_code, 401)
        for _ in range(10):
            r = anon.post("/api/admin/login", json={"password": "x"})
        self.assertEqual(r.status_code, 429)

    def test_accounts_and_passwords(self):
        c, h = self.user("Ána", "Silva")
        dup = site.app.test_client().post("/api/account/register",
                                          json={"first_name": "ana ", "last_name": "SILVA", "password": "outrasenha"})
        self.assertEqual(dup.status_code, 409)
        with db.tx() as q:
            stored = q("SELECT password_hash FROM users")[0]["password_hash"]
        self.assertNotIn("segredo123", stored)
        login = lambda pw: site.app.test_client().post("/api/account/login",
                                                       json={"first_name": "Ana", "last_name": "Silva", "password": pw})
        self.assertEqual(login("segredo123").status_code, 200)
        self.assertEqual(login("errada").status_code, 401)
        # a própria cliente troca
        r = c.post("/api/account/password", json={"current": "segredo123", "password": "novasenha1"}, headers=h)
        self.assertEqual(r.status_code, 200)
        self.assertEqual(login("novasenha1").status_code, 200)
        # a profissional redefine: sessão antiga cai e a troca é obrigatória
        uid = self.admin.get("/api/admin/clients").json[0]["id"]
        temp = self.admin.post(f"/api/admin/clients/{uid}/password", json={}, headers=self.ah).json["password"]
        self.assertIsNone(c.get("/api/account").json["user"])
        self.assertEqual(login("novasenha1").status_code, 401)
        fresh = site.app.test_client()
        me = fresh.post("/api/account/login", json={"first_name": "Ana", "last_name": "Silva", "password": temp}).json
        self.assertTrue(me["must_change"])
        fh = {"X-CSRF-Token": me["csrf"]}
        self.assertEqual(self.book(fresh, fh).status_code, 403)
        fresh.post("/api/account/password", json={"current": temp, "password": "definitiva1"}, headers=fh)
        self.assertEqual(self.book(fresh, fh).status_code, 201)

    def test_booking_requires_account_and_consent(self):
        self.assertEqual(self.book(site.app.test_client(), {}).status_code, 401)
        c, h = self.user()
        self.assertEqual(self.book(c, {}).status_code, 403)
        r = c.post("/api/appointments", json={"service_id": 1, "phone": "11912345678", "location": "estudio",
                                              "date": self.day, "time": "09:00"}, headers=h)
        self.assertEqual(r.status_code, 400)

    def test_services_images_settings(self):
        import io
        from PIL import Image
        buf = io.BytesIO()
        Image.new("RGB", (30, 30), "#811043").save(buf, "PNG")
        buf.seek(0)
        image_id = self.admin.post("/api/admin/images", data={"file": (buf, "a.png")}, headers=self.ah).json["id"]
        self.assertEqual(self.admin.get(f"/img/{image_id}").mimetype, "image/webp")
        bad = self.admin.post("/api/admin/images", data={"file": (io.BytesIO(b"x"), "a.png")}, headers=self.ah)
        self.assertEqual(bad.status_code, 400)
        s = dict(self.services["Esmaltação"], price_cents=2500, duration_min=40, image_id=image_id)
        self.assertEqual(self.admin.post("/api/admin/services", json=s, headers=self.ah).status_code, 200)
        public = self.admin.get("/api/public").json
        row = next(x for x in public["services"] if x["name"] == "Esmaltação")
        self.assertEqual((row["price_cents"], row["duration_min"], row["image_id"]), (2500, 40, image_id))
        r = self.admin.post("/api/admin/gallery", json={"image_id": image_id, "home": True}, headers=self.ah)
        self.assertEqual(r.status_code, 201)
        self.assertEqual(self.admin.delete(f"/api/admin/gallery/{r.json['id']}", headers=self.ah).status_code, 200)
        self.assertEqual(self.admin.post("/api/admin/settings", json={"instagram": "javascript:x"}, headers=self.ah).status_code, 400)
        self.assertEqual(self.admin.post("/api/admin/settings", json={"studio_address": "Rua B"}, headers=self.ah).status_code, 200)
        self.assertEqual(self.admin.get("/api/public").json["settings"]["studio_address"], "Rua B")

    def test_webhook_needs_valid_signature(self):
        import hashlib
        import hmac
        c, h = self.user()
        self.book(c, h)
        self.wait_messages(2)
        time.sleep(0.3)
        raw = json.dumps({"entry": [{"changes": [{"value": {"statuses": [{"id": "wamid.1", "status": "delivered"}]}}]}]}).encode()
        self.assertEqual(c.post("/webhooks/whatsapp", data=raw, content_type="application/json").status_code, 403)
        sig = "sha256=" + hmac.new(b"app-secret", raw, hashlib.sha256).hexdigest()
        r = c.post("/webhooks/whatsapp", data=raw, content_type="application/json", headers={"X-Hub-Signature-256": sig})
        self.assertEqual(r.status_code, 200)
        messages = self.admin.get(f"/api/admin/appointments/{self.appts()[0]['id']}").json["messages"]
        self.assertEqual(sorted(m["status"] for m in messages), ["aceito", "entregue"])


if __name__ == "__main__":
    unittest.main()
