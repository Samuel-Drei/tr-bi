from django.conf import settings

from . import crm
from .models import EstoqueSnapshot, Importacao


def loja(request):
    ctx = {"loja_nome": settings.LOJA_NOME, "loja_local": settings.LOJA_LOCAL}
    if getattr(request, "user", None) and request.user.is_authenticated:
        ult = Importacao.objects.order_by("-criado_em").values_list("criado_em", flat=True).first()
        ctx["ultima_importacao"] = ult.astimezone().strftime("%d/%m %H:%M") if ult else None
        ref = EstoqueSnapshot.objects.order_by("-data_ref").values_list("data_ref", flat=True).first()
        parados = EstoqueSnapshot.objects.filter(data_ref=ref, dias__gt=settings.DIAS_PARADO).order_by("-dias") if ref else EstoqueSnapshot.objects.none()
        ctx["mostrar_crm"] = crm.configurado() and crm.e_dono(request.user)
        ctx["mostrar_card_atualizar"] = settings.MOSTRAR_CARD_ATUALIZAR
        ctx["alertas"] = parados.count() or None
        ctx["alertas_itens"] = [{"modelo": e.modelo.title(), "placa": e.placa, "dias": e.dias, "codigo": e.codigo} for e in parados[:5]]
        ctx["dias_parado"] = settings.DIAS_PARADO
        from .gerente import pode_editar
        ctx["ve_financeiro"] = pode_editar(request.user)
    return ctx
