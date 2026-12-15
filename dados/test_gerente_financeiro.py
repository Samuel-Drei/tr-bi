"""Financeiro analítico (DRE) e acesso restrito. A tela da gerente de vendas foi para o CRM."""
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path

from django.contrib.auth.models import Group, User
from django.db import connection
from django.test import TestCase, override_settings
from django.urls import reverse

from .views import brl
from .models import Dre, EstoqueSnapshot, Financiamento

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



@override_settings(DIAS_PARADO=80)
class BordasTest(TestCase):
    """Casos que os testes acima não exercitam: limite exato de dias, cliente pagando mais."""

    def test_limite_de_80_dias(self):
        for cod, dias in (("L80", 80), ("L81", 81)):
            EstoqueSnapshot.objects.create(data_ref=HOJE, codigo=cod, marca="FORD", modelo="KA", ano="2020", dias=dias,
                                           custo_compra=1, custo_lancamentos=0, custo_total=1, valor_venda=2)
        u = User.objects.create_user("g", password="x")
        self.client.force_login(u)
        r = self.client.get(reverse("painel"))
        self.assertEqual([c["codigo"] for c in r.context["alertas_itens"]], ["L81"])  # "mais de 80": 80 ainda não conta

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
