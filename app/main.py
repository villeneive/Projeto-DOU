"""
Servidor Web, PWA Mobile e API REST FastAPI - Radar DOU & Gestor de Concursos.

Inclui:
- Painel Web Enxuto e Responsivo + PWA Instalável (`GET /`, `/manifest.json`, `/sw.js`)
- Ação "Programar Concurso" (`POST /api/concursos/{id}/programar`): IA verifica todas as
  datas do cronograma, salva na agenda, detecta colisões e gera links diretos + `.ics`
- Integração tripla com Google Agenda (links 1-clique por etapa, download imediato `.ics`
  por concurso/carteira sem risco de cold-start e feed de assinatura `/calendar/{token}/meus-concursos.ics` com suporte a GET/HEAD)
- Integração e teste direto com **Telegram Bot** (`POST /api/telegram/testar`)
- Sincronização sob demanda do DOU e concursos abertos (`POST /api/sincronizar`)
"""

from __future__ import annotations

import hashlib
import logging
import os
import secrets
import time
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any, Literal, Optional

import httpx
from bs4 import BeautifulSoup
from dotenv import load_dotenv
from fastapi import BackgroundTasks, FastAPI, Header, HTTPException, Query, Request
from fastapi.responses import FileResponse, HTMLResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from pydantic import BaseModel, Field

from services.calendar_service import (
    construir_url_assinatura_google_1clique,
    detectar_colisoes_datas,
    enriquecer_cronograma_para_agenda,
    gerar_feed_ics_meus_concursos,
    gerar_ics_concurso_individual,
)
from services.demo_store import get_demo_store, obter_panorama_dou_fallback
from services.supabase_client import SupabaseService, get_supabase_service
from services.telegram_service import TelegramService
from worker.dou_collector import (
    DEFAULT_HEADERS,
    DOUCollector,
    construir_url_leitor_completo_dou,
    construir_url_pdf_oficial_dou,
    extrair_texto_pdf_bytes_em_memoria,
    ultimo_dia_util,
)
from worker.gemini_analyzer import GeminiDOUAnalyzer
from worker.pipeline import executar_pipeline_diario, sincronizar_base_verificada

load_dotenv()

logger = logging.getLogger("app.main")

BASE_DIR = Path(__file__).resolve().parent.parent
TEMPLATES_DIR = BASE_DIR / "templates"
STATIC_DIR = Path(__file__).resolve().parent / "static"

app = FastAPI(
    title="Radar DOU & Gestor de Concursos",
    description="Monitoramento completo do DOU, concursos abertos e previstos com Google Agenda e Telegram.",
    version="2.1.0",
)

app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")
templates = Jinja2Templates(directory=str(TEMPLATES_DIR))

_seed_verificado_executado = False
_CACHE_PANORAMA_DOU: dict[str, tuple[float, dict[str, Any]]] = {}
GOOGLE_IMPORT_SETTINGS_URL = "https://calendar.google.com/calendar/u/0/r/settings/export"


class ProgramarConcursoRequest(BaseModel):
    nivel_interesse: Literal["ESTUDANDO", "INSCRITO", "ACOMPANHANDO"] = "ESTUDANDO"
    notas_pessoais: Optional[str] = None


class AdicionarMeuConcursoRequest(BaseModel):
    concurso_id: str = Field(..., min_length=1)
    nivel_interesse: Literal["ESTUDANDO", "INSCRITO", "ACOMPANHANDO"] = "ESTUDANDO"
    notas_pessoais: Optional[str] = None


class AtualizarMeuConcursoRequest(BaseModel):
    nivel_interesse: Optional[Literal["ESTUDANDO", "INSCRITO", "ACOMPANHANDO"]] = None
    notas_pessoais: Optional[str] = None


class TestarTelegramRequest(BaseModel):
    bot_token: Optional[str] = None
    chat_id: Optional[str] = None


def obter_token_calendario() -> str:
    """
    Retorna um token estável para o feed `.ics`. Caso `CALENDAR_SECRET_TOKEN` não
    tenha sido customizado, deriva um hash estável a partir do projeto para não
    quebrar assinaturas existentes no Google Agenda a cada reinício.
    """
    token = (os.getenv("CALENDAR_SECRET_TOKEN") or "").strip()
    placeholders = {
        "",
        "troque_por_um_token_secreto_longo_e_unico",
        "troque_por_um_token_secreto_estavel",
    }
    if token not in placeholders:
        return token
    semente = (os.getenv("SUPABASE_URL") or "radar-dou-default-feed").encode("utf-8")
    return "rdou-" + hashlib.sha256(semente).hexdigest()[:20]


