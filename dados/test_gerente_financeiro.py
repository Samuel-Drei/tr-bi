"""Tela da gerente (parados +80 dias, ideias, ficha, bancos x meta, FIPE) e financeiro analítico (DRE)."""
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path
from unittest import mock

from django.contrib.auth.models import Group, User
from django.core.cache import cache
from django.db import connection
from django.test import TestCase, override_settings
from django.urls import reverse

from . import fipe
from .gerente import _dre_mes, bancos_do_mes
from .views import brl
from .models import (Dre, EstoqueSnapshot, Financiamento, FipeCarro, FipePreco, IdeiaCarro, MetaBanco, Veiculo)

HOJE = date.today()
MES = date(HOJE.year, HOJE.month, 1)
ANT = date(MES.year - (MES.month == 1), (MES.month - 2) % 12 + 1, 1)
ANT2 = date(ANT.year - (ANT.month == 1), (ANT.month - 2) % 12 + 1, 1)


def dre_tabela():
    """dados_dre é carregada direto no banco (managed=False): no teste, criamos a tabela."""
    if "dados_dre" not in connection.introspection.table_names():
        with connection.cursor() as cur:  # DDL simples: cabe na transação do teste (desfeita no fim)
            cur.execute("create table dados_dre (id integer primary key autoincrement, mes date not null, "
                        "grupo varchar(40) not null, conta varchar(120) not null, setor varchar(60) null, "
                        "valor decimal(14,2) not null, total bool not null, importado_em datetime not null)")


def dre(mes, linhas):
    for grupo, conta, setor, valor in linhas:
        Dre.objects.create(mes=mes, grupo=grupo, conta=conta, setor=setor, valor=Decimal(valor), total=False)


# DRE do mês, no formato real do Revenda Mais (sinais inclusos)
LINHAS = [
    ("Receita Operacional", "RECEITA COM VENDAS", None, "1072600.00"),
    ("Receita Operacional", "ENTRADA DAS MERCADORIAS VENDIDAS", None, "-929300.00"),
    ("Receita Operacional", "CUSTO DE LANÇAMENTOS", None, "-17726.95"),
    ("Receita Operacional", "DIFERENÇA DA QUITAÇÃO", None, "-2302.84"),
    ("Receita Operacional", "MARGEM BRUTA", None, "123270.21"),
    ("Vendas Veiculos", "TOTAL DE VENDAS DO MÊS", None, "17"),
    ("Outras Receitas", "RETORNO SOBRE FINANCIAMENTO", None, "20526.73"),
    ("Outras Receitas", "BONUS SOBRE META DE FINANCIAMENTO", None, "20125.04"),
    ("Outras Receitas", "RECEITA SOBRE TRANSFERÊNCIA DE DOCUMENTOS", None, "4850.00"),
    ("Outras Receitas", "RECEITA COM LAVA JATO", None, "270.00"),
    ("Despesas", "MARKETING - PUBLICIDADE", "MARKETING", "-3855.00"),
    ("Despesas", "MARKETING - PORTAL INTERNET", "MARKETING", "-540.00"),
    ("Despesas", "INFRAESTRUTURA - ALUGUÉIS", "INFRAESTRUTURA", "-21500.00"),
    ("Despesas", "PROCESSO DE TRANSFERENCIA - TAXAS VEICULOS VENDIDOS", "DOCUMENTAÇÃO (TRANSFERÊNCIA)", "-3431.61"),
    ("Despesas", "PROCESSO DE TRANSFERENCIA - VISTORIA", "DOCUMENTAÇÃO (TRANSFERÊNCIA)", "-1200.00"),
    ("Despesas", "ADMINISTRATIVAS - DESPESAS COM DOCUMENTOS", "ADMINISTRATIVAS", "-6684.53"),
    ("Despesas", "ADMINISTRATIVAS - CONTADOR", "ADMINISTRATIVAS", "-2672.45"),
    ("Despesas", "MARKETING - BRINDES", "MARKETING", "0.00"),
]


