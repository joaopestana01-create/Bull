# Análise de Ações

App em Python + Streamlit que roda, para **qualquer ticker do Yahoo Finance**, as análises criadas
na conversa original com o Claude.

A página inicial mostra os índices do dia (lista com minigráfico intradiário e selo de variação) e o
cabeçalho do ativo buscado: preço, variação do dia e os dados do pregão (abertura, máxima, mínima, volume,
valor de mercado, P/L, faixa de 52 semanas, beta). Abaixo ficam as abas:

| Aba | O que faz |
|---|---|
| **Deep Research** | Modelo de negócio (descrição em português quando a IA está configurada), moat vs. top 3 concorrentes, **qualidade do negócio** (ROIC de até 5 anos, conversão de caixa, dívida líquida ÷ EBITDA e variação do nº de ações em 3 anos, com indicador verde/amarelo/vermelho), catalisadores e assimetria piso/teto (com controles ajustáveis) |
| **Notícias** | Manchetes recentes do Yahoo sobre o ativo, com destaque para liderança, investigações e regulação |
| **Valuation** | Lista dos ativos comparados (preço e variação em 1 mês), P/S (TTM e forward), P/FCF, EV/EBITDA, margem bruta, crescimento YoY e **Score Valor/Crescimento** (P/S TTM ÷ crescimento %, menor = melhor). **DCF reverso**: o crescimento anual do FCF por 10 anos que o preço atual implica (desconto e perpetuidade editáveis), comparado com o crescimento real de receita e FCF |
| **Red flags** | Visão cética: concentração de clientes, margens em 4 trimestres, venda de insiders, gap GAAP vs. ajustado e cortes de estimativas, ranqueados por gravidade |
| **Sinais** | Sinais de compra e venda por regras fixas (valuation vs. histórico e pares, médias móveis, RSI, distância da máxima, fundamentos, revisões, notícias), resumo "X de Y favoráveis", suas regras pessoais e um backtest de 5 anos. Não é previsão |
| **Gráficos** | 10 gráficos interativos (preço em linha ou velas, com médias opcionais e volume; desempenho vs. S&P 500, valuation, receita/lucro e margens trimestrais, carteira, segmentos, correlação, distância da máxima, histórico salvo), períodos 1D, 1S, 1M, 3M, 6M, 1A, 5A, YTD e Máx, US$/R$, botão Atualizar e atualização automática no pregão. Cache de 5 minutos |
| **Simulador** | Até 3 carteiras × cenários hipotéticos editáveis, com resultado em US$ e R$ |
| **Carteira vs. CDI** | Suas posições (rules.json) em reais vs. CDI acumulado (Banco Central, SGS série 12) e S&P 500 em reais, em gráfico, e o retorno de cada posição separado em ação e câmbio |
| **Assistente IA** | Chat com o Claude sobre o ativo, usando os dados das outras abas. Também: botão **Resumo IA** (Deep Research) e **Desafie minha tese** (Sinais). Requer chave da API |
| **Histórico** | Análises salvas em `dados.json`, com data, filtráveis por ticker |
| **Glossário** | 40 termos explicados do zero (Valuation, Rentabilidade, Saúde financeira, Mercado, Conceitos), com busca, fórmula, exemplo com os números do ticker atual, como interpretar, uma "pegadinha" e termos relacionados |

**Ajuda em todo o app:** um "?" ao lado dos indicadores (grades, títulos de seção e de gráfico, cartões) mostra a
definição do glossário e o link **saiba mais**, que abre a aba Glossário nesse termo numa nova aba do navegador
(a análise atual fica como está). Nas tabelas, a definição aparece ao passar o mouse no cabeçalho da coluna, e
os links ficam na linha "Termos desta tabela" embaixo.

