"""
Orquestrador do Worker Diário (`worker/pipeline.py`).

Fluxo completo de execução:
1. Coleta publicações das Seções 1, 2 e 3 do DOU na Imprensa Nacional e pré-filtra via Regex.
2. Analisa os textos filtrados via `gemini-2.5-flash` com Structured Outputs (Pydantic).
3. Salva a edição em `edicoes_dou` (apenas URL oficial `in.gov.br` e resumo, zero PDF Storage).
4. Faz upsert inteligente em `concursos` e registra histórico em `movimentacoes_concurso`.
5. Se um concurso atualizado pertencer a `meus_concursos`:
   - Reexecuta o detector de colisão de datas entre todos os `meus_concursos`;
   - Atualiza `alerta_colisao` no banco;
   - Gera notificação urgente no sistema web (`notificacoes_sistema`) e dispara WhatsApp imediato via CallMeBot.
6. Gera alertas do `RADAR_ACRE` e `DIARIO_NOVO` e envia o resumo consolidado diário via CallMeBot.

Uso via CLI:
    python -m worker.pipeline
    python -m worker.pipeline --data 2026-12-11
    python -m worker.pipeline --data 2026-12-11 --dry-run
"""

from __future__ import annotations

import argparse
import logging
import sys
from datetime import date, datetime
from typing import Any, Optional

from dotenv import load_dotenv

from services.calendar_service import detectar_colisoes_datas
from services.supabase_client import SupabaseService, get_supabase_service
from services.whatsapp_service import WhatsAppService
from worker.dou_collector import DOUCollector
from worker.gemini_analyzer import GeminiDOUAnalyzer

load_dotenv()

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)-8s | %(name)s | %(message)s",
)
logger = logging.getLogger("worker.pipeline")