class FinanceiroTest(TestCase):
    @classmethod
    def setUpTestData(cls):
        dre_tabela()
        dre(ANT, LINHAS)  # último mês fechado
        dre(ANT2, [("Receita Operacional", "RECEITA COM VENDAS", None, "800000"), ("Receita Operacional", "MARGEM BRUTA", None, "90000"),
                  ("Vendas Veiculos", "TOTAL DE VENDAS DO MÊS", None, "14"),
                  ("Outras Receitas", "RETORNO SOBRE FINANCIAMENTO", None, "15000"),
                  ("Outras Receitas", "RECEITA SOBRE TRANSFERÊNCIA DE DOCUMENTOS", None, "6000"),
                  ("Despesas", "MARKETING - PUBLICIDADE", "MARKETING", "-16000"),
                  ("Despesas", "PROCESSO DE TRANSFERENCIA - VISTORIA", "DOCUMENTAÇÃO (TRANSFERÊNCIA)", "-2000")])
        for i, banco in enumerate(["Bradesco", "Bradesco", "BV Financeira", "Safra"]):
            Financiamento.objects.create(id=i + 1, sold_at=ANT + timedelta(days=i), tipo="FINSP", banco=banco, financiado=50000)
        Financiamento.objects.create(id=9, sold_at=ANT, tipo="REFIN", banco="Safra", financiado=1)
        cls.u = User.objects.create_user("fin", password="x")
        cls.u.groups.add(Group.objects.get_or_create(name="Donos")[0])

    def setUp(self):
        self.client.force_login(self.u)

    def test_kpis_batem_com_o_dre(self):
        r = self.client.get(reverse("financeiro"))
        self.assertEqual(r.status_code, 200)
        k = {x["nome"]: x["valor"] for x in r.context["kpis"]}
        outras = 20526.73 + 20125.04 + 4850 + 270
        desp = 3855 + 540 + 21500 + 3431.61 + 1200 + 6684.53 + 2672.45
        self.assertEqual(k["Receita com veículos"], "R$ 1,07 mi")
        self.assertEqual(k["Outras receitas"], "R$ 45.771,77")
        self.assertAlmostEqual(outras, 45771.77, 2)
        self.assertEqual(k["Despesas"], "R$ 39.883,59")
        self.assertAlmostEqual(desp, 39883.59, 2)
        self.assertEqual(k["Resultado"], "R$ 129.158,39")  # margem + outras − despesas
        self.assertIsNotNone(r.context["kpis"][0]["delta"])  # compara com o mês anterior

    def test_despesas_setor_e_contas(self):
        desp = self.client.get(reverse("financeiro")).context["desp"]
        self.assertEqual(desp[0]["nome"], "Infraestrutura")
        mk = next(s for s in desp if s["nome"] == "Marketing")
        self.assertEqual([c["nome"] for c in mk["contas"]], ["Publicidade", "Portal Internet"])  # conta zerada some
        self.assertEqual(mk["valor"], "R$ 4.395,00")
        self.assertLess(mk["delta"], 0)  # 16 mil no mês anterior -> caiu

    def test_outras_receitas_e_bancos(self):
        ctx = self.client.get(reverse("financeiro")).context
        grupos = {g["nome"]: g["valor"] for g in ctx["outras"]}
        self.assertEqual(grupos["Financiamento"], "R$ 40.651,77")
        self.assertEqual(grupos["Documentos e transferência"], "R$ 4.850,00")
        self.assertEqual(ctx["tot_fin"], 4)  # refinanciamento não conta como carro financiado
        self.assertEqual(ctx["bancos"][0]["banco"], "Bradesco")

    def test_documentacao_cliente_x_loja(self):
        doc = self.client.get(reverse("financeiro")).context["doc"]
        self.assertEqual(doc["cli"], "R$ 4.850,00")
        self.assertEqual(doc["loja"], "R$ 11.316,14")  # taxas + vistoria + despesas com documentos
        self.assertTrue(doc["saldo_neg"])
        self.assertEqual(doc["quem"], "a loja")

    def test_periodos(self):
        r = self.client.get(reverse("financeiro"), {"p": "tudo"})
        self.assertEqual(len(r.context["meses_periodo"]), 2)
        self.assertEqual(r.context["kpis"][1]["valor"], "R$ 1,87 mi")
        de = ANT2.strftime("%Y-%m")
        r = self.client.get(reverse("financeiro"), {"de": de, "ate": de})
        self.assertEqual(r.context["kpis"][1]["valor"], "R$ 800.000,00")
        self.assertEqual(self.client.get(reverse("financeiro"), {"de": "lixo"}).status_code, 200)

    def test_mes_corrente_parcial_nao_compara(self):
        dre(MES, [("Receita Operacional", "RECEITA COM VENDAS", None, "100"), ("Despesas", "MARKETING - PUBLICIDADE", "MARKETING", "-5")])
        r = self.client.get(reverse("financeiro"))
        self.assertTrue(r.context["parcial"])
        self.assertTrue(all(k["delta"] is None for k in r.context["kpis"]))
        self.assertIsNone(r.context["desp"][0]["delta"])

    def test_acesso_so_donos_gerente_e_admin(self):
        urls = [reverse(n) for n in ("financeiro", "fechamentos", "despesas")]
        self.client.logout()
        for url in urls:
            self.assertIn("/entrar/", self.client.get(url)["Location"], url)
        vend = User.objects.create_user("vend_fin", password="x")
        self.client.force_login(vend)
        for url in urls:
            self.assertRedirects(self.client.get(url), reverse("inicio"), fetch_redirect_response=False)
            self.assertEqual(self.client.get(url, {"csv": "1", "p": "tudo"}).status_code, 302, url)  # nem o CSV
        menu = self.client.get(reverse("painel"))
        for url in urls[:1] + urls[2:]:  # Fechamentos não tem item próprio no menu
            self.assertNotContains(menu, f'href="{url}"')
        ger = User.objects.create_user("ger_fin", password="x")
        ger.groups.add(Group.objects.get_or_create(name="Gerente")[0])
        adm = User.objects.create_user("adm_fin", password="x", is_staff=True)
        for u in (self.u, ger, adm):  # Donos, Gerente, admin
            self.client.force_login(u)
            for url in urls:
                self.assertEqual(self.client.get(url).status_code, 200, (u.username, url))
            menu = self.client.get(reverse("painel"))
            for url in urls[:1] + urls[2:]:
                self.assertContains(menu, f'href="{url}"')

    def test_exporta_csv(self):
        r = self.client.get(reverse("financeiro"), {"p": "tudo", "csv": "1"})
        linhas = r.content.decode("utf-8-sig").strip().splitlines()
        self.assertEqual(linhas[0], "Mês;Grupo;Setor;Conta;Valor")
        self.assertEqual(len(linhas) - 1, Dre.objects.exclude(valor=0).count())


