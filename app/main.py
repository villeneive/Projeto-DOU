"""
Servidor Web, PWA Mobile e API REST FastAPI - Radar DOU & Gestor de Concursos.

Fornece:
- Painel Web Responsivo + PWA Instalável no Celular (`GET /`, `/manifest.json`, `/sw.js`)
- Feed dinâmico Google Agenda `.ics` protegido por token secreto (`GET /calendar/{token}/meus-concursos.ics`)
- Endpoints REST para busca Full-Text, Radar Acre, gestão de `meus_concursos`
  com recálculo instantâneo de colisões de prova, histórico de edições do DOU
  e central de notificações internas.
- Fallback automático para Modo Demonstração Interativo caso o Supabase ainda não esteja configurado.
"""

from __future__ import annotations

import logging
import os
import secrets
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any, Literal, Optional

from dotenv import load_dotenv
from fastapi import BackgroundTasks, FastAPI, Header, HTTPException, Query, Request
from fastapi.responses import FileResponse, HTMLResponse, Response
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from pydantic import BaseModel, Field

from services.calendar_service import (
    detectar_colisoes_datas,
    gerar_feed_ics_meus_concursos,
)
from services.demo_store import get_demo_store
from services.supabase_client import SupabaseService, get_supabase_service
from worker.dou_collector import construir_url_pdf_oficial_dou
from worker.pipeline import executar_pipeline_diario

load_dotenv()

logger = logging.getLogger("app.main")

BASE_DIR = Path(__file__).resolve().parent.parent
TEMPLATES_DIR = BASE_DIR / "templates"
STATIC_DIR = Path(__file__).resolve().parent / "static"

app = FastAPI(
    title="Radar DOU & Gestor de Concursos",
    description="Monitoramento inteligente do Diário Oficial da União com foco nacional, Radar Acre e PWA instalável.",
    version="1.1.0",
)

app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")
templates = Jinja2Templates(directory=str(TEMPLATES_DIR))

UFS_BRASIL = [
    "AC", "AL", "AM", "AP", "BA", "CE", "DF", "ES", "GO",
    "MA", "MG", "MS", "MT", "PA", "PB", "PE", "PI", "PR",
    "RJ", "RN", "RO", "RR", "RS", "SC", "SE", "SP", "TO",
    "NACIONAL",
]


# =============================================================================
# SCHEMAS DE ENTRADA DA API
# =============================================================================


class AdicionarMeuConcursoRequest(BaseModel):
    concurso_id: str = Field(..., min_length=1)
    nivel_interesse: Literal["ESTUDANDO", "INSCRITO", "ACOMPANHANDO"] = "ESTUDANDO"
    notas_pessoais: Optional[str] = None


class AtualizarMeuConcursoRequest(BaseModel):
    nivel_interesse: Optional[Literal["ESTUDANDO", "INSCRITO", "ACOMPANHANDO"]] = None
    notas_pessoais: Optional[str] = None


# =============================================================================
# UTILITÁRIOS DE URL E AUTENTICAÇÃO DE TOKEN DO CALENDÁRIO
# =============================================================================


def obter_token_calendario() -> str:
    token = (os.getenv("CALENDAR_SECRET_TOKEN") or "").strip()
    if not token or token == "troque_por_um_token_secreto_longo_e_unico":
        return "radar-dou-configure-seu-token-no-env"
    return token


def construir_url_ics(request: Request) -> str:
    """
    Constrói a URL completa do feed `.ics` respeitando proxies HTTPS (como Render)
    ou a variável `APP_BASE_URL` quando configurada para produção.
    """
    token = obter_token_calendario()
    base_env = (os.getenv("APP_BASE_URL") or "").strip().rstrip("/")

    proto = request.headers.get("x-forwarded-proto")
    host = request.headers.get("x-forwarded-host") or request.headers.get("host")

    if base_env and "localhost" not in base_env and "127.0.0.1" not in base_env:
        base = base_env
    elif host:
        esquema = proto or request.url.scheme or "http"
        base = f"{esquema}://{host}"
    else:
        base = str(request.base_url).rstrip("/")

    return f"{base}/calendar/{token}/meus-concursos.ics"


