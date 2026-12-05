from django.contrib.auth.models import User
from django.test import Client, TestCase


class CsrfVencidoTest(TestCase):
    def test_login_com_token_vencido_volta_para_login(self):
        c = Client(enforce_csrf_checks=True)
        r = c.post("/entrar/", {"username": "x", "password": "y", "csrfmiddlewaretoken": "vencido"})
        self.assertRedirects(r, "/entrar/", fetch_redirect_response=False)
        r = c.get("/entrar/")
        self.assertContains(r, "desatualizada")

    def test_sair_com_token_vencido_desloga(self):
        User.objects.create_user("u", password="senha12345")
        c = Client(enforce_csrf_checks=True)
        c.login(username="u", password="senha12345")
        r = c.post("/sair/", {"csrfmiddlewaretoken": "vencido"})
        self.assertRedirects(r, "/entrar/", fetch_redirect_response=False)
        self.assertNotIn("_auth_user_id", c.session)
