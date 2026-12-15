from django.contrib import admin

from . import models

admin.site.site_header = "Administração"
admin.site.site_title = "Administração"
admin.site.index_title = "Dados da revenda"

# nomes legíveis no admin (sem exigir migração)
NOMES = {
    "importacao": ("Importação", "Importações"), "veiculo": ("Veículo", "Veículos"),
    "cliente": ("Cliente", "Clientes"), "notavenda": ("Nota de venda", "Notas de venda"),
    "estoquesnapshot": ("Posição de estoque", "Posições de estoque"),
    "vendasvendedormes": ("Vendas por vendedor/mês", "Vendas por vendedor/mês"),
    "vendacanal": ("Venda por canal", "Vendas por canal"), "fechamento": ("Fechamento mensal", "Fechamentos mensais"),
}
for m in (models.Importacao, models.Veiculo, models.Cliente, models.NotaVenda,
          models.EstoqueSnapshot, models.VendasVendedorMes, models.VendaCanal, models.Fechamento):
    admin.site.register(m)

for m in (models.Importacao, models.Veiculo, models.Cliente, models.NotaVenda, models.EstoqueSnapshot,
          models.VendasVendedorMes, models.VendaCanal, models.Fechamento):
    m._meta.verbose_name, m._meta.verbose_name_plural = NOMES[m._meta.model_name]


@admin.register(models.WebhookRevenda)
class WebhookRevendaAdmin(admin.ModelAdmin):
    list_display = ("recebido_em", "tipo", "content_type", "ip", "processado")
    list_filter = ("tipo", "processado")
    readonly_fields = ("recebido_em", "tipo", "content_type", "corpo", "dados", "ip", "user_agent")
    search_fields = ("corpo",)

    def has_add_permission(self, request):
        return False


@admin.register(models.MetaBanco)
class MetaBancoAdmin(admin.ModelAdmin):
    list_display = ("mes", "banco", "meta", "atualizado_em")
    list_filter = ("mes", "banco")


@admin.register(models.IdeiaCarro)
class IdeiaCarroAdmin(admin.ModelAdmin):
    list_display = ("criado_em", "codigo", "texto", "autor", "feito")
    list_filter = ("feito",)
    search_fields = ("codigo", "texto", "autor")


@admin.register(models.FipeCarro)
class FipeCarroAdmin(admin.ModelAdmin):
    list_display = ("codigo", "codigo_fipe", "ano_fipe", "descricao", "vinculado_em")
    search_fields = ("codigo", "codigo_fipe", "descricao")


@admin.register(models.FipePreco)
class FipePrecoAdmin(admin.ModelAdmin):
    list_display = ("codigo_fipe", "ano_fipe", "mes", "valor", "consultado_em")
    list_filter = ("mes",)


@admin.register(models.FipeRevenda)
class FipeRevendaAdmin(admin.ModelAdmin):
    list_display = ("codigo", "mes", "valor", "data_ref", "atualizado_em")
    list_filter = ("mes",)
    search_fields = ("codigo",)
