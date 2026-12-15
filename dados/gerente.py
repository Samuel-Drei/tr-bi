"""Tela da gerente de vendas: resumo do mês, carros parados (+80 dias) com ideias, ficha do carro e bancos x metas."""
from collections import defaultdict
from datetime import date
from decimal import Decimal
from functools import wraps

from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db import DatabaseError, connection
from django.db.models import Count, Sum
from django.http import Http404, HttpResponseForbidden, JsonResponse
from django.shortcuts import redirect, render
from django.urls import reverse
from django.views.decorators.http import require_POST

from . import fipe
from .models import (Dre, EstoqueSnapshot, Financiamento, FipeCarro, FipeRevenda, IdeiaCarro, MetaBanco, Veiculo)
from .views import MES, MES_LONGO, brl

GRUPO = "Gerente"


def pode_editar(user):
    """Metas por banco e acesso ao financeiro: gerente, donos e administradores."""
    return user.is_staff or user.groups.filter(name__in=(GRUPO, "Donos")).exists()


def restrito_financeiro(view):
    """Financeiro, Despesas e Fechamentos (resultado, gastos, margens): só Donos, Gerente e admin.
    Os demais voltam para o início com um aviso. Usar abaixo de @login_required."""
    @wraps(view)
    def wrapper(request, *args, **kwargs):
        if not pode_editar(request.user):
            messages.warning(request, "Os números financeiros são restritos aos donos e à gerência.")
            return redirect("inicio")
        return view(request, *args, **kwargs)
    return wrapper


def e_gerente(user):
    return user.is_authenticated and user.groups.filter(name=GRUPO).exists()


def _mes(txt, padrao):
    try:
        d = date.fromisoformat(txt)
        return date(d.year, d.month, 1)
    except (TypeError, ValueError):
        return padrao


def _mes_ant(m):
    return date(m.year - (m.month == 1), (m.month - 2) % 12 + 1, 1)


def _prox(m):
    return date(m.year + (m.month == 12), m.month % 12 + 1, 1)


def _rot(m):
    return f"{MES_LONGO[m.month - 1].capitalize()}/{m.year}"


def _dre_mes(m):
    """Vendas e receita do mês pelo DRE do Revenda Mais (atualizado todo dia)."""
    try:
        linhas = dict(Dre.objects.filter(mes=m, total=False, conta__in=(
            "TOTAL DE VENDAS DO MÊS", "RECEITA COM VENDAS", "MARGEM BRUTA")).values_list("conta", "valor"))
    except DatabaseError:
        return None
    if not linhas:
        return None
    return {"vendas": int(linhas.get("TOTAL DE VENDAS DO MÊS", 0)), "receita": linhas.get("RECEITA COM VENDAS", 0),
            "margem": linhas.get("MARGEM BRUTA", 0)}


def _meta_loja(m):
    """Soma das metas de venda dos vendedores no CRM (visão dados_metaloja sobre public.goals). None se não houver."""
    if connection.vendor != "postgresql":
        return None
    try:
        with connection.cursor() as cur:
            cur.execute("select to_regclass('dados_metaloja') is not null")
            if not cur.fetchone()[0]:
                return None
            cur.execute("select meta from dados_metaloja where mes = %s", [m])
            r = cur.fetchone()
    except DatabaseError:
        return None
    return int(r[0]) if r and r[0] else None


def _parados():
    ref = EstoqueSnapshot.objects.order_by("-data_ref").values_list("data_ref", flat=True).first()
    if not ref:
        return [], None
    est = list(EstoqueSnapshot.objects.filter(data_ref=ref).order_by("-dias"))
    return est, ref