def executar_pipeline_diario(
    data_alvo: Optional[date] = None,
    dry_run: bool = False,
    db: Optional[SupabaseService] = None,
    collector: Optional[DOUCollector] = None,
    analyzer: Optional[GeminiDOUAnalyzer] = None,
    whatsapp: Optional[WhatsAppService] = None,
) -> dict[str, Any]:
    """
    Executa o ciclo diário completo de monitoramento do DOU.
    Retorna um dicionário de telemetria com os contadores e resultados da execução.
    """
    alvo = data_alvo or date.today()
    data_br = alvo.strftime("%d/%m/%Y")

    db_svc = db or get_supabase_service()
    collector_svc = collector or DOUCollector()
    analyzer_svc = analyzer or GeminiDOUAnalyzer()
    whatsapp_svc = whatsapp or WhatsAppService()

    logger.info("============================================================")
    logger.info("Iniciando Pipeline Radar DOU - Data alvo: %s (dry_run=%s)", alvo.isoformat(), dry_run)
    logger.info("============================================================")

    # 1. Coleta e Pré-filtragem Regex nas Seções 1, 2 e 3
    coleta = collector_svc.coletar_edicao_do_dia(data_alvo=alvo, incluir_extras=True)

    # Em fins de semana/feriados sem nenhuma publicação no DOU
    if coleta.total_materias_inspecionadas == 0 and not coleta.materias_filtradas:
        logger.info(
            "Nenhuma edição publicada no portal da Imprensa Nacional em %s (fim de semana ou feriado).",
            data_br,
        )
        return {
            "status": "SEM_EDICAO",
            "data_publicacao": alvo.isoformat(),
            "materias_inspecionadas": 0,
            "materias_filtradas": 0,
            "concursos_processados": 0,
        }

    # 2. Extração Estruturada com Gemini 2.5 Flash
    if coleta.materias_filtradas:
        resumo_geral_dia, concursos_extraidos = analyzer_svc.analisar_materias_do_dia(
            data_publicacao=alvo,
            materias=coleta.materias_filtradas,
        )
    else:
        resumo_geral_dia = (
            f"Edição {coleta.edicao} do DOU de {data_br} verificada "
            f"({coleta.total_materias_inspecionadas} atos inspecionados): "
            f"nenhuma publicação de concurso público encontrada hoje."
        )
        concursos_extraidos = []

    if dry_run:
        logger.info("[DRY-RUN] Resumo do dia: %s", resumo_geral_dia)
        logger.info("[DRY-RUN] Concursos extraídos pela IA: %d", len(concursos_extraidos))
        whatsapp_svc.enviar_resumo_diario_dou(
            data_publicacao=data_br,
            edicao=coleta.edicao,
            resumo_geral=resumo_geral_dia,
            url_pdf_completo=coleta.url_pdf_completo,
            atualizacoes_meus=[],
            radar_acre=[
                c for c in concursos_extraidos if c.get("tem_vaga_acre") or c.get("prova_no_acre")
            ],
            principais_nacionais=concursos_extraidos,
            dry_run=True,
        )
        return {
            "status": "DRY_RUN_CONCLUIDO",
            "data_publicacao": alvo.isoformat(),
            "edicao": coleta.edicao,
            "url_pdf_completo": coleta.url_pdf_completo,
            "materias_inspecionadas": coleta.total_materias_inspecionadas,
            "materias_filtradas": len(coleta.materias_filtradas),
            "concursos_processados": len(concursos_extraidos),
            "resumo_geral_dia": resumo_geral_dia,
            "concursos": concursos_extraidos,
        }

    # 3. Persistência da Edição do DOU (apenas metadados + URL oficial in.gov.br)
    edicao_salva = db_svc.upsert_edicao_dou(
        data_publicacao=alvo,
        edicao=coleta.edicao,
        url_pdf_completo=coleta.url_pdf_completo,
        resumo_geral_dia=resumo_geral_dia,
    )
    edicao_id = edicao_salva["id"]

    # Carrega mapa atual de `meus_concursos` para resposta imediata a retificações
    meus_atuais = db_svc.listar_meus_concursos()
    ids_meus_concursos = {str(m["concurso_id"]) for m in meus_atuais if m.get("concurso_id")}

    atualizacoes_meus_hoje: list[dict[str, Any]] = []
    destaques_radar_acre: list[dict[str, Any]] = []
    principais_nacionais: list[dict[str, Any]] = []
    novas_movimentacoes_criadas = 0

    # 4. Upsert de cada Concurso + Registro de Movimentação + Gatilhos de Alerta
    for item_ia in concursos_extraidos:
        concurso_salvo, criado_agora, mudancas = db_svc.upsert_concurso_inteligente(
            edicao_id=edicao_id,
            dados=item_ia,
        )
        concurso_id = str(concurso_salvo["id"])
        tipo_mov = item_ia["tipo_movimentacao"]
        resumo_mov = item_ia["resumo_ia"]

        _, mov_nova = db_svc.registrar_movimentacao(
            concurso_id=concurso_id,
            edicao_id=edicao_id,
            tipo=tipo_mov,
            data_movimentacao=alvo,
            resumo_ia=resumo_mov,
        )
        if mov_nova:
            novas_movimentacoes_criadas += 1

        eh_acre = bool(
            concurso_salvo.get("tem_vaga_acre") or concurso_salvo.get("prova_no_acre")
        )
        if eh_acre:
            destaques_radar_acre.append(concurso_salvo)
            if mov_nova and (criado_agora or tipo_mov in ("NOVO_EDITAL", "AUTORIZACAO", "RETIFICACAO")):
                sigla_ou_orgao = concurso_salvo.get("sigla") or concurso_salvo["orgao"]
                db_svc.criar_notificacao(
                    tipo="RADAR_ACRE",
                    titulo=f"Radar Acre: {sigla_ou_orgao} ({tipo_mov})",
                    mensagem=resumo_mov,
                    link_referencia=concurso_salvo.get("link_edital"),
                )

        principais_nacionais.append(concurso_salvo)

        # 5. Tratamento Especial para Concursos Monitorados em `meus_concursos`
        if concurso_id in ids_meus_concursos and mov_nova:
            logger.info(
                "Detectada atualização em concurso monitorado pelo usuário: %s (%s)",
                concurso_salvo.get("orgao"),
                tipo_mov,
            )

            # Recalcula colisões entre TODOS os concursos de `meus_concursos` com as novas datas
            meus_recarregados = db_svc.listar_meus_concursos()
            resultado_colisoes = detectar_colisoes_datas(meus_recarregados)
            db_svc.atualizar_alertas_colisao_em_lote(
                resultado_colisoes.alertas_por_concurso
            )
            alerta_colisao_deste = resultado_colisoes.alertas_por_concurso.get(concurso_id)

            sigla_txt = concurso_salvo.get("sigla") or concurso_salvo["orgao"]
            detalhe_mudancas = f" Alterações: {'; '.join(mudancas)}." if mudancas else ""

            db_svc.criar_notificacao(
                tipo="ATUALIZACAO_MEU_CONCURSO",
                titulo=f"Atualização em {sigla_txt} [{tipo_mov}]",
                mensagem=f"{resumo_mov}{detalhe_mudancas}",
                link_referencia=concurso_salvo.get("link_edital"),
            )

            if alerta_colisao_deste:
                db_svc.criar_notificacao(
                    tipo="COLISAO_DATAS",
                    titulo=f"Colisão de Datas Detectada: {sigla_txt}",
                    mensagem=alerta_colisao_deste,
                    link_referencia=concurso_salvo.get("link_edital"),
                )

            # Disparo imediato de alerta urgente no WhatsApp via CallMeBot
            whatsapp_svc.enviar_alerta_urgente_meu_concurso(
                concurso=concurso_salvo,
                tipo_movimentacao=tipo_mov,
                resumo_ia=resumo_mov,
                mudancas=mudancas,
                alerta_colisao=alerta_colisao_deste,
                dry_run=False,
            )

            atualizacoes_meus_hoje.append(
                {
                    "concurso_id": concurso_id,
                    "orgao": concurso_salvo["orgao"],
                    "sigla": concurso_salvo.get("sigla"),
                    "tipo_movimentacao": tipo_mov,
                    "resumo_curto": resumo_mov,
                    "alerta_colisao": alerta_colisao_deste,
                }
            )

    # Garante sincronia de colisões mesmo quando não houve retificação específica
    if ids_meus_concursos and not atualizacoes_meus_hoje:
        meus_finais = db_svc.listar_meus_concursos()
        res_col = detectar_colisoes_datas(meus_finais)
        db_svc.atualizar_alertas_colisao_em_lote(res_col.alertas_por_concurso)

    # 6. Notificação Interna do Resumo Diário + Boletim Consolidado no WhatsApp
    if novas_movimentacoes_criadas > 0 or not coleta.materias_filtradas:
        db_svc.criar_notificacao(
            tipo="DIARIO_NOVO",
            titulo=f"DOU Processado ({data_br} - {coleta.edicao})",
            mensagem=resumo_geral_dia,
            link_referencia=coleta.url_pdf_completo,
        )

        whatsapp_svc.enviar_resumo_diario_dou(
            data_publicacao=data_br,
            edicao=coleta.edicao,
            resumo_geral=resumo_geral_dia,
            url_pdf_completo=coleta.url_pdf_completo,
            atualizacoes_meus=atualizacoes_meus_hoje,
            radar_acre=destaques_radar_acre,
            principais_nacionais=principais_nacionais,
            dry_run=False,
        )
    else:
        logger.info(
            "Nenhuma movimentação inédita em relação à execução anterior do dia %s; evitando reenvio duplicado no WhatsApp.",
            data_br,
        )

    relatorio = {
        "status": "SUCESSO",
        "data_publicacao": alvo.isoformat(),
        "edicao": coleta.edicao,
        "edicao_id": edicao_id,
        "url_pdf_completo": coleta.url_pdf_completo,
        "materias_inspecionadas": coleta.total_materias_inspecionadas,
        "materias_filtradas": len(coleta.materias_filtradas),
        "concursos_processados": len(concursos_extraidos),
        "novas_movimentacoes": novas_movimentacoes_criadas,
        "atualizacoes_meus_concursos": len(atualizacoes_meus_hoje),
        "destaques_radar_acre": len(destaques_radar_acre),
    }
    logger.info("Pipeline finalizado com sucesso: %s", relatorio)
    return relatorio


def _parse_args(argv: Optional[list[str]] = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Worker Diário do Radar DOU & Gestor de Concursos"
    )
    parser.add_argument(
        "--data",
        type=str,
        default=None,
        help="Data alvo no formato YYYY-MM-DD (padrão: data de hoje).",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Executa coleta e IA sem gravar no Supabase ou disparar WhatsApp real.",
    )
    return parser.parse_args(argv)


def main() -> int:
    args = _parse_args()
    data_alvo: Optional[date] = None
    if args.data:
        try:
            data_alvo = datetime.strptime(args.data.strip(), "%Y-%m-%d").date()
        except ValueError:
            logger.error("Formato de --data inválido (%s). Use YYYY-MM-DD.", args.data)
            return 2

    try:
        executar_pipeline_diario(data_alvo=data_alvo, dry_run=args.dry_run)
        return 0
    except Exception as exc:
        logger.exception("Erro fatal durante execução do pipeline DOU: %s", exc)
        return 1


if __name__ == "__main__":
    sys.exit(main())
