# 📊 Painel da Revenda

Painel gerencial (BI) para revendas de veículos, alimentado pelos relatórios que o ERP **Revenda Mais** já exporta. Transforma planilhas e PDFs soltos em vendas, estoque, margem e impostos num só lugar, com filtros e exportação.

![Visão geral do painel](docs/painel.png)

---

## Por que existe

O dono de uma revenda acompanha o negócio em relatórios separados do ERP: um para estoque, outro para vendas, outro para impostos. Cada um precisa ser aberto, exportado e cruzado à mão.

O painel lê esses mesmos relatórios, padroniza os dados e mostra o que importa: quanto vendeu, com que margem, quais carros estão parados e quanto de imposto saiu.

Foi construído para uma rede de revenda de veículos de 3 lojas.

---

## O que ele mostra

| Página | Responde |
|---|---|
| **Painel** | Receita, custo, lucro e vendas do período num resumo |
| **Gerente de vendas** | Tela inicial da gerente: vendas do mês x meta, estoque, carros parados há mais de 80 dias (com ideias de ação), financiamentos por banco x meta e a ficha de cada carro (custos, FIPE e depreciação) |
| **Vendas** | O que foi vendido, por vendedor, canal e período |
| **Estoque** | Veículos em estoque, dias parados, custo e valor de venda |
| **Financeiro** | Receita x despesa com KPIs, despesas por setor > conta mês a mês, outras receitas detalhadas, financiamentos por banco e documentação paga pelo cliente x pela loja (DRE do Revenda Mais). Os fechamentos mensais ficam em *Financeiro › Fechamentos mensais* |
| **Despesas** | Gastos por setor e conta, mês a mês (DRE do Revenda Mais) |
| **Notas fiscais** | Vendas com nota, CFOP e impostos (ICMS, PIS, COFINS, IRPJ, CSLL) |
| **Clientes** | Base de clientes, última compra e veículos comprados |
| **Equipe** | Desempenho por vendedor |
| **Importar dados** | Envio dos relatórios pelo navegador |
| **Busca global** | Procura por placa, modelo ou cliente em todas as páginas |

Todas as listas têm **filtros e exportação CSV**. O **login é obrigatório**.
**Financeiro, Fechamentos e Despesas** só abrem para os grupos **Donos** e **Gerente** e para administradores: para os demais, os itens somem do menu e o acesso direto volta para o início.

---

## Como funciona

```text
Relatórios do Revenda Mais          Painel (Django)
┌─────────────────────────┐     ┌───────────────────────────────────┐
│ XLS · XLSX · PDF        │     │ Importadores (Python)             │
│ estoque, vendas,        │ ──► │  reconhece o tipo pelo nome,      │ ──► Postgres ──► Páginas
│ impostos, clientes      │     │  limpa e grava sem duplicar       │                 + CSV
└─────────────────────────┘     └───────────────────────────────────┘
```

- **Leitura de formatos difíceis:** os `.XLS` do ERP são, na verdade, XML Spreadsheet 2003 (lidos com `lxml`); os PDFs são lidos com `pdfplumber`; o XLSX, com `pandas`.
- **Importação idempotente:** reimportar um período substitui os dados dele, sem duplicar.
- **Por que relatórios e não API:** a API pública do Revenda Mais que conhecemos é só de entrada de leads. Por isso a ingestão parte dos relatórios exportados.

### Relatórios aceitos

| Relatório | Formato |
|---|---|
| Histórico de estoque | XLS |
| Lista Gerencial de Estoque com Margem | XLS |
| Lista de Impostos de Veículos Vendidos | XLS |
| Vendas Mensais por Vendedor | PDF |
| Relatório Canal de Venda | PDF |
| Exportação de clientes | XLSX |

O tipo é reconhecido pelo nome do arquivo.

---

## Stack

| Camada | Tecnologia |
|---|---|
| Backend | Python, Django 5 |
| Banco | PostgreSQL (SQLite local) |
| Dados | pandas, openpyxl, lxml, pdfplumber |
| Servidor | Gunicorn, WhiteNoise |
| Deploy | Render (`render.yaml`), Docker, Procfile |

