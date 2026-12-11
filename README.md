# Radar DOU & Gestor de Concursos

Plataforma completa, modular e **100% hospedável em camadas gratuitas (Custo Zero)** para monitoramento diário automatizado do **Diário Oficial da União (Seções 1, 2 e 3)**, extração estruturada de editais/retificações via **Gemini 2.5 Flash**, foco especial em oportunidades no **Acre (AC)** e abrangência nacional, detecção automática de **colisão de datas de provas**, sincronização dinâmica com **Google Agenda (`.ics` sem OAuth)** e alertas no **WhatsApp via CallMeBot**.

---

## 1. Arquitetura e Regras de Economia (Free Tier)

- **Zero Upload de PDF no Supabase Storage:** O sistema **nunca** armazena PDFs no banco (respeitando folgadamente o limite gratuito de 500 MB do Supabase). Apenas metadados, JSON estruturado e a URL direta oficial na Imprensa Nacional (`in.gov.br`) são gravados. Quando necessário ler um PDF, o `PyMuPDF (fitz)` processa os bytes exclusivamente em memória RAM.
- **Pré-Filtragem Regex antes da IA:** O coletor (`worker/dou_collector.py`) filtra milhares de atos administrativos do DOU localmente via expressões regulares antes de acionar o `gemini-2.5-flash`, economizando mais de 95% da cota gratuita do Google AI Studio.
- **Google Agenda sem Google Cloud Console:** O endpoint `/calendar/{token}/meus-concursos.ics` gera um calendário RFC 5545 dinâmico. Quando uma retificação altera a data de uma prova no DOU, o banco é atualizado via *upsert* inteligente e o Google Agenda reflete a nova data automaticamente.
- **Radar Acre & Nacional:** Identificação explícita com flags `tem_vaga_acre` e `prova_no_acre` para certames no Acre, Rio Branco, municípios acreanos, Região Norte ou concursos nacionais com provas nas capitais.

### Estrutura do Projeto

```text
.
├── .env.example                     # Modelo de variáveis de ambiente
├── .github/workflows/daily_dou.yml  # Agendamento gratuito 2x/dia útil no GitHub Actions
├── README.md                        # Guia completo de configuração e deploy
├── requirements.txt                 # Dependências Python 3.11+
├── schema.sql                       # Modelagem PostgreSQL + Full-Text Search (Supabase)
├── app/
│   └── main.py                      # Backend FastAPI + API REST + Rota .ics
├── services/
│   ├── calendar_service.py          # Gerador iCalendar (.ics) e detector de colisão de provas
│   ├── supabase_client.py           # CRUD, Full-Text Search e upsert inteligente de retificações
│   └── whatsapp_service.py          # Notificador WhatsApp via CallMeBot API
├── templates/
│   ├── base.html                    # Layout base HTML5 + Tailwind CDN + Alpine.js
│   └── index.html                   # Interface completa com abas, modais e sininho de alertas
└── worker/
    ├── dou_collector.py             # Coleta DOU (Seções 1, 2 e 3), PyMuPDF em RAM e filtro Regex
    ├── gemini_analyzer.py           # Schemas Pydantic + extração com google-genai (gemini-2.5-flash)
    └── pipeline.py                  # Orquestrador diário, recálculo de colisões e alertas
```

---

## 2. Passo a Passo de Configuração das Chaves Gratuitas

