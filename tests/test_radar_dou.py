"""
Suíte de testes automatizados do Radar DOU & Gestor de Concursos (v2 Enxuta).

Cobre:
1. Pré-filtragem Regex do DOU, último dia útil e detecção geográfica do Acre (AC)
2. Extração de PDF em memória RAM via PyMuPDF (`fitz`)
3. Extração de cronograma de concursos abertos e mesclagem em retificações
4. Geração `.ics` RFC 5545, links 1-clique Google Agenda e colisão de datas
5. Serviço oficial do Telegram Bot (particionamento HTML e modo dry-run)
6. Pipeline diário completo (DOU + Concursos Abertos + alertas Telegram)
7. Endpoints FastAPI: `POST /api/concursos/{id}/programar`, `GET` e `HEAD` no `.ics`, download individual `.ics` e PWA
"""

from __future__ import annotations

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
    enriquecer_cronograma_para_agenda,
    gerar_feed_ics_meus_concursos,
    gerar_link_google_calendar_evento,
)
from services.supabase_client import gerar_chave_unica_concurso, mesclar_cronogramas
from services.telegram_service import TelegramService, quebrar_mensagem_telegram
from worker.dou_collector import (
    ColetaDiariaDOU,
    MateriaDOU,
    detectar_indicio_geografico_acre,
    extrair_texto_pdf_bytes_em_memoria,
    texto_passa_prefiltro_concurso,
    ultimo_dia_util,
)
from worker.gemini_analyzer import (
    ConcursoExtraidoSchema,
    GeminiDOUAnalyzer,
    ItemCronogramaSchema,
    reforcar_flags_geograficas,
)
from worker.open_concursos_collector import extrair_cronograma_do_texto
from worker.pipeline import executar_pipeline_diario


def test_prefiltro_regex_e_ultimo_dia_util() -> None:
    # Sábado (12/12/2026) deve recuar para sexta-feira (11/12/2026)
    assert ultimo_dia_util(date(2026, 12, 12)) == date(2026, 12, 11)

    assert texto_passa_prefiltro_concurso(
        titulo="EDITAL Nº 1, DE 10 DE DEZEMBRO DE 2026",
        tipo_ato="Edital",
        orgao="Polícia Federal",
        conteudo="Torna pública a abertura de inscrições para o concurso público para provimento de cargos efetivos.",
    )
    assert not texto_passa_prefiltro_concurso(
        titulo="PORTARIA Nº 432",
        tipo_ato="Portaria",
        orgao="Ministério da Saúde",
        conteudo="Conceder aposentadoria voluntária ao servidor.",
    )


def test_deteccao_acre_e_auditoria_cronograma() -> None:
    assert detectar_indicio_geografico_acre("Provas em Rio Branco/AC e Cruzeiro do Sul.")

    schema = ConcursoExtraidoSchema(
        orgao="Polícia Civil do Estado do Acre",
        sigla="PC-AC",
        tipo_movimentacao="NOVO_EDITAL",
        status="INSCRICOES_ABERTAS",
        tem_vaga_acre=False,
        prova_no_acre=False,
        estados_abrangencia=[],
        data_prova="24/01/2027",
        cronograma_detalhado=[
            ItemCronogramaSchema(evento="Prova Objetiva", data_inicio="24/01/2027")
        ],
        resumo_ia="139 vagas no Acre.",
    )
    enriquecido = reforcar_flags_geograficas(schema)
    assert enriquecido.tem_vaga_acre is True
    assert enriquecido.prova_no_acre is True
    assert enriquecido.data_prova == "2027-01-24"

    # Auditoria determinística garante todas as etapas canônicas sem exigir chave externa
    analyzer = GeminiDOUAnalyzer(api_key="")
    etapas = analyzer.auditar_cronograma_concurso(
        {
            "orgao": "PC-AC",
            "banca": "IDECAN",
            "data_inicio_inscricao": "2026-11-11",
            "data_isencao": "2026-11-12",
            "data_fim_inscricao": "2026-12-14",
            "data_prova": "2027-01-24",
            "cronograma_detalhado": [],
        }
    )
    assert len(etapas) >= 4

    etapas_txt = extrair_cronograma_do_texto(
        "Seleção com prova discursiva, prova de títulos e aptidão física. Pagamento até 15/12/2026.",
        "2026-11-11",
        "2026-12-14",
        "2026-11-12",
        "2027-01-24",
    )
    assert any("Pagamento" in e["evento"] or "Taxa" in e["evento"] for e in etapas_txt)
    assert any("TAF" in e["evento"] for e in etapas_txt)