def construir_url_ics(request: Request) -> str:
    token = obter_token_calendario()
    base_env = (os.getenv("APP_BASE_URL") or "").strip().rstrip("/")
    proto_raw = request.headers.get("x-forwarded-proto") or ""
    host_raw = request.headers.get("x-forwarded-host") or request.headers.get("host") or ""

    proto = proto_raw.split(",")[0].strip()
    host = host_raw.split(",")[0].strip()

    if base_env and "localhost" not in base_env and "127.0.0.1" not in base_env:
        base = base_env
    elif host:
        esquema = proto or request.url.scheme or "http"
        if host.endswith(".onrender.com"):
            esquema = "https"
        base = f"{esquema}://{host}"
    else:
        base = str(request.base_url).rstrip("/")

    return f"{base}/calendar/{token}/meus-concursos.ics"


def garantir_seed_inicial_se_necessario(db: SupabaseService) -> None:
    """Sincroniza retificações verificadas (ex: PC-AC 28/02/2027), previstos e DOU completo uma vez por boot."""
    global _seed_verificado_executado
    if _seed_verificado_executado or not db.is_configured:
        return
    try:
        sincronizar_base_verificada(db)
        _seed_verificado_executado = True
    except Exception as exc:
        logger.warning("Aviso ao sincronizar base verificada no Supabase: %s", exc)


def recalcular_e_persistir_colisoes(db: SupabaseService) -> dict[str, Any]:
    meus = db.listar_meus_concursos()
    resultado = detectar_colisoes_datas(meus)
    db.atualizar_alertas_colisao_em_lote(resultado.alertas_por_concurso)

    for item in meus:
        cid = str(item.get("concurso_id") or "")
        item["alerta_colisao"] = resultado.alertas_por_concurso.get(cid)
        if item.get("concursos"):
            item["concursos"]["cronograma_detalhado"] = enriquecer_cronograma_para_agenda(
                item["concursos"]
            )

    return {
        "itens": meus,
        "conflitos": resultado.conflitos_detalhados,
        "possui_colisoes": resultado.possui_colisoes,
    }


def _buscar_texto_publicacao_para_auditoria(url: Optional[str]) -> str:
    """Obtém texto da página/PDF do edital em memória para auditoria de datas pela IA."""
    if not url or not url.startswith("http"):
        return ""
    try:
        with httpx.Client(headers=DEFAULT_HEADERS, timeout=12.0, follow_redirects=True) as client:
            resp = client.get(url)
            if resp.status_code != 200:
                return ""
            if resp.content[:4] == b"%PDF" or "pdf" in (resp.headers.get("content-type") or "").lower():
                return extrair_texto_pdf_bytes_em_memoria(resp.content, filtrar_paginas_concurso=False)[:9000]
            soup = BeautifulSoup(resp.text, "html.parser")
            el = soup.select_one("#noticia") or soup.select_one("article") or soup.body
            return el.get_text("\n", strip=True)[:9000] if el else ""
    except Exception:
        return ""


# =============================================================================
# ROTAS PWA & HEALTHCHECK
# =============================================================================


@app.get("/manifest.json", include_in_schema=False)
def pwa_manifest() -> FileResponse:
    return FileResponse(STATIC_DIR / "manifest.json", media_type="application/manifest+json")


@app.get("/sw.js", include_in_schema=False)
def pwa_service_worker() -> FileResponse:
    return FileResponse(
        STATIC_DIR / "sw.js",
        media_type="application/javascript",
        headers={"Service-Worker-Allowed": "/"},
    )


@app.get("/health", tags=["Sistema"])
def healthcheck() -> dict[str, Any]:
    db = get_supabase_service()
    tg = TelegramService()
    return {
        "status": "ok",
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "supabase_configured": db.is_configured,
        "telegram_configured": tg.is_configured,
    }


@app.get("/", response_class=HTMLResponse, tags=["Interface Web"])
def pagina_principal(request: Request) -> HTMLResponse:
    db = get_supabase_service()
    garantir_seed_inicial_se_necessario(db)
    tg = TelegramService()
    ics_url = construir_url_ics(request)

    return templates.TemplateResponse(
        request=request,
        name="index.html",
        context={
            "supabase_configured": db.is_configured,
            "telegram_configured": tg.is_configured,
            "ics_url": ics_url,
            "google_subscribe_url": construir_url_assinatura_google_1clique(ics_url),
            "data_hoje_br": date.today().strftime("%d/%m/%Y"),
            "url_pdf_hoje_fallback": construir_url_pdf_oficial_dou(date.today()),
        },
    )


# =============================================================================
# GOOGLE AGENDA (.ICS ASSINATURA GET/HEAD & DOWNLOAD DIRETO SEM COLD-START)
# =============================================================================


