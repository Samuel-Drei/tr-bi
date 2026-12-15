"""Financeiro analítico (DRE do Revenda Mais): receita x despesa com KPIs, despesas por setor > conta com a evolução
mês a mês, outras receitas detalhadas (financiamento, documentos…) e documentação paga pelo cliente x pela loja.

O DRE vem por mês. Lançamento a lançamento e filtro por dia/semana dependem de relatórios que o Revenda Mais
entrega por data (Recebimento, contas pagas): quando forem importados, entram aqui.
"""
import csv
from collections import defaultdict
from datetime import date
from decimal import Decimal

from django.contrib.auth.decorators import login_required
from django.db import DatabaseError
from django.db.models import Count, Sum
from django.http import HttpResponse
from django.shortcuts import render

from .gerente import restrito_financeiro
from .models import Dre, Financiamento
from .views import MES, MES_LONGO, brl, delta, ym, ym_to_date

PRESETS = [("mes", "Mês"), ("3m", "3 meses"), ("6m", "6 meses"), ("ano", "Ano"), ("tudo", "Tudo")]

# Outras receitas agrupadas como a financeira enxerga
GRUPOS_OUTRAS = [
    ("Financiamento", ("RETORNO SOBRE FINANCIAMENTO", "BONUS SOBRE META DE FINANCIAMENTO", "RECEITA PLUS SOBRE FINANCIAMENTOS",
                       "RECEITA TAC SOBRE FINANCIAMENTOS", "RECEITA TIF SOBRE FINANCIAMENTOS", "VENDA DE REFINANCIAMENTO",
                       "RECEITA SOBRE SEGUROS DE FINANCIAMENTO")),
    ("Documentos e transferência", ("RECEITA SOBRE TRANSFERÊNCIA DE DOCUMENTOS",)),
    ("Serviços (lava jato, polimento)", ("RECEITA COM LAVA JATO", "RECEITA COM POLIMENTO")),
    ("Intermediações", ("RECEITA SOBRE INTERMEDIAÇÕES",)),
    ("Financeiras", ("OUTRAS RECEITA FINANCEIRAS", "RECEITA SOBRE APLICAÇÕES FINANCEIRAS")),
    ("Não operacionais", ("OUTRAS RECEITA NÃO OPERACIONAIS",)),
]
# Documentação: o que o cliente pagou à loja x o que a loja pagou
DOC_CLIENTE = ("RECEITA SOBRE TRANSFERÊNCIA DE DOCUMENTOS",)
DOC_LOJA_SETOR = ("DOCUMENTAÇÃO (TRANSFERÊNCIA)",)
DOC_LOJA_CONTA = ("ADMINISTRATIVAS - DESPESAS COM DOCUMENTOS",)


def _cap(s):
    return " ".join(w.lower() if i and w in ("DE", "DA", "DO", "E", "S/", "COM", "SOBRE") else w.capitalize()
                    for i, w in enumerate((s or "").split()))


def _grupo_outra(conta):
    for nome, contas in GRUPOS_OUTRAS:
        if conta in contas:
            return nome
    return "Outras"


def _subconta(conta, setor):
    """'MARKETING - PORTAL INTERNET' -> 'Portal Internet'; contas sem prefixo ficam com o nome inteiro."""
    partes = conta.split(" - ", 1)
    return _cap(partes[1] if len(partes) == 2 else conta)


def _rot(i):
    return f"{MES[i % 12]}/{str(i // 12)[2:]}"


def _linhas():
    try:
        return list(Dre.objects.filter(total=False).values_list("mes", "grupo", "conta", "setor", "valor"))
    except DatabaseError:  # banco sem a tabela do DRE
        return []