@override_settings(DIAS_PARADO=80)
class GerenteTest(TestCase):
    @classmethod
    def setUpTestData(cls):
        dre_tabela()
        dre(MES, LINHAS)
        for cod, dias, custo, preco in (("A1", 120, 50000, 45000), ("A2", 85, 30000, 0), ("B1", 40, 60000, 70000)):
            EstoqueSnapshot.objects.create(data_ref=HOJE, codigo=cod, marca="FORD", modelo=f"KA SE {cod}", ano="2020/2021",
                                           placa=f"AAA{cod}", dias=dias, custo_compra=custo - 2000, custo_lancamentos=2000,
                                           custo_total=custo, valor_venda=preco)
            Veiculo.objects.create(codigo=cod, marca="FORD", modelo=f"KA SE {cod}", dt_compra=HOJE - timedelta(days=dias), situacao="Estoque")
        for i, b in enumerate(["Bradesco"] * 5 + ["BV Financeira"]):
            Financiamento.objects.create(id=i + 1, sold_at=MES, tipo="FINSP", banco=b, financiado=40000)
        MetaBanco.objects.create(mes=MES, banco="Bradesco", meta=5)
        MetaBanco.objects.create(mes=MES, banco="Safra", meta=3)
        cls.gerente = User.objects.create_user("diandra", password="x")
        cls.gerente.groups.add(Group.objects.create(name="Gerente"))
        cls.vendedor = User.objects.create_user("vend", password="x")

    def test_login_da_gerente_cai_na_tela_dela(self):
        self.client.force_login(self.gerente)
        self.assertRedirects(self.client.get(reverse("inicio")), reverse("gerente"))
        self.client.force_login(self.vendedor)
        self.assertRedirects(self.client.get(reverse("inicio")), reverse("painel"))

    def test_tela_inicial(self):
        self.client.force_login(self.gerente)
        r = self.client.get(reverse("gerente"))
        self.assertEqual(r.status_code, 200)
        k = r.context["k"]
        self.assertEqual(k["vendas"], 17)  # DRE do mês
        self.assertEqual(k["estoque"], 3)
        self.assertEqual(k["parados"], 2)
        self.assertEqual([c["codigo"] for c in r.context["parados"]], ["A1", "A2"])  # mais parado primeiro, só > 80
        self.assertTrue(r.context["parados"][1]["sem_preco"])
        self.assertContains(r, "2 carros há mais de 80 dias")

    def test_bancos_x_meta(self):
        self.client.force_login(self.gerente)
        b = {x["banco"]: x for x in self.client.get(reverse("gerente")).context["bancos"]["linhas"]}
        self.assertTrue(b["Bradesco"]["batida"])
        self.assertEqual(b["Safra"]["falta"], 3)
        self.assertIsNone(b["BV Financeira"]["meta"])

    def test_salvar_metas(self):
        url = reverse("metas_banco")
        self.client.force_login(self.vendedor)
        self.assertEqual(self.client.post(url, {"m": MES.isoformat(), "meta:Bradesco": "9"}).status_code, 403)
        self.client.force_login(self.gerente)
        r = self.client.post(url, {"m": MES.isoformat(), "meta:Bradesco": "7", "meta:Safra": "", "meta:BV Financeira": "abc",
                                   "novo_banco": "Itaú", "novo_meta": "2"})
        self.assertEqual(r.status_code, 302)
        metas = dict(MetaBanco.objects.filter(mes=MES).values_list("banco", "meta"))
        self.assertEqual(metas, {"Bradesco": 7, "Itaú": 2})  # vazio apaga, inválido é ignorado

    def test_ficha_e_ideias(self):
        self.client.force_login(self.vendedor)
        r = self.client.get(reverse("ficha", args=["A1"]), {"parcial": 1})
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "Custos lançados")
        self.assertContains(r, "Vincular este carro à tabela FIPE")
        self.assertNotContains(r, "<html")
        self.assertEqual(self.client.get(reverse("ficha", args=["NAOEXISTE"])).status_code, 404)
        volta = reverse("gerente") + "?ficha=A1#parados"
        r = self.client.post(reverse("ideia_nova", args=["A1"]), {"texto": "Gravar vídeo novo", "voltar": volta})
        self.assertRedirects(r, volta, fetch_redirect_response=False)
        i = IdeiaCarro.objects.get()
        self.assertEqual((i.codigo, i.autor), ("A1", "vend"))
        self.client.post(reverse("ideia_feita", args=[i.pk]), {"voltar": "https://fora.com"})
        i.refresh_from_db()
        self.assertTrue(i.feito)
        r = self.client.post(reverse("ideia_nova", args=["A1"]), {"texto": "x", "voltar": "//fora.com"})
        self.assertEqual(r["Location"], reverse("ficha", args=["A1"]))  # não redireciona para fora
        r = self.client.get(reverse("ficha", args=["A1"]), {"voltar": "javascript:alert(1)"})
        self.assertEqual(r.context["voltar"], reverse("gerente"))

    def test_estoque_abre_a_ficha_do_carro(self):
        self.client.force_login(self.vendedor)
        r = self.client.get(reverse("estoque"), {"faixa": "parado"})
        self.assertContains(r, 'data-ficha="A1"')
        self.assertContains(r, 'id="dlg-ficha"')
        self.assertContains(r, reverse("ficha", args=["A1"]) + "?voltar=")  # link de verdade: funciona sem JS e em nova aba
        self.assertNotContains(r, 'data-ficha="B1"')  # filtro "parados" respeitado
        r = self.client.get(reverse("clientes"))
        self.assertNotContains(r, 'id="dlg-ficha"')  # listas sem carro não carregam o pop-up
        r = self.client.get(reverse("ficha", args=["A1"]), {"parcial": 1, "voltar": "/estoque/?faixa=parado&ficha=A1"})
        self.assertContains(r, 'value="/estoque/?faixa=parado&amp;ficha=A1"')  # salvar ideia volta para o estoque filtrado

    def test_ficha_com_fipe_mostra_depreciacao(self):
        FipeCarro.objects.create(codigo="A1", codigo_fipe="003429-0", ano_fipe="2021-1", descricao="Ka 1.0 SE 2021")
        for mes, v in ((ANT2, "80000"), (ANT, "78000"), (MES, "75000")):  # relativo a hoje: não quebra em jan/fev
            FipePreco.objects.create(codigo_fipe="003429-0", ano_fipe="2021-1", mes=mes, valor=Decimal(v))
        self.client.force_login(self.vendedor)
        r = self.client.get(reverse("ficha", args=["A1"]), {"parcial": 1})
        f = r.context["fipe"]
        self.assertEqual(f["atual"], "R$ 75.000,00")
        self.assertEqual(f["dif_mes"], "-R$ 3.000,00")
        self.assertEqual(f["dif_tot"], "-R$ 5.000,00")
        self.assertTrue(f["vs_custo_neg"] is False)


