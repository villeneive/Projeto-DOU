# Radar DOU & Gestor de Concursos

Plataforma enxuta, responsiva (PWA instalável no celular) e **100% gratuita** para acompanhamento do **Diário Oficial da União (`pesquisa.in.gov.br`)**, **concursos públicos já abertos e em andamento** (com destaque para o **Acre** e âmbito nacional), auditoria de cronograma completo com **Gemini 2.5 Flash**, agendamento direto no **Google Agenda** e alertas no **Telegram**.

---

## 1. Como Configurar suas Chaves Gratuitas (Render & GitHub)

### A) `GEMINI_API_KEY` (Google AI Studio)
1. Acesse [aistudio.google.com/apikey](https://aistudio.google.com/apikey) e clique em **Create API key**.
2. Cole o código gerado em `GEMINI_API_KEY`.

### B) `SUPABASE_URL` e `SUPABASE_KEY` (Banco de Dados PostgreSQL)
1. Em [supabase.com/dashboard](https://supabase.com/dashboard), abra seu projeto e vá em **SQL Editor → New query**.
2. Cole o conteúdo de [`schema.sql`](schema.sql) e clique em **Run** (necessário apenas na primeira vez).
3. Em **Settings → API Keys / Data API**, copie a **Project URL** (`SUPABASE_URL`) e a **Secret key (`sb_secret_...`)** (`SUPABASE_KEY`).

### C) `TELEGRAM_BOT_TOKEN` e `TELEGRAM_CHAT_ID` (Alertas no Telegram)
1. No aplicativo do Telegram, abra o perfil oficial **[@BotFather](https://t.me/BotFather)** e envie o comando `/newbot`.
2. Escolha um nome e um `@usuario_bot`; o BotFather responderá com o **`TELEGRAM_BOT_TOKEN`** (ex.: `123456789:AAF...`).
3. Abra o seu novo bot no Telegram e toque em **Começar (`/start`)**.
4. No painel web do Radar DOU, clique no botão **Telegram** no topo e depois em **"Descobrir Chat ID & Enviar Teste"** — o sistema descobrirá automaticamente o seu número de `TELEGRAM_CHAT_ID` e enviará uma mensagem de confirmação.

---

## 2. Como Funciona o "Programar Concurso" e o Google Agenda

Ao clicar em **Programar Concurso** em qualquer certame:
1. A IA verifica e estrutura **todas as datas do cronograma** (isenção, inscrições, vencimento da taxa, provas objetivas/discursivas e demais etapas).
2. O sistema confere automaticamente se há **colisão de datas de prova** com outros concursos já programados.
3. Na aba **Minha Agenda**, você pode:
   - Clicar em **Importar tudo no Google Agenda (.ics)** para adicionar todas as etapas de uma só vez no celular ou computador (sem depender do tempo de resposta do servidor gratuito);
   - Clicar em **Agendar no Google** ao lado de qualquer etapa individual para abri-la direto no Google Agenda em 1 clique;
   - Ou usar o **Link de sincronia contínua** em *Google Agenda → Outras agendas (+) → De URL*.

---

## 3. Execução Local

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env

# Sincronizar DOU + Concursos Abertos:
python -m worker.pipeline

# Iniciar servidor web:
uvicorn app.main:app --reload --host 0.0.0.0 --port 8000
```

---

## 4. Deploy Gratuito no Render e Automação 2x/Dia no GitHub Actions

1. **Render (Site + PWA Instalável no Celular):** Conecte o repositório `villeneive/Projeto-DOU` em [dashboard.render.com/blueprints](https://dashboard.render.com/blueprints). O arquivo [`render.yaml`](render.yaml) configura tudo automaticamente. Após publicado, abra o link `https://...onrender.com` no celular e toque em **Baixar App** (Android) ou **Compartilhar → Adicionar à Tela de Início** (iPhone).
2. **GitHub Actions (Coleta Automática 2x por dia útil):** Em **Settings → Secrets and variables → Actions** no GitHub, cadastre `GEMINI_API_KEY`, `SUPABASE_URL`, `SUPABASE_KEY`, `TELEGRAM_BOT_TOKEN` e `TELEGRAM_CHAT_ID`.