@app.api_route(
    "/calendar/{token}/meus-concursos.ics",
    methods=["GET", "HEAD"],
    tags=["Google Agenda (.ics)"],
    response_class=Response,
)
def feed_google_agenda_ics(token: str, request: Request) -> Response:
    """
    Suporta `GET` e `HEAD` para compatibilidade total com o validador de URLs
    do Google Agenda.
    """
    token_esperado = obter_token_calendario()
    if not secrets.compare_digest(token.strip(), token_esperado):
        raise HTTPException(status_code=403, detail="Token de calendário inválido.")

    db = get_supabase_service()
    garantir_seed_inicial_se_necessario(db)
    meus = db.listar_meus_concursos() if db.is_configured else get_demo_store().listar_meus_concursos()
    conteudo_ics = b"" if request.method == "HEAD" else gerar_feed_ics_meus_concursos(meus)

    return Response(
        content=conteudo_ics,
        media_type="text/calendar; charset=utf-8",
        headers={
            "Content-Disposition": 'inline; filename="meus-concursos.ics"',
            "Cache-Control": "no-cache, no-store, must-revalidate",
        },
    )


@app.get(
    "/api/agenda/meus-concursos.ics",
    tags=["Google Agenda (.ics)"],
    response_class=Response,
)
def download_direto_carteira_ics() -> Response:
    """Download imediato do arquivo `.ics` de todos os concursos programados."""
    db = get_supabase_service()
    garantir_seed_inicial_se_necessario(db)
    meus = db.listar_meus_concursos() if db.is_configured else get_demo_store().listar_meus_concursos()
    conteudo_ics = gerar_feed_ics_meus_concursos(meus)
    return Response(
        content=conteudo_ics,
        media_type="text/calendar; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="minha-agenda-concursos.ics"'},
    )


@app.get(
    "/api/concursos/{concurso_id}/agenda.ics",
    tags=["Google Agenda (.ics)"],
    response_class=Response,
)
def download_ics_concurso_unico(concurso_id: str) -> Response:
    """Baixa o arquivo `.ics` com todas as datas verificadas de um concurso específico."""
    db = get_supabase_service()
    garantir_seed_inicial_se_necessario(db)
    concurso = (
        db.obter_concurso_detalhado(concurso_id)
        if db.is_configured
        else get_demo_store().obter_concurso_detalhado(concurso_id)
    )
    if not concurso:
        raise HTTPException(status_code=404, detail="Concurso não encontrado.")

    meu = concurso.get("meu_concurso") or {}
    conteudo_ics = gerar_ics_concurso_individual(
        concurso=concurso,
        nivel_interesse=meu.get("nivel_interesse") or "ESTUDANDO",
        alerta_colisao=meu.get("alerta_colisao"),
    )
    slug = (concurso.get("sigla") or "concurso").lower().replace(" ", "-")
    return Response(
        content=conteudo_ics,
        media_type="text/calendar; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="cronograma-{slug}.ics"'},
    )


# =============================================================================
# ROTAS REST: DADOS CONSOLIDADOS, CONCURSOS & "PROGRAMAR CONCURSO" COM IA
# =============================================================================


@app.get("/api/overview", tags=["Dashboard"])
def obter_overview_dashboard(request: Request) -> dict[str, Any]:
    db = get_supabase_service()
    garantir_seed_inicial_se_necessario(db)
    tg = TelegramService()
    ics_url = construir_url_ics(request)

    if not db.is_configured:
        demo = get_demo_store()
        ultima_demo = demo.edicoes[0]
        return {
            "supabase_configured": False,
            "telegram_configured": tg.is_configured,
            "ics_url": ics_url,
            "ultima_edicao": ultima_demo,
            "url_pdf_padrao": ultima_demo["url_pdf_completo"],
            "metricas": demo.obter_metricas(),
            "movimentacoes_recentes": demo.listar_movimentacoes_recentes(),
            "destaques_acre": demo.listar_concursos(apenas_acre=True),
        }

    ultima_edicao = db.obter_ultima_edicao_dou()
    metricas = db.obter_metricas_dashboard()
    movimentacoes = db.listar_movimentacoes_recentes(limite=15)
    destaques_acre = db.listar_concursos(apenas_acre=True, limite=10)

    return {
        "supabase_configured": True,
        "telegram_configured": tg.is_configured,
        "ics_url": ics_url,
        "ultima_edicao": ultima_edicao,
        "url_pdf_padrao": (
            ultima_edicao.get("url_pdf_completo")
            if ultima_edicao
            else construir_url_pdf_oficial_dou(date.today())
        ),
        "metricas": metricas,
        "movimentacoes_recentes": movimentacoes,
        "destaques_acre": destaques_acre,
    }


