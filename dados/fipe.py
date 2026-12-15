"""Tabela FIPE pela API pública da Parallelum (fipe.parallelum.com.br, v2).

Sem token a API dá o preço atual e os 2 meses anteriores (500 consultas/dia). Com FIPE_TOKEN (assinatura em
fipe.api.br) libera o histórico longo. O BI guarda cada mês consultado em FipePreco: o histórico cresce sozinho,
mês a mês, e é a base da depreciação na ficha do carro.
"""
import logging
import re
import unicodedata
from datetime import date
from decimal import Decimal

import requests
from django.conf import settings
from django.core.cache import cache

from .models import FipeCarro, FipePreco

log = logging.getLogger(__name__)
BASE = "https://fipe.parallelum.com.br/api/v2/cars"
MESES = {m: i + 1 for i, m in enumerate(["janeiro", "fevereiro", "março", "abril", "maio", "junho", "julho",
                                         "agosto", "setembro", "outubro", "novembro", "dezembro"])}


class FipeErro(Exception):
    pass


def _get(caminho, cache_seg=0):
    chave = "fipe:" + caminho
    if cache_seg and (v := cache.get(chave)) is not None:
        return v
    h = {"X-Subscription-Token": settings.FIPE_TOKEN} if settings.FIPE_TOKEN else {}
    try:
        r = requests.get(BASE + caminho, headers=h, timeout=10)
    except requests.RequestException as e:
        raise FipeErro("Não foi possível falar com a tabela FIPE agora.") from e
    if r.status_code == 429:
        raise FipeErro("Limite diário de consultas à FIPE atingido. Tente amanhã.")
    if r.status_code >= 400:
        raise FipeErro(f"A tabela FIPE respondeu com erro ({r.status_code}).")
    v = r.json()
    if cache_seg:
        cache.set(chave, v, cache_seg)
    return v


def valor(txt):
    """'R$ 98.397,00' -> Decimal('98397.00')"""
    return Decimal(re.sub(r"[^\d,]", "", txt or "0").replace(",", ".") or "0")


def mes_ref(txt):
    """'dezembro de 2026' ou 'dezembro/2026' -> date(2026, 12, 1)"""
    m = re.match(r"\s*([a-zç]+)\D+(\d{4})", (txt or "").lower())
    if not m or m.group(1) not in MESES:
        raise FipeErro(f"Mês de referência inesperado: {txt!r}")
    return date(int(m.group(2)), MESES[m.group(1)], 1)


def _sem_acento(s):
    return "".join(c for c in unicodedata.normalize("NFD", s or "") if unicodedata.category(c) != "Mn").lower()


def marcas():
    return _get("/brands", 86400)


def marca_do_carro(nome):
    """Código FIPE da marca que bate com a marca do Revenda Mais (ex.: 'Volkswagen' -> 'VW - VolksWagen')."""
    alvo = _sem_acento(nome).strip()
    if not alvo:
        return None
    lista = marcas()
    for m in lista:
        n = _sem_acento(m["name"])
        if n == alvo or alvo in n.split(" - ") or n.endswith(" - " + alvo):
            return m["code"]
    for m in lista:
        if alvo in _sem_acento(m["name"]):
            return m["code"]
    return None


def modelos(marca):
    return _get(f"/brands/{int(marca)}/models", 86400)


def anos(marca, modelo):
    return _get(f"/brands/{int(marca)}/models/{int(modelo)}/years", 86400)


def consulta(marca, modelo, ano):
    """Preço do mês atual para a escolha da lista (traz o código FIPE)."""
    if not re.fullmatch(r"\d{4}-\d", ano or ""):
        raise FipeErro("Ano inválido.")
    return _get(f"/brands/{int(marca)}/models/{int(modelo)}/years/{ano}")


def atualizar(codigo_fipe, ano):
    """Busca o histórico (atual + meses anteriores que a API liberar) e grava em FipePreco. Devolve quantos meses."""
    if not re.fullmatch(r"\d{6}-\d", codigo_fipe or "") or not re.fullmatch(r"\d{4}-\d", ano or ""):
        raise FipeErro("Código FIPE inválido.")
    d = _get(f"/{codigo_fipe}/years/{ano}/history")
    n = 0
    for p in d.get("priceHistory") or []:
        FipePreco.objects.update_or_create(codigo_fipe=codigo_fipe, ano_fipe=ano, mes=mes_ref(p["month"]),
                                           defaults={"valor": valor(p["price"])})
        n += 1
    return n


def vincular(codigo, codigo_fipe, ano, descricao=""):
    n = atualizar(codigo_fipe, ano)
    FipeCarro.objects.update_or_create(codigo=codigo, defaults={"codigo_fipe": codigo_fipe, "ano_fipe": ano,
                                                                 "descricao": descricao[:200]})
    return n


def precos(vinculo, atualizar_se_preciso=True):
    """Histórico do carro, do mais antigo ao mais novo. Se o mês corrente ainda não foi consultado, consulta agora
    (uma vez por dia, no máximo) — assim o histórico mensal se monta sem precisar de tarefa agendada."""
    qs = FipePreco.objects.filter(codigo_fipe=vinculo.codigo_fipe, ano_fipe=vinculo.ano_fipe)
    hoje = date.today()
    if atualizar_se_preciso and not qs.filter(mes=date(hoje.year, hoje.month, 1)).exists():
        chave = f"fipe-tentou:{vinculo.codigo_fipe}:{vinculo.ano_fipe}:{hoje}"
        if cache.add(chave, 1, 86400):
            try:
                atualizar(vinculo.codigo_fipe, vinculo.ano_fipe)
            except FipeErro as e:
                log.info("FIPE: %s", e)
    return list(qs.order_by("mes"))
