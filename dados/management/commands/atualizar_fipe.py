"""Consulta a FIPE de todos os carros vinculados e guarda o mês corrente (e os anteriores que a API liberar).

A ficha do carro já faz isso sozinha ao ser aberta; este comando serve para rodar 1x por mês (cron) e manter o
histórico de todos os carros, mesmo dos que ninguém abriu.
"""
from django.core.management.base import BaseCommand

from dados import fipe
from dados.models import FipeCarro


class Command(BaseCommand):
    help = "Atualiza os preços FIPE de todos os carros vinculados."

    def handle(self, **kw):
        ok = erro = 0
        for par in FipeCarro.objects.values_list("codigo_fipe", "ano_fipe").distinct():
            try:
                fipe.atualizar(*par)
                ok += 1
            except fipe.FipeErro as e:
                erro += 1
                self.stderr.write(f"{par[0]} {par[1]}: {e}")
        self.stdout.write(f"FIPE atualizada: {ok} modelo(s), {erro} com erro.")