def test_extracao_pdf_pymupdf_em_memoria() -> None:
    doc = fitz.open()
    p1 = doc.new_page()
    p1.insert_text((50, 72), "EDITAL DE ABERTURA DE CONCURSO PÚBLICO Nº 5/2026 - Rio Branco - AC.")
    pdf_bytes = doc.tobytes()
    doc.close()

    texto = extrair_texto_pdf_bytes_em_memoria(pdf_bytes, filtrar_paginas_concurso=True)
    assert "CONCURSO PÚBLICO" in texto


def test_detector_colisoes_links_google_e_ics() -> None:
    link_gcal = gerar_link_google_calendar_evento(
        titulo="[PC-AC] Prova Objetiva",
        dt_inicio=date(2027, 1, 24),
        local="Rio Branco / Acre (AC)",
    )
    assert "calendar.google.com/calendar/render" in link_gcal
    assert "dates=20270124%2F20270125" in link_gcal or "dates=20270124/20270125" in link_gcal

    meus = [
        {
            "id": "m1",
            "concurso_id": "c-sarah",
            "nivel_interesse": "INSCRITO",
            "alerta_colisao": None,
            "concursos": {
                "id": "c-sarah",
                "orgao": "Rede SARAH",
                "sigla": "SARAH",
                "data_prova": "2027-01-31",
                "cronograma_detalhado": [
                    {"evento": "Prova Objetiva", "data_inicio": "2027-01-31"}
                ],
            },
        },
        {
            "id": "m2",
            "concurso_id": "c-ibge",
            "nivel_interesse": "ESTUDANDO",
            "alerta_colisao": None,
            "concursos": {
                "id": "c-ibge",
                "orgao": "IBGE",
                "sigla": "IBGE",
                "prova_no_acre": True,
                "data_prova": "2027-01-31",
                "cronograma_detalhado": [],
            },
        },
    ]

    res = detectar_colisoes_datas(meus)
    assert res.possui_colisoes is True
    assert "31/01/2027" in (res.alertas_por_concurso["c-sarah"] or "")

    enriq = enriquecer_cronograma_para_agenda(meus[0]["concursos"])
    assert enriq[0]["google_calendar_url"] is not None

    ics_bytes = gerar_feed_ics_meus_concursos(meus)
    cal = Calendar.from_ical(ics_bytes)
    assert any(comp.name == "VEVENT" for comp in cal.walk())
    assert len(mesclar_cronogramas([{"evento": "Prova", "data_inicio": "2027-01-01"}], [{"evento": "Prova", "data_inicio": "2027-01-31"}])) == 1
    assert gerar_chave_unica_concurso("Polícia Civil do Acre", "PC-AC").startswith("pc-ac__")


def test_telegram_quebra_e_dry_run() -> None:
    longo = "\n".join([f"Linha #{i} de atualização de concurso no DOU" for i in range(140)])
    partes = quebrar_mensagem_telegram(longo, tamanho_maximo=1500)
    assert len(partes) > 1

    tg = TelegramService(bot_token="123456:ABCDEF", chat_id="987654321")
    assert tg.is_configured is True
    assert tg.enviar_mensagem("<b>Teste</b>", dry_run=True) is False