**Editar o glossário:** todo o texto fica em `glossario.json` (um termo por bloco; o campo `_como_editar` no
topo explica cada campo). Os exemplos ao vivo usam `{campos}` como `{preco}` e `{pl}`; a lista dos campos
disponíveis está em `core/glossary.py` (`KNOWN_KEYS`). Se algo ficar errado no arquivo, a aba mostra o
problema em vez de quebrar, e `pytest tests/test_glossary.py` aponta o termo com defeito. Para o "?" aparecer
num rótulo novo da tela, inclua uma regra em `LABEL_RULES` no mesmo arquivo.

**Regras pessoais (`rules.json`):** máximo por ativo, níveis de revisão de queda e de alta e, por ticker, preço
médio, % da carteira, data da compra (opcional) e "minha tese". Edite pelo app (aba Sinais → Minhas regras →
Salvar, ou a tabela de posições da aba Carteira vs. CDI) ou direto no arquivo:

```json
{
  "max_posicao_pct": 20.0,
  "stop_revisao_pct": -25.0,
  "realizacao_revisao_pct": 50.0,
  "posicoes": {"NVDA": {"preco_medio": 150.0, "pct_carteira": 12.0, "data_compra": "2025-06-02",
                        "tese": "Liderança em IA..."}}
}
```

**Carteira vs. CDI:** o gráfico compra a carteira no início do período com os pesos atuais (renormalizados para
100%), sem rebalancear: é uma aproximação, que não considera aportes em datas diferentes. A tabela mede cada
posição desde a sua data da compra (com o preço médio, se informado); sem data, desde o início do período. O CDI
vem da API pública do Banco Central (só as datas são enviadas) e fica em cache por 1 hora.

**Checagem de preço:** se a variação entre os dois últimos pontos de preço passar de 10%, o app mostra
um alerta vermelho ("verifique este preço em outra fonte") no topo e em cada análise.

Os dados vêm **só do `yfinance`** (sem scraping). Dado indisponível aparece como **N/A**, nunca é
inventado. Cada análise mostra a data/hora da coleta e da cotação.

## Instalação

Requer Python 3.10 ou mais novo.

```bash
cd stock-app
python -m venv .venv

# Windows (PowerShell)
.venv\Scripts\Activate.ps1
# macOS / Linux
source .venv/bin/activate

pip install -r requirements-dev.txt   # app + pytest (no servidor basta requirements.txt)
```

(As versões ficam fixas em `requirements.txt`, as mesmas testadas.)

## Como rodar

```bash
streamlit run app.py
```

O navegador abre em `http://localhost:8501`. Digite um ticker:

- Ações americanas: `NVDA`, `AAPL`, `MSFT`
- B3: `PETR4.SA`, `VALE3.SA`
- BDRs: `NVDC34.SA`. Os fundamentos vêm do ativo-objeto (NVDA), detectado automaticamente; dá
  para corrigir no campo **Ativo-objeto do BDR**.

Os pares são sugeridos pela indústria do Yahoo e podem ser editados em cada aba. O botão
**Salvar no histórico** grava todas as análises do ticker atual em `dados.json`.

## Visual

Tema escuro e plano, no estilo de um app nativo de finanças: fundo preto, superfícies `#1C1C1E`, linhas
finas `#2C2C2E`, texto branco e cinza `#8E8E93`. Só duas cores de destaque: verde `#30D158` (alta) e
vermelho `#FF453A` (queda); o azul `#0A84FF` fica para links e a aba ativa. Fonte do sistema, números com
algarismos tabulares, conteúdo com no máximo 900 px de largura (no celular, margem de 16 px).

- Todo o CSS fica em `style.css` (carregado uma vez por processo; reinicie o servidor depois de editar).
- As cores dos componentes do Streamlit ficam em `.streamlit/config.toml`.
- Todos os gráficos usam o template Plotly de `core/theme.py`.

## Publicar no Streamlit Community Cloud (grátis)