class DreRealTest(TestCase):
    """Gabarito independente: DRE real de nov/2026 exportado do Revenda Mais (dados/fixtures). Os valores esperados
    são as linhas TOTAIS/TOTAL que o próprio Revenda Mais calcula, não contas feitas à mão com a mesma regra do código."""

    @classmethod
    def setUpTestData(cls):
        dre_tabela()
        cls.totais = {}
        caminho = Path(__file__).parent / "fixtures" / "dre_real_2026_11.txt"
        for linha in caminho.read_text(encoding="utf-8").splitlines():
            grupo, conta, setor, valor, total = linha.split("|")
            # as linhas de total entram no banco como no real: o código tem que ignorá-las (senão conta em dobro)
            Dre.objects.create(mes=ANT, grupo=grupo, conta=conta, setor=setor or None, valor=Decimal(valor), total=total == "1")
            if total == "1":
                cls.totais[grupo] = Decimal(valor)
        cls.u = User.objects.create_user("real", password="x", is_staff=True)

    def test_kpis_batem_com_os_totais_do_revenda_mais(self):
        self.client.force_login(self.u)
        k = {x["nome"]: x["valor"] for x in self.client.get(reverse("financeiro")).context["kpis"]}
        self.assertEqual(k["Outras receitas"], brl(self.totais["Outras Receitas"]))
        self.assertEqual(k["Despesas"], brl(-self.totais["Despesas"]))
        self.assertEqual(k["Resultado"], brl(self.totais["Resultado"]))

    def test_soma_dos_setores_bate_com_o_total_de_despesas(self):
        self.client.force_login(self.u)
        desp = self.client.get(reverse("financeiro")).context["desp"]
        soma = sum(Decimal(s["valor"].replace("R$", "").replace(".", "").replace(",", ".").strip()) for s in desp)
        self.assertEqual(soma, -self.totais["Despesas"])  # nenhuma conta perdida nem duplicada no drill-down

    def test_grupos_de_outras_receitas_cobrem_todas_as_contas(self):
        self.client.force_login(self.u)
        outras = self.client.get(reverse("financeiro")).context["outras"]
        soma = sum(Decimal(g["valor"].replace("R$", "").replace(".", "").replace(",", ".").strip()) for g in outras)
        self.assertEqual(soma, self.totais["Outras Receitas"])  # conta nova não cai fora dos grupos

    def test_tela_da_gerente_le_o_mes_real(self):
        self.assertEqual(_dre_mes(ANT)["vendas"], 46)


