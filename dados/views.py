import csv
from collections import defaultdict
from datetime import date, datetime
from decimal import Decimal

from django.conf import settings
from django.contrib.auth.decorators import login_required
from django.db.models import Count, Sum
from django.http import HttpResponse
from django.shortcuts import render

from .models import (Dre, EstoqueSnapshot, Importacao, NotaVenda, Veiculo, VendaCanal,
                     VendasVendedorMes)

MES = ["jan", "fev", "mar", "abr", "mai", "jun", "jul", "ago", "set", "out", "nov", "dez"]
MES_LONGO = ["janeiro", "fevereiro", "março", "abril", "maio", "junho", "julho",
             "agosto", "setembro", "outubro", "novembro", "dezembro"]
CORES = ["#f5a623", "#1f2937", "#16c79a", "#fb7185", "#c9bfa5"]
PERIODOS = {"mes": 1, "3m": 3, "6m": 6, "ano": 0}
PERIODO_CURTO = {"mes": "Mês", "3m": "3 meses", "6m": "6 meses", "ano": "Ano"}
PERIODO_ROTULO = {"mes": "Mês atual", "3m": "Últimos 3 meses", "6m": "Últimos 6 meses", "ano": "Ano todo"}


def brl(v, compacto=False):
    v = float(v or 0)
    if compacto and abs(v) >= 1_000_000:
        return f"R$ {v / 1_000_000:.2f} mi".replace(".", ",")
    s = f"{abs(v):,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
    return f"{'-' if v < 0 else ''}R$ {s}"


def ym(d):
    return d.year * 12 + d.month - 1


