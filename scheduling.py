"""Regras da agenda: horários livres e conflitos."""
import os
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

TZ = ZoneInfo(os.environ.get("TIMEZONE", "America/Sao_Paulo"))
ACTIVE = ("pendente", "aguardando", "confirmado", "concluido")


def now():
    return datetime.now(TZ)


def parse_date(s):
    return date.fromisoformat(str(s))


def hhmm(m):
    return f"{m // 60:02d}:{m % 60:02d}"


def to_min(s):
    h, m = str(s).split(":")
    h, m = int(h), int(m)
    if not (0 <= h <= 24 and 0 <= m < 60 and h * 60 + m <= 1440):
        raise ValueError("horário inválido")
    return h * 60 + m


def absolute(day, minute):
    return parse_date(day).toordinal() * 1440 + minute


def buffers(cfg, location):
    """Minutos reservados antes e depois (deslocamento e preparação)."""
    travel = int(cfg["travel_min"]) if location == "domicilio" else 0
    return travel, travel + int(cfg["cleanup_min"])


def windows(q, day):
    """Períodos de atendimento da data: horários especiais substituem os semanais."""
    rows = q("SELECT start_min, end_min FROM day_hours WHERE date=%s ORDER BY start_min", (day,))
    if not rows:
        rows = q("SELECT start_min, end_min FROM hours WHERE weekday=%s ORDER BY start_min",
                 (parse_date(day).weekday(),))
    merged = []
    for r in rows:
        if merged and r["start_min"] <= merged[-1][1]:
            merged[-1][1] = max(merged[-1][1], r["end_min"])
        else:
            merged.append([r["start_min"], r["end_min"]])
    return merged


def busy(q, day, ignore_id=None):
    """Intervalos ocupados, em minutos relativos ao início do dia."""
    base = absolute(day, 0)
    marks = ",".join(["%s"] * len(ACTIVE))
    rows = q(f"SELECT id, abs_start, abs_end FROM appointments WHERE status IN ({marks}) "
             "AND abs_start < %s AND abs_end > %s", (*ACTIVE, base + 1440, base))
    out = [(r["abs_start"] - base, r["abs_end"] - base) for r in rows if r["id"] != ignore_id]
    out += [(r["start_min"], r["end_min"])
            for r in q("SELECT start_min, end_min FROM blocks WHERE date=%s", (day,))]
    return out


def free(occupied, start, end):
    return all(end <= a or start >= b for a, b in occupied)


def slots(q, cfg, day, duration, location, ignore_id=None):
    """Horários em que o serviço inteiro cabe, respeitando agenda e antecedência."""
    d = parse_date(day)
    current = now()
    if d < current.date() or d > current.date() + timedelta(days=int(cfg["max_days"])):
        return []
    earliest = current + timedelta(minutes=int(cfg["lead_min"]))
    step = max(5, int(cfg["slot_step"]))
    before, after = buffers(cfg, location)
    occupied = busy(q, day, ignore_id)
    out = []
    for open_, close in windows(q, day):
        t = open_
        while t + duration <= close:
            moment = datetime(d.year, d.month, d.day, tzinfo=TZ) + timedelta(minutes=t)
            if moment >= earliest and free(occupied, t - before, t + duration + after):
                out.append(t)
            t += step
    return out