def bancos_do_mes(m):
    """Realizado x meta por banco no mês: carros financiados (vendas FINSP do CRM) e meta combinada."""
    qs = Financiamento.objects.filter(sold_at__gte=m, sold_at__lt=_prox(m)).exclude(tipo="REFIN")
    real = {b: (n, v) for b, n, v in qs.values_list("banco").annotate(n=Count("id"), v=Sum("financiado"))
            .values_list("banco", "n", "v")}
    metas = dict(MetaBanco.objects.filter(mes=m).values_list("banco", "meta"))
    # bancos usados nos últimos 6 meses também aparecem (para lançar a meta mesmo sem venda ainda)
    ini6 = m
    for _ in range(5):
        ini6 = _mes_ant(ini6)
    recentes = set(Financiamento.objects.filter(sold_at__gte=ini6, sold_at__lt=_prox(m)).exclude(tipo="REFIN")
                   .values_list("banco", flat=True).distinct())
    nomes = {b for b in set(real) | set(metas) | recentes if b}
    linhas = []
    for b in nomes:
        n, v = real.get(b, (0, Decimal(0)))
        meta = metas.get(b)
        linhas.append({
            "banco": b, "qtd": n, "valor": brl(v or 0, True), "meta": meta,
            "pct": min(100, round(100 * n / meta)) if meta else None,
            "pct_real": round(100 * n / meta) if meta else None,
            "falta": max(0, meta - n) if meta else None, "batida": bool(meta) and n >= meta,
        })
    linhas.sort(key=lambda x: (x["meta"] is None, -x["qtd"], x["banco"]))  # com meta primeiro
    tot = sum(x["qtd"] for x in linhas)
    tot_meta = sum(x["meta"] or 0 for x in linhas)
    return {"linhas": linhas, "total": tot, "meta": tot_meta or None,
            "valor": brl(qs.aggregate(v=Sum("financiado"))["v"] or 0, True)}


@login_required
def inicio(request):
    """Depois do login: a gerente cai direto na tela dela; os demais, no painel geral."""
    return redirect("gerente" if e_gerente(request.user) else "painel")


@login_required
def gerente(request):
    hoje = date.today()
    mes_atual = date(hoje.year, hoje.month, 1)
    m = _mes(request.GET.get("m"), mes_atual)
    ant = _mes_ant(m)
    dre, dre_ant = _dre_mes(m), _dre_mes(ant)
    meta_loja = _meta_loja(m)

    est, ref = _parados()
    lim = settings.DIAS_PARADO
    parados = [e for e in est if e.dias > lim]
    ideias = defaultdict(list)
    for i in IdeiaCarro.objects.filter(codigo__in=[e.codigo for e in parados]).order_by("-criado_em"):
        ideias[i.codigo].append(i)
    lista = [{"codigo": e.codigo, "modelo": e.modelo.title(), "marca": e.marca.title(), "ano": e.ano, "placa": e.placa,
              "dias": e.dias, "custo": brl(e.custo_total), "preco": brl(e.valor_venda) if e.valor_venda else "—",
              "margem": brl(e.margem) if e.valor_venda else "—", "neg": bool(e.valor_venda) and e.margem < 0,
              "sem_preco": not e.valor_venda, "ideias": ideias.get(e.codigo, [])[:2], "n_ideias": len(ideias.get(e.codigo, []))}
             for e in parados]
    custo_est = sum((e.custo_total for e in est), Decimal(0))
    parados_custo = sum((e.custo_total for e in parados), Decimal(0))

    vendidos_mes = Veiculo.objects.filter(dt_venda__gte=m, dt_venda__lt=_prox(m)).count()
    entradas_mes = Veiculo.objects.filter(dt_compra__gte=m, dt_compra__lt=_prox(m)).count()
    bancos = bancos_do_mes(m)

    vendas = dre["vendas"] if dre else vendidos_mes
    kpis = {
        "vendas": vendas, "fonte_vendas": "DRE do Revenda Mais" if dre else "estoque (carros com data de venda)",
        "vendas_ant": dre_ant["vendas"] if dre_ant else None,
        "receita": brl(dre["receita"], True) if dre else None,
        "margem": brl(dre["margem"], True) if dre else None,
        "meta": meta_loja, "meta_pct": min(100, round(100 * vendas / meta_loja)) if meta_loja else None,
        "estoque": len(est), "estoque_custo": brl(custo_est, True),
        "dias_med": round(sum(e.dias for e in est) / len(est)) if est else 0,
        "parados": len(parados), "parados_custo": brl(parados_custo, True),
        "parados_pct": round(100 * len(parados) / len(est)) if est else 0,
        "sem_ideia": sum(1 for x in lista if not x["n_ideias"]), "entradas": entradas_mes,
    }
    meses = []
    x = mes_atual
    for _ in range(12):
        meses.append((x.isoformat(), _rot(x)))
        x = _mes_ant(x)
    return render(request, "dados/gerente.html", {
        "ativo": "gerente", "k": kpis, "parados": lista, "lim": lim, "bancos": bancos,
        "m": m.isoformat(), "mes_rotulo": _rot(m), "ant_rotulo": f"{MES[ant.month - 1]}/{ant.year}", "meses": meses,
        "data_estoque": ref.strftime("%d/%m/%Y") if ref else "—", "pode_editar": pode_editar(request.user),
        "ideias_recentes": IdeiaCarro.objects.filter(feito=False)[:6],
    })