@app.get("/api/concursos", tags=["Concursos"])
def api_listar_concursos(
    q: Optional[str] = Query(default=None),
    uf: Optional[str] = Query(default=None),
    banca: Optional[str] = Query(default=None),
    escolaridade: Optional[str] = Query(default=None),
    status: Optional[str] = Query(default=None),
    apenas_acre: bool = Query(default=False),
    aba: Optional[str] = Query(default=None),
    limite: int = Query(default=150, ge=1, le=300),
) -> dict[str, Any]:
    db = get_supabase_service()
    garantir_seed_inicial_se_necessario(db)

    if not db.is_configured:
        demo = get_demo_store()
        concursos = demo.listar_concursos(
            busca=q,
            uf=uf,
            banca=banca,
            escolaridade=escolaridade,
            status=status,
            apenas_acre=apenas_acre,
            aba=aba,
        )[:limite]
        meus = demo.meus_concursos
    else:
        concursos = db.listar_concursos(
            busca=q,
            uf=uf,
            banca=banca,
            escolaridade=escolaridade,
            status=status,
            apenas_acre=apenas_acre,
            aba=aba,
            limite=limite,
        )
        meus = db.listar_meus_concursos()

    mapa_meus = {str(m["concurso_id"]): m for m in meus if m.get("concurso_id")}

    for c in concursos:
        cid = str(c["id"])
        vinculo = mapa_meus.get(cid)
        c["em_meus_concursos"] = vinculo is not None
        c["meu_nivel_interesse"] = vinculo.get("nivel_interesse") if vinculo else None
        c["meu_alerta_colisao"] = vinculo.get("alerta_colisao") if vinculo else None
        c["cronograma_detalhado"] = enriquecer_cronograma_para_agenda(c)

    return {"total": len(concursos), "itens": concursos}


@app.get("/api/concursos/{concurso_id}", tags=["Concursos"])
def api_detalhar_concurso(concurso_id: str) -> dict[str, Any]:
    db = get_supabase_service()
    garantir_seed_inicial_se_necessario(db)
    concurso = (
        db.obter_concurso_detalhado(concurso_id)
        if db.is_configured
        else get_demo_store().obter_concurso_detalhado(concurso_id)
    )
    if not concurso:
        raise HTTPException(status_code=404, detail="Concurso não encontrado.")
    concurso["cronograma_detalhado"] = enriquecer_cronograma_para_agenda(concurso)
    return concurso


