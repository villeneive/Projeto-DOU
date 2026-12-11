"""
Suíte de testes automatizados do Radar DOU & Gestor de Concursos.

Valida:
1. Pré-filtragem Regex do DOU e detecção geográfica do Acre (AC)
2. Extração de PDF em memória RAM via PyMuPDF (`fitz`) sem gravar em disco/Storage
3. Normalização, mesclagem de cronogramas em retificações e schemas Pydantic
4. Geração do feed iCalendar `.ics` RFC 5545 e detector de colisão de datas
5. Quebra e codificação URL de mensagens longas do WhatsApp (CallMeBot)
6. Orquestração do pipeline diário (incluindo alertas urgentes em `meus_concursos`)
7. Rotas FastAPI (`GET /`, `GET /health`, `GET /calendar/{token}/meus-concursos.ics`, APIs REST)
"""

from __future__ import annotations

import os
from datetime import date

try:
    import pymupdf as fitz
except ImportError:  # pragma: no cover
    import fitz  # type: ignore[no-redef]
from fastapi.testclient import TestClient
from icalendar import Calendar

from app.main import app
from services.calendar_service import (
    detectar_colisoes_datas,
    gerar_feed_ics_meus_concursos,
)
from services.supabase_client import (
    gerar_chave_unica_concurso,
    mesclar_cronogramas,
)
from services.whatsapp_service import WhatsAppService, quebrar_mensagem_longa
from worker.dou_collector import (
    ColetaDiariaDOU,
    MateriaDOU,
    detectar_indicio_geografico_acre,
    extrair_texto_pdf_bytes_em_memoria,
    texto_passa_prefiltro_concurso,
)
from worker.gemini_analyzer import (
    ConcursoExtraidoSchema,
    ItemCronogramaSchema,
    reforcar_flags_geograficas,
)
from worker.pipeline import executar_pipeline_diario


def test_prefiltro_regex_concursos_e_descarte_ruido() -> None:
    # Deve aprovar edital legítimo
    assert texto_passa_prefiltro_concurso(
        titulo="EDITAL Nº 1, DE 10 DE DEZEMBRO DE 2026",
        tipo_ato="Edital",
        orgao="Ministério da Justiça / Polícia Federal",
        conteudo="Torna pública a abertura de inscrições para o concurso público para provimento de cargos efetivos.",
    )

    # Deve aprovar dispensa de licitação para contratação de banca organizadora na Seção 3
    assert texto_passa_prefiltro_concurso(
        titulo="EXTRATO DE DISPENSA DE LICITAÇÃO",
        tipo_ato="Extrato",
        orgao="Universidade Federal do Acre - UFAC",
        conteudo="Extrato de contrato por dispensa de licitação com o Cebraspe para realização de concurso público.",
    )

    # Deve descartar portaria individual de aposentadoria/progressão funcional
    assert not texto_passa_prefiltro_concurso(
        titulo="PORTARIA Nº 432",
        tipo_ato="Portaria",
        orgao="Ministério da Saúde",
        conteudo="Conceder aposentadoria voluntária ao servidor fulano de tal.",
    )

    # Deve descartar pregão eletrônico comum
    assert not texto_passa_prefiltro_concurso(
        titulo="AVISO DE LICITAÇÃO - PREGÃO ELETRÔNICO Nº 90/2026",
        tipo_ato="Aviso",
        orgao="Prefeitura Militar",
        conteudo="Pregão eletrônico para aquisição de material de escritório mediante processo seletivo de fornecedores.",
    )


def test_deteccao_geografica_acre_e_reforco_flags() -> None:
    assert detectar_indicio_geografico_acre("Vagas distribuídas em Rio Branco/AC e Cruzeiro do Sul.")
    assert detectar_indicio_geografico_acre("Provas aplicadas em todas as capitais da Federação.")

    schema = ConcursoExtraidoSchema(
        orgao="Instituto Federal do Acre",
        sigla="IFAC",
        tipo_movimentacao="NOVO_EDITAL",
        status="INSCRICOES_ABERTAS",
        tem_vaga_acre=False,
        prova_no_acre=False,
        estados_abrangencia=[],
        data_prova="15/03/2027",
        cronograma_detalhado=[
            ItemCronogramaSchema(evento="Prova Objetiva", data_inicio="15/03/2027")
        ],
        resumo_ia="Abertura de edital para docentes e técnicos em Rio Branco.",
    )
    enriquecido = reforcar_flags_geograficas(schema)
    assert enriquecido.tem_vaga_acre is True
    assert enriquecido.prova_no_acre is True
    assert "AC" in enriquecido.estados_abrangencia
    assert enriquecido.data_prova == "2027-03-15"


