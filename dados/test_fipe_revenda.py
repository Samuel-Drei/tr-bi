"""FIPE Atual do Revenda Mais (Lista Gerencial de Estoque, relatório 39): importação e uso na ficha do carro.

O arquivo de teste imita o formato real, descrito a partir dos relatórios de 15/12/2026: XML Spreadsheet 2003
com extensão .XLS, títulos nas linhas 1 e 2, cabeçalho na linha 3 com colunas vazias à esquerda (ss:Index),
linhas em branco e rodapé "Página: 1 / 1". Nenhum dado real de cliente ou veículo.
"""
import tempfile
from datetime import date
from decimal import Decimal
from pathlib import Path

from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse

from .importadores import detectar, importar_arquivo, importar_estoque_fipe
from .models import EstoqueSnapshot, FipeCarro, FipePreco, FipeRevenda, Importacao


def _cel(v, idx=None):
    i = f' ss:Index="{idx}"' if idx else ""
    return f'<Cell{i}><Data ss:Type="String">{v}</Data></Cell>' if v is not None else f"<Cell{i}/>"


def relatorio(carros, titulo2="15 de dez de 2026 10:38 - Usuário: teste"):
    """carros: [(código, marca, modelo, ano, fipe)] -> conteúdo do .XLS (XML Spreadsheet 2003)."""
    linhas = [
        f'<Row>{_cel("Lista Gerencial de Estoque", 2)}</Row>',
        f"<Row>{_cel(titulo2, 2)}</Row>",
        "<Row>" + _cel("Código", 2) + _cel("Marca") + _cel("Modelo") + _cel("Ano") + _cel("Placa")
        + _cel("Chassi") + _cel("Valor p/ Venda", 9) + _cel("FIPE Atual") + _cel("Marcador") + "</Row>",
        "<Row/>",
    ]
    for cod, marca, modelo, ano, fipe in carros:
        linhas.append("<Row>" + _cel(cod, 2) + _cel(marca) + _cel(modelo) + _cel(ano) + _cel("ABC1D23")
                      + _cel("9BWZZZ") + _cel("99900.0", 9) + _cel(fipe) + _cel("") + "</Row>")
    linhas += ["<Row/>", f'<Row>{_cel("Página: 1 / 1", 2)}</Row>']
    return ('<?xml version="1.0" encoding="UTF-8"?>\n'
            '<Workbook xmlns="urn:schemas-microsoft-com:office:spreadsheet" '
            'xmlns:ss="urn:schemas-microsoft-com:office:spreadsheet"><Worksheet ss:Name="Plan1"><Table>'
            + "".join(linhas) + "</Table></Worksheet></Workbook>")


CARROS = [
    ("8589364", "VOLKSWAGEN", "AMAROK V6 EXTREME", "2022/2023", "201912.0"),
    ("8347265", "FIAT", "ARGO 1.0", "2024/2025", "68635.0"),
    ("8422570", "HONDA", "BIZ 110I", "2016/2016", "10524.0"),
    ("8000001", "FORD", "KA SE", "2019/2020", ""),  # sem FIPE: ignorado
]


