from django.db import models


class Importacao(models.Model):
    """Registro de cada arquivo importado; o hash evita processar o mesmo arquivo duas vezes."""

    arquivo = models.CharField(max_length=300)
    tipo = models.CharField(max_length=40)
    sha256 = models.CharField(max_length=64, unique=True)
    linhas = models.PositiveIntegerField(default=0)
    periodo_ini = models.DateField(null=True, blank=True)
    periodo_fim = models.DateField(null=True, blank=True)
    criado_em = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-criado_em"]

    def __str__(self):
        return f"{self.tipo} · {self.arquivo}"


class Veiculo(models.Model):
    """Histórico de estoque: todo veículo que passou pela loja."""

    codigo = models.CharField(max_length=20, primary_key=True)
    marca = models.CharField(max_length=60, blank=True)
    modelo = models.CharField(max_length=120)
    ano_fab = models.PositiveSmallIntegerField(null=True, blank=True)
    ano_mod = models.PositiveSmallIntegerField(null=True, blank=True)
    cor = models.CharField(max_length=40, blank=True)
    placa = models.CharField(max_length=10, blank=True, db_index=True)
    status = models.CharField(max_length=10, blank=True)  # NOVO / USADO
    tipo = models.CharField(max_length=20, blank=True)  # PRÓPRIO / CONSIG.
    dt_compra = models.DateField(null=True, blank=True)
    dt_venda = models.DateField(null=True, blank=True, db_index=True)
    situacao = models.CharField(max_length=20, blank=True, db_index=True)
    marcador = models.CharField(max_length=60, blank=True)  # PF, PJ, CONSIGNADO...

    def __str__(self):
        return f"{self.modelo} {self.placa}"


class Cliente(models.Model):
    clie_cod = models.CharField(max_length=20, primary_key=True)
    cpf_cnpj = models.CharField(max_length=20, blank=True, db_index=True)
    pessoa = models.CharField(max_length=20, blank=True)
    nome = models.CharField(max_length=200)
    cidade = models.CharField(max_length=80, blank=True)
    estado = models.CharField(max_length=2, blank=True)
    grupos = models.CharField(max_length=200, blank=True)
    dt_cadastro = models.DateField(null=True, blank=True)
    dt_ultima_compra = models.DateField(null=True, blank=True)
    qtd_veiculos_comprados = models.PositiveIntegerField(default=0)

    def __str__(self):
        return self.nome


class NotaVenda(models.Model):
    """Lista de impostos de veículos vendidos: uma linha por nota (entrada 1102, saída 5102...)."""

    codigo = models.CharField(max_length=20, db_index=True)
    dt_venda = models.DateField(db_index=True)
    modelo = models.CharField(max_length=120)
    placa = models.CharField(max_length=20, blank=True)
    tipo = models.CharField(max_length=20, blank=True)
    cfop = models.CharField(max_length=6, db_index=True)
    valor_compra = models.DecimalField(max_digits=12, decimal_places=2)
    valor_venda = models.DecimalField(max_digits=12, decimal_places=2)
    icms = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    pis = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    cofins = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    irpj = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    csll = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    localizacao = models.CharField(max_length=40, blank=True)

    @property
    def impostos(self):
        return self.icms + self.pis + self.cofins + self.irpj + self.csll


class EstoqueSnapshot(models.Model):
    """Foto diária da Lista Gerencial de Estoque com Margem."""

    data_ref = models.DateField(db_index=True)
    codigo = models.CharField(max_length=20)
    marca = models.CharField(max_length=60, blank=True)
    modelo = models.CharField(max_length=120)
    ano = models.CharField(max_length=10, blank=True)
    cor = models.CharField(max_length=40, blank=True)
    placa = models.CharField(max_length=10, blank=True)
    dias = models.PositiveIntegerField(default=0)
    custo_compra = models.DecimalField(max_digits=12, decimal_places=2)
    custo_lancamentos = models.DecimalField(max_digits=12, decimal_places=2)
    custo_total = models.DecimalField(max_digits=12, decimal_places=2)
    valor_venda = models.DecimalField(max_digits=12, decimal_places=2)

    class Meta:
        unique_together = [("data_ref", "codigo")]

    @property
    def margem(self):
        return self.valor_venda - self.custo_total