@app.post("/api/concursos/{concurso_id}/programar", tags=["Programar Concurso"])
def api_programar_concurso_com_ia(
    concurso_id: str,
    request: Request,
    payload: Optional[ProgramarConcursoRequest] = None,
) -> dict[str, Any]:
    """
    Ação 'Programar Concurso':
    1. A IA (`gemini-2.5-flash` + validador determinístico) verifica todas as datas
       do cronograma do edital (isenção, inscrições, boleto, provas e etapas).
    2. Atualiza o `cronograma_detalhado` completo do concurso.
    3. Salva em `meus_concursos`, verifica colisões com outras provas agendadas e
       retorna todos os eventos prontos para o Google Agenda (`.ics` + links 1-clique).
    """
    opcoes = payload or ProgramarConcursoRequest()
    db = get_supabase_service()
    garantir_seed_inicial_se_necessario(db)

    concurso = (
        db.obter_concurso_detalhado(concurso_id)
        if db.is_configured
        else get_demo_store().obter_concurso_detalhado(concurso_id)
    )
    if not concurso:
        raise HTTPException(status_code=404, detail="Concurso não encontrado.")

    analyzer = GeminiDOUAnalyzer()
    texto_fonte = ""
    if len(concurso.get("cronograma_detalhado") or []) < 3:
        texto_fonte = _buscar_texto_publicacao_para_auditoria(concurso.get("link_edital"))

    cronograma_verificado = analyzer.auditar_cronograma_concurso(
        concurso=concurso,
        texto_extra_edital=texto_fonte,
    )
    concurso["cronograma_detalhado"] = cronograma_verificado

    if not db.is_configured:
        demo = get_demo_store()
        demo.atualizar_cronograma_concurso(concurso_id, cronograma_verificado)
        existente = next(
            (m for m in demo.meus_concursos if m["concurso_id"] == concurso_id),
            None,
        )
        if existente:
            existente["nivel_interesse"] = opcoes.nivel_interesse
            if opcoes.notas_pessoais is not None:
                existente["notas_pessoais"] = opcoes.notas_pessoais
        else:
            demo.meus_concursos.append(
                {
                    "id": f"meu-{len(demo.meus_concursos) + 1}",
                    "concurso_id": concurso_id,
                    "nivel_interesse": opcoes.nivel_interesse,
                    "alerta_colisao": None,
                    "notas_pessoais": opcoes.notas_pessoais,
                    "criado_em": datetime.now(timezone.utc).isoformat(),
                }
            )
        estado = demo.recalcular_colisoes()
        for it in estado["itens"]:
            if it.get("concursos"):
                it["concursos"]["cronograma_detalhado"] = enriquecer_cronograma_para_agenda(
                    it["concursos"]
                )
    else:
        db.atualizar_cronograma_concurso(concurso_id, cronograma_verificado)
        db.adicionar_meu_concurso(
            concurso_id=concurso_id,
            nivel_interesse=opcoes.nivel_interesse,
            notas_pessoais=opcoes.notas_pessoais,
        )
        estado = recalcular_e_persistir_colisoes(db)

    alerta_deste = next(
        (
            it.get("alerta_colisao")
            for it in estado["itens"]
            if str(it.get("concurso_id")) == concurso_id
        ),
        None,
    )

    if db.is_configured and alerta_deste:
        sigla = concurso.get("sigla") or concurso.get("orgao")
        db.criar_notificacao(
            tipo="COLISAO_DATAS",
            titulo=f"Conflito de prova ao programar {sigla}",
            mensagem=str(alerta_deste),
            link_referencia=concurso.get("link_edital"),
        )

    TelegramService().enviar_confirmacao_programacao(
        concurso=concurso,
        cronograma=cronograma_verificado,
        alerta_colisao=alerta_deste,
    )

    etapas_enriquecidas = enriquecer_cronograma_para_agenda(concurso)
    ics_url = construir_url_ics(request)
    return {
        "mensagem": f"Cronograma verificado ({len(etapas_enriquecidas)} etapa(s)) e pronto para agendar no Google Agenda!",
        "concurso_id": concurso_id,
        "concurso_resumo": {
            "id": concurso_id,
            "sigla": concurso.get("sigla"),
            "orgao": concurso.get("orgao"),
            "banca": concurso.get("banca"),
            "data_prova": concurso.get("data_prova"),
        },
        "etapas_verificadas": etapas_enriquecidas,
        "download_ics_concurso_url": f"/api/concursos/{concurso_id}/agenda.ics",
        "download_ics_carteira_url": "/api/agenda/meus-concursos.ics",
        "ics_url": ics_url,
        "google_subscribe_url": construir_url_assinatura_google_1clique(ics_url),
        "google_import_settings_url": GOOGLE_IMPORT_SETTINGS_URL,
        **estado,
    }


# =============================================================================
# DIÁRIO OFICIAL DA UNIÃO COMPLETO DIÁRIO (TODOS OS CADERNOS + PDF ASSINADO)
# =============================================================================


def _parse_data_iso_ou_util(data_str: Optional[str]) -> date:
    if data_str and data_str.strip():
        try:
            return ultimo_dia_util(datetime.strptime(data_str.strip()[:10], "%Y-%m-%d").date())
        except ValueError:
            raise HTTPException(status_code=400, detail="Data inválida. Use YYYY-MM-DD.")
    return ultimo_dia_util(date.today())


