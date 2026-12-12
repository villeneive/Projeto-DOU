"""
Sentinela Automática de Publicação do Diário Oficial da União (`services/dou_watcher.py`).

Monitora continuamente o portal oficial `pesquisa.in.gov.br` (com frequência
acelerada de 5 em 5 minutos na janela matinal de lançamento do DOU e a cada 15 minutos
ao longo dos dias úteis para capturar Edições Extras assim que forem publicadas).

Quando detecta uma nova edição ordinária ou um novo caderno extra:
1. Obtém imediatamente todos os cadernos completos e atos de concursos do dia;
2. Grava permanentemente todos os links no Acervo Permanente de Links;
3. Dispara o pipeline de análise + colisão + sincronização automática Google Cloud + alerta Telegram.
"""

from __future__ import annotations

import asyncio
from datetime import date, datetime, timedelta, timezone
import logging
import os
from typing import Any, Callable, Optional
from zoneinfo import ZoneInfo

from services.supabase_client import SupabaseService, get_supabase_service
from worker.dou_collector import CadernoCompletoDOU, DOUCollector, ultimo_dia_util

logger = logging.getLogger("services.dou_watcher")


def obter_agora_brasil() -> datetime:
    tz_nome = os.getenv("APP_TIMEZONE", "America/Rio_Branco")
    try:
        return datetime.now(ZoneInfo(tz_nome))
    except Exception:
        return datetime.now(timezone(timedelta(hours=-5)))


def calcular_intervalo_sentinela_segundos(agora_local: Optional[datetime] = None) -> int:
    """
    Define a frequência de verificação automática:
    - Dias úteis das 03h30 às 08h30 (horário local): a cada 5 minutos (300s) para pegar o DOU no minuto em que sair.
    - Dias úteis das 08h30 às 21h00: a cada 15 minutos (900s) para capturar Edições Extras imediatamente.
    - Noite / fim de semana: a cada 45 minutos (2700s).
    """
    override = os.getenv("DOU_POLL_INTERVAL_SECONDS")
    if override and override.isdigit():
        return max(60, int(override))

    dt = agora_local or obter_agora_brasil()
    if dt.weekday() >= 5:
        return 2700

    minutos_dia = dt.hour * 60 + dt.minute
    if (3 * 60 + 30) <= minutos_dia <= (8 * 60 + 30):
        return 300
    if (8 * 60 + 30) < minutos_dia <= (21 * 60):
        return 900
    return 2700


def gerar_assinatura_cadernos(data_iso: str, cadernos: list[CadernoCompletoDOU]) -> str:
    codigos = ",".join(sorted(c.jornal_codigo for c in cadernos))
    total_pags = sum(c.total_paginas for c in cadernos)
    return f"{data_iso}:{codigos}:{total_pags}"


def extrair_links_permanentes_do_panorama(panorama: dict[str, Any]) -> list[dict[str, Any]]:
    """Converte todos os cadernos e atos de um panorama diário do DOU em registros permanentes de links."""
    data_ref = str(panorama.get("data_publicacao") or date.today().isoformat())
    links: list[dict[str, Any]] = []

    for cad in panorama.get("cadernos") or []:
        pags = cad.get("total_paginas") or 0
        suf_pags = f" ({pags} págs)" if pags else ""
        if cad.get("url_leitor_completo"):
            links.append(
                {
                    "url": cad["url_leitor_completo"],
                    "titulo": f"{cad['nome']}{suf_pags} — Leitor Oficial",
                    "categoria": "CADERNO_DOU",
                    "orgao_ou_secao": f"DOU {panorama.get('data_br', data_ref)}",
                    "data_referencia": data_ref,
                }
            )
        if cad.get("url_download_direto"):
            links.append(
                {
                    "url": cad["url_download_direto"],
                    "titulo": f"{cad['nome']}{suf_pags} — PDF Completo Assinado",
                    "categoria": "CADERNO_DOU",
                    "orgao_ou_secao": f"DOU {panorama.get('data_br', data_ref)}",
                    "data_referencia": data_ref,
                }
            )

    for ato in panorama.get("atos_concursos") or []:
        if ato.get("url_leitor_pagina"):
            links.append(
                {
                    "url": ato["url_leitor_pagina"],
                    "titulo": f"{ato.get('secao', 'DOU')} Pág. {ato.get('pagina', '1')} — {ato.get('categoria', 'Concurso')}: {(ato.get('resumo_trecho') or '')[:110]}",
                    "categoria": "ATO_DOU",
                    "orgao_ou_secao": f"{ato.get('secao', 'DOU')} · Pág. {ato.get('pagina', '1')}",
                    "data_referencia": data_ref,
                }
            )

    return links