def test_extracao_pdf_pymupdf_em_memoria() -> None:
    doc = fitz.open()
    pag1 = doc.new_page()
    pag1.insert_text((50, 72), "Portaria comum de férias de servidor.")
    pag2 = doc.new_page()
    pag2.insert_text(
        (50, 72),
        "EDITAL DE ABERTURA DE CONCURSO PÚBLICO Nº 5/2026 - Vagas em Rio Branco - AC.",
    )
    pdf_bytes = doc.tobytes()
    doc.close()

    texto_filtrado = extrair_texto_pdf_bytes_em_memoria(pdf_bytes, filtrar_paginas_concurso=True)
    assert "CONCURSO PÚBLICO" in texto_filtrado
    assert "Página PDF 2" in texto_filtrado
    assert "férias de servidor" not in texto_filtrado


def test_mesclagem_cronograma_em_retificacao() -> None:
    original = [
        {"evento": "Início das Inscrições", "data_inicio": "2027-01-10", "data_fim": "2027-01-10"},
        {"evento": "Prova Objetiva", "data_inicio": "2027-03-01", "data_fim": "2027-03-01"},
    ]
    retificacao = [
        {"evento": "Prova Objetiva", "data_inicio": "2027-03-22", "data_fim": "2027-03-22"},
    ]
    mesclado = mesclar_cronogramas(original, retificacao)
    assert len(mesclado) == 2
    mapa = {m["evento"]: m["data_inicio"] for m in mesclado}
    assert mapa["Início das Inscrições"] == "2027-01-10"
    assert mapa["Prova Objetiva"] == "2027-03-22"
    assert gerar_chave_unica_concurso("Polícia Federal", "PF").startswith("pf__")


def test_detector_colisoes_e_gerador_ics() -> None:
    meus = [
        {
            "id": "m1",
            "concurso_id": "c-ufac",
            "nivel_interesse": "INSCRITO",
            "notas_pessoais": "Cargo Analista TI",
            "alerta_colisao": None,
            "concursos": {
                "id": "c-ufac",
                "orgao": "Universidade Federal do Acre",
                "sigla": "UFAC",
                "banca": "Cebraspe",
                "tem_vaga_acre": True,
                "prova_no_acre": True,
                "estados_abrangencia": ["AC"],
                "data_inicio_inscricao": "2027-01-05",
                "data_fim_inscricao": "2027-01-28",
                "data_isencao": "2027-01-10",
                "data_prova": "2027-04-18",
                "link_edital": "https://www.in.gov.br/web/dou/-/edital-ufac",
                "cronograma_detalhado": [
                    {"evento": "Prova Discursiva", "data_inicio": "2027-04-18"}
                ],
            },
        },
        {
            "id": "m2",
            "concurso_id": "c-ibama",
            "nivel_interesse": "ESTUDANDO",
            "notas_pessoais": "Analista Ambiental",
            "alerta_colisao": None,
            "concursos": {
                "id": "c-ibama",
                "orgao": "IBAMA",
                "sigla": "IBAMA",
                "banca": "FGV",
                "tem_vaga_acre": True,
                "prova_no_acre": True,
                "estados_abrangencia": ["NACIONAL"],
                "data_prova": "2027-04-18",
                "link_edital": "https://www.in.gov.br/web/dou/-/edital-ibama",
                "cronograma_detalhado": [],
            },
        },
    ]

    resultado = detectar_colisoes_datas(meus)
    assert resultado.possui_colisoes is True
    assert "18/04/2027" in (resultado.alertas_por_concurso["c-ufac"] or "")
    assert "18/04/2027" in (resultado.alertas_por_concurso["c-ibama"] or "")

    # Injeta alerta e gera o feed .ics
    meus[0]["alerta_colisao"] = resultado.alertas_por_concurso["c-ufac"]
    ics_bytes = gerar_feed_ics_meus_concursos(meus)
    cal = Calendar.from_ical(ics_bytes)
    eventos = [comp for comp in cal.walk() if comp.name == "VEVENT"]
    assert len(eventos) >= 5
    sumarios = [str(ev.get("summary")) for ev in eventos]
    assert any("COLISÃO" in s for s in sumarios)