class VendasVendedorMes(models.Model):
    ano = models.PositiveSmallIntegerField(db_index=True)
    mes = models.PositiveSmallIntegerField()
    rotulo = models.CharField(max_length=200)  # texto original do relatório
    vendedor = models.CharField(max_length=120, db_index=True)
    origem = models.CharField(max_length=30, blank=True)  # PRÓPRIO, LEAD, CONSIGNADO...
    qtd = models.PositiveIntegerField()

    class Meta:
        unique_together = [("ano", "mes", "rotulo")]


class VendaCanal(models.Model):
    vendedor = models.CharField(max_length=120)
    dt_venda = models.DateField(db_index=True)
    modelo = models.CharField(max_length=120)
    placa = models.CharField(max_length=10)
    canal = models.CharField(max_length=60, db_index=True)


class Fechamento(models.Model):
    """Fechamento mensal (PDF do sistema). Lançado à mão no admin até haver relatório em XLS."""

    mes = models.DateField(unique=True, help_text="Primeiro dia do mês")
    receita_vendas = models.DecimalField(max_digits=14, decimal_places=2, default=0)
    custo_mercadorias = models.DecimalField(max_digits=14, decimal_places=2, default=0)
    custo_lancamentos = models.DecimalField(max_digits=14, decimal_places=2, default=0)
    custo_comissoes = models.DecimalField(max_digits=14, decimal_places=2, default=0)
    custo_impostos = models.DecimalField(max_digits=14, decimal_places=2, default=0)
    receita_financeiras = models.DecimalField(max_digits=14, decimal_places=2, default=0)
    receita_despachante = models.DecimalField(max_digits=14, decimal_places=2, default=0)
    custo_despachante = models.DecimalField(max_digits=14, decimal_places=2, default=0)
    diferenca_quitacao = models.DecimalField(max_digits=14, decimal_places=2, default=0)
    margem_bruta = models.DecimalField(max_digits=14, decimal_places=2, default=0)
    estoque_proprio = models.DecimalField(max_digits=14, decimal_places=2, default=0)
    contas_pagar = models.DecimalField(max_digits=14, decimal_places=2, default=0)
    contas_receber = models.DecimalField(max_digits=14, decimal_places=2, default=0)
    vendas_proprio = models.PositiveIntegerField(default=0)
    vendas_consignado = models.PositiveIntegerField(default=0)
    dias_medio_estoque = models.PositiveIntegerField(default=0)
    giro_estoque_pct = models.DecimalField(max_digits=6, decimal_places=2, default=0)
    recebimentos = models.DecimalField(max_digits=14, decimal_places=2, default=0)
    pagamentos = models.DecimalField(max_digits=14, decimal_places=2, default=0)

    class Meta:
        ordering = ["-mes"]


class Dre(models.Model):
    """Linhas do DRE do Revenda Mais (Demonstração de Resultados). Carregado direto no banco (tabela dados_dre)."""

    mes = models.DateField(db_index=True)
    grupo = models.CharField(max_length=40)  # Vendas Veiculos / Receita Operacional / Outras Receitas / Despesas
    conta = models.CharField(max_length=120)
    setor = models.CharField(max_length=60, null=True, blank=True)  # só despesas
    valor = models.DecimalField(max_digits=14, decimal_places=2)
    total = models.BooleanField(default=False)
    importado_em = models.DateTimeField(auto_now_add=True)

    class Meta:
        managed = False
        db_table = "dados_dre"
        unique_together = [("mes", "grupo", "conta")]


class WebhookRevenda(models.Model):
    """Aviso recebido dos Alertas do Revenda Mais (entrada/saída de estoque), guardado como chegou.

    O formato do corpo ainda não é documentado pelo Revenda Mais: por isso guardamos o texto bruto e,
    quando der para ler, o JSON/formulário em `dados`. O processamento vem depois de vermos avisos reais.
    """

    TIPOS = [("entrada", "Entrada de estoque"), ("saida", "Saída de estoque"), ("", "Não informado")]

    recebido_em = models.DateTimeField(auto_now_add=True, db_index=True)
    tipo = models.CharField(max_length=10, choices=TIPOS, blank=True, default="")
    content_type = models.CharField(max_length=120, blank=True, default="")
    corpo = models.TextField(blank=True, default="")
    dados = models.JSONField(null=True, blank=True)
    ip = models.CharField(max_length=45, blank=True, default="")
    user_agent = models.CharField(max_length=300, blank=True, default="")
    processado = models.BooleanField(default=False)

    class Meta:
        ordering = ["-recebido_em"]
        verbose_name = "Aviso do Revenda Mais"
        verbose_name_plural = "Avisos do Revenda Mais"

    def __str__(self):
        return f"{self.get_tipo_display()} · {self.recebido_em:%d/%m/%Y %H:%M}"