def exigir_supabase_configurado(db: SupabaseService) -> None:
    if not db.is_configured:
        raise HTTPException(
            status_code=503,
            detail=(
                "Banco de dados Supabase ainda não configurado. "
                "Defina SUPABASE_URL e SUPABASE_KEY no arquivo .env e execute o schema.sql."
            ),
        )


def recalcular_e_persistir_colisoes(db: SupabaseService) -> dict[str, Any]:
    """Recalcula colisões de datas em `meus_concursos` e sincroniza alertas no banco."""
    meus = db.listar_meus_concursos()
    resultado = detectar_colisoes_datas(meus)
    db.atualizar_alertas_colisao_em_lote(resultado.alertas_por_concurso)

    for item in meus:
        cid = str(item.get("concurso_id") or "")
        item["alerta_colisao"] = resultado.alertas_por_concurso.get(cid)

    return {
        "itens": meus,
        "conflitos": resultado.conflitos_detalhados,
        "possui_colisoes": resultado.possui_colisoes,
    }


# =============================================================================
# ROTAS PWA (MANIFEST.JSON & SERVICE WORKER NA RAIZ)
# =============================================================================


@app.get("/manifest.json", include_in_schema=False)
def pwa_manifest() -> FileResponse:
    return FileResponse(
        STATIC_DIR / "manifest.json",
        media_type="application/manifest+json",
    )


@app.get("/sw.js", include_in_schema=False)
def pwa_service_worker() -> FileResponse:
    return FileResponse(
        STATIC_DIR / "sw.js",
        media_type="application/javascript",
        headers={"Service-Worker-Allowed": "/"},
    )


# =============================================================================
# ROTA PRINCIPAL HTML (INTERFACE WEB) & HEALTHCHECK
# =============================================================================


@app.get("/health", tags=["Sistema"])
def healthcheck() -> dict[str, Any]:
    db = get_supabase_service()
    return {
        "status": "ok",
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "supabase_configured": db.is_configured,
    }


@app.get("/", response_class=HTMLResponse, tags=["Interface Web"])
def pagina_principal(request: Request) -> HTMLResponse:
    """Renderiza o painel unificado responsivo e PWA do Radar DOU & Gestor de Concursos."""
    db = get_supabase_service()
    ics_url = construir_url_ics(request)
    url_pdf_hoje_fallback = construir_url_pdf_oficial_dou(date.today())

    return templates.TemplateResponse(
        request=request,
        name="index.html",
        context={
            "supabase_configured": db.is_configured,
            "ics_url": ics_url,
            "ufs_brasil": UFS_BRASIL,
            "data_hoje_br": date.today().strftime("%d/%m/%Y"),
            "url_pdf_hoje_fallback": url_pdf_hoje_fallback,
        },
    )


# =============================================================================
# FEED DINÂMICO GOOGLE AGENDA (.ICS PROTEGIDO POR TOKEN SECRETO)
# =============================================================================


@app.get(
    "/calendar/{token}/meus-concursos.ics",
    tags=["Google Agenda (.ics)"],
    response_class=Response,
)
def feed_google_agenda_ics(token: str) -> Response:
    """
    Endpoint público protegido por token secreto na URL para assinatura direta
    no Google Agenda ("Adicionar agenda -> De URL"), sem OAuth.
    """
    token_esperado = obter_token_calendario()
    if not secrets.compare_digest(token.strip(), token_esperado):
        raise HTTPException(
            status_code=403,
            detail="Token de acesso ao calendário inválido.",
        )

    db = get_supabase_service()
    if db.is_configured:
        meus_concursos = db.listar_meus_concursos()
    else:
        meus_concursos = get_demo_store().listar_meus_concursos()

    conteudo_ics = gerar_feed_ics_meus_concursos(meus_concursos)

    return Response(
        content=conteudo_ics,
        media_type="text/calendar; charset=utf-8",
        headers={
            "Content-Disposition": 'inline; filename="meus-concursos.ics"',
            "Cache-Control": "no-cache, no-store, must-revalidate",
            "Pragma": "no-cache",
            "Expires": "0",
        },
    )