def test_whatsapp_quebra_mensagens_e_dry_run() -> None:
    texto_longo = "\n".join([f"Linha de destaque #{i}: Concurso Público Nacional" for i in range(80)])
    partes = quebrar_mensagem_longa(texto_longo, tamanho_maximo=600)
    assert len(partes) > 1
    assert "Parte 1/" in partes[0]

    svc = WhatsAppService(phone="5568999999999", apikey="123456")
    assert svc.enviar_mensagem("Teste dry-run", dry_run=True) is False


def test_pipeline_orquestracao_com_mocks() -> None:
    class FakeCollector:
        def coletar_edicao_do_dia(self, data_alvo=None, incluir_extras=True):
            return ColetaDiariaDOU(
                data_publicacao=data_alvo or date(2026, 12, 11),
                edicao="Ordinária",
                url_pdf_completo="https://pesquisa.in.gov.br/imprensa/jsp/visualiza/index.jsp?data=11/12/2026&jornal=530&pagina=1",
                total_materias_inspecionadas=120,
                materias_filtradas=[
                    MateriaDOU(
                        secao="DO3",
                        edicao_extra=False,
                        orgao_hierarquia="UFAC",
                        tipo_ato="Edital",
                        titulo="RETIFICAÇÃO DE CRONOGRAMA",
                        url_materia="https://www.in.gov.br/web/dou/-/retificacao-ufac",
                        url_pdf_pagina=None,
                        texto_limpo="Retifica a data da prova objetiva do concurso público da UFAC para 2027-05-10.",
                        indicio_acre=True,
                    )
                ],
            )

    class FakeAnalyzer:
        def analisar_materias_do_dia(self, data_publicacao, materias):
            return (
                "DOU com 1 retificação importante no Acre (UFAC).",
                [
                    {
                        "orgao": "Universidade Federal do Acre",
                        "sigla": "UFAC",
                        "banca": "Cebraspe",
                        "status": "EM_ANDAMENTO",
                        "tipo_movimentacao": "RETIFICACAO",
                        "tem_vaga_acre": True,
                        "prova_no_acre": True,
                        "estados_abrangencia": ["AC"],
                        "vagas_totais": 45,
                        "salario_min": 4500.0,
                        "salario_max": 10500.0,
                        "escolaridade": "Nível Superior",
                        "data_inicio_inscricao": None,
                        "data_fim_inscricao": None,
                        "data_isencao": None,
                        "data_prova": "2027-05-10",
                        "link_edital": "https://www.in.gov.br/web/dou/-/retificacao-ufac",
                        "cronograma_detalhado": [],
                        "dados_completos": {},
                        "resumo_ia": "Prova objetiva da UFAC adiada para 10/05/2027.",
                    }
                ],
            )

    class FakeDB:
        def __init__(self):
            self.notificacoes = []
            self.alertas = {}

        def upsert_edicao_dou(self, **kwargs):
            return {"id": "ed-1", **kwargs}

        def listar_meus_concursos(self):
            return [
                {
                    "id": "meu-1",
                    "concurso_id": "conc-ufac",
                    "nivel_interesse": "INSCRITO",
                    "alerta_colisao": None,
                    "concursos": {
                        "id": "conc-ufac",
                        "orgao": "Universidade Federal do Acre",
                        "sigla": "UFAC",
                        "prova_no_acre": True,
                        "estados_abrangencia": ["AC"],
                        "data_prova": "2027-05-10",
                    },
                },
                {
                    "id": "meu-2",
                    "concurso_id": "conc-pf",
                    "nivel_interesse": "ESTUDANDO",
                    "alerta_colisao": None,
                    "concursos": {
                        "id": "conc-pf",
                        "orgao": "Polícia Federal",
                        "sigla": "PF",
                        "prova_no_acre": True,
                        "estados_abrangencia": ["NACIONAL"],
                        "data_prova": "2027-05-10",
                    },
                },
            ]

        def upsert_concurso_inteligente(self, edicao_id, dados):
            return (
                {"id": "conc-ufac", **dados},
                False,
                ["Data da prova: 2027-04-18 -> 2027-05-10"],
            )

        def registrar_movimentacao(self, **kwargs):
            return ({"id": "mov-1", **kwargs}, True)

        def criar_notificacao(self, **kwargs):
            self.notificacoes.append(kwargs)
            return kwargs

        def atualizar_alertas_colisao_em_lote(self, mapa):
            self.alertas.update(mapa)

    class FakeWhatsApp:
        def __init__(self):
            self.urgentes = 0
            self.resumos = 0

        def enviar_alerta_urgente_meu_concurso(self, **kwargs):
            self.urgentes += 1
            return True

        def enviar_resumo_diario_dou(self, **kwargs):
            self.resumos += 1
            return True

    fake_db = FakeDB()
    fake_wpp = FakeWhatsApp()

    relatorio = executar_pipeline_diario(
        data_alvo=date(2026, 12, 11),
        dry_run=False,
        db=fake_db,  # type: ignore[arg-type]
        collector=FakeCollector(),  # type: ignore[arg-type]
        analyzer=FakeAnalyzer(),  # type: ignore[arg-type]
        whatsapp=fake_wpp,  # type: ignore[arg-type]
    )

    assert relatorio["status"] == "SUCESSO"
    assert relatorio["atualizacoes_meus_concursos"] == 1
    assert fake_wpp.urgentes == 1
    assert fake_wpp.resumos == 1
    tipos_notif = {n["tipo"] for n in fake_db.notificacoes}
    assert "ATUALIZACAO_MEU_CONCURSO" in tipos_notif
    assert "COLISAO_DATAS" in tipos_notif
    assert "RADAR_ACRE" in tipos_notif
    assert "DIARIO_NOVO" in tipos_notif
    assert fake_db.alertas.get("conc-ufac") is not None