@app.get("/api/dou/panorama", tags=["Diário Oficial Completo"])
def api_panorama_dou_completo(
    data: Optional[str] = Query(default=None, description="Data YYYY-MM-DD (padrão: último dia útil)"),
) -> dict[str, Any]:
    """
    Garante todos os dias o DOU completo no site: retorna Seção 1, Seção 2, Seção 3
    e Edições Extras (com total real de páginas, leitor integral e link de PDF assinado)
    mais todas as páginas de atos de concursos públicos do dia.
    """
    alvo = _parse_data_iso_ou_util(data)
    chave_cache = alvo.isoformat()
    agora_ts = time.time()

    em_cache = _CACHE_PANORAMA_DOU.get(chave_cache)
    if em_cache and (agora_ts - em_cache[0]) < 1200:
        return em_cache[1]

    db = get_supabase_service()
    garantir_seed_inicial_se_necessario(db)

    panorama: Optional[dict[str, Any]] = None
    try:
        coletor = DOUCollector(timeout=14.0)
        vivo = coletor.obter_panorama_completo_dou_dia(alvo)
        if vivo.get("cadernos"):
            panorama = vivo
    except Exception as exc:
        logger.warning("Fallback acionado para panorama DOU (%s): %s", chave_cache, exc)

    if not panorama:
        panorama = obter_panorama_dou_fallback(chave_cache)

    if not panorama:
        url_fb = construir_url_leitor_completo_dou(alvo, "530", 1)
        panorama = {
            "data_publicacao": chave_cache,
            "data_br": alvo.strftime("%d/%m/%Y"),
            "numero_edicao": "S/N",
            "edicao": "Ordinária",
            "total_paginas_dia": 0,
            "url_pdf_completo": url_fb,
            "resumo_geral_dia": f"DOU de {alvo.strftime('%d/%m/%Y')} disponível no portal oficial da Imprensa Nacional.",
            "cadernos": [
                {
                    "jornal_codigo": "515",
                    "nome": "Diário Oficial da União — Seção 1",
                    "numero_edicao": "Oficial",
                    "total_paginas": 0,
                    "eh_extra": False,
                    "url_leitor_completo": construir_url_leitor_completo_dou(alvo, "515", 1),
                    "url_download_direto": f"/api/dou/{chave_cache}/pdf/515",
                },
                {
                    "jornal_codigo": "529",
                    "nome": "Diário Oficial da União — Seção 2",
                    "numero_edicao": "Oficial",
                    "total_paginas": 0,
                    "eh_extra": False,
                    "url_leitor_completo": construir_url_leitor_completo_dou(alvo, "529", 1),
                    "url_download_direto": f"/api/dou/{chave_cache}/pdf/529",
                },
                {
                    "jornal_codigo": "530",
                    "nome": "Diário Oficial da União — Seção 3",
                    "numero_edicao": "Oficial",
                    "total_paginas": 0,
                    "eh_extra": False,
                    "url_leitor_completo": url_fb,
                    "url_download_direto": f"/api/dou/{chave_cache}/pdf/530",
                },
            ],
            "atos_concursos": [],
        }

    # Persiste automaticamente a edição completa do dia no histórico
    if panorama.get("total_paginas_dia", 0) > 0 and panorama.get("resumo_geral_dia"):
        url_ed = panorama.get("url_pdf_completo") or construir_url_leitor_completo_dou(alvo, "530", 1)
        if db.is_configured:
            try:
                db.upsert_edicao_dou(
                    data_publicacao=panorama["data_publicacao"],
                    edicao=panorama.get("edicao", "Ordinária"),
                    url_pdf_completo=url_ed,
                    resumo_geral_dia=panorama["resumo_geral_dia"],
                )
            except Exception as exc:
                logger.debug("Aviso ao persistir edição diária do panorama: %s", exc)
        else:
            demo = get_demo_store()
            if not any(e["data_publicacao"] == panorama["data_publicacao"] for e in demo.edicoes):
                demo.edicoes.insert(
                    0,
                    {
                        "id": f"dou-{panorama['data_publicacao']}",
                        "data_publicacao": panorama["data_publicacao"],
                        "edicao": panorama.get("edicao", "Ordinária"),
                        "url_pdf_completo": url_ed,
                        "resumo_geral_dia": panorama["resumo_geral_dia"],
                        "criado_em": datetime.now(timezone.utc).isoformat(),
                    },
                )

    _CACHE_PANORAMA_DOU[chave_cache] = (agora_ts, panorama)
    return panorama


@app.get("/api/dou/{data_iso}/pdf/{jornal_codigo}", tags=["Diário Oficial Completo"])
def api_redirecionar_pdf_completo_caderno_dou(
    data_iso: str,
    jornal_codigo: str,
) -> RedirectResponse:
    """
    Obtém na hora o link oficial assinado (`download.in.gov.br/sgpub/...ASSINADO_doX.pdf`)
    do caderno completo de centenas de páginas da Imprensa Nacional e redireciona (302).
    """
    alvo = _parse_data_iso_ou_util(data_iso)
    codigo_limpo = "".join(ch for ch in jornal_codigo if ch.isdigit()) or "530"

    try:
        cadernos = DOUCollector(timeout=12.0).listar_cadernos_completos_do_dia(alvo)
        caderno = next((c for c in cadernos if c.jornal_codigo == codigo_limpo), None)
        if caderno:
            if caderno.url_pdf_assinado_completo:
                return RedirectResponse(url=caderno.url_pdf_assinado_completo, status_code=302)
            return RedirectResponse(url=caderno.url_leitor_completo, status_code=302)
    except Exception as exc:
        logger.warning("Fallback leitor completo para jornal %s em %s: %s", codigo_limpo, alvo, exc)

    return RedirectResponse(
        url=construir_url_leitor_completo_dou(alvo, jornal_codigo=codigo_limpo, pagina=1),
        status_code=302,
    )


