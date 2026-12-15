from django.urls import path

from django.views.generic import RedirectView

from . import crm, financeiro, paginas, views, webhook

urlpatterns = [
    path("", views.painel, name="painel"),
    path("inicio/", RedirectView.as_view(pattern_name="painel"), name="inicio"),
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
