"""Recebe os avisos (webhooks) dos Alertas do Revenda Mais: Conf. Gerais → Alertas → Entrada/Saída de estoque.

URL cadastrada no Revenda Mais: https://<domínio>/webhook/revenda-mais/<REVENDA_WEBHOOK_TOKEN>/entrada/
(e .../saida/). O token na URL é a autenticação, porque o Revenda Mais não deixa configurar cabeçalhos.
"""
import hmac
import json
import logging

from django.conf import settings
from django.http import Http404, JsonResponse
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_http_methods

from .models import WebhookRevenda

log = logging.getLogger(__name__)
LIMITE_BYTES = 1024 * 1024  # 1 MB por aviso


def _token_valido(token):
    esperado = settings.REVENDA_WEBHOOK_TOKEN
    return bool(esperado) and hmac.compare_digest(token.encode(), esperado.encode())


def _ip(request):
    encaminhado = request.META.get("HTTP_X_FORWARDED_FOR", "")
    return (encaminhado.split(",")[0].strip() or request.META.get("REMOTE_ADDR", ""))[:45]


def _ler(request, texto):
    ct = request.content_type or ""
    if "json" in ct or texto.lstrip()[:1] in ("{", "["):
        try:
            return json.loads(texto)
        except ValueError:
            return None
    if ct in ("application/x-www-form-urlencoded", "multipart/form-data"):
        return {k: v if len(v) > 1 else v[0] for k, v in request.POST.lists()}
    return None


@csrf_exempt
@require_http_methods(["GET", "POST"])
def receber(request, token, tipo=""):
    if not _token_valido(token) or tipo not in ("", "entrada", "saida"):
        raise Http404
    if request.method == "GET":  # o Revenda Mais (ou alguém) testando se a URL responde
        return JsonResponse({"ok": True})
    if int(request.META.get("CONTENT_LENGTH") or 0) > LIMITE_BYTES:
        return JsonResponse({"ok": False, "erro": "corpo grande demais"}, status=413)
    bruto = request.body[:LIMITE_BYTES]
    texto = bruto.decode("utf-8", errors="replace")
    aviso = WebhookRevenda.objects.create(
        tipo=tipo, content_type=(request.content_type or "")[:120], corpo=texto, dados=_ler(request, texto),
        ip=_ip(request), user_agent=request.META.get("HTTP_USER_AGENT", "")[:300],
    )
    log.info("webhook Revenda Mais recebido: id=%s tipo=%s bytes=%s", aviso.id, tipo or "-", len(bruto))
    return JsonResponse({"ok": True, "id": aviso.id})
