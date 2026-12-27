"""Envio real pela WhatsApp Business Cloud API (Meta), usando modelos aprovados.

Cada entrada de TEMPLATES precisa existir, com o mesmo nome e texto, no
Gerenciador do WhatsApp. Sem credenciais nada é enviado: a mensagem fica
registrada como "nao_configurado" para envio manual pelo painel.
"""
import logging
import os
import threading

import requests

import db
from scheduling import now

log = logging.getLogger("whatsapp")

TEMPLATES = {
    "pro_novo_agendamento": "Novo agendamento recebido!\n\nCliente: {{1}}\nServiço: {{2}}\nData: {{3}}\n"
        "Horário: {{4}}\nAtendimento: {{5}}\nWhatsApp: {{6}}\n\nAcesse o painel administrativo para aprovar ou recusar.",
    "pro_solicitacao": "Atenção: {{1}} registrada por {{2}}.\nServiço: {{3}}\nHorário atual: {{4}}\n\nAcesse o painel administrativo.",
    "pro_confirmado": "Agendamento confirmado pela cliente {{1}}.\nServiço: {{2}}\nQuando: {{3}}\n\nConfira no painel.",
    "cliente_recebido": "Olá, {{1}}!\n\nRecebemos sua solicitação de agendamento na Vitória Nail Design.\n\n"
        "Seu horário está aguardando confirmação. Assim que a profissional aprovar, você receberá seu código de confirmação.\n\nProtocolo: {{2}}. Até breve!",
    "cliente_aprovado": "Olá, {{1}}! Seu agendamento foi aprovado.\n\nServiço: {{2}}\nQuando: {{3}}\n\n"
        "Você receberá um código de confirmação na próxima mensagem. Informe-o em {{4}} para confirmar seu horário.",
    "cliente_confirmado": "Tudo certo, {{1}}! Seu horário está confirmado: {{2}} em {{3}}. Esperamos por você.",
    "cliente_cancelado": "Olá, {{1}}. Seu agendamento de {{2}} em {{3}} foi cancelado.\nMotivo: {{4}}\n\nPara escolher outro horário, acesse nosso site.",
    "cliente_alterado": "Olá, {{1}}. Seu agendamento de {{2}} mudou para {{3}}.\n\nEm caso de dúvida, responda pelo nosso contato.",
}
AUTH_TEMPLATE_LABEL = "codigo_confirmacao"


def setting(name, default=""):
    return os.environ.get(name, default).strip()


def configured():
    return bool(setting("WHATSAPP_TOKEN") and setting("WHATSAPP_PHONE_NUMBER_ID"))


def international(phone):
    """Os telefones são guardados com DDD; a API exige o código do país."""
    return phone if len(phone) > 11 else "55" + phone


def clean(value):
    # A Meta recusa parâmetros com quebra de linha, tabulação ou vazios.
    return " ".join(str(value).split())[:300] or "-"


def render(name, params):
    text = TEMPLATES[name]
    for i, p in enumerate(params, 1):
        text = text.replace("{{%d}}" % i, clean(p))
    return text


def payload(phone, name, params, code=None):
    if code:  # modelo de autenticação: o código vai no corpo e no botão "copiar"
        template = setting("WHATSAPP_AUTH_TEMPLATE", AUTH_TEMPLATE_LABEL)
        components = [
            {"type": "body", "parameters": [{"type": "text", "text": code}]},
            {"type": "button", "sub_type": "url", "index": "0",
             "parameters": [{"type": "text", "text": code}]},
        ]
    else:
        template = name
        components = [{"type": "body", "parameters": [{"type": "text", "text": clean(p)} for p in params]}]
    return {
        "messaging_product": "whatsapp", "to": international(phone), "type": "template",
        "template": {"name": template, "language": {"code": setting("WHATSAPP_LANG", "pt_BR")},
                     "components": components},
    }


def queue(q, appointment_id, recipient, phone, name, params=(), code=None):
    """Registra a mensagem dentro da transação e devolve o envio para depois do commit."""
    if not phone:
        return None
    preview = "Código de confirmação (oculto por segurança)" if code else render(name, params)
    status = "enviando" if configured() else "nao_configurado"
    row = q("INSERT INTO messages (appointment_id, at, recipient, phone, template, preview, status) "
            "VALUES (%s,%s,%s,%s,%s,%s,%s) RETURNING id",
            (appointment_id, now().isoformat(), recipient, phone,
             AUTH_TEMPLATE_LABEL if code else name, preview, status))[0]
    if not configured():
        return None
    return row["id"], payload(phone, name, params, code)


def _deliver(jobs):
    base = setting("WHATSAPP_API_BASE", "https://graph.facebook.com")
    version = setting("WHATSAPP_API_VERSION", "v23.0")
    url = f"{base}/{version}/{setting('WHATSAPP_PHONE_NUMBER_ID')}/messages"
    for message_id, body in jobs:
        status, error, wa_id = "falhou", "", None
        try:
            r = requests.post(url, json=body, timeout=15,
                              headers={"Authorization": "Bearer " + setting("WHATSAPP_TOKEN")})
            data = r.json()
            if r.ok and data.get("messages"):
                status, wa_id = "aceito", data["messages"][0].get("id")
            else:
                error = data.get("error", {}).get("message", f"HTTP {r.status_code}")
        except (requests.RequestException, ValueError) as exc:
            error = type(exc).__name__
        if error:
            log.warning("WhatsApp falhou (mensagem %s): %s", message_id, error)
        with db.tx() as q:
            q("UPDATE messages SET status=%s, error=%s, wa_id=%s WHERE id=%s",
              (status, error[:300], wa_id, message_id))


def dispatch(jobs):
    """Envia em segundo plano, em ordem, sem atrasar a resposta ao usuário."""
    jobs = [j for j in jobs if j]
    if jobs:
        threading.Thread(target=_deliver, args=(jobs,), daemon=True).start()