@app.get("/api/edicoes", tags=["Histórico DOU"])
def api_listar_edicoes(
    q: Optional[str] = Query(default=None),
    limite: int = Query(default=45, ge=1, le=180),
) -> dict[str, Any]:
    db = get_supabase_service()
    garantir_seed_inicial_se_necessario(db)
    if not db.is_configured:
        edicoes = get_demo_store().edicoes
        if q:
            edicoes = [
                e for e in edicoes if q.lower() in (e.get("resumo_geral_dia") or "").lower()
            ]
        return {"total": len(edicoes), "itens": edicoes[:limite]}

    edicoes = db.listar_edicoes_dou(busca=q, limite=limite)
    return {"total": len(edicoes), "itens": edicoes}


# =============================================================================
# ROTAS REST: MINHA AGENDA (MEUS CONCURSOS)
# =============================================================================


@app.get("/api/meus-concursos", tags=["Minha Agenda"])
def api_listar_meus_concursos(request: Request) -> dict[str, Any]:
    db = get_supabase_service()
    garantir_seed_inicial_se_necessario(db)
    ics_url = construir_url_ics(request)
    google_sub_url = construir_url_assinatura_google_1clique(ics_url)

    if not db.is_configured:
        estado_demo = get_demo_store().recalcular_colisoes()
        for it in estado_demo["itens"]:
            if it.get("concursos"):
                it["concursos"]["cronograma_detalhado"] = enriquecer_cronograma_para_agenda(
                    it["concursos"]
                )
        return {
            "total": len(estado_demo["itens"]),
            "ics_url": ics_url,
            "google_subscribe_url": google_sub_url,
            "google_import_settings_url": GOOGLE_IMPORT_SETTINGS_URL,
            **estado_demo,
        }

    estado = recalcular_e_persistir_colisoes(db)
    return {
        "total": len(estado["itens"]),
        "ics_url": ics_url,
        "google_subscribe_url": google_sub_url,
        "google_import_settings_url": GOOGLE_IMPORT_SETTINGS_URL,
        **estado,
    }


@app.post("/api/meus-concursos", tags=["Minha Agenda"])
def api_adicionar_meu_concurso(
    payload: AdicionarMeuConcursoRequest,
    request: Request,
) -> dict[str, Any]:
    """Atalho compatível que delega para a programação completa com verificação de cronograma."""
    return api_programar_concurso_com_ia(
        concurso_id=payload.concurso_id,
        request=request,
        payload=ProgramarConcursoRequest(
            nivel_interesse=payload.nivel_interesse,
            notas_pessoais=payload.notas_pessoais,
        ),
    )


@app.patch("/api/meus-concursos/{concurso_id}", tags=["Minha Agenda"])
def api_atualizar_meu_concurso(
    concurso_id: str,
    payload: AtualizarMeuConcursoRequest,
) -> dict[str, Any]:
    db = get_supabase_service()
    if not db.is_configured:
        demo = get_demo_store()
        alvo = next((m for m in demo.meus_concursos if m["concurso_id"] == concurso_id), None)
        if not alvo:
            raise HTTPException(status_code=404, detail="Registro não encontrado.")
        if payload.nivel_interesse is not None:
            alvo["nivel_interesse"] = payload.nivel_interesse
        if payload.notas_pessoais is not None:
            alvo["notas_pessoais"] = payload.notas_pessoais
        return {"mensagem": "Atualizado.", "registro": alvo}

    atualizado = db.atualizar_meu_concurso(
        concurso_id=concurso_id,
        nivel_interesse=payload.nivel_interesse,
        notas_pessoais=payload.notas_pessoais,
    )
    if not atualizado:
        raise HTTPException(status_code=404, detail="Registro não encontrado.")
    return {"mensagem": "Atualizado.", "registro": atualizado}


@app.delete("/api/meus-concursos/{concurso_id}", tags=["Minha Agenda"])
def api_remover_meu_concurso(concurso_id: str, request: Request) -> dict[str, Any]:
    db = get_supabase_service()
    if not db.is_configured:
        demo = get_demo_store()
        demo.meus_concursos = [m for m in demo.meus_concursos if m["concurso_id"] != concurso_id]
        estado_demo = demo.recalcular_colisoes()
        for it in estado_demo["itens"]:
            if it.get("concursos"):
                it["concursos"]["cronograma_detalhado"] = enriquecer_cronograma_para_agenda(
                    it["concursos"]
                )
        return {"mensagem": "Concurso removido da agenda.", "ics_url": construir_url_ics(request), **estado_demo}

    db.remover_meu_concurso(concurso_id)
    estado = recalcular_e_persistir_colisoes(db)
    return {"mensagem": "Concurso removido da agenda.", "ics_url": construir_url_ics(request), **estado}


# =============================================================================
# ROTAS REST: TELEGRAM, SINCRONIZAÇÃO AO VIVO & NOTIFICAÇÕES
# =============================================================================