def verificar_lancamento_dou(
    db: Optional[SupabaseService] = None,
    forcar_pipeline: bool = False,
    data_alvo: Optional[date] = None,
    collector: Optional[DOUCollector] = None,
    on_novo_panorama: Optional[Callable[[dict[str, Any]], None]] = None,
    executar_pipeline_callback: Optional[Callable[[date], dict[str, Any]]] = None,
) -> dict[str, Any]:
    """
    Sonda a Imprensa Nacional para verificar se o DOU de hoje (ou nova Edição Extra)
    acabou de sair. Caso positivo, registra imediatamente no sistema e arquiva todos os links.
    """
    db_svc = db or get_supabase_service()
    coletor = collector or DOUCollector(timeout=15.0)
    agora_utc = datetime.now(timezone.utc).isoformat()
    hoje_local = data_alvo or obter_agora_brasil().date()

    cofre = db_svc.ler_cofre_sistema()
    estado_ant = dict(cofre.get("sentinela_dou") or {})

    # Sonda primeiro a data exata de hoje (pega lançamento matinal ou extra de sábado)
    cadernos = coletor.listar_cadernos_completos_do_dia(hoje_local, respeitar_data_exata=True)
    data_efetiva = hoje_local

    # Se hoje for fim de semana/feriado sem edição própria ainda, garante ao menos o último dia útil indexado
    if not cadernos and hoje_local.weekday() >= 5:
        ultimo_util = ultimo_dia_util(hoje_local)
        cadernos = coletor.listar_cadernos_completos_do_dia(ultimo_util, respeitar_data_exata=True)
        data_efetiva = ultimo_util

    if not cadernos:
        novo_estado = {
            **estado_ant,
            "status_atual": "AGUARDANDO_PUBLICACAO_DO_DIA",
            "data_monitorada": hoje_local.isoformat(),
            "ultima_verificacao_em": agora_utc,
            "proxima_verificacao_segundos": calcular_intervalo_sentinela_segundos(),
        }
        db_svc.salvar_cofre_sistema({"sentinela_dou": novo_estado})
        return {"detectou_novidade": False, **novo_estado}

    assinatura = gerar_assinatura_cadernos(data_efetiva.isoformat(), cadernos)
    ja_processado = (estado_ant.get("ultima_assinatura_processada") == assinatura) and not forcar_pipeline

    if ja_processado:
        novo_estado = {
            **estado_ant,
            "status_atual": "EDICAO_DO_DIA_SINCRONIZADA",
            "data_monitorada": data_efetiva.isoformat(),
            "cadernos_detectados": len(cadernos),
            "total_paginas_hoje": sum(c.total_paginas for c in cadernos),
            "ultima_verificacao_em": agora_utc,
            "proxima_verificacao_segundos": calcular_intervalo_sentinela_segundos(),
        }
        db_svc.salvar_cofre_sistema({"sentinela_dou": novo_estado})
        return {"detectou_novidade": False, **novo_estado}

    logger.info(
        "Sentinela DOU detectou publicação oficial (%s — %d cadernos, assinatura=%s)!",
        data_efetiva.isoformat(),
        len(cadernos),
        assinatura,
    )

    panorama = coletor.obter_panorama_completo_dou_dia(data_efetiva)
    links_novos = db_svc.registrar_links_permanentes(extrair_links_permanentes_do_panorama(panorama))

    if db_svc.is_configured and panorama.get("resumo_geral_dia"):
        db_svc.upsert_edicao_dou(
            data_publicacao=data_efetiva,
            edicao=panorama.get("edicao", "Ordinária"),
            url_pdf_completo=panorama.get("url_pdf_completo", ""),
            resumo_geral_dia=panorama["resumo_geral_dia"],
        )

    if on_novo_panorama:
        on_novo_panorama(panorama)

    resultado_pipeline: Optional[dict[str, Any]] = None
    if executar_pipeline_callback:
        resultado_pipeline = executar_pipeline_callback(data_efetiva)

    novo_estado = {
        "status_atual": "EDICAO_DO_DIA_SINCRONIZADA",
        "data_monitorada": data_efetiva.isoformat(),
        "ultima_assinatura_processada": assinatura,
        "cadernos_detectados": len(cadernos),
        "total_paginas_hoje": sum(c.total_paginas for c in cadernos),
        "ultima_verificacao_em": agora_utc,
        "ultima_publicacao_detectada_em": agora_utc,
        "novos_links_arquivados": links_novos,
        "proxima_verificacao_segundos": calcular_intervalo_sentinela_segundos(),
    }
    db_svc.salvar_cofre_sistema({"sentinela_dou": novo_estado})
    return {
        "detectou_novidade": True,
        "panorama": panorama,
        "pipeline": resultado_pipeline,
        **novo_estado,
    }


async def loop_sentinela_dou_background(
    on_novo_panorama: Optional[Callable[[dict[str, Any]], None]] = None,
    executar_pipeline_callback: Optional[Callable[[date], dict[str, Any]]] = None,
) -> None:
    """Loop assíncrono leve iniciado junto ao servidor FastAPI para captura imediata do DOU."""
    await asyncio.sleep(3)
    while True:
        try:
            await asyncio.to_thread(
                verificar_lancamento_dou,
                None,
                False,
                None,
                None,
                on_novo_panorama,
                executar_pipeline_callback,
            )
        except asyncio.CancelledError:
            break
        except Exception as exc:
            logger.warning("Aviso no ciclo da Sentinela DOU: %s", exc)

        espera = calcular_intervalo_sentinela_segundos()
        try:
            await asyncio.sleep(espera)
        except asyncio.CancelledError:
            break
