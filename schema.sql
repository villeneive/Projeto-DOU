-- =============================================================================
-- RADAR DOU & GESTOR DE CONCURSOS
-- Modelagem PostgreSQL / Supabase (100% compatível com Free Tier - Zero Storage)
-- =============================================================================

-- Extensões necessárias para UUID, busca textual sem acentos e trigramas
CREATE EXTENSION IF NOT EXISTS "pgcrypto";
CREATE EXTENSION IF NOT EXISTS "unaccent";
CREATE EXTENSION IF NOT EXISTS "pg_trgm";

-- Configuração de busca textual em Português sem acentos (imutável para índices)
CREATE OR REPLACE FUNCTION public.immutable_unaccent(text)
RETURNS text
LANGUAGE sql
IMMUTABLE PARALLEL SAFE STRICT
AS $$
    SELECT public.unaccent('public.unaccent', $1);
$$;

-- Função automática para atualizar o timestamp 'atualizado_em'
CREATE OR REPLACE FUNCTION public.trigger_set_atualizado_em()
RETURNS TRIGGER
LANGUAGE plpgsql
AS $$
BEGIN
    NEW.atualizado_em = NOW();
    RETURN NEW;
END;
$$;

-- =============================================================================
-- 1. TABELA: edicoes_dou
-- Armazena apenas metadados, resumo do dia e URL oficial do PDF na Imprensa Nacional
-- =============================================================================
CREATE TABLE IF NOT EXISTS public.edicoes_dou (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    data_publicacao DATE NOT NULL UNIQUE,
    edicao TEXT NOT NULL DEFAULT 'Ordinária'
        CHECK (edicao IN ('Ordinária', 'Extra', 'Ordinária e Extra')),
    url_pdf_completo TEXT NOT NULL,
    resumo_geral_dia TEXT,
    fts_resumo TSVECTOR GENERATED ALWAYS AS (
        to_tsvector('portuguese', coalesce(resumo_geral_dia, ''))
    ) STORED,
    criado_em TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

COMMENT ON TABLE public.edicoes_dou IS 'Metadados diários do DOU com link direto para o PDF oficial em in.gov.br (sem ocupar Supabase Storage).';

CREATE INDEX IF NOT EXISTS idx_edicoes_dou_data
    ON public.edicoes_dou (data_publicacao DESC);

CREATE INDEX IF NOT EXISTS idx_edicoes_dou_fts
    ON public.edicoes_dou USING GIN (fts_resumo);

-- =============================================================================
-- 2. TABELA: concursos
-- Cadastro mestre de concursos previstos, autorizados, abertos e em andamento
-- =============================================================================
CREATE TABLE IF NOT EXISTS public.concursos (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    edicao_id UUID REFERENCES public.edicoes_dou(id) ON DELETE SET NULL,
    chave_unica TEXT UNIQUE,
    orgao TEXT NOT NULL,
    sigla TEXT,
    banca TEXT,
    status TEXT NOT NULL DEFAULT 'PREVISTO'
        CHECK (status IN (
            'PREVISTO',
            'AUTORIZADO',
            'INSCRICOES_ABERTAS',
            'EM_ANDAMENTO',
            'ENCERRADO'
        )),
    tem_vaga_acre BOOLEAN NOT NULL DEFAULT FALSE,
    prova_no_acre BOOLEAN NOT NULL DEFAULT FALSE,
    estados_abrangencia TEXT[] NOT NULL DEFAULT '{}',
    vagas_totais INTEGER DEFAULT 0,
    salario_min NUMERIC(12, 2),
    salario_max NUMERIC(12, 2),
    escolaridade TEXT,
    data_inicio_inscricao DATE,
    data_fim_inscricao DATE,
    data_isencao DATE,
    data_prova DATE,
    link_edital TEXT,
    cronograma_detalhado JSONB NOT NULL DEFAULT '[]'::jsonb,
    dados_completos JSONB NOT NULL DEFAULT '{}'::jsonb,
    fts_busca TSVECTOR GENERATED ALWAYS AS (
        setweight(to_tsvector('portuguese', coalesce(sigla, '')), 'A') ||
        setweight(to_tsvector('portuguese', coalesce(orgao, '')), 'A') ||
        setweight(to_tsvector('portuguese', coalesce(banca, '')), 'B') ||
        setweight(to_tsvector('portuguese', coalesce(escolaridade, '')), 'C')
    ) STORED,
    atualizado_em TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

COMMENT ON TABLE public.concursos IS 'Concursos extraídos do DOU com suporte a upsert em retificações e flags dedicadas ao Acre.';

DROP TRIGGER IF EXISTS set_concursos_atualizado_em ON public.concursos;
CREATE TRIGGER set_concursos_atualizado_em
BEFORE UPDATE ON public.concursos
FOR EACH ROW
EXECUTE FUNCTION public.trigger_set_atualizado_em();

-- Índices de performance e Full-Text Search em concursos
CREATE INDEX IF NOT EXISTS idx_concursos_fts
    ON public.concursos USING GIN (fts_busca);

CREATE INDEX IF NOT EXISTS idx_concursos_orgao_trgm
    ON public.concursos USING GIN (public.immutable_unaccent(orgao) gin_trgm_ops);

CREATE INDEX IF NOT EXISTS idx_concursos_status
    ON public.concursos (status);

CREATE INDEX IF NOT EXISTS idx_concursos_radar_acre
    ON public.concursos (tem_vaga_acre, prova_no_acre)
    WHERE tem_vaga_acre = TRUE OR prova_no_acre = TRUE;

CREATE INDEX IF NOT EXISTS idx_concursos_estados_gin
    ON public.concursos USING GIN (estados_abrangencia);

CREATE INDEX IF NOT EXISTS idx_concursos_data_prova
    ON public.concursos (data_prova)
    WHERE data_prova IS NOT NULL;

CREATE INDEX IF NOT EXISTS idx_concursos_atualizado_em
    ON public.concursos (atualizado_em DESC);

-- =============================================================================
-- 3. TABELA: movimentacoes_concurso
-- Histórico cronológico de editais, retificações, comissões e homologações
-- =============================================================================
CREATE TABLE IF NOT EXISTS public.movimentacoes_concurso (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    concurso_id UUID NOT NULL REFERENCES public.concursos(id) ON DELETE CASCADE,
    edicao_id UUID REFERENCES public.edicoes_dou(id) ON DELETE SET NULL,
    tipo TEXT NOT NULL
        CHECK (tipo IN (
            'NOVO_EDITAL',
            'RETIFICACAO',
            'COMISSAO_FORMADA',
            'AUTORIZACAO',
            'HOMOLOGACAO',
            'RESULTADO'
        )),
    data_movimentacao DATE NOT NULL DEFAULT CURRENT_DATE,
    resumo_ia TEXT NOT NULL,
    fts_resumo TSVECTOR GENERATED ALWAYS AS (
        to_tsvector('portuguese', coalesce(resumo_ia, ''))
    ) STORED,
    criado_em TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

COMMENT ON TABLE public.movimentacoes_concurso IS 'Linha do tempo auditável de todas as publicações do DOU referentes a um concurso.';

CREATE INDEX IF NOT EXISTS idx_movimentacoes_concurso_id
    ON public.movimentacoes_concurso (concurso_id, data_movimentacao DESC);

CREATE INDEX IF NOT EXISTS idx_movimentacoes_edicao_id
    ON public.movimentacoes_concurso (edicao_id);

CREATE INDEX IF NOT EXISTS idx_movimentacoes_fts
    ON public.movimentacoes_concurso USING GIN (fts_resumo);

-- =============================================================================
-- 4. TABELA: meus_concursos
-- Gestão pessoal de estudos, acompanhamento e alertas de colisão de datas
-- =============================================================================
CREATE TABLE IF NOT EXISTS public.meus_concursos (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    concurso_id UUID NOT NULL UNIQUE REFERENCES public.concursos(id) ON DELETE CASCADE,
    nivel_interesse TEXT NOT NULL DEFAULT 'ACOMPANHANDO'
        CHECK (nivel_interesse IN ('ESTUDANDO', 'INSCRITO', 'ACOMPANHANDO')),
    alerta_colisao TEXT,
    notas_pessoais TEXT,
    criado_em TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

COMMENT ON TABLE public.meus_concursos IS 'Concursos monitorados pelo usuário para sincronização .ics no Google Agenda e detecção de conflitos.';

CREATE INDEX IF NOT EXISTS idx_meus_concursos_nivel
    ON public.meus_concursos (nivel_interesse);

-- =============================================================================
-- 5. TABELA: notificacoes_sistema
-- Central de alertas internos na interface web (sininho)
-- =============================================================================
CREATE TABLE IF NOT EXISTS public.notificacoes_sistema (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tipo TEXT NOT NULL
        CHECK (tipo IN (
            'DIARIO_NOVO',
            'ATUALIZACAO_MEU_CONCURSO',
            'COLISAO_DATAS',
            'RADAR_ACRE'
        )),
    titulo TEXT NOT NULL,
    mensagem TEXT NOT NULL,
    link_referencia TEXT,
    lida BOOLEAN NOT NULL DEFAULT FALSE,
    fts_notificacao TSVECTOR GENERATED ALWAYS AS (
        to_tsvector('portuguese', coalesce(titulo, '') || ' ' || coalesce(mensagem, ''))
    ) STORED,
    criado_em TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

COMMENT ON TABLE public.notificacoes_sistema IS 'Notificações internas exibidas no painel web com controle de leitura.';

CREATE INDEX IF NOT EXISTS idx_notificacoes_nao_lidas
    ON public.notificacoes_sistema (lida, criado_em DESC);

CREATE INDEX IF NOT EXISTS idx_notificacoes_fts
    ON public.notificacoes_sistema USING GIN (fts_notificacao);

-- =============================================================================
-- 6. TABELA: acervo_links
-- Registro permanente e imutável de todos os links capturados (DOU, editais, retificações)
-- =============================================================================
CREATE TABLE IF NOT EXISTS public.acervo_links (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    url TEXT NOT NULL UNIQUE,
    titulo TEXT NOT NULL,
    categoria TEXT NOT NULL DEFAULT 'EDITAL_CONCURSO'
        CHECK (categoria IN (
            'CADERNO_DOU',
            'ATO_DOU',
            'EDITAL_CONCURSO',
            'RETIFICACAO',
            'ATO_PREPARATORIO'
        )),
    orgao_ou_secao TEXT,
    data_referencia DATE NOT NULL DEFAULT CURRENT_DATE,
    registrado_em TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_acervo_links_data
    ON public.acervo_links (data_referencia DESC, registrado_em DESC);

-- =============================================================================
-- 7. TABELA: integracoes_sistema
-- Estado persistente do Google Cloud OAuth2 (Google Calendar API) e Sentinela DOU
-- =============================================================================
CREATE TABLE IF NOT EXISTS public.integracoes_sistema (
    chave TEXT PRIMARY KEY,
    dados JSONB NOT NULL DEFAULT '{}'::jsonb,
    atualizado_em TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