@override_settings(DIAS_PARADO=80)
class BordasTest(TestCase):
    """Casos que os testes acima não exercitam: limite exato de dias, REFIN na tela da gerente, cliente pagando mais."""

    def test_limite_de_80_dias(self):
        for cod, dias in (("L80", 80), ("L81", 81)):
            EstoqueSnapshot.objects.create(data_ref=HOJE, codigo=cod, marca="FORD", modelo="KA", ano="2020", dias=dias,
                                           custo_compra=1, custo_lancamentos=0, custo_total=1, valor_venda=2)
        u = User.objects.create_user("g", password="x")
        self.client.force_login(u)
        r = self.client.get(reverse("gerente"))
        self.assertEqual([c["codigo"] for c in r.context["parados"]], ["L81"])  # "mais de 80": 80 ainda não conta

    def test_refin_nao_conta_na_meta_do_banco(self):
        Financiamento.objects.create(id=1, sold_at=MES, tipo="FINSP", banco="Safra", financiado=1)
        Financiamento.objects.create(id=2, sold_at=MES, tipo="REFIN", banco="Safra", financiado=1)
        Financiamento.objects.create(id=3, sold_at=MES, tipo="REFIN", banco="Omni", financiado=1)
        MetaBanco.objects.create(mes=MES, banco="Safra", meta=2)
        b = {x["banco"]: x for x in bancos_do_mes(MES)["linhas"]}
        self.assertEqual(b["Safra"]["qtd"], 1)
        self.assertFalse(b["Safra"]["batida"])
        self.assertNotIn("Omni", b)  # banco só com refinanciamento não aparece

    def test_documentacao_quando_clientes_pagam_mais(self):
        dre_tabela()
        dre(ANT, [("Outras Receitas", "RECEITA SOBRE TRANSFERÊNCIA DE DOCUMENTOS", None, "9000"),
                  ("Despesas", "PROCESSO DE TRANSFERENCIA - VISTORIA", "DOCUMENTAÇÃO (TRANSFERÊNCIA)", "-2000")])
        u = User.objects.create_user("f", password="x")
        u.groups.add(Group.objects.create(name="Gerente"))
        self.client.force_login(u)
        doc = self.client.get(reverse("financeiro")).context["doc"]
        self.assertFalse(doc["saldo_neg"])
        self.assertEqual(doc["quem"], "os clientes")
        self.assertEqual(doc["saldo"], "R$ 7.000,00")