@login_required
@require_POST
def metas_banco(request):
    if not pode_editar(request.user):
        return HttpResponseForbidden()
    m = _mes(request.POST.get("m"), None)
    if not m:
        raise Http404
    pares = [(k[5:], v) for k, v in request.POST.items() if k.startswith("meta:")]
    novo = (request.POST.get("novo_banco") or "").strip()[:80]
    if novo:
        pares.append((novo, request.POST.get("novo_meta", "")))
    for banco, v in pares:
        v = (v or "").strip()
        if not banco:
            continue
        if not v:
            MetaBanco.objects.filter(mes=m, banco=banco).delete()
            continue
        if not v.isdigit() or int(v) > 999:
            messages.error(request, f"Meta inválida para {banco}: use um número de carros.")
            continue
        MetaBanco.objects.update_or_create(mes=m, banco=banco, defaults={"meta": int(v)})
    messages.success(request, f"Metas de {_rot(m)} salvas.")
    return redirect(f"{reverse('gerente')}?m={m.isoformat()}#bancos")


# ------------------------------------------------------------------------------------------ ficha do carro
def _carro(codigo):
    e = EstoqueSnapshot.objects.filter(codigo=codigo).order_by("-data_ref").first()
    v = Veiculo.objects.filter(codigo=codigo).first()
    if not e and not v:
        raise Http404("Carro não encontrado")
    return e, v


def _ficha_ctx(request, codigo):
    e, v = _carro(codigo)
    vinc = FipeCarro.objects.filter(codigo=codigo).first()
    hist = fipe.precos(vinc) if vinc else []
    fonte = "api"
    if not hist:  # sem vínculo (ou API fora do ar): FIPE Atual importado do Revenda Mais, mês a mês
        hist = list(FipeRevenda.objects.filter(codigo=codigo).order_by("mes"))
        fonte = "revenda"
    fipe_ctx = None
    if hist:
        atual, primeiro = hist[-1], hist[0]
        anterior = hist[-2] if len(hist) > 1 else None
        dif_mes = atual.valor - anterior.valor if anterior else None
        dif_tot = atual.valor - primeiro.valor
        # barras a partir de 90% do menor valor: a queda mês a mês fica visível
        maior, base = max(h.valor for h in hist), min(h.valor for h in hist) * Decimal("0.9")
        escala = (maior - base) or 1
        fipe_ctx = {
            "atual": brl(atual.valor), "mes": _rot(atual.mes), "fonte": fonte,
            "codigo": vinc.codigo_fipe if vinc else None, "descricao": vinc.descricao if vinc else None,
            "dif_mes": brl(dif_mes) if dif_mes is not None else None, "dif_mes_neg": dif_mes is not None and dif_mes < 0,
            "dif_tot": brl(dif_tot), "dif_tot_neg": dif_tot < 0, "desde": _rot(primeiro.mes),
            "hist": [{"mes": f"{MES[h.mes.month - 1]}/{str(h.mes.year)[2:]}", "valor": brl(h.valor),
                      "w": max(4, round(100 * float(h.valor - base) / float(escala)))} for h in hist],
            "vs_preco": brl(e.valor_venda - atual.valor) if e and e.valor_venda else None,
            "vs_preco_neg": bool(e and e.valor_venda and e.valor_venda < atual.valor),
            "vs_custo": brl(atual.valor - e.custo_total) if e else None,
            "vs_custo_neg": bool(e and atual.valor < e.custo_total),
        }
    elif vinc:
        fipe_ctx = {"codigo": vinc.codigo_fipe, "descricao": vinc.descricao, "sem_preco": True}
    marca = (e.marca if e else v.marca) or ""
    modelo = (e.modelo if e else v.modelo) or ""
    return {
        "codigo": codigo, "e": e, "v": v, "modelo": modelo.title(), "marca": marca.title(),
        "ano": e.ano if e else f"{v.ano_fab or ''}/{v.ano_mod or ''}", "placa": (e.placa if e else v.placa) or "—",
        "cor": ((e.cor if e else v.cor) or "").title(), "dias": e.dias if e else None, "lim": settings.DIAS_PARADO,
        "compra": brl(e.custo_compra) if e else None, "lanc": brl(e.custo_lancamentos) if e else None,
        "total": brl(e.custo_total) if e else None, "preco": brl(e.valor_venda) if e and e.valor_venda else None,
        "margem": brl(e.margem) if e and e.valor_venda else None, "margem_neg": bool(e and e.valor_venda and e.margem < 0),
        "lanc_pct": f"{100 * float(e.custo_lancamentos) / float(e.custo_compra):.1f}%".replace(".", ",") if e and e.custo_compra else None,
        "dt_compra": v.dt_compra.strftime("%d/%m/%Y") if v and v.dt_compra else None,
        "fipe": fipe_ctx, "marca_busca": marca, "modelo_busca": (modelo.split() or [""])[0].title(),
        "ideias": IdeiaCarro.objects.filter(codigo=codigo), "voltar": _seguro(request.GET.get("voltar")) or reverse("gerente"),
    }