# =============================================================================
# ROTAS REST: DASHBOARD, BUSCA DE CONCURSOS E HISTÓRICO DO DOU
# =============================================================================


@app.get("/api/overview", tags=["Dashboard"])
def obter_overview_dashboard(request: Request) -> dict[str, Any]:
    """Retorna todos os dados iniciais do Dashboard (Hoje no DOU + contadores + alertas)."""
    db = get_supabase_service()
    ics_url = construir_url_ics(request)

    if not db.is_configured:
        demo = get_demo_store()
        ultima_demo = demo.edicoes[0]
        return {
            "supabase_configured": False,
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
    destaques_acre = db.listar_concursos(apenas_acre=True, limite=8)

    return {
        "supabase_configured": True,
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
    q: Optional[str] = Query(default=None, description="Busca textual Full-Text"),
    uf: Optional[str] = Query(default=None, description="Filtro por UF (ex: AC, DF, NACIONAL)"),
    banca: Optional[str] = Query(default=None, description="Filtro por banca organizadora"),
    escolaridade: Optional[str] = Query(default=None, description="Filtro por escolaridade"),
    status: Optional[str] = Query(default=None, description="Status exato do concurso"),
    apenas_acre: bool = Query(default=False, description="Filtra apenas vagas/provas no Acre"),
    aba: Optional[str] = Query(
        default=None,
        description="Visão pré-configurada: radar_acre, em_andamento, previstos ou todos",
    ),
    limite: int = Query(default=100, ge=1, le=250),
) -> dict[str, Any]:
    """Lista e filtra concursos enriquecendo cada item com o status de `meus_concursos`."""
    db = get_supabase_service()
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

    return {
        "total": len(concursos),
        "itens": concursos,
    }


@app.get("/api/concursos/{concurso_id}", tags=["Concursos"])
def api_detalhar_concurso(concurso_id: str) -> dict[str, Any]:
    """Retorna os detalhes completos, cronograma e histórico de retificações de um concurso."""
    db = get_supabase_service()
    if not db.is_configured:
        concurso = get_demo_store().obter_concurso_detalhado(concurso_id)
    else:
        concurso = db.obter_concurso_detalhado(concurso_id)

    if not concurso:
        raise HTTPException(status_code=404, detail="Concurso não encontrado.")
    return concurso


@app.get("/api/edicoes", tags=["Histórico DOU"])
def api_listar_edicoes(
    q: Optional[str] = Query(default=None, description="Busca nos resumos diários"),
    limite: int = Query(default=45, ge=1, le=180),
) -> dict[str, Any]:
    """Retorna o histórico de todas as edições do DOU já processadas pelo sistema."""
    db = get_supabase_service()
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
# ROTAS REST: MEUS CONCURSOS (GESTÃO DE ESTUDOS & COLISÃO DE DATAS)
# =============================================================================


@app.get("/api/meus-concursos", tags=["Meus Concursos"])
def api_listar_meus_concursos(request: Request) -> dict[str, Any]:
    """Retorna a carteira pessoal de concursos, alertas de colisão ativos e URL `.ics`."""
    db = get_supabase_service()
    ics_url = construir_url_ics(request)

    if not db.is_configured:
        estado_demo = get_demo_store().recalcular_colisoes()
        return {
            "total": len(estado_demo["itens"]),
            "ics_url": ics_url,
            **estado_demo,
        }

    meus = db.listar_meus_concursos()
    resultado_colisoes = detectar_colisoes_datas(meus)

    precisa_sync = any(
        item.get("alerta_colisao")
        != resultado_colisoes.alertas_por_concurso.get(str(item.get("concurso_id")))
        for item in meus
    )
    if precisa_sync:
        db.atualizar_alertas_colisao_em_lote(resultado_colisoes.alertas_por_concurso)
        for item in meus:
            cid = str(item.get("concurso_id"))
            item["alerta_colisao"] = resultado_colisoes.alertas_por_concurso.get(cid)

    return {
        "total": len(meus),
        "itens": meus,
        "conflitos": resultado_colisoes.conflitos_detalhados,
        "possui_colisoes": resultado_colisoes.possui_colisoes,
        "ics_url": ics_url,
    }


@app.post("/api/meus-concursos", tags=["Meus Concursos"])
def api_adicionar_meu_concurso(
    payload: AdicionarMeuConcursoRequest,
    request: Request,
) -> dict[str, Any]:
    """
    Adiciona um concurso à gestão pessoal e executa imediatamente o detector
    de colisão de datas de provas com os demais concursos monitorados.
    """
    db = get_supabase_service()

    if not db.is_configured:
        demo = get_demo_store()
        concurso = demo.obter_concurso_detalhado(payload.concurso_id)
        if not concurso:
            raise HTTPException(status_code=404, detail="Concurso não encontrado.")
        existente = next(
            (m for m in demo.meus_concursos if m["concurso_id"] == payload.concurso_id),
            None,
        )
        if existente:
            existente["nivel_interesse"] = payload.nivel_interesse
            existente["notas_pessoais"] = payload.notas_pessoais
        else:
            demo.meus_concursos.append(
                {
                    "id": f"demo-meu-{len(demo.meus_concursos) + 1}",
                    "concurso_id": payload.concurso_id,
                    "nivel_interesse": payload.nivel_interesse,
                    "alerta_colisao": None,
                    "notas_pessoais": payload.notas_pessoais,
                    "criado_em": datetime.now(timezone.utc).isoformat(),
                }
            )
        estado_demo = demo.recalcular_colisoes()
        return {
            "mensagem": "Concurso adicionado (Modo Demonstração).",
            "ics_url": construir_url_ics(request),
            **estado_demo,
        }

    concurso = db.obter_concurso_detalhado(payload.concurso_id)
    if not concurso:
        raise HTTPException(status_code=404, detail="Concurso informado não existe.")

    db.adicionar_meu_concurso(
        concurso_id=payload.concurso_id,
        nivel_interesse=payload.nivel_interesse,
        notas_pessoais=payload.notas_pessoais,
    )

    estado_colisoes = recalcular_e_persistir_colisoes(db)

    for item in estado_colisoes["itens"]:
        if str(item.get("concurso_id")) == payload.concurso_id and item.get("alerta_colisao"):
            sigla = concurso.get("sigla") or concurso.get("orgao")
            db.criar_notificacao(
                tipo="COLISAO_DATAS",
                titulo=f"Conflito de Agenda ao adicionar {sigla}",
                mensagem=str(item["alerta_colisao"]),
                link_referencia=concurso.get("link_edital"),
            )
            break

    return {
        "mensagem": "Concurso adicionado aos Meus Concursos com sucesso.",
        "ics_url": construir_url_ics(request),
        **estado_colisoes,
    }


@app.patch("/api/meus-concursos/{concurso_id}", tags=["Meus Concursos"])
def api_atualizar_meu_concurso(
    concurso_id: str,
    payload: AtualizarMeuConcursoRequest,
) -> dict[str, Any]:
    """Atualiza o nível de interesse (`ESTUDANDO`, `INSCRITO`, `ACOMPANHANDO`) ou notas pessoais."""
    db = get_supabase_service()
    if not db.is_configured:
        demo = get_demo_store()
        alvo = next(
            (m for m in demo.meus_concursos if m["concurso_id"] == concurso_id),
            None,
        )
        if not alvo:
            raise HTTPException(status_code=404, detail="Registro não encontrado.")
        if payload.nivel_interesse is not None:
            alvo["nivel_interesse"] = payload.nivel_interesse
        if payload.notas_pessoais is not None:
            alvo["notas_pessoais"] = payload.notas_pessoais
        return {"mensagem": "Dados atualizados.", "registro": alvo}

    atualizado = db.atualizar_meu_concurso(
        concurso_id=concurso_id,
        nivel_interesse=payload.nivel_interesse,
        notas_pessoais=payload.notas_pessoais,
    )
    if not atualizado:
        raise HTTPException(
            status_code=404,
            detail="Registro não encontrado em Meus Concursos.",
        )
    return {"mensagem": "Dados atualizados.", "registro": atualizado}


@app.delete("/api/meus-concursos/{concurso_id}", tags=["Meus Concursos"])
def api_remover_meu_concurso(concurso_id: str, request: Request) -> dict[str, Any]:
    """Remove um concurso da carteira pessoal e reavalia colisões remanescentes."""
    db = get_supabase_service()
    if not db.is_configured:
        demo = get_demo_store()
        demo.meus_concursos = [
            m for m in demo.meus_concursos if m["concurso_id"] != concurso_id
        ]
        estado_demo = demo.recalcular_colisoes()
        return {
            "mensagem": "Concurso removido.",
            "ics_url": construir_url_ics(request),
            **estado_demo,
        }

    db.remover_meu_concurso(concurso_id)
    estado_colisoes = recalcular_e_persistir_colisoes(db)

    return {
        "mensagem": "Concurso removido de Meus Concursos.",
        "ics_url": construir_url_ics(request),
        **estado_colisoes,
    }


# =============================================================================
# ROTAS REST: CENTRAL DE NOTIFICAÇÕES INTERNAS (SININHO)
# =============================================================================


@app.get("/api/notificacoes", tags=["Notificações"])
def api_listar_notificacoes(
    apenas_nao_lidas: bool = Query(default=False),
    limite: int = Query(default=30, ge=1, le=100),
) -> dict[str, Any]:
    db = get_supabase_service()
    if not db.is_configured:
        demo = get_demo_store()
        itens = demo.notificacoes
        if apenas_nao_lidas:
            itens = [n for n in itens if not n.get("lida")]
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
        nao_lidas = sum(1 for n in demo.notificacoes if not n.get("lida"))
        return {"mensagem": "Notificação marcada como lida.", "nao_lidas": nao_lidas}

    reg = db.marcar_notificacao_lida(notificacao_id)
    if not reg:
        raise HTTPException(status_code=404, detail="Notificação não encontrada.")
    return {
        "mensagem": "Notificação marcada como lida.",
        "nao_lidas": db.contar_notificacoes_nao_lidas(),
    }


@app.post("/api/notificacoes/ler-todas", tags=["Notificações"])
def api_marcar_todas_lidas() -> dict[str, Any]:
    db = get_supabase_service()
    if not db.is_configured:
        demo = get_demo_store()
        for n in demo.notificacoes:
            n["lida"] = True
        return {"mensagem": "Notificações marcadas como lidas.", "nao_lidas": 0}

    qtd = db.marcar_todas_notificacoes_lidas()
    return {"mensagem": f"{qtd} notificação(ões) marcada(s) como lida(s).", "nao_lidas": 0}


# =============================================================================
# ROTA OPCIONAL: DISPARO MANUAL DO WORKER DOU EM BACKGROUND
# =============================================================================


@app.post("/api/worker/executar", tags=["Sistema"])
def api_disparar_worker_manual(
    background_tasks: BackgroundTasks,
    data_alvo: Optional[str] = Query(default=None, description="YYYY-MM-DD opcional"),
    x_admin_token: Optional[str] = Header(default=None),
) -> dict[str, Any]:
    """Permite acionar uma varredura sob demanda do DOU (protegida se ADMIN_ACTION_TOKEN estiver definido)."""
    db = get_supabase_service()
    exigir_supabase_configurado(db)

    admin_token_env = (os.getenv("ADMIN_ACTION_TOKEN") or "").strip()
    if (
        admin_token_env
        and admin_token_env != "opcional_token_para_disparo_manual_via_web"
    ):
        if not x_admin_token or not secrets.compare_digest(
            x_admin_token.strip(), admin_token_env
        ):
            raise HTTPException(
                status_code=403,
                detail="Cabeçalho X-Admin-Token inválido ou ausente.",
            )

    dt_parsed: Optional[date] = None
    if data_alvo:
        try:
            dt_parsed = datetime.strptime(data_alvo.strip(), "%Y-%m-%d").date()
        except ValueError as exc:
            raise HTTPException(
                status_code=400, detail="Data inválida. Use YYYY-MM-DD."
            ) from exc

    background_tasks.add_task(executar_pipeline_diario, dt_parsed, False)
    return {
        "status": "AGENDADO",
        "mensagem": "Coleta e análise do DOU iniciadas em segundo plano.",
        "data_alvo": (dt_parsed or date.today()).isoformat(),
    }