**O que NÃO vai para o GitHub** (está no `.gitignore`): `.streamlit/secrets.toml` (chave da API), `rules.json`
(posições e teses), `dados.json` (histórico), `ai_cache.json` e a pasta `.venv`. No app publicado, carteira e
histórico começam vazios.

1. Crie uma conta em **github.com** e instale o **GitHub Desktop** (desktop.github.com).
2. No GitHub Desktop: *File → Add local repository →* escolha a pasta `stock-app` → *create a repository*.
   Na lista de alterações, confira que **não** aparecem `rules.json`, `dados.json`, `ai_cache.json` nem
   `.streamlit/secrets.toml`. Faça o *Commit* e depois *Publish repository* com **Keep this code private** marcado.
3. Em **share.streamlit.io**: entre com o GitHub (autorize o acesso a repositórios privados) → *Create app* →
   repositório `stock-app`, branch `main`, arquivo `app.py`.
4. *Advanced settings*: Python **3.14** (a mesma versão do computador; se não houver, 3.13) e, em **Secrets**:
   `ANTHROPIC_API_KEY = "sk-ant-..."`. Depois do deploy, os segredos ficam em *⋮ → Settings → Secrets*.
5. Acesso: app de repositório privado já nasce privado. Em *Settings → Sharing*, mantenha "Only specific people
   can view this app" e convide os e-mails permitidos (entram com Google ou link por e-mail). O plano grátis
   permite 1 app privado por vez.

Atualizar o app: altere no computador → *Commit* + *Push* no GitHub Desktop → o Cloud reinstala sozinho.
Observações: sem visitas por 12 horas o app "dorme" (abrir de novo acorda em alguns segundos); arquivos gravados
pelo app na nuvem (posições, histórico) não têm garantia de sobreviver a reinícios; o Yahoo às vezes limita
pedidos vindos de servidores na nuvem (aguarde e recarregue).

## IA (Claude, API da Anthropic)

As funções de IA são opcionais: sem chave, o resto do app funciona normalmente e as áreas de IA mostram
como configurar.

1. Crie uma chave em **console.anthropic.com**. A cobrança é por uso, separada da assinatura do Claude;
   defina um limite de gasto no console.
2. Abra `.streamlit/secrets.toml` e troque o texto de exemplo pela sua chave:
   ```toml
   ANTHROPIC_API_KEY = "sk-ant-..."
   ```
   (Alternativa: variável de ambiente `ANTHROPIC_API_KEY`.) Recarregue a página.

- **Segurança:** a chave só é lida do `secrets.toml` ou do ambiente; nunca aparece na tela, no log nem no
  `dados.json`. O `secrets.toml` está no `.gitignore`. Trate a chave como senha.
- **O que a IA vê:** um resumo em texto das abas Deep Research, Valuation, Red flags, Sinais e Notícias
  (expander "O que a IA está vendo" na aba Assistente). Ela é instruída a usar só esses dados, dizer quando
  algo não está lá, responder em português simples e nunca dar ordem de compra/venda nem previsão de preço.
- **Modelo e custo:** `claude-haiku-5-5` (rápido e barato), configurável em `core/ai.py` (`MODEL`,
  `EFFORT`, `MAX_TOKENS` e a tabela de preços). Cada resposta mostra os tokens usados e o custo estimado;
  a aba Assistente mostra o total da sessão. Uma pergunta típica custa frações de centavo de dólar.
- **Cache:** o Resumo IA e o Desafie minha tese ficam guardados em `ai_cache.json` por ticker e por dia
  (no caso da tese, também pelo texto). Clicar de novo no mesmo dia não gera custo; "Gerar novamente"
  força um texto novo. Os dados do app vão com *prompt caching*, o que barateia perguntas seguidas.
- **Tradução da descrição:** com a chave configurada, a descrição da empresa (em inglês no Yahoo) é
  traduzida automaticamente uma vez por ticker e guardada no mesmo `ai_cache.json` (cerca de US$ 0,001 cada;
  refeita depois de 7 dias, quando o cache é limpo). Sem chave, aparece o original em inglês.