@login_required
def ficha(request, codigo):
    ctx = _ficha_ctx(request, codigo)
    tpl = "dados/_ficha.html" if request.GET.get("parcial") else "dados/ficha.html"
    ctx["ativo"] = "gerente"
    return render(request, tpl, ctx)


@login_required
@require_POST
def ideia_nova(request, codigo):
    _carro(codigo)
    texto = (request.POST.get("texto") or "").strip()
    if texto:
        u = request.user
        IdeiaCarro.objects.create(codigo=codigo, texto=texto[:1000], autor=(u.get_full_name() or u.username)[:150])
        messages.success(request, "Ideia registrada.")
    return redirect(_volta(request, codigo))


@login_required
@require_POST
def ideia_feita(request, pk):
    i = IdeiaCarro.objects.filter(pk=pk).first()
    if not i:
        raise Http404
    i.feito = not i.feito
    i.save(update_fields=["feito"])
    return redirect(_volta(request, i.codigo))


def _seguro(url):
    """Só caminhos internos do próprio BI (evita redirecionar para outro site)."""
    url = url or ""
    return url if url.startswith("/") and not url.startswith("//") and "\\" not in url else ""


def _volta(request, codigo):
    return _seguro(request.POST.get("voltar")) or reverse("ficha", args=[codigo])


# ------------------------------------------------------------------------------------------ FIPE
def _json_fipe(fn):
    @login_required
    def w(request, *a, **kw):
        try:
            return JsonResponse(fn(request, *a, **kw), safe=False)
        except fipe.FipeErro as e:
            return JsonResponse({"erro": str(e)}, status=502)
        except (TypeError, ValueError):
            return JsonResponse({"erro": "Parâmetro inválido."}, status=400)
    return w


@_json_fipe
def fipe_marcas(request):
    return {"marcas": fipe.marcas(), "sugerida": fipe.marca_do_carro(request.GET.get("nome", ""))}


@_json_fipe
def fipe_modelos(request):
    return fipe.modelos(request.GET["marca"])


@_json_fipe
def fipe_anos(request):
    return fipe.anos(request.GET["marca"], request.GET["modelo"])


@login_required
@require_POST
def fipe_vincular(request, codigo):
    _carro(codigo)
    try:
        d = fipe.consulta(request.POST.get("marca"), request.POST.get("modelo"), request.POST.get("ano"))
        fipe.vincular(codigo, d["codeFipe"], request.POST.get("ano"), f"{d.get('model', '')} {d.get('modelYear', '')}")
        messages.success(request, f"FIPE vinculada: {d.get('model')} ({d.get('codeFipe')}).")
    except fipe.FipeErro as e:
        messages.error(request, str(e))
    except (KeyError, TypeError, ValueError):
        messages.error(request, "Escolha marca, modelo e ano da FIPE.")
    return redirect(_volta(request, codigo))
