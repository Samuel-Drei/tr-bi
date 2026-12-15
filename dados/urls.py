from django.urls import path

from . import crm, financeiro, gerente, paginas, views, webhook

urlpatterns = [
    path("", views.painel, name="painel"),
    path("inicio/", gerente.inicio, name="inicio"),
    path("gerente/", gerente.gerente, name="gerente"),
    path("gerente/metas-banco/", gerente.metas_banco, name="metas_banco"),
    path("carro/<str:codigo>/", gerente.ficha, name="ficha"),
    path("carro/<str:codigo>/ideia/", gerente.ideia_nova, name="ideia_nova"),
    path("carro/<str:codigo>/fipe/", gerente.fipe_vincular, name="fipe_vincular"),
    path("ideia/<int:pk>/feito/", gerente.ideia_feita, name="ideia_feita"),
    path("fipe/marcas/", gerente.fipe_marcas, name="fipe_marcas"),
    path("fipe/modelos/", gerente.fipe_modelos, name="fipe_modelos"),
    path("fipe/anos/", gerente.fipe_anos, name="fipe_anos"),
    path("vendas/", paginas.vendas, name="vendas"),
    path("estoque/", paginas.estoque, name="estoque"),
    path("financeiro/", financeiro.financeiro, name="financeiro"),
    path("financeiro/fechamentos/", paginas.financeiro, name="fechamentos"),
    path("despesas/", paginas.despesas, name="despesas"),
    path("equipe/", paginas.equipe, name="equipe"),
    path("clientes/", paginas.clientes, name="clientes"),
    path("notas/", paginas.notas, name="notas"),
    path("importar/", paginas.importar, name="importar"),
    path("buscar/", paginas.buscar, name="buscar"),
    path("abrir-crm", crm.abrir_crm, name="abrir_crm"),
    path("abrir-crm/", crm.abrir_crm),
    path("webhook/revenda-mais/<str:token>/", webhook.receber, name="webhook_revenda"),
    path("webhook/revenda-mais/<str:token>/<str:tipo>/", webhook.receber, name="webhook_revenda_tipo"),
]