def ym_to_date(i):
    return date(i // 12, i % 12 + 1, 1)


def delta(atual, anterior):
    if not anterior:
        return None
    return round((float(atual) - float(anterior)) / abs(float(anterior)) * 100, 1)


def soma_nf(ini_ym, fim_ym):
    """Totais das vendas com nota (CFOP 5102) entre dois índices de mês, inclusive."""
    ini, fim = ym_to_date(ini_ym), ym_to_date(fim_ym + 1)
    qs = NotaVenda.objects.filter(cfop="5102", dt_venda__gte=ini, dt_venda__lt=fim)
    a = qs.aggregate(v=Sum("valor_venda"), c=Sum("valor_compra"), i=Sum("icms"), p=Sum("pis"),
                     cf=Sum("cofins"), ir=Sum("irpj"), cs=Sum("csll"), n=Count("codigo", distinct=True))
    z = Decimal(0)
    imp = sum((a[k] or z) for k in ("i", "p", "cf", "ir", "cs"))
    v, c = a["v"] or z, a["c"] or z
    return {"venda": v, "compra": c, "impostos": imp, "lucro": v - c - imp, "n": a["n"] or 0}


def dre_mensal():
    """Totais do DRE (Revenda Mais) por índice de mês: receita, custo dos veículos, margem, outras receitas,
    despesas e resultado. Fonte oficial do faturamento enquanto não houver notas fiscais importadas."""
    z = Decimal(0)
    out = defaultdict(lambda: {"venda": z, "compra": z, "margem": z, "outras": z, "despesas": z, "n": 0})
    try:
        linhas = list(Dre.objects.filter(total=False).values_list("mes", "grupo", "conta", "valor"))
    except Exception:  # tabela ausente (banco local sem DRE)
        linhas = []
    for mes, grupo, conta, valor in linhas:
        d = out[ym(mes)]
        if conta == "RECEITA COM VENDAS":
            d["venda"] += valor
        elif conta in ("ENTRADA DAS MERCADORIAS VENDIDAS", "CUSTO DE LANÇAMENTOS"):
            d["compra"] -= valor
        elif conta == "MARGEM BRUTA":
            d["margem"] += valor
        elif conta == "TOTAL DE VENDAS DO MÊS":
            d["n"] += int(valor)
        elif grupo == "Outras Receitas":
            d["outras"] += valor
        elif grupo == "Despesas":
            d["despesas"] -= valor
    for d in out.values():
        d["lucro"] = d["margem"] + d["outras"] - d["despesas"]
    return out


def soma_dre(dre, ini_ym, fim_ym):
    z = Decimal(0)
    tot = {"venda": z, "compra": z, "margem": z, "outras": z, "despesas": z, "lucro": z, "n": 0, "meses": 0}
    for m in range(ini_ym, fim_ym + 1):
        if m in dre:
            tot["meses"] += 1
            for k in ("venda", "compra", "margem", "outras", "despesas", "lucro", "n"):
                tot[k] += dre[m][k]
    return tot


@login_required
def painel(request):
    p = request.GET.get("p", "mes")
    if p not in PERIODOS:
        p = "mes"

    # referência: último mês com vendas (relatório por vendedor); o mês corrente ainda não fechou
    dre = dre_mensal()
    ult_v = VendasVendedorMes.objects.order_by("-ano", "-mes").values_list("ano", "mes").first()
    ref = ult_v[0] * 12 + ult_v[1] - 1 if ult_v else ym(date.today())
    ultima = ym_to_date(ref)
    meses_p = PERIODOS[p] or (ultima.month)
    ini, fim = ref - meses_p + 1, ref
    ini_ant, fim_ant = ini - meses_p, ini - 1

    atual, anterior = soma_dre(dre, ini, fim), soma_dre(dre, ini_ant, fim_ant)

    # séries mensais (meses com DRE até a referência) -------------------------------------------
    meses_dre = sorted(m for m in dre if m <= ref and dre[m]["venda"])
    serie_meses = list(range(meses_dre[0], ref + 1)) if meses_dre else [ref]
    mensal = {m: soma_dre(dre, m, m) for m in serie_meses}
    rot = [f"{MES[m % 12]}/{str(m // 12)[2:]}" for m in serie_meses]

    # estoque ----------------------------------------------------------------------------------
    data_ref = EstoqueSnapshot.objects.order_by("-data_ref").values_list("data_ref", flat=True).first()
    est = list(EstoqueSnapshot.objects.filter(data_ref=data_ref)) if data_ref else []
    n_est = len(est)
    custo_est = sum((e.custo_total for e in est), Decimal(0))
    dias_med = round(sum(e.dias for e in est) / n_est) if n_est else 0
    entradas = defaultdict(int)
    for d in Veiculo.objects.filter(dt_compra__isnull=False).values_list("dt_compra", flat=True):
        entradas[ym(d)] += 1
    ent_serie = [entradas.get(m, 0) for m in serie_meses]

    def pct(k):
        return round(100 * k / n_est) if n_est else 0

    comp = [
        ("Até 60 dias", pct(sum(1 for e in est if e.dias <= 60))),
        ("Até 90 dias", pct(sum(1 for e in est if e.dias <= 90))),
        ("Margem positiva", pct(sum(1 for e in est if e.margem > 0))),
        ("Margem ≥ 10%", pct(sum(1 for e in est if e.custo_total and e.margem / e.custo_total >= Decimal("0.10")))),
    ]
    score = round(sum(c[1] for c in comp) / len(comp)) if comp else 0
    selo = "Bom" if score >= 70 else ("Atenção" if score >= 50 else "Crítico")
    lim = settings.DIAS_PARADO
    parados = [e for e in est if e.dias > lim]
    parados_valor = sum((e.custo_total for e in parados), Decimal(0))

    # vendas por vendedor / origem --------------------------------------------------------------
    linhas = list(VendasVendedorMes.objects.all())
    por_v = defaultdict(lambda: defaultdict(int))
    por_origem = defaultdict(int)
    total_p = total_ant = 0
    for l in linhas:
        m = l.ano * 12 + l.mes - 1
        por_v[l.vendedor][m] += l.qtd
        if ini <= m <= fim:
            total_p += l.qtd
            por_origem[l.origem] += l.qtd
        if ini_ant <= m <= fim_ant:
            total_ant += l.qtd
    vend_rows = []
    for nome, d in por_v.items():
        if nome.upper().startswith("VENDAS FEIR"):
            continue
        atu = sum(q for m, q in d.items() if ini <= m <= fim)
        ant = sum(q for m, q in d.items() if ini_ant <= m <= fim_ant)
        if atu == 0 and ant == 0:
            continue
        vend_rows.append({
            "nome": nome, "atual": atu, "delta": atu - ant,
            "part": round(100 * atu / total_p) if total_p else 0,
            "serie": [d.get(m, 0) for m in serie_meses],
            "ano": sum(d.values()),
        })
    vend_rows.sort(key=lambda r: (-r["atual"], -r["ano"]))
    vend_todos = list(vend_rows)
    vend_rows = vend_rows[:4]

    # composição (donut) -----------------------------------------------------------------------
    def top(d, n=4):
        itens = sorted(d.items(), key=lambda x: -x[1])
        if len(itens) > n:
            itens = itens[:n] + [("Outros", sum(v for _, v in itens[n:]))]
        return itens

    ini_d, fim_d = ym_to_date(ini), ym_to_date(fim + 1)
    por_canal = defaultdict(int)
    for c, n in VendaCanal.objects.values_list("canal").annotate(n=Count("id")):
        por_canal[c.title()] += n
    por_pessoa = defaultdict(int)
    for m in Veiculo.objects.filter(situacao="Vendido", dt_venda__gte=ini_d, dt_venda__lt=fim_d).values_list("marcador", flat=True):
        k = "Pessoa Física" if m.startswith("PF") else "Pessoa Jurídica" if m.startswith("PJ") else \
            "Consignado" if "CONSIG" in m else "Outros"
        por_pessoa[k] += 1
    abas = {}
    for chave, titulo, dados in (("origem", "Por Origem", por_origem), ("canal", "Por Canal", por_canal),
                                 ("pessoa", "Por Cliente", por_pessoa)):
        if chave == "canal" and not dados:  # sem relatório "Canal de Venda": esconde a aba
            continue
        itens = top({k.title() if k.isupper() else k: v for k, v in dados.items()})
        tot = sum(v for _, v in itens)
        abas[chave] = {"titulo": titulo, "total": tot, "itens": [
            {"nome": n, "valor": v, "pct": round(100 * v / tot) if tot else 0, "cor": CORES[i]}
            for i, (n, v) in enumerate(itens)]}

    # últimas movimentações ---------------------------------------------------------------------
    from .paginas import _origem  # import tardio: paginas importa este módulo
    mov = []
    for v in VendaCanal.objects.order_by("-dt_venda", "-id")[:4]:
        mov.append({"titulo": v.modelo.title()[:30], "sub": f"Venda · {v.placa} · {v.vendedor.title().split(' ')[0]}",
                    "valor": _origem(v.canal), "tipo": "pos", "data": v.dt_venda.strftime("%d/%m/%Y")})

    def sem(k):  # período sem DRE carregado
        return None if not atual["meses"] else brl(atual[k], True)
    kpis = [
        {"nome": "Faturamento", "valor": sem("venda") or "—", "delta": delta(atual["venda"], anterior["venda"]) if anterior["meses"] == atual["meses"] else None,
         "serie": [float(mensal[m]["venda"]) for m in serie_meses], "cor": "#16c79a", "icone": "badge-dollar-sign", "tom": "indigo", "sobe_bom": True},
        {"nome": "Margem bruta", "valor": sem("margem") or "—", "delta": delta(atual["margem"], anterior["margem"]) if anterior["meses"] == atual["meses"] else None,
         "serie": [float(mensal[m]["margem"]) for m in serie_meses], "cor": "#f5a623", "icone": "trending-up", "tom": "indigo", "sobe_bom": True},
        {"nome": "Lucro (após despesas)", "valor": sem("lucro") or "—", "delta": delta(atual["lucro"], anterior["lucro"]) if anterior["meses"] == atual["meses"] else None,
         "serie": [float(mensal[m]["lucro"]) for m in serie_meses], "cor": "#0e9f78", "icone": "wallet", "tom": "indigo", "sobe_bom": True},
        {"nome": "Estoque atual", "valor": brl(custo_est, True), "chip": f"{n_est} veículos",
         "serie": ent_serie, "cor": "#f5a524", "icone": "warehouse", "tom": "orange", "sobe_bom": True,
         "sub": f"{dias_med} dias em média"},
    ]
    for k in kpis:
        d = k.get("delta")
        if d is not None:
            k["abs"], k["seta"], k["bom"] = abs(d), ("↑" if d >= 0 else "↓"), (d >= 0) == k["sobe_bom"]
    if request.GET.get("csv"):
        num = lambda v: f"{float(v):.2f}".replace(".", ",")
        resp = HttpResponse(content_type="text/csv; charset=utf-8")
        resp["Content-Disposition"] = f'attachment; filename="resumo-{p}.csv"'
        resp.write("﻿")
        w = csv.writer(resp, delimiter=";")
        w.writerow(["Período", f"{MES[ini % 12]}/{ini // 12} a {MES[fim % 12]}/{fim // 12}"])
        w.writerow(["Comparado com", f"{MES[ini_ant % 12]}/{ini_ant // 12} a {MES[fim_ant % 12]}/{fim_ant // 12}"])
        w.writerow([])
        w.writerow(["Indicador", "Período", "Período anterior"])
        w.writerow(["Faturamento (DRE)", num(atual["venda"]), num(anterior["venda"])])
        w.writerow(["Custo dos veículos", num(atual["compra"]), num(anterior["compra"])])
        w.writerow(["Margem bruta", num(atual["margem"]), num(anterior["margem"])])
        w.writerow(["Outras receitas", num(atual["outras"]), num(anterior["outras"])])
        w.writerow(["Despesas", num(atual["despesas"]), num(anterior["despesas"])])
        w.writerow(["Lucro após despesas", num(atual["lucro"]), num(anterior["lucro"])])
        w.writerow(["Vendas (DRE)", atual["n"], anterior["n"]])
        w.writerow(["Vendas (relatório por vendedor)", total_p, total_ant])
        w.writerow(["Estoque atual (custo)", num(custo_est), ""])
        w.writerow(["Veículos em estoque", n_est, ""])
        w.writerow([])
        w.writerow(["Vendedor", "Vendas no período", "Variação", "Participação %"])
        for r in vend_todos:
            w.writerow([r["nome"], r["atual"], r["delta"], r["part"]])
        return resp

    imp = Importacao.objects.order_by("-criado_em").first()
    hora = datetime.now().hour
    ctx = {
        "ativo": "painel", "alertas": len(parados) or None,
        "saudacao": "Bom dia" if hora < 12 else "Boa tarde" if hora < 18 else "Boa noite",
        "periodo": p, "periodos": list(PERIODO_CURTO.items()),
        "periodo_txt": f"{MES[ini % 12]}/{ini // 12} – {MES[fim % 12]}/{fim // 12}" if ini != fim else f"{MES[ini % 12]}/{ini // 12}",
        "periodo_ant_txt": f"{MES[ini_ant % 12]}/{ini_ant // 12} – {MES[fim_ant % 12]}/{fim_ant // 12}" if ini_ant != fim_ant else f"{MES[ini_ant % 12]}/{ini_ant // 12}",
        "kpis": kpis,
        "grafico": {"labels": rot, "receita": [float(mensal[m]["venda"]) for m in serie_meses],
                    "custo": [float(mensal[m]["compra"]) for m in serie_meses],
                    "lucro": [float(mensal[m]["lucro"]) for m in serie_meses]},
        "dre_meses": f"{rot[0]} a {rot[-1]}" if meses_dre else None, "total_vendas": total_p,
        "lucro_serie": [float(mensal[m]["lucro"]) for m in serie_meses],
        "saude": {"score": score, "selo": selo, "comp": comp, "parados": len(parados),
                  "parados_valor": brl(parados_valor, True), "tem": bool(n_est), "lim": lim},
        "vendedores": vend_rows, "abas": abas, "mov": mov,
        "ultima_importacao": imp.criado_em.strftime("%d/%m %H:%M") if imp else "—",
        "data_estoque": data_ref.strftime("%d/%m/%Y") if data_ref else "—",
    }
    return render(request, "dados/painel.html", ctx)


def csrf_falhou(request, reason=""):
    """Formulário com código de segurança vencido (página aberta há muito tempo, login em outra aba,
    servidor reiniciado). Em vez da página 403 do Django, volta para a tela certa com um aviso."""
    from django.contrib import messages
    from django.shortcuts import redirect
    if request.user.is_authenticated:
        if request.path.rstrip("/").endswith("sair"):
            from django.contrib.auth import logout
            logout(request)
            return redirect("login")
        messages.warning(request, "A página estava desatualizada. Tente de novo.")
        return redirect(request.path if not request.path.startswith("/admin") else "painel")
    messages.warning(request, "A página de login estava desatualizada. Entre de novo.")
    return redirect("login")