@app.post("/api/telegram/testar", tags=["Telegram"])
def api_testar_telegram(payload: Optional[TestarTelegramRequest] = None) -> dict[str, Any]:
    """
    Testa o envio de alertas no Telegram e descobre automaticamente o `chat_id`
    caso o usuário tenha informado apenas `TELEGRAM_BOT_TOKEN` e enviado `/start` ao bot.
    """
    req = payload or TestarTelegramRequest()
    tg = TelegramService(bot_token=req.bot_token, chat_id=req.chat_id)

    if not tg.has_token:
        raise HTTPException(
            status_code=400,
            detail="Configure TELEGRAM_BOT_TOKEN (criado no @BotFather) nas variáveis de ambiente ou informe para testar.",
        )

    if not tg.chat_id:
        descoberto = tg.descobrir_chat_id()
        if not descoberto:
            raise HTTPException(
                status_code=400,
                detail="Envie primeiro uma mensagem '/start' para o seu bot no Telegram e clique em Testar novamente.",
            )

    ok = tg.enviar_mensagem(
        "<b>Radar DOU conectado ao Telegram!</b>\n"
        f"Seu <code>TELEGRAM_CHAT_ID</code> é: <code>{tg.chat_id}</code>.\n"
        "Você receberá alertas de retificações, colisões de prova e resumos diários aqui."
    )
    if not ok:
        raise HTTPException(
            status_code=502,
            detail="Não foi possível entregar a mensagem no Telegram. Verifique o token e o chat_id.",
        )
    return {
        "mensagem": "Mensagem de teste enviada com sucesso para o seu Telegram!",
        "chat_id": tg.chat_id,
    }


@app.post("/api/sincronizar", tags=["Sistema"])
def api_sincronizar_dados(
    background_tasks: BackgroundTasks,
    x_admin_token: Optional[str] = Header(default=None),
) -> dict[str, Any]:
    """Dispara a coleta atualizada do DOU + Concursos Abertos e Em Andamento."""
    admin_token_env = (os.getenv("ADMIN_ACTION_TOKEN") or "").strip()
    if admin_token_env and (
        not x_admin_token or not secrets.compare_digest(x_admin_token.strip(), admin_token_env)
    ):
        raise HTTPException(status_code=403, detail="X-Admin-Token inválido.")

    db = get_supabase_service()
    if not db.is_configured:
        return {
            "status": "LOCAL_ATUALIZADO",
            "mensagem": "Base local verificada ativa. Conecte o Supabase no Render para persistir novas varreduras.",
        }

    background_tasks.add_task(executar_pipeline_diario, None, False)
    return {
        "status": "SINCRONIZANDO",
        "mensagem": "Atualizando DOU e concursos abertos em segundo plano. A lista será renovada em instantes.",
    }


@app.get("/api/notificacoes", tags=["Notificações"])
def api_listar_notificacoes(
    apenas_nao_lidas: bool = Query(default=False),
    limite: int = Query(default=25, ge=1, le=100),
) -> dict[str, Any]:
    db = get_supabase_service()
    if not db.is_configured:
        demo = get_demo_store()
        itens = [n for n in demo.notificacoes if not n.get("lida")] if apenas_nao_lidas else demo.notificacoes
        nao_lidas = sum(1 for n in demo.notificacoes if not n.get("lida"))
        return {"nao_lidas": nao_lidas, "itens": itens[:limite]}

    itens = db.listar_notificacoes(apenas_nao_lidas=apenas_nao_lidas, limite=limite)
    nao_lidas = db.contar_notificacoes_nao_lidas()
    return {"nao_lidas": nao_lidas, "itens": itens}


@app.patch("/api/notificacoes/{notificacao_id}/lida", tags=["Notificações"])
def api_marcar_notificacao_lida(notificacao_id: str) -> dict[str, Any]:
    db = get_supabase_service()
    if not db.is_configured:
        demo = get_demo_store()
        for n in demo.notificacoes:
            if n["id"] == notificacao_id:
                n["lida"] = True
                break
        return {"nao_lidas": sum(1 for n in demo.notificacoes if not n.get("lida"))}

    reg = db.marcar_notificacao_lida(notificacao_id)
    if not reg:
        raise HTTPException(status_code=404, detail="Notificação não encontrada.")
    return {"nao_lidas": db.contar_notificacoes_nao_lidas()}


@app.post("/api/notificacoes/ler-todas", tags=["Notificações"])
def api_marcar_todas_lidas() -> dict[str, Any]:
    db = get_supabase_service()
    if not db.is_configured:
        for n in get_demo_store().notificacoes:
            n["lida"] = True
        return {"nao_lidas": 0}

    db.marcar_todas_notificacoes_lidas()
    return {"nao_lidas": 0}
