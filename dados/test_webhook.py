import json

from django.test import TestCase, override_settings

from .models import WebhookRevenda

TOKEN = "token-de-teste-123"


@override_settings(REVENDA_WEBHOOK_TOKEN=TOKEN)
class WebhookRevendaTests(TestCase):
    def url(self, token=TOKEN, tipo=""):
        return f"/webhook/revenda-mais/{token}/" + (f"{tipo}/" if tipo else "")

    def test_json_e_guardado(self):
        corpo = {"placa": "ABC1D23", "evento": "saida"}
        r = self.client.post(self.url(tipo="saida"), json.dumps(corpo), content_type="application/json")
        self.assertEqual(r.status_code, 200)
        a = WebhookRevenda.objects.get()
        self.assertEqual((a.tipo, a.dados), ("saida", corpo))
        self.assertEqual(r.json(), {"ok": True, "id": a.id})

    def test_formulario_e_guardado(self):
        self.client.post(self.url(tipo="entrada"), {"placa": "XYZ9A88", "valor": "1000"})
        a = WebhookRevenda.objects.get()
        self.assertEqual((a.tipo, a.dados), ("entrada", {"placa": "XYZ9A88", "valor": "1000"}))

    def test_texto_qualquer_fica_bruto(self):
        self.client.post(self.url(), "<xml>oi</xml>", content_type="text/xml")
        a = WebhookRevenda.objects.get()
        self.assertEqual((a.corpo, a.dados, a.tipo), ("<xml>oi</xml>", None, ""))

    def test_json_invalido_nao_quebra(self):
        r = self.client.post(self.url(), "{quebrado", content_type="application/json")
        self.assertEqual(r.status_code, 200)
        self.assertIsNone(WebhookRevenda.objects.get().dados)

    def test_token_errado_404_sem_gravar(self):
        r = self.client.post(self.url(token="errado"), "{}", content_type="application/json")
        self.assertEqual(r.status_code, 404)
        self.assertFalse(WebhookRevenda.objects.exists())

    def test_tipo_invalido_404(self):
        self.assertEqual(self.client.post(self.url(tipo="outro"), "{}", content_type="application/json").status_code, 404)

    @override_settings(REVENDA_WEBHOOK_TOKEN="")
    def test_sem_token_configurado_fica_desligado(self):
        self.assertEqual(self.client.post(self.url(token=""), "{}", content_type="application/json").status_code, 404)
        self.assertEqual(self.client.post(self.url(), "{}", content_type="application/json").status_code, 404)

    def test_get_responde_sem_gravar(self):
        self.assertEqual(self.client.get(self.url(tipo="entrada")).json(), {"ok": True})
        self.assertFalse(WebhookRevenda.objects.exists())

    def test_ip_vem_do_proxy(self):
        self.client.post(self.url(), "{}", content_type="application/json", HTTP_X_FORWARDED_FOR="1.2.3.4, 10.0.0.1")
        self.assertEqual(WebhookRevenda.objects.get().ip, "1.2.3.4")

    def test_corpo_grande_413(self):
        r = self.client.post(self.url(), "x" * (1024 * 1024 + 1), content_type="text/plain")
        self.assertEqual(r.status_code, 413)
        self.assertFalse(WebhookRevenda.objects.exists())