- As conversas do chat ficam só na sessão do navegador (não vão para o histórico).

## Testes

```bash
pytest                         # fórmulas e IA com cliente falso (offline, rápido, sem custo)
pytest -m network              # NVDA, AMD e AVGO com dados reais + testes ponta a ponta da interface
```

## Limites dos dados (e por que alguns campos são N/A)

| Item do prompt original | No app |
|---|---|
| Concentração de clientes (10-K) | N/A, com link para o 10-K na SEC |
| Status 10b5-1 das vendas de insiders | N/A, com link para os Form 4 na SEC |
| Gap GAAP vs. non-GAAP | *Proxy*: EPS GAAP vs. EPS ajustado usado pelo Yahoo |
| Cortes de guidance | *Proxy*: revisões do consenso dos analistas em 90 dias |
| Moat qualitativo, lançamentos, eventos regulatórios | N/A (exigem notícias e julgamento) |
| Receita por segmento | N/A |

O app também confere o Yahoo contra ele mesmo (market cap vs. preço × ações, EV recalculado,
margem bruta vs. demonstrativos, FCO vs. soma trimestral) e mostra um aviso quando há divergência.

## Como adicionar uma análise nova

Cada análise é um arquivo em `analyses/` que expõe um objeto `ANALYSIS`. O app descobre o arquivo
sozinho e cria a aba; não é preciso mexer em `app.py`.

```python
# analyses/minha_analise.py
import streamlit as st

from analyses.base import Analysis
from core import fmt, ui


def run(snap, peers):            # snap = dados do ativo (core.data.Snapshot)
    return {"as_of": snap.as_of(), "pl": snap.info.get("trailingPE")}


def render(result, key):         # desenha a seção (também usado no Histórico)
    ui.data_caption(result["as_of"])
    st.metric("P/L", fmt.mult(result["pl"]))


ANALYSIS = Analysis(key="minha_analise", title="Minha análise",
                    description="…", order=40, run=run, render=render,
                    peer_count=0)  # > 0 para pedir pares
```

Regras: `run` devolve um dicionário serializável em JSON, sempre com `as_of`; as fórmulas puras
ficam em `core/metrics.py`, com teste em `tests/test_metrics.py`.

## Estrutura

```
app.py              interface (abas, busca, histórico)
analyses/           uma análise por arquivo (research, valuation, red_flags, news, signals, charts,
                    simulator, portfolio_cdi, assistant)
core/data.py        coleta via yfinance + cache de 5 min + data/hora
core/ai.py          IA: modelo, prompt de sistema, chave, chamada, custo e erros
core/ai_context.py  texto com os dados do app enviado à IA
core/ai_cache.py    ai_cache.json (respostas guardadas por dia)
core/ai_ui.py       componentes visuais da IA
core/metrics.py     fórmulas puras e testadas
core/fundamentals.py DCF reverso, crescimento histórico e qualidade do negócio (puras e testadas)
core/portfolio.py   carteira em R$, CDI acumulado e separação ação/câmbio (puras e testadas)
core/peers.py       sugestão de pares por indústria/setor
core/bdr.py         BDR → ativo-objeto
core/history.py     leitura/gravação do dados.json
core/fmt.py, ui.py  formatação pt-BR e componentes visuais (listas, selos, grade chave/valor, notícias)
core/theme.py       paleta e template Plotly únicos
core/glossary.py    glossário: leitura, busca, exemplos ao vivo e mapa rótulo → termo
core/glossary_ui.py aba Glossário
glossario.json      todo o texto do glossário (editável)
style.css           todo o CSS do app
tests/              testes offline e com dados reais
dados.json          histórico (local; fora do Git)
rules.json          posições e regras pessoais (local; fora do Git)
requirements.txt    dependências do app (versões fixas); requirements-dev.txt = + pytest
```

---

*Material de estudo. Não é recomendação de investimento.*