class FipeRevendaImportTest(TestCase):
    def arquivo(self, conteudo, nome="Lista_Gerencial_de_Estoque_15122026.XLS"):
        d = Path(tempfile.mkdtemp())
        p = d / nome
        p.write_text(conteudo, encoding="utf-8")
        self.addCleanup(lambda: (p.unlink(missing_ok=True), d.rmdir()))
        return p

    def test_reconhece_o_relatorio_pelo_nome(self):
        casos = {
            "Lista_Gerencial_de_Estoque_15122026.XLS": "estoque_fipe",  # como o Revenda Mais baixa
            "Lista Gerencial de Estoque_15122026.XLS": "estoque_fipe",
            "Lista Gerencial de Estoque com Margem_06102026.XLS": "estoque_margem",
            "Lista_Gerencial_de_Estoque_com_Margem_06102026.XLS": "estoque_margem",
        }
        for nome, tipo in casos.items():
            self.assertEqual(detectar(nome)[0], tipo, nome)
        for nome in ("Lista_Gerencial_de_Estoque_com_Documentacao_15122026.XLS",
                     "Lista Gerencial de Estoque em Data Específica.XLS",
                     "Lista_Gerencial_de_Veiculos_com_Renavam_15122026.XLS"):
            self.assertIsNone(detectar(nome)[0], nome)

    def test_importa_fipe_de_cada_carro(self):
        n, ini, fim = importar_estoque_fipe(str(self.arquivo(relatorio(CARROS))))
        self.assertEqual(n, 3)  # o carro sem FIPE, o rodapé e as linhas em branco ficam de fora
        self.assertEqual(ini, date(2026, 12, 15))
        v = dict(FipeRevenda.objects.values_list("codigo", "valor"))
        self.assertEqual(v, {"8589364": Decimal("201912.00"), "8347265": Decimal("68635.00"), "8422570": Decimal("10524.00")})
        self.assertEqual(set(FipeRevenda.objects.values_list("mes", flat=True)), {date(2026, 12, 1)})

    def test_data_pelo_nome_quando_o_titulo_nao_tem(self):
        p = self.arquivo(relatorio(CARROS[:1], titulo2="Usuário: teste"), "Lista_Gerencial_de_Estoque_03112026.XLS")
        _n, ini, _f = importar_estoque_fipe(str(p), nome=p.name)
        self.assertEqual(ini, date(2026, 11, 3))
        self.assertEqual(FipeRevenda.objects.get().mes, date(2026, 11, 1))

    def test_reimportar_no_mes_atualiza_e_outro_mes_acumula(self):
        importar_estoque_fipe(str(self.arquivo(relatorio(CARROS[:1], titulo2="3 de nov de 2026"))))
        importar_estoque_fipe(str(self.arquivo(relatorio([("8589364", "VW", "AMAROK", "2022/2023", "203000.0")],
                                                          titulo2="20 de nov de 2026"))))
        importar_estoque_fipe(str(self.arquivo(relatorio(CARROS[:1]))))  # dezembro
        hist = list(FipeRevenda.objects.filter(codigo="8589364").values_list("mes", "valor", "data_ref"))
        self.assertEqual(hist, [(date(2026, 11, 1), Decimal("203000.00"), date(2026, 11, 20)),  # a mais recente do mês vale
                                (date(2026, 12, 1), Decimal("201912.00"), date(2026, 12, 15))])

    def test_formato_errado_avisa(self):
        with self.assertRaisesMessage(ValueError, "FIPE Atual"):
            importar_estoque_fipe(str(self.arquivo(relatorio(CARROS).replace("FIPE Atual", "Outra coisa"))))

    def test_pela_pagina_importar(self):
        p = self.arquivo(relatorio(CARROS))
        self.assertEqual(importar_arquivo(p, nome=p.name), ("ok", "estoque_fipe", 3))
        self.assertEqual(Importacao.objects.get().tipo, "estoque_fipe")
        admin = User.objects.create_superuser("adm", password="x")
        self.client.force_login(admin)
        with p.open("rb") as f:
            r = self.client.post(reverse("importar"), {"arquivos": f, "forcar": "1"})
        self.assertContains(r, "estoque_fipe: 3 linhas importadas")


class FipeRevendaFichaTest(TestCase):
    @classmethod
    def setUpTestData(cls):
        EstoqueSnapshot.objects.create(data_ref=date(2026, 12, 15), codigo="8589364", marca="VOLKSWAGEN",
                                       modelo="AMAROK V6 EXTREME", ano="2022/2023", dias=100, custo_compra=190000,
                                       custo_lancamentos=5000, custo_total=195000, valor_venda=219900)
        for mes, v in ((date(2026, 10, 1), "205000"), (date(2026, 11, 1), "203000"), (date(2026, 12, 1), "201912")):
            FipeRevenda.objects.create(codigo="8589364", mes=mes, valor=Decimal(v), data_ref=mes)
        cls.u = User.objects.create_user("v", password="x")

    def setUp(self):
        self.client.force_login(self.u)

    def test_ficha_mostra_fipe_do_revenda_mais(self):
        f = self.client.get(reverse("ficha", args=["8589364"]), {"parcial": 1}).context["fipe"]
        self.assertEqual(f["fonte"], "revenda")
        self.assertEqual(f["atual"], "R$ 201.912,00")
        self.assertEqual(f["dif_mes"], "-R$ 1.088,00")
        self.assertEqual(f["dif_tot"], "-R$ 3.088,00")  # desde outubro
        self.assertEqual(f["vs_custo"], "R$ 6.912,00")  # FIPE − custo total
        self.assertEqual(len(f["hist"]), 3)

    def test_vinculo_com_a_api_tem_prioridade(self):
        FipeCarro.objects.create(codigo="8589364", codigo_fipe="005506-9", ano_fipe="2023-3", descricao="AMAROK Extreme")
        FipePreco.objects.create(codigo_fipe="005506-9", ano_fipe="2023-3", mes=date.today().replace(day=1), valor=Decimal("201912"))
        f = self.client.get(reverse("ficha", args=["8589364"]), {"parcial": 1}).context["fipe"]
        self.assertEqual(f["fonte"], "api")
        self.assertEqual(f["codigo"], "005506-9")

    def test_carro_sem_fipe_nenhuma_continua_pedindo_vinculo(self):
        EstoqueSnapshot.objects.create(data_ref=date(2026, 12, 15), codigo="X1", marca="FORD", modelo="KA", ano="2020",
                                       dias=10, custo_compra=1, custo_lancamentos=0, custo_total=1, valor_venda=2)
        r = self.client.get(reverse("ficha", args=["X1"]), {"parcial": 1})
        self.assertIsNone(r.context["fipe"])
        self.assertContains(r, "Vincular este carro à tabela FIPE")
