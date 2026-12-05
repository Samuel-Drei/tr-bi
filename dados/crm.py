"""Botão "Abrir CRM": login automático no CRM (Supabase Auth) para o grupo "Donos".

O BI pede ao Supabase um link mágico de uso único (Admin API) e redireciona o usuário para ele.
A chave service_role fica só no servidor. O link funciona como senha temporária: nunca é registrado em log.
Nenhum usuário é criado: o e-mail precisa já existir (e estar ativo) no CRM.
"""
import logging

import requests
from django.conf import settings
from django.contrib.auth.decorators import login_required
from django.http import HttpResponseForbidden
from django.shortcuts import redirect, render
from django.views.decorators.cache import never_cache

log = logging.getLogger(__name__)
GRUPO = "Donos"


def configurado():
    return bool(settings.SUPABASE_URL and settings.SUPABASE_SERVICE_ROLE_KEY and settings.CRM_URL)


def e_dono(user):
    return user.is_authenticated and user.groups.filter(name=GRUPO).exists()


def _headers():
    key = settings.SUPABASE_SERVICE_ROLE_KEY
    if key.startswith("sb_secret_"):  # chave secreta nova: não é JWT, vai só em apikey
        return {"apikey": key}
    return {"apikey": key, "Authorization": f"Bearer {key}"}  # service_role legada (JWT)


def _conta_crm(email):
    """Devolve a conta do CRM com esse e-mail (dict) ou None. Só consulta; não cria nada."""
    pagina, por_pagina = 1, 1000
    while True:
        r = requests.get(f"{settings.SUPABASE_URL}/auth/v1/admin/users", headers=_headers(),
                         params={"page": pagina, "per_page": por_pagina}, timeout=10)
        r.raise_for_status()
        usuarios = r.json().get("users", [])
        for u in usuarios:
            if (u.get("email") or "").strip().lower() == email:
                return u
        if len(usuarios) < por_pagina:
            return None
        pagina += 1


def _perfil_ativo(user_id):
    r = requests.get(f"{settings.SUPABASE_URL}/rest/v1/profiles", headers=_headers(),
                     params={"id": f"eq.{user_id}", "select": "active"}, timeout=10)
    r.raise_for_status()
    linhas = r.json()
    return bool(linhas and linhas[0].get("active"))


def _aviso(request, texto, status):
    return render(request, "crm_sem_conta.html", {"texto": texto}, status=status)


@never_cache
@login_required
def abrir_crm(request):
    if not e_dono(request.user):
        return HttpResponseForbidden()
    if not configurado():
        return _aviso(request, "A integração com o CRM ainda não foi configurada. Fale com o administrador.", 503)
    email = (request.user.email or "").strip().lower()
    if not email:
        return _aviso(request, "Seu e-mail não tem conta no CRM. Peça ao administrador.", 403)
    try:
        conta = _conta_crm(email)
        if conta is None:
            return _aviso(request, "Seu e-mail não tem conta no CRM. Peça ao administrador.", 403)
        if not _perfil_ativo(conta["id"]):
            return _aviso(request, "Sua conta no CRM está inativa. Peça ao administrador.", 403)
        r = requests.post(f"{settings.SUPABASE_URL}/auth/v1/admin/generate_link", headers=_headers(),
                          json={"type": "magiclink", "email": email, "redirect_to": settings.CRM_URL}, timeout=10)
        if r.status_code in (404, 422):
            return _aviso(request, "Seu e-mail não tem conta no CRM. Peça ao administrador.", 403)
        r.raise_for_status()
        link = r.json().get("action_link", "")
    except (requests.RequestException, ValueError, KeyError) as exc:
        log.warning("abrir_crm: falha ao falar com o Supabase (%s)", type(exc).__name__)  # sem corpo, sem link
        return _aviso(request, "Não foi possível abrir o CRM agora. Tente de novo em instantes.", 502)
    if not link.startswith(f"{settings.SUPABASE_URL}/auth/v1/verify"):
        log.warning("abrir_crm: link de login com destino inesperado; descartado")
        return _aviso(request, "Não foi possível abrir o CRM agora. Tente de novo em instantes.", 502)
    resp = redirect(link)
    resp["Referrer-Policy"] = "no-referrer"
    return resp