---

## Rodar localmente

```bash
pip install -r requirements.txt
python manage.py migrate
python manage.py gerar_demo        # loja fictícia
# ou: python manage.py importar "<pasta com os relatórios>"
python manage.py createsuperuser
python manage.py runserver         # http://localhost:8000
```

Testes:

```bash
python manage.py test dados
```

---

## Publicar

### Render (recomendado)
1. **New → Blueprint** e selecione este repositório (usa o `render.yaml`).
2. Informe a senha do administrador (`DJANGO_SUPERUSER_PASSWORD`) quando o Render pedir.
3. Abra a URL gerada e entre com o usuário `admin`.

O primeiro deploy carrega a loja fictícia (`SEED_DEMO=1`). Para usar dados reais, mude `SEED_DEMO` para `0` e envie os relatórios pela página **Importar dados**.

### Docker, Railway, Heroku ou Koyeb
Use o `Dockerfile`/`docker-compose.yml` ou o `Procfile`, adicione um Postgres e defina as variáveis abaixo.

### Vercel
Funciona, mas o upload pela tela de importação esbarra no limite de 4,5 MB por requisição. Nesse caso importe pelo computador, com `DATABASE_URL` apontando para o banco de produção:

```bash
python manage.py importar "<arquivo ou pasta>"
```

### Variáveis de ambiente

| Variável | Função |
|---|---|
| `DJANGO_SECRET_KEY` | obrigatória em produção (sem ela o app não sobe) |
| `DATABASE_URL` | Postgres; sem ela usa SQLite local |
| `LOJA_NOME`, `LOJA_LOCAL` | identidade exibida no painel |
| `DJANGO_SUPERUSER_USERNAME` / `_PASSWORD` / `_EMAIL` | cria o administrador no deploy (comando `preparar`) |
| `SEED_DEMO=1` | carrega a loja fictícia se o banco estiver vazio |
| `DJANGO_ALLOWED_HOSTS`, `DJANGO_CSRF_ORIGINS` | domínios próprios, separados por vírgula |

### Produção na VPS com Supabase (CRM integrado)

Em produção o painel lê o banco do CRM no Supabase (projeto `tr-crm2`, schema `bi`), com o usuário `bi_painel` (`search_path=bi`, limite de 30 s por consulta). A conexão vem de `DATABASE_URL` no `.env` da VPS; sem ela o `docker-compose.vps.yml` usa o Postgres local, que fica como reserva.

- **Vêm do CRM (views somente leitura):** `dados_veiculo`, `dados_estoquesnapshot`, `dados_vendasvendedormes` e `dados_vendacanal`. Estoque, veículos e vendas por vendedor entram pelo CRM, e a página **Importar dados** não grava nessas tabelas.
- **Continuam pela importação do BI:** notas fiscais, clientes e fechamento mensal.
- A tela **Importar dados** recusa, com aviso, os relatórios que o CRM fornece (a tabela é uma visão): o BI detecta isso sozinho e não grava nada.
- A aba **Por Canal** do Painel fica oculta enquanto `dados_vendacanal` estiver vazia e volta sozinha quando o relatório "Canal de Venda" chegar.
- Subir com Traefik: `docker compose -f docker-compose.vps.yml up -d --build`.

### Botão "Abrir CRM" (login automático)

Usuários do grupo **Donos** veem o botão **Entrar no CRM** no menu lateral, no lugar do card "Atualizar dados". Ele abre `/abrir-crm`, que pede ao Supabase Auth um link mágico de uso único (Admin API) para o e-mail do usuário e redireciona para ele. O dono cai no CRM já logado.