def _totais(linhas):
    z = Decimal(0)
    t = {"venda": z, "custo": z, "margem": z, "outras": z, "despesas": z, "n": 0}
    for _m, grupo, conta, _s, v in linhas:
        if conta == "RECEITA COM VENDAS":
            t["venda"] += v
        elif conta in ("ENTRADA DAS MERCADORIAS VENDIDAS", "CUSTO DE LANÇAMENTOS", "DIFERENÇA DA QUITAÇÃO"):
            t["custo"] -= v
        elif conta == "MARGEM BRUTA":
            t["margem"] += v
        elif conta == "TOTAL DE VENDAS DO MÊS":
            t["n"] += int(v)
        elif grupo == "Outras Receitas":
            t["outras"] += v
        elif grupo == "Despesas":
            t["despesas"] -= v
    t["receita"] = t["venda"] + t["outras"]
    t["resultado"] = t["margem"] + t["outras"] - t["despesas"]
    return t


def _periodo(request, meses):
    """Devolve (chave, ini, fim) em índices de mês. ?de=&ate= (AAAA-MM) vence o atalho ?p=."""
    ult = meses[-1]
    de, ate = request.GET.get("de", ""), request.GET.get("ate", "")
    try:
        if de or ate:
            i = ym(date.fromisoformat((de or ate) + "-01"))
            f = ym(date.fromisoformat((ate or de) + "-01"))
            i, f = min(i, f), max(i, f)
            return "custom", max(i, meses[0]), min(f, ult)
    except ValueError:
        pass
    p = request.GET.get("p", "mes")
    if p == "3m":
        return p, ult - 2, ult
    if p == "6m":
        return p, ult - 5, ult
    if p == "ano":
        return p, ult - ult % 12, ult
    if p == "tudo":
        return p, meses[0], ult
    return "mes", ult, ult


