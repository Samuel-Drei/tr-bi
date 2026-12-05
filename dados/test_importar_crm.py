"""Relatórios cujas tabelas são visões do CRM não podem ser gravados pelo BI."""
import tempfile
from unittest import mock

from django.contrib.auth.models import User
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.urls import reverse

from dados import fontes, importadores
from dados.models import Importacao, VendaCanal


def arquivo(nome):
    f = tempfile.NamedTemporaryFile(suffix=".pdf", delete=False)
    f.write(b"%PDF-1.4 teste"); f.close()
    return f.name


class ImportarViaCrmTests(TestCase):
    def test_canal_de_venda_nao_grava_quando_e_visao_do_crm(self):
        with mock.patch("dados.fontes.tabela_somente_leitura", return_value=True), \
             mock.patch.object(importadores, "importar_canal_venda") as grava:
            status, tipo, n = importadores.importar_arquivo(arquivo("x"), nome="Relatório Canal de Venda.pdf")
        self.assertEqual((status, tipo, n), ("via_crm", "canal_venda", 0))
        grava.assert_not_called()
        self.assertFalse(Importacao.objects.exists())
        self.assertFalse(VendaCanal.objects.exists())

    def test_os_quatro_relatorios_do_crm_sao_recusados(self):
        casos = {"Histórico de estoque.xls": "historico_estoque", "Estoque com margem.xls": "estoque_margem",
                 "Vendas mensais por vendedor.pdf": "vendas_vendedor", "Canal de venda.pdf": "canal_venda"}
        with mock.patch("dados.fontes.tabela_somente_leitura", return_value=True):
            for nome, tipo in casos.items():
                self.assertEqual(importadores.importar_arquivo(arquivo("x"), nome=nome)[:2], ("via_crm", tipo), nome)

    def test_clientes_e_notas_continuam_pela_importacao_do_bi(self):
        with mock.patch("dados.fontes.tabela_somente_leitura", return_value=True):
            self.assertFalse(fontes.tipo_via_crm("clientes"))
            self.assertFalse(fontes.tipo_via_crm("impostos"))

    def test_banco_local_com_tabela_normal_nao_bloqueia(self):  # SQLite/Postgres local: tabela comum
        for tipo in fontes.TABELAS_POR_TIPO:
            self.assertFalse(fontes.tipo_via_crm(tipo), tipo)

    def test_tela_importar_explica_em_vez_de_dar_erro(self):
        User.objects.create_user("adm", "a@a.com", "x", is_staff=True)
        self.client.login(username="adm", password="x")
        with mock.patch("dados.fontes.tabela_somente_leitura", return_value=True), \
             mock.patch.object(importadores, "importar_canal_venda") as grava:
            r = self.client.post(reverse("importar"), {"arquivos": SimpleUploadedFile("Relatório Canal de Venda.pdf", b"%PDF-1.4")})
        self.assertContains(r, "Canal de venda entra pelo CRM")
        self.assertNotContains(r, "Falha ao ler")
        grava.assert_not_called()

    def test_tela_importar_marca_o_que_entra_pelo_crm(self):
        User.objects.create_user("adm", "a@a.com", "x", is_staff=True)
        self.client.login(username="adm", password="x")
        with mock.patch("dados.fontes.tabela_somente_leitura", side_effect=lambda m: m.__name__ in ("VendaCanal", "Veiculo", "EstoqueSnapshot", "VendasVendedorMes")):
            r = self.client.get(reverse("importar"))
        self.assertContains(r, "entra pelo CRM", count=4)  # estoque, margem, vendedor, canal; não notas nem clientes