### Passo 2.1 — Banco de Dados no Supabase (Gratuito)
1. Acesse [supabase.com/dashboard](https://supabase.com/dashboard) e crie um novo projeto gratuito (**Free Plan**).
2. No menu lateral esquerdo, abra **SQL Editor** -> **New query**.
3. Copie todo o conteúdo do arquivo [`schema.sql`](schema.sql) deste repositório, cole no editor e clique em **Run**. Isso criará as 5 tabelas (`edicoes_dou`, `concursos`, `movimentacoes_concurso`, `meus_concursos` e `notificacoes_sistema`) com índices GIN de Full-Text Search em português.
4. No menu lateral, acesse **Project Settings** -> **API**:
   - Copie a **Project URL** -> será o seu `SUPABASE_URL`.
   - Copie a chave **`service_role` (secret)** (recomendada para o backend/worker) ou a chave `anon` (caso mantenha RLS desativado no uso pessoal) -> será o seu `SUPABASE_KEY`.

### Passo 2.2 — Chave de IA no Google AI Studio (`gemini-2.5-flash`)
1. Acesse [aistudio.google.com/apikey](https://aistudio.google.com/apikey) com sua conta Google.
2. Clique em **Create API key** (camada gratuita, sem necessidade de cartão de crédito).
3. Copie a chave gerada -> será o seu `GEMINI_API_KEY`.

### Passo 2.3 — Alertas no WhatsApp Pessoal via CallMeBot (Gratuito)
1. Adicione o número oficial do CallMeBot aos contatos do seu celular: **`+34 644 71 81 99`** (ou verifique o número ativo em [callmebot.com/blog/free-api-whatsapp-messages](https://www.callmebot.com/blog/free-api-whatsapp-messages/)).
2. Envie pelo seu WhatsApp exatamente a seguinte mensagem para esse contato:
   ```text
   I allow callmebot to send me messages
   ```
3. Em poucos segundos, o bot responderá informando sua **`apikey`** numérica (ex: `123456`).
4. Configure no seu `.env`:
   - `CALLMEBOT_PHONE`: Seu número com código do país e DDD, apenas números (ex: `5568999999999`).
   - `CALLMEBOT_APIKEY`: A chave recebida na resposta do bot.

### Passo 2.4 — Token Secreto da Agenda (`.ics`)
Gere um token aleatório seguro no terminal para proteger sua rota de calendário:
```bash
python3 -c "import secrets; print(secrets.token_urlsafe(24))"
```
Salve o resultado em `CALENDAR_SECRET_TOKEN`.

---

## 3. Execução Local

1. Clone o repositório e crie o ambiente virtual Python 3.11+:
   ```bash
   python3 -m venv .venv
   source .venv/bin/activate
   pip install -r requirements.txt
   ```

2. Crie seu arquivo `.env` a partir do modelo:
   ```bash
   cp .env.example .env
   ```
   Edite o `.env` preenchendo `GEMINI_API_KEY`, `SUPABASE_URL`, `SUPABASE_KEY`, `CALENDAR_SECRET_TOKEN`, `CALLMEBOT_PHONE` e `CALLMEBOT_APIKEY`.

3. Execute o Worker Diário manualmente (modo real ou simulação `--dry-run`):
   ```bash
   # Simulação sem gravar no banco:
   python -m worker.pipeline --dry-run

   # Execução completa gravando no Supabase e notificando no WhatsApp:
   python -m worker.pipeline

   # Processar uma data específica do DOU:
   python -m worker.pipeline --data 2026-12-11
   ```

4. Inicie o Painel Web FastAPI:
   ```bash
   uvicorn app.main:app --reload --host 0.0.0.0 --port 8000
   ```
   Acesse `http://localhost:8000` no navegador.

---

## 4. Deploy Gratuito do Site (HTTPS) em 1 Clique no Render

Para abrir o sistema como um **site público na internet** (com HTTPS obrigatório para instalar o aplicativo no celular):

### Opção A — Automática em 1 Clique (Blueprint `render.yaml`)
1. Acesse [dashboard.render.com/blueprints](https://dashboard.render.com/blueprints) (crie uma conta gratuita com seu login do GitHub).
2. Clique em **New Blueprint Instance** e selecione o seu repositório **`villeneive/Projeto-DOU`**.
3. O Render lerá automaticamente o arquivo [`render.yaml`](render.yaml), criará o serviço gratuito e pedirá apenas que você cole suas chaves (`SUPABASE_URL`, `SUPABASE_KEY`, `GEMINI_API_KEY`, `CALLMEBOT_PHONE` e `CALLMEBOT_APIKEY`).
   > **Dica:** Você pode clicar em **Apply** mesmo antes de preencher as chaves para abrir e testar o site imediatamente no **Modo Demonstração Interativo**, e adicionar as chaves depois na aba *Environment*!
4. Em cerca de 2 minutos, o Render exibirá o link público do seu site (ex: `https://radar-dou-concursos.onrender.com`).

### Opção B — Manual (Web Service)
1. Em [render.com](https://render.com), clique em **New +** -> **Web Service** e conecte `villeneive/Projeto-DOU`.
2. Configure **Build Command:** `pip install -r requirements.txt`, **Start Command:** `uvicorn app.main:app --host 0.0.0.0 --port $PORT` e **Instance Type:** `Free`.
3. Adicione as variáveis do `.env.example` em **Environment Variables** e clique em **Deploy**.

---

## 4.1 Como Baixar / Instalar como Aplicativo no Celular (PWA)

O site já é um **PWA (Progressive Web App)** 100% responsivo com barra de navegação inferior nativa:
- **No Android (Chrome / Samsung / Edge):** Abra o link `https://...onrender.com` no celular e toque no botão verde **"Baixar App"** no topo do site (ou toque nos 3 pontinhos `⋮` do navegador -> **Instalar aplicativo**).
- **No iPhone / iPad (Safari):** Abra o link no **Safari**, toque no botão **Compartilhar** (quadrado com seta para cima) e selecione **"Adicionar à Tela de Início"**. O ícone **Radar DOU** aparecerá junto aos seus aplicativos e abrirá em tela cheia!

---

## 5. Automação Gratuita 2x ao Dia no GitHub Actions

O workflow [`.github/workflows/daily_dou.yml`](.github/workflows/daily_dou.yml) já está configurado para rodar automaticamente **2x por dia útil** (manhã às `08:30 BRT` para edições ordinárias e tarde às `16:00 BRT` para edições extras), sem depender do servidor web estar acordado no Render.

Para ativar:
1. No seu repositório no GitHub, acesse **Settings** -> **Secrets and variables** -> **Actions**.
2. Clique em **New repository secret** e cadastre cada um dos 5 segredos:
   - `GEMINI_API_KEY`
   - `SUPABASE_URL`
   - `SUPABASE_KEY`
   - `CALLMEBOT_PHONE`
   - `CALLMEBOT_APIKEY`
3. Para testar imediatamente, abra a aba **Actions** do repositório, selecione **Radar DOU - Coleta e Análise Diária** e clique em **Run workflow**.

---

## 6. Como Sincronizar com o Google Agenda (Sem OAuth)

1. Abra o seu painel web (no Render), vá na aba **Meus Concursos** e clique em **"Sincronizar com Google Agenda"** (ou copie o endereço `https://seu-app.onrender.com/calendar/SEU_TOKEN/meus-concursos.ics`).
2. No computador, acesse o [Google Agenda — Adicionar por URL](https://calendar.google.com/calendar/u/0/r/settings/addbyurl) (ou clique no sinal **`+`** ao lado de *Outras agendas* -> **De URL**).
3. Cole a sua URL `.ics` secreta e clique em **Adicionar agenda**.
4. Pronto! Todos os prazos de inscrição, isenção, provas e etapas dos seus concursos aparecerão automaticamente no Google Agenda do computador e do celular, atualizando sozinhos sempre que o DOU publicar uma retificação.
