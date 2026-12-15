"""De onde vem cada tabela do BI: gravada pela importação do BI ou lida do CRM.

No Supabase, as tabelas de estoque, veículos, vendas por vendedor e canal são VISÕES que leem o CRM
em tempo real. Visão não aceita escrita, então a importação desses relatórios é feita no CRM.
A detecção é automática (olha se a tabela é uma visão), para funcionar igual no banco local.
"""
from django.db import connection

from .models import EstoqueSnapshot, VendaCanal, VendasVendedorMes, Veiculo

# tipo de relatório (ver importadores.detectar) -> tabelas que a importação grava
TABELAS_POR_TIPO = {
    "historico_estoque": (Veiculo,),
    "estoque_margem": (EstoqueSnapshot, Veiculo),
    "vendas_vendedor": (VendasVendedorMes,),
    "canal_venda": (VendaCanal,),
}

ROTULO = {
    "historico_estoque": "Histórico de estoque",
    "estoque_margem": "Estoque com margem",
    "vendas_vendedor": "Vendas por vendedor",
    "canal_venda": "Canal de venda",
    "estoque_fipe": "FIPE do estoque",
}


def tabela_somente_leitura(model):
    """True se a tabela do modelo é uma visão (ou visão materializada) no banco atual."""
    if connection.vendor != "postgresql":
        return False
    with connection.cursor() as cur:
        cur.execute(
            "select c.relkind from pg_class c join pg_namespace n on n.oid = c.relnamespace "
            "where c.relname = %s and n.nspname = any(current_schemas(false)) "
            "order by array_position(current_schemas(false), n.nspname) limit 1",
            [model._meta.db_table])
        linha = cur.fetchone()
    return bool(linha) and linha[0] in ("v", "m")


def tipo_via_crm(tipo):
    """True se esse tipo de relatório entra pelo CRM (alguma tabela que ele grava é só leitura)."""
    return any(tabela_somente_leitura(m) for m in TABELAS_POR_TIPO.get(tipo, ()))