def test_fastapi_endpoints_e_protecao_ics(monkeypatch) -> None:
    monkeypatch.setenv("CALENDAR_SECRET_TOKEN", "token-teste-seguro-123")
    client = TestClient(app)

    # Página inicial HTML
    resp_home = client.get("/")
    assert resp_home.status_code == 200
    assert "Radar DOU" in resp_home.text
    assert "Sincronizar com Google Agenda" in resp_home.text

    # Healthcheck
    resp_health = client.get("/health")
    assert resp_health.status_code == 200
    assert resp_health.json()["status"] == "ok"

    # Proteção do endpoint .ics com token inválido -> 403
    resp_ics_negado = client.get("/calendar/token-errado/meus-concursos.ics")
    assert resp_ics_negado.status_code == 403

    # Endpoint .ics com token correto -> 200 text/calendar válido
    resp_ics_ok = client.get("/calendar/token-teste-seguro-123/meus-concursos.ics")
    assert resp_ics_ok.status_code == 200
    assert "text/calendar" in resp_ics_ok.headers["content-type"]
    assert "BEGIN:VCALENDAR" in resp_ics_ok.text

    # APIs de consulta e modo demonstração interativo
    overview = client.get("/api/overview")
    assert overview.status_code == 200
    assert overview.json()["metricas"]["total_concursos"] >= 4

    assert client.get("/api/concursos").status_code == 200
    assert client.get("/api/meus-concursos").status_code == 200
    assert client.get("/api/edicoes").status_code == 200
    assert client.get("/api/notificacoes").status_code == 200

    # Endpoints PWA para instalação no celular (Android / iOS)
    resp_manifest = client.get("/manifest.json")
    assert resp_manifest.status_code == 200
    assert resp_manifest.json()["display"] == "standalone"

    resp_sw = client.get("/sw.js")
    assert resp_sw.status_code == 200
    assert resp_sw.headers.get("service-worker-allowed") == "/"

    resp_icon = client.get("/static/icons/icon-192.png")
    assert resp_icon.status_code == 200