@login_required
@restrito_financeiro
def financeiro(request):
    todas = _linhas()
    if not todas:
        return render(request, "dados/financeiro.html", {"ativo": "financeiro", "vazio": True})
    por_mes = defaultdict(list)
    for l in todas:
        por_mes[ym(l[0])].append(l)
    meses = sorted(por_mes)
    p, ini, fim = _periodo(request, meses)
    n = fim - ini + 1
    ini_a, fim_a = ini - n, ini - 1
    sel = [l for m in range(ini, fim + 1) for l in por_mes.get(m, [])]
    ant = [l for m in range(ini_a, fim_a + 1) for l in por_mes.get(m, [])]
    t, ta = _totais(sel), _totais(ant)
    tem_ant = any(m in por_mes for m in range(ini_a, fim_a + 1))
    serie = list(range(ini, fim + 1)) if n > 1 else list(range(max(meses[0], fim - 5), fim + 1))
    mensal = {m: _totais(por_mes.get(m, [])) for m in serie}

    hoje = date.today()
    parcial = fim == meses[-1] and ym_to_date(fim) == date(hoje.year, hoje.month, 1)

    def k(nome, chave, sub=None, cls="", sobe_bom=True, fmt=lambda v: brl(v, True)):
        # mês corrente ainda aberto: comparar com um mês fechado engana, então não mostra variação
        d = delta(t[chave], ta[chave]) if tem_ant and not parcial else None
        return {"nome": nome, "valor": fmt(t[chave]), "sub": sub, "cls": cls, "delta": d,
                "bom": d is not None and (d >= 0) == sobe_bom, "seta": "↑" if (d or 0) >= 0 else "↓", "abs": abs(d) if d is not None else 0,
                "serie": [float(mensal[m][chave]) for m in serie]}

    pct = lambda a, b: f"{100 * float(a) / float(b):.1f}%".replace(".", ",") if b else "—"
    kpis = [
        k("Receita total", "receita", "vendas de veículos + outras receitas"),
        k("Receita com veículos", "venda", f"{t['n']} veículos vendidos"),
        k("Outras receitas", "outras", pct(t["outras"], t["receita"]) + " da receita"),
        k("Despesas", "despesas", pct(t["despesas"], t["receita"]) + " da receita", "neg", sobe_bom=False),
        k("Resultado", "resultado", "lucro" if t["resultado"] >= 0 else "prejuízo", "pos" if t["resultado"] >= 0 else "neg"),
        k("Margem bruta", "margem", pct(t["margem"], t["venda"]) + " sobre as vendas"),
    ]

    # despesas: setor > conta, com a série mensal de cada conta ---------------------------------------
    setores = defaultdict(lambda: {"total": Decimal(0), "contas": defaultdict(lambda: defaultdict(Decimal))})
    for mes, grupo, conta, setor, v in sel:
        if grupo == "Despesas" and v:
            s = setores[setor or "OUTROS"]
            s["total"] -= v
            s["contas"][conta][ym(mes)] -= v
    tot_desp = sum((s["total"] for s in setores.values()), Decimal(0))
    ant_setor = defaultdict(Decimal)
    for _m, grupo, _c, setor, v in ant:
        if grupo == "Despesas":
            ant_setor[setor or "OUTROS"] -= v
    desp = []
    for nome, s in sorted(setores.items(), key=lambda x: -x[1]["total"]):
        if not s["total"]:
            continue
        contas = []
        for c, ms in sorted(s["contas"].items(), key=lambda x: -sum(x[1].values())):
            tot_c = sum(ms.values())
            if not tot_c:
                continue
            contas.append({"nome": _subconta(c, nome), "conta": c, "valor": brl(tot_c), "pct": pct(tot_c, s["total"]),
                           "w": round(100 * float(tot_c) / float(s["total"])) if s["total"] else 0,
                           "meses": [brl(ms.get(m, 0)) if ms.get(m) else "—" for m in range(ini, fim + 1)]})
        da = delta(s["total"], ant_setor.get(nome)) if tem_ant and not parcial else None
        desp.append({"nome": _cap(nome), "valor": brl(s["total"]), "pct": pct(s["total"], tot_desp),
                     "rec": pct(s["total"], t["receita"]), "w": round(100 * float(s["total"]) / float(tot_desp)) if tot_desp else 0,
                     "contas": contas, "delta": da, "sobe": da is not None and da > 0})

    # outras receitas: grupo > conta -----------------------------------------------------------------
    outras = defaultdict(lambda: defaultdict(Decimal))
    for mes, grupo, conta, _s, v in sel:
        if grupo == "Outras Receitas" and v:
            outras[_grupo_outra(conta)][conta] += v
    outras_l = [{"nome": g, "valor": brl(sum(cs.values())), "pct": pct(sum(cs.values()), t["outras"]),
                 "w": round(100 * float(sum(cs.values())) / float(t["outras"])) if t["outras"] else 0,
                 "contas": [{"nome": _cap(c), "valor": brl(v)} for c, v in sorted(cs.items(), key=lambda x: -x[1])]}
                for g, cs in sorted(outras.items(), key=lambda x: -sum(x[1].values()))]

    # financiamentos por banco (CRM) no período ---------------------------------------------------------
    d_ini, d_fim = ym_to_date(ini), ym_to_date(fim + 1)
    try:
        fin = list(Financiamento.objects.filter(sold_at__gte=d_ini, sold_at__lt=d_fim).exclude(tipo="REFIN")
                   .values("banco").annotate(n=Count("id"), v=Sum("financiado")).order_by("-n", "-v"))
    except DatabaseError:
        fin = []
    tot_fin = sum(f["n"] for f in fin)
    ret_fin = sum((v for g, cs in outras.items() if g == "Financiamento" for v in cs.values()), Decimal(0))
    bancos = [{"banco": f["banco"] or "—", "n": f["n"], "valor": brl(f["v"] or 0, True), "pct": pct(f["n"], tot_fin),
               "w": round(100 * f["n"] / fin[0]["n"]) if fin else 0} for f in fin]

    # documentação: cliente x loja -----------------------------------------------------------------
    doc = []
    for m in range(ini, fim + 1):
        cli = sum((v for _x, _g, c, _s, v in por_mes.get(m, []) if c in DOC_CLIENTE), Decimal(0))
        loja = -sum((v for _x, g, c, s, v in por_mes.get(m, []) if g == "Despesas" and (s in DOC_LOJA_SETOR or c in DOC_LOJA_CONTA)), Decimal(0))
        loja_det = defaultdict(Decimal)
        for _x, g, c, s, v in por_mes.get(m, []):
            if g == "Despesas" and (s in DOC_LOJA_SETOR or c in DOC_LOJA_CONTA) and v:
                loja_det[_subconta(c, s)] -= v
        doc.append({"mes": _rot(m), "cli": cli, "loja": loja, "det": sorted(loja_det.items(), key=lambda x: -x[1])})
    doc_cli = sum((d["cli"] for d in doc), Decimal(0))
    doc_loja = sum((d["loja"] for d in doc), Decimal(0))
    doc_det = defaultdict(Decimal)
    for d in doc:
        for nome, v in d["det"]:
            doc_det[nome] += v
    documentacao = {
        "cli": brl(doc_cli), "loja": brl(doc_loja), "saldo": brl(doc_cli - doc_loja), "saldo_neg": doc_cli < doc_loja,
        "quem": "a loja" if doc_loja > doc_cli else "os clientes", "cobre": pct(doc_cli, doc_loja),
        "det": [{"nome": n_, "valor": brl(v)} for n_, v in sorted(doc_det.items(), key=lambda x: -x[1])],
        "meses": [{"mes": d["mes"], "cli": brl(d["cli"]), "loja": brl(d["loja"]), "saldo": brl(d["cli"] - d["loja"]),
                   "neg": d["cli"] < d["loja"]} for d in doc],
        "grafico": {"labels": [d["mes"] for d in doc], "cli": [float(d["cli"]) for d in doc], "loja": [float(d["loja"]) for d in doc]},
    }

    if request.GET.get("csv"):
        return _csv(sel, ini, fim)

    opcoes = [(ym_to_date(m).strftime("%Y-%m"), f"{MES_LONGO[m % 12].capitalize()}/{m // 12}") for m in reversed(meses)]
    return render(request, "dados/financeiro.html", {
        "ativo": "financeiro", "kpis": kpis, "p": p, "presets": PRESETS, "opcoes": opcoes,
        "de": ym_to_date(ini).strftime("%Y-%m"), "ate": ym_to_date(fim).strftime("%Y-%m"),
        "periodo_txt": _rot(ini) if n == 1 else f"{_rot(ini)} a {_rot(fim)}",
        "ant_txt": (_rot(ini_a) if n == 1 else f"{_rot(ini_a)} a {_rot(fim_a)}") if tem_ant else None,
        "parcial": parcial, "meses_periodo": [_rot(m) for m in range(ini, fim + 1)],
        "grafico": {"labels": [_rot(m) for m in serie], "receita": [float(mensal[m]["receita"]) for m in serie],
                    "despesas": [float(mensal[m]["despesas"]) for m in serie],
                    "resultado": [float(mensal[m]["resultado"]) for m in serie],
                    "bruto": [float(mensal[m]["margem"] + mensal[m]["outras"]) for m in serie],
                    "venda": [float(mensal[m]["venda"]) for m in serie], "outras": [float(mensal[m]["outras"]) for m in serie]},
        "desp": desp, "tot_desp": brl(tot_desp), "outras": outras_l, "tot_outras": brl(t["outras"]),
        "bancos": bancos, "tot_fin": tot_fin, "ret_fin": brl(ret_fin), "ret_por_carro": brl(ret_fin / tot_fin) if tot_fin else None,
        "doc": documentacao,
    })


def _csv(sel, ini, fim):
    resp = HttpResponse(content_type="text/csv; charset=utf-8")
    resp["Content-Disposition"] = f'attachment; filename="dre-{ym_to_date(ini):%Y-%m}-a-{ym_to_date(fim):%Y-%m}.csv"'
    resp.write("﻿")
    w = csv.writer(resp, delimiter=";")
    w.writerow(["Mês", "Grupo", "Setor", "Conta", "Valor"])
    for mes, grupo, conta, setor, v in sorted(sel, key=lambda l: (l[0], l[1], l[3] or "", l[2])):
        if v:
            w.writerow([mes.strftime("%m/%Y"), grupo, setor or "", conta, f"{v:.2f}".replace(".", ",")])
    return resp