def resp(data, status=200):
    m = mock.Mock(status_code=status)
    m.json.return_value = data
    return m


HIST = {"priceHistory": [{"price": "R$ 98.397,00", "month": "dezembro de 2026", "reference": "340"},
                         {"price": "R$ 101.966,00", "month": "novembro de 2026", "reference": "339"}]}


class FipeTest(TestCase):
    def setUp(self):
        cache.clear()
        EstoqueSnapshot.objects.create(data_ref=HOJE, codigo="C1", marca="VOLKSWAGEN", modelo="AMAROK", ano="2016",
                                       dias=10, custo_compra=1, custo_lancamentos=0, custo_total=1, valor_venda=2)
        self.client.force_login(User.objects.create_user("u", password="x"))

    def test_conversoes(self):
        self.assertEqual(fipe.valor("R$ 98.397,00"), Decimal("98397.00"))
        self.assertEqual(fipe.mes_ref("dezembro de 2026"), date(2026, 12, 1))
        self.assertEqual(fipe.mes_ref("março/2025"), date(2025, 3, 1))
        with self.assertRaises(fipe.FipeErro):
            fipe.mes_ref("lixo")

    @mock.patch("dados.fipe.requests.get")
    def test_marca_do_carro(self, get):
        get.return_value = resp([{"code": "59", "name": "VW - VolksWagen"}, {"code": "22", "name": "Ford"},
                                 {"code": "48", "name": "Mitsubishi"}])
        self.assertEqual(fipe.marca_do_carro("Volkswagen"), "59")
        self.assertEqual(fipe.marca_do_carro("FORD"), "22")
        self.assertIsNone(fipe.marca_do_carro(""))

    @mock.patch("dados.fipe.requests.get")
    def test_vincular_guarda_historico(self, get):
        get.side_effect = [resp({"codeFipe": "005340-6", "model": "AMAROK High", "modelYear": 2016, "price": "R$ 1,00"}), resp(HIST)]
        r = self.client.post(reverse("fipe_vincular", args=["C1"]), {"marca": "59", "modelo": "5585", "ano": "2016-3"})
        self.assertEqual(r.status_code, 302)
        v = FipeCarro.objects.get(codigo="C1")
        self.assertEqual((v.codigo_fipe, v.ano_fipe), ("005340-6", "2016-3"))
        self.assertEqual(list(FipePreco.objects.values_list("mes", "valor")),
                         [(date(2026, 11, 1), Decimal("101966.00")), (date(2026, 12, 1), Decimal("98397.00"))])
        self.assertIn("/history", get.call_args_list[1].args[0])

    @mock.patch("dados.fipe.requests.get")
    def test_vincular_com_erro_nao_quebra(self, get):
        get.return_value = resp({"error": "x"}, 429)
        r = self.client.post(reverse("fipe_vincular", args=["C1"]), {"marca": "59", "modelo": "5585", "ano": "2016-3"}, follow=True)
        self.assertContains(r, "Limite diário")
        self.assertFalse(FipeCarro.objects.exists())
        r = self.client.post(reverse("fipe_vincular", args=["C1"]), {"marca": "59", "modelo": "x", "ano": "2016-3"})
        self.assertEqual(r.status_code, 302)

    @mock.patch("dados.fipe.requests.get")
    def test_endpoints_json(self, get):
        get.return_value = resp([{"code": "1", "name": "Acura"}])
        r = self.client.get(reverse("fipe_marcas"), {"nome": "acura"})
        self.assertEqual(r.json()["sugerida"], "1")
        get.return_value = resp([{"code": "2016-3", "name": "2016 Diesel"}])
        self.assertEqual(self.client.get(reverse("fipe_anos"), {"marca": "59", "modelo": "5585"}).json()[0]["code"], "2016-3")
        self.assertEqual(self.client.get(reverse("fipe_modelos"), {"marca": "abc"}).status_code, 400)
        get.side_effect = __import__("requests").ConnectionError()
        self.assertEqual(self.client.get(reverse("fipe_modelos"), {"marca": "7"}).status_code, 502)

    @mock.patch("dados.fipe.requests.get")
    def test_ficha_atualiza_mes_corrente_uma_vez_por_dia(self, get):
        FipeCarro.objects.create(codigo="C1", codigo_fipe="005340-6", ano_fipe="2016-3")
        get.return_value = resp({"priceHistory": [{"price": "R$ 90.000,00", "month": f"{list(fipe.MESES)[MES.month - 1]} de {MES.year}"}]})
        self.client.get(reverse("ficha", args=["C1"]), {"parcial": 1})
        self.client.get(reverse("ficha", args=["C1"]), {"parcial": 1})
        self.assertEqual(get.call_count, 1)
        self.assertEqual(FipePreco.objects.get().mes, MES)


class ComandoFipeTest(TestCase):
    @mock.patch("dados.fipe.requests.get")
    def test_atualizar_fipe(self, get):
        from django.core.management import call_command
        FipeCarro.objects.create(codigo="X", codigo_fipe="005340-6", ano_fipe="2016-3")
        get.return_value = resp(HIST)
        call_command("atualizar_fipe", stdout=mock.Mock())
        self.assertEqual(FipePreco.objects.count(), 2)