- Variáveis no `.env` da VPS (não versionar): `SUPABASE_URL`, `SUPABASE_SERVICE_ROLE_KEY` e `CRM_URL`. A chave `service_role` fica só no servidor e nunca vai a template, JavaScript ou log. Sem ela o botão fica oculto.
- O e-mail do usuário do BI precisa ser o mesmo de uma conta **ativa** no CRM. Nenhuma conta é criada automaticamente (o `generate_link` do Supabase criaria o usuário, por isso o BI consulta antes). Sem conta, o usuário vê um aviso.
- O link gerado funciona como senha temporária: não é registrado em log, a página não é guardada em cache e o destino é validado.
- O grupo `Donos` é criado pelo comando `preparar`. Adicione os usuários em **Administração → Grupos**.
- O card "Atualizar dados" do menu lateral está escondido; `MOSTRAR_CARD_ATUALIZAR=1` no `.env` volta a exibi-lo.
- Testes: `python manage.py test dados` (`dados/test_crm.py`).

### Webhook do Revenda Mais (entrada e saída de estoque)

O Revenda Mais não tem API de leitura, mas os **Alertas** (Menu → Conf. Gerais → Alertas → Entrada de estoque / Saída de estoque) aceitam uma URL de webhook. O BI recebe esses avisos em:

```
https://paineltr.grupotech.cloud/webhook/revenda-mais/<REVENDA_WEBHOOK_TOKEN>/entrada/
https://paineltr.grupotech.cloud/webhook/revenda-mais/<REVENDA_WEBHOOK_TOKEN>/saida/
```

- `REVENDA_WEBHOOK_TOKEN` fica no `.env` da VPS (gere com `python -c "import secrets;print(secrets.token_urlsafe(32))"`). Vazio = endpoint desligado (404). Token errado também devolve 404 e nada é gravado.
- Cada aviso é guardado como chegou (texto bruto e, se der, JSON/formulário) em **Administração → Avisos do Revenda Mais**. O formato ainda não é documentado: o processamento (atualizar estoque, pré-venda, ranking) vem depois de vermos avisos reais.
- GET na URL responde `{"ok": true}` sem gravar, para testar. Corpo acima de 1 MB é recusado (413).
- Testes: `dados/test_webhook.py`.

---

## Limitações conhecidas

- Receita, custo e lucro do Painel e de Vendas vêm da lista de impostos: só cobrem vendas com nota fiscal.
- O Fechamento Mensal (PDF em imagem) não é lido automaticamente; lance pelo botão **Lançar fechamento** em Financeiro.
- Uma instalação por loja (sem multiempresa).
- A ingestão depende da exportação manual dos relatórios.

---

## Roadmap

- [ ] Ingestão automática (API ou webhook de saída do ERP, ou exportação agendada)
- [ ] Auditoria automática dos dados: margem negativa, custo zerado, placa duplicada
- [ ] Explicação das variações do mês em linguagem natural, com a conta aberta
- [ ] Alertas no WhatsApp dos donos, sob pedido
- [ ] Multiempresa

---

## Autor

Desenvolvido por **Samuel Teixeira** · [LinkedIn](https://linkedin.com/in/samuel-andrei) · [GitHub](https://github.com/Samuel-Drei)


---

## Gerente de vendas e FIPE

- Usuários do grupo **Gerente** (criado pelo `preparar`) caem direto em `/gerente/` depois do login e no app (PWA).
- **Parado** = mais de `DIAS_PARADO` dias em estoque (padrão 80). O alerta do sino usa o mesmo limite.
- **Metas por banco**: lançadas na própria tela (gerente, grupo Donos ou admin). O realizado vem das vendas financiadas do CRM (`bi.dados_financiamento`, visão sobre `public.financing_sales`; refinanciamentos não contam).
- **Meta da loja**: soma das metas dos vendedores no CRM (`bi.dados_metaloja`, visão sobre `public.goals`).
- **FIPE**: API pública da Parallelum (`fipe.parallelum.com.br`). Na ficha do carro escolhe-se marca > modelo > ano uma vez; o BI guarda o preço de cada mês e calcula a depreciação. Sem token a API libera o mês atual e os 2 anteriores; com `FIPE_TOKEN` (assinatura em fipe.api.br) vem o histórico longo. Para manter o histórico de todos os carros: `python manage.py atualizar_fipe` 1x por mês (a ficha também atualiza sozinha ao ser aberta).

No Supabase, as visões sobre o CRM pertencem ao `postgres` (o usuário do BI não lê o schema `public`) e dão leitura ao `bi_painel`.
