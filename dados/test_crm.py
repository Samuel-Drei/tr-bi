from unittest import mock

from django.contrib.auth.models import Group, User
from django.test import TestCase, override_settings
from django.urls import reverse

SUPA = "https://proj.supabase.co"
LINK = f"{SUPA}/auth/v1/verify?token=SEGREDO&type=magiclink&redirect_to=https://crm.exemplo"


def resp(status=200, data=None):
    m = mock.Mock(status_code=status)
    m.json.return_value = data
    m.raise_for_status.side_effect = None if status < 400 else __import__("requests").HTTPError()
    return m


@override_settings(SUPABASE_URL=SUPA, SUPABASE_SERVICE_ROLE_KEY="chave-teste", CRM_URL="https://crm.exemplo")
class AbrirCrmTests(TestCase):
    def setUp(self):
        self.dono = User.objects.create_user("dono", "Dono@Loja.com", "x")
        self.dono.groups.add(Group.objects.create(name="Donos"))
        self.outro = User.objects.create_user("outro", "outro@loja.com", "x")
        self.url = reverse("abrir_crm")

    def crm(self, get_side_effect, post=None):
        p = mock.patch("dados.crm.requests")
        m = p.start(); self.addCleanup(p.stop)
        m.RequestException = __import__("requests").RequestException
        m.get.side_effect = get_side_effect
        m.post.return_value = post or resp(200, {"action_link": LINK})
        return m

    def test_anonimo_vai_para_login(self):
        r = self.client.get(self.url)
        self.assertEqual(r.status_code, 302); self.assertIn("/entrar", r["Location"])

    def test_fora_do_grupo_donos_recebe_403(self):
        m = self.crm([])
        self.client.force_login(self.outro)
        self.assertEqual(self.client.get(self.url).status_code, 403)
        m.post.assert_not_called()

    def test_dono_com_conta_ativa_e_redirecionado_ao_link(self):
        m = self.crm([resp(200, {"users": [{"id": "u1", "email": "dono@loja.com"}]}), resp(200, [{"active": True}])])
        self.client.force_login(self.dono)
        with self.assertNoLogs():  # o link não pode ir para log
            r = self.client.get(self.url)
        self.assertRedirects(r, LINK, fetch_redirect_response=False)
        self.assertEqual(r["Referrer-Policy"], "no-referrer"); self.assertIn("no-store", r["Cache-Control"])
        m.post.assert_called_once()
        self.assertEqual(m.post.call_args.kwargs["json"], {"type": "magiclink", "email": "dono@loja.com", "redirect_to": "https://crm.exemplo"})

    def test_email_sem_conta_no_crm_mostra_aviso_e_nao_cria_usuario(self):
        m = self.crm([resp(200, {"users": [{"id": "u9", "email": "outra@pessoa.com"}]})])
        self.client.force_login(self.dono)
        r = self.client.get(self.url)
        self.assertContains(r, "não tem conta no CRM", status_code=403)
        m.post.assert_not_called()  # generate_link criaria o usuário: nunca chamar sem conta

    def test_conta_inativa_no_crm(self):
        m = self.crm([resp(200, {"users": [{"id": "u1", "email": "dono@loja.com"}]}), resp(200, [{"active": False}])])
        self.client.force_login(self.dono)
        self.assertContains(self.client.get(self.url), "inativa", status_code=403)
        m.post.assert_not_called()

    def test_link_com_destino_estranho_e_descartado(self):
        self.crm([resp(200, {"users": [{"id": "u1", "email": "dono@loja.com"}]}), resp(200, [{"active": True}])],
                 post=resp(200, {"action_link": "https://malicioso.exemplo/x"}))
        self.client.force_login(self.dono)
        self.assertEqual(self.client.get(self.url).status_code, 502)

    def test_dono_sem_email_no_bi(self):
        self.dono.email = ""; self.dono.save()
        m = self.crm([])
        self.client.force_login(self.dono)
        self.assertContains(self.client.get(self.url), "não tem conta no CRM", status_code=403)
        m.get.assert_not_called()

    @override_settings(SUPABASE_SERVICE_ROLE_KEY="")
    def test_sem_configuracao_nao_chama_nada(self):
        m = self.crm([])
        self.client.force_login(self.dono)
        self.assertEqual(self.client.get(self.url).status_code, 503)
        m.get.assert_not_called()

    def test_botao_so_para_donos_e_so_se_configurado(self):
        self.client.force_login(self.dono)
        self.assertContains(self.client.get(reverse("painel")), 'href="/abrir-crm"')
        self.client.force_login(self.outro)
        self.assertNotContains(self.client.get(reverse("painel")), "abrir-crm")
        with override_settings(SUPABASE_SERVICE_ROLE_KEY=""):
            self.client.force_login(self.dono)
            self.assertNotContains(self.client.get(reverse("painel")), "abrir-crm")

    def test_card_atualizar_dados_escondido_e_botao_crm_no_lugar(self):
        self.client.force_login(self.dono)
        pag = self.client.get(reverse("painel"))
        self.assertNotContains(pag, "Atualizar dados")                      # card escondido por padrão
        self.assertContains(pag, "Entrar no CRM")                           # botão do CRM no lugar
        self.assertNotContains(pag, 'class="crm-btn"')                      # não fica mais no topo
        with override_settings(MOSTRAR_CARD_ATUALIZAR=True):                # o código continua: volta com a flag
            self.assertContains(self.client.get(reverse("painel")), "Atualizar dados")

    def test_botao_crm_do_menu_nao_aparece_para_quem_nao_e_dono(self):
        self.client.force_login(self.outro)
        self.assertNotContains(self.client.get(reverse("painel")), "Entrar no CRM")

    def test_chave_nunca_aparece_na_pagina(self):
        self.client.force_login(self.dono)
        self.assertNotContains(self.client.get(reverse("painel")), "chave-teste")


class CabecalhosTests(TestCase):
    def test_chave_secreta_nova_vai_so_em_apikey(self):
        from dados import crm
        with override_settings(SUPABASE_SERVICE_ROLE_KEY="sb_secret_abc"):
            self.assertEqual(crm._headers(), {"apikey": "sb_secret_abc"})
        with override_settings(SUPABASE_SERVICE_ROLE_KEY="eyJlegada"):
            self.assertEqual(crm._headers(), {"apikey": "eyJlegada", "Authorization": "Bearer eyJlegada"})
