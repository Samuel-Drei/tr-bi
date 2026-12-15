"""Quem vê os números financeiros (Financeiro, Despesas, Fechamentos): Donos, Gerente e admin.
A tela da gerente de vendas foi para o CRM (só o papel gestor) em 15/12/2026."""
from functools import wraps

from django.contrib import messages
from django.shortcuts import redirect

GRUPO = "Gerente"


def pode_editar(user):
    """Metas por banco e acesso ao financeiro: gerente, donos e administradores."""
    return user.is_staff or user.groups.filter(name__in=(GRUPO, "Donos")).exists()


def restrito_financeiro(view):
    """Financeiro, Despesas e Fechamentos (resultado, gastos, margens): só Donos, Gerente e admin.
    Os demais voltam para o início com um aviso. Usar abaixo de @login_required."""
    @wraps(view)
    def wrapper(request, *args, **kwargs):
        if not pode_editar(request.user):
            messages.warning(request, "Os números financeiros são restritos aos donos e à gerência.")
            return redirect("inicio")
        return view(request, *args, **kwargs)
    return wrapper