def test_pipeline_com_telegram_e_colisao() -> None:
    class FakeCollector:
        def coletar_edicao_do_dia(self, data_alvo=None, incluir_extras=True):
            return ColetaDiariaDOU(
                data_publicacao=date(2026, 12, 11),
                edicao="Ordinária",
                url_pdf_completo="https://pesquisa.in.gov.br/imprensa/servlet/INPDFViewer?jornal=530&pagina=1&data=11/12/2026&captchafield=firstAccess",
                total_materias_inspecionadas=10,
                materias_filtradas=[
                    MateriaDOU(
                        secao="DO3",
                        edicao_extra=False,
                        orgao_hierarquia="IBGE",
                        tipo_ato="Edital",
                        titulo="RETIFICAÇÃO",
                        url_materia="https://pesquisa.in.gov.br",
                        url_pdf_pagina=None,
                        texto_limpo="Retificação da data da prova do concurso público do IBGE para 2027-01-24.",
                        indicio_acre=True,
                    )
                ],
            )

    class FakeOpenCollector:
        def coletar_concursos_abertos_e_em_andamento(self, data_ref=None):
            return []

    class FakeAnalyzer:
        is_configured = True

        def analisar_materias_do_dia(self, data_publicacao, materias):
            return (
                "Retificação do IBGE publicada.",
                [
                    {
                        "orgao": "IBGE",
                        "sigla": "IBGE",
                        "banca": "Banca Nacional",
                        "status": "EM_ANDAMENTO",
                        "tipo_movimentacao": "RETIFICACAO",
                        "tem_vaga_acre": True,
                        "prova_no_acre": True,
                        "estados_abrangencia": ["AC", "NACIONAL"],
                        "vagas_totais": 27279,
                        "salario_min": 2676.0,
                        "salario_max": 4370.0,
                        "escolaridade": "Médio",
                        "data_inicio_inscricao": None,
                        "data_fim_inscricao": None,
                        "data_isencao": None,
                        "data_prova": "2027-01-24",
                        "link_edital": "https://pesquisa.in.gov.br",
                        "cronograma_detalhado": [],
                        "dados_completos": {},
                        "resumo_ia": "Prova do IBGE alterada para 24/01/2027.",
                    }
                ],
            )

    class FakeDB:
        def __init__(self):
            self.notificacoes = []
            self.alertas = {}

        def upsert_edicao_dou(self, **kwargs):
            return {"id": "ed-233", **kwargs}

        def listar_meus_concursos(self):
            return [
                {
                    "id": "m1",
                    "concurso_id": "c-ibge",
                    "nivel_interesse": "ESTUDANDO",
                    "alerta_colisao": None,
                    "concursos": {"id": "c-ibge", "orgao": "IBGE", "sigla": "IBGE", "prova_no_acre": True, "data_prova": "2027-01-24"},
                },
                {
                    "id": "m2",
                    "concurso_id": "c-pcac",
                    "nivel_interesse": "INSCRITO",
                    "alerta_colisao": None,
                    "concursos": {"id": "c-pcac", "orgao": "Polícia Civil AC", "sigla": "PC-AC", "prova_no_acre": True, "data_prova": "2027-01-24"},
                },
            ]

        def upsert_concurso_inteligente(self, edicao_id, dados):
            return ({"id": "c-ibge", **dados}, False, ["Data da prova: 2027-01-31 -> 2027-01-24"])

        def registrar_movimentacao(self, **kwargs):
            return ({"id": "mov-1", **kwargs}, True)

        def criar_notificacao(self, **kwargs):
            self.notificacoes.append(kwargs)
            return kwargs

        def atualizar_alertas_colisao_em_lote(self, mapa):
            self.alertas.update(mapa)

    class FakeTelegram:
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
    fake_tg = FakeTelegram()

    rel = executar_pipeline_diario(
        data_alvo=date(2026, 12, 11),
        db=fake_db,  # type: ignore[arg-type]
        collector=FakeCollector(),  # type: ignore[arg-type]
        open_collector=FakeOpenCollector(),  # type: ignore[arg-type]
        analyzer=FakeAnalyzer(),  # type: ignore[arg-type]
        telegram=fake_tg,  # type: ignore[arg-type]
    )
    assert rel["status"] == "SUCESSO"
    assert fake_tg.urgentes == 1
    assert fake_tg.resumos == 1
    assert fake_db.alertas.get("c-ibge") is not None


def test_fastapi_programar_concurso_agenda_head_e_pwa(monkeypatch) -> None:
    monkeypatch.setenv("CALENDAR_SECRET_TOKEN", "token-estavel-123")
    client = TestClient(app)

    assert client.get("/").status_code == 200
    assert client.get("/health").status_code == 200

    # HEAD e GET no feed .ics do Google Agenda
    assert client.head("/calendar/token-estavel-123/meus-concursos.ics").status_code == 200
    resp_ics = client.get("/calendar/token-estavel-123/meus-concursos.ics")
    assert resp_ics.status_code == 200
    assert "BEGIN:VCALENDAR" in resp_ics.text
    assert client.get("/calendar/errado/meus-concursos.ics").status_code == 403

    # Ação 'Programar Concurso' verifica cronograma completo e detecta colisão (Rede SARAH x IBGE em 31/01/2027)
    r_prog1 = client.post("/api/concursos/real-aps-sarah-2026/programar")
    assert r_prog1.status_code == 200
    assert len(r_prog1.json()["etapas_verificadas"]) >= 2

    r_prog2 = client.post("/api/concursos/real-ibge-2026/programar")
    assert r_prog2.status_code == 200
    assert r_prog2.json()["possui_colisoes"] is True

    # Download direto .ics individual e completo
    assert client.get("/api/concursos/real-pcac-2026/agenda.ics").status_code == 200
    assert client.get("/api/agenda/meus-concursos.ics").status_code == 200

    # PWA
    assert client.get("/manifest.json").status_code == 200
    assert client.get("/sw.js").status_code == 200