class Financiamento(models.Model):
    """Vendas financiadas (CRM: financing_sales). No Supabase é uma VISÃO só de leitura; no banco local, tabela."""

    sold_at = models.DateField(db_index=True)
    tipo = models.CharField(max_length=20, blank=True, default="")  # FINSP / REFIN
    modelo = models.CharField(max_length=120, blank=True, default="")
    placa = models.CharField(max_length=10, blank=True, default="")
    financiado = models.DecimalField(max_digits=14, decimal_places=2, default=0)
    banco = models.CharField(max_length=80, blank=True, default="")
    vendedor = models.CharField(max_length=120, blank=True, default="")

    class Meta:
        db_table = "dados_financiamento"
        ordering = ["-sold_at"]


class MetaBanco(models.Model):
    """Meta mensal de carros financiados por banco, combinada pela gerente com cada banco."""

    mes = models.DateField(help_text="Primeiro dia do mês")
    banco = models.CharField(max_length=80)
    meta = models.PositiveIntegerField()
    atualizado_em = models.DateTimeField(auto_now=True)

    class Meta:
        unique_together = [("mes", "banco")]
        verbose_name = "Meta por banco"
        verbose_name_plural = "Metas por banco"


class IdeiaCarro(models.Model):
    """Ideia para vender um carro parado (vídeo novo, baixar preço…), vista pela gerente, marketing e equipe."""

    codigo = models.CharField(max_length=20, db_index=True)  # código do veículo no Revenda Mais
    texto = models.TextField(max_length=1000)
    autor = models.CharField(max_length=150, blank=True, default="")
    criado_em = models.DateTimeField(auto_now_add=True)
    feito = models.BooleanField(default=False)

    class Meta:
        ordering = ["-criado_em"]
        verbose_name = "Ideia para carro parado"
        verbose_name_plural = "Ideias para carros parados"


class FipeCarro(models.Model):
    """Vínculo do carro do estoque com a tabela FIPE (código FIPE + ano/combustível)."""

    codigo = models.CharField(max_length=20, primary_key=True)  # código do veículo
    codigo_fipe = models.CharField(max_length=12)
    ano_fipe = models.CharField(max_length=10)  # ex.: 2016-3 (ano-combustível da API)
    descricao = models.CharField(max_length=200, blank=True, default="")
    vinculado_em = models.DateTimeField(auto_now_add=True)


class FipeRevenda(models.Model):
    """Preço FIPE de cada carro segundo o Revenda Mais (coluna "FIPE Atual" da Lista Gerencial de Estoque).

    Uma linha por carro por mês: a importação mais recente do mês prevalece. Conferido em 15/12/2026:
    bate centavo a centavo com a tabela FIPE oficial do mês (12 de 12 carros na amostra)."""

    codigo = models.CharField("código do veículo", max_length=20)
    mes = models.DateField("mês de referência")
    valor = models.DecimalField(max_digits=12, decimal_places=2)
    data_ref = models.DateField("data do relatório")
    atualizado_em = models.DateTimeField(auto_now=True)

    class Meta:
        unique_together = [("codigo", "mes")]
        ordering = ["mes"]
        verbose_name = "FIPE do Revenda Mais"
        verbose_name_plural = "FIPE do Revenda Mais"

    def __str__(self):
        return f"{self.codigo} · {self.mes:%m/%Y} · {self.valor}"


class FipePreco(models.Model):
    """Preço FIPE de um código/ano em um mês de referência: o histórico guardado mês a mês."""

    codigo_fipe = models.CharField(max_length=12)
    ano_fipe = models.CharField(max_length=10)
    mes = models.DateField()
    valor = models.DecimalField(max_digits=12, decimal_places=2)
    consultado_em = models.DateTimeField(auto_now=True)

    class Meta:
        unique_together = [("codigo_fipe", "ano_fipe", "mes")]
        ordering = ["mes"]
