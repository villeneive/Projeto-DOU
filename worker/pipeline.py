"""
Orquestrador do Worker Diário (`worker/pipeline.py`).

Fluxo completo:
1. Coleta publicações do DOU via portal oficial `pesquisa.in.gov.br` (com recuo
   automático para o último dia útil em fins de semana/feriados) e analisa com Gemini 2.5 Flash.
2. Coleta concursos atualmente abertos e em andamento no Brasil, Região Norte e Acre
   (`OpenConcursosCollector`) com cronograma completo.
3. Persiste em `edicoes_dou`, `concursos` (upsert inteligente preservando etapas) e `movimentacoes_concurso`.
4. Recalcula colisões de datas nos concursos programados (`meus_concursos`) e dispara
   alertas internos + notificações via **Telegram Bot API**.
"""

from __future__ import annotations

import argparse
import logging
import sys
from datetime import date, datetime
from typing import Any, Optional

from dotenv import load_dotenv

from services.calendar_service import detectar_colisoes_datas
from services.demo_store import (
    obter_concursos_verificados_atuais,
    obter_edicoes_dou_verificadas,
    obter_links_iniciais_verificados,
)
from services.dou_watcher import (
    extrair_links_permanentes_do_panorama,
    verificar_lancamento_dou,
)
from services.google_calendar_cloud import GoogleCalendarCloudService
from services.supabase_client import SupabaseService, get_supabase_service
from services.telegram_service import TelegramService
from worker.dou_collector import DOUCollector, ultimo_dia_util
from worker.gemini_analyzer import GeminiDOUAnalyzer
from worker.open_concursos_collector import OpenConcursosCollector

load_dotenv()

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)-8s | %(name)s | %(message)s",
)
logger = logging.getLogger("worker.pipeline")


def sincronizar_base_verificada(db: SupabaseService) -> int:
    """
    Sincroniza de forma idempotente as edições completas verificadas do DOU,
    retificações oficiais (como Edital nº 002 PC-AC com prova em 28/02/2027)
    e concursos previstos/autorizados no Supabase — inclusive atualizando bancos
    já existentes para que nenhum registro desatualizado permaneça ativo.
    """
    if not db.is_configured:
        return 0

    logger.info("Sincronizando base rigorosamente verificada (retificações + previstos + DOU completo)...")

    # Remove eventual duplicata antiga 'PCAC' sem hífen caso exista junto com 'PC-AC'
    try:
        r_pc = (
            db.client.table("concursos")
            .select("id, sigla, data_prova")
            .in_("sigla", ["PCAC", "PC-AC"])
            .execute()
        )
        linhas_pc = r_pc.data or []
        if len(linhas_pc) > 1:
            principal = next((x for x in linhas_pc if x.get("sigla") == "PC-AC"), linhas_pc[0])
            for dup in linhas_pc:
                if dup["id"] != principal["id"]:
                    meu_dup = db.obter_meu_concurso_por_concurso_id(str(dup["id"]))
                    if meu_dup:
                        db.adicionar_meu_concurso(
                            concurso_id=str(principal["id"]),
                            nivel_interesse=meu_dup.get("nivel_interesse") or "INSCRITO",
                            notas_pessoais=meu_dup.get("notas_pessoais"),
                        )
                    db.client.table("concursos").delete().eq("id", dup["id"]).execute()
    except Exception as exc:
        logger.debug("Verificação de duplicata PC-AC ignorada: %s", exc)

    mapa_edicoes: dict[str, str] = {}
    for ed in obter_edicoes_dou_verificadas():
        salva = db.upsert_edicao_dou(
            data_publicacao=ed["data_publicacao"],
            edicao=ed["edicao"],
            url_pdf_completo=ed["url_pdf_completo"],
            resumo_geral_dia=ed["resumo_geral_dia"],
        )
        mapa_edicoes[ed["id"]] = salva["id"]

    sincronizados = 0
    for conc in obter_concursos_verificados_atuais():
        ed_id_real = mapa_edicoes.get(conc.get("edicao_id", ""))
        salvo, _, _ = db.upsert_concurso_inteligente(edicao_id=ed_id_real, dados=conc)
        dados_comp = conc.get("dados_completos") or {}
        resumo = dados_comp.get("ultimo_resumo_ia") or conc["orgao"]
        tipo_mov = dados_comp.get("ultimo_tipo_movimentacao") or (
            "NOVO_EDITAL"
            if conc["status"] == "INSCRICOES_ABERTAS"
            else ("AUTORIZACAO" if conc["status"] in ("PREVISTO", "AUTORIZADO") else "RESULTADO")
        )
        db.registrar_movimentacao(
            concurso_id=str(salvo["id"]),
            edicao_id=ed_id_real,
            tipo=tipo_mov,
            data_movimentacao="2026-12-11",
            resumo_ia=resumo,
        )
        sincronizados += 1

    db.registrar_links_permanentes(obter_links_iniciais_verificados())
    return sincronizados


# Alias compatível
semear_base_verificada_se_vazia = sincronizar_base_verificada


def executar_pipeline_diario(
    data_alvo: Optional[date] = None,
    dry_run: bool = False,
    incluir_abertos: bool = True,
    forcar_envio: bool = False,
    db: Optional[SupabaseService] = None,
    collector: Optional[DOUCollector] = None,
    open_collector: Optional[OpenConcursosCollector] = None,
    analyzer: Optional[GeminiDOUAnalyzer] = None,
    telegram: Optional[TelegramService] = None,
) -> dict[str, Any]:
    """Executa o ciclo completo de sincronização do DOU Completo + Abertos + Previstos + Telegram."""
    alvo = ultimo_dia_util(data_alvo or date.today())

    db_svc = db or get_supabase_service()
    collector_svc = collector or DOUCollector()
    open_collector_svc = open_collector or OpenConcursosCollector()
    analyzer_svc = analyzer or GeminiDOUAnalyzer()
    telegram_svc = telegram or TelegramService()

    logger.info("Iniciando sincronização Radar DOU (data útil=%s, dry_run=%s)", alvo.isoformat(), dry_run)

    # 1. Coleta oficial completa do DOU (Seções 1, 2, 3 e Extras)
    coleta = collector_svc.coletar_edicao_do_dia(data_alvo=alvo, incluir_extras=True)
    data_efetiva = coleta.data_publicacao
    data_br = data_efetiva.strftime("%d/%m/%Y")

    cadernos_dia = getattr(coleta, "cadernos", None) or []
    prefixo_cadernos = ""
    if cadernos_dia:
        total_pags = sum(c.total_paginas for c in cadernos_dia)
        atos_resumo = [{"secao": m.secao} for m in coleta.materias_filtradas]
        num_ed = cadernos_dia[0].numero_edicao if cadernos_dia else "S/N"
        prefixo_cadernos = DOUCollector._montar_resumo_rico_do_dia(
            data_efetiva, num_ed, cadernos_dia, total_pags, atos_resumo
        )

    # 2. Análise via Gemini 2.5 Flash das páginas filtradas do DOU
    concursos_extraidos: list[dict[str, Any]] = []
    if coleta.materias_filtradas and getattr(analyzer_svc, "is_configured", True):
        resumo_ia_dia, concursos_dou = analyzer_svc.analisar_materias_do_dia(
            data_publicacao=data_efetiva,
            materias=coleta.materias_filtradas,
        )
        resumo_geral_dia = f"{prefixo_cadernos} {resumo_ia_dia}".strip() if prefixo_cadernos else resumo_ia_dia
        concursos_extraidos.extend(concursos_dou)
    elif prefixo_cadernos:
        resumo_geral_dia = prefixo_cadernos
    elif coleta.materias_filtradas:
        resumo_geral_dia = (
            f"Edição {coleta.edicao} do DOU de {data_br} completa verificada "
            f"({len(coleta.materias_filtradas)} página(s) oficial(is) com atos de concursos)."
        )
    else:
        resumo_geral_dia = (
            f"Edição {coleta.edicao} do DOU de {data_br} completa verificada na Imprensa Nacional."
        )

    # 3. Coleta complementar de Concursos Abertos, Em Andamento e Previstos (Nacional + Norte/Acre)
    if incluir_abertos and open_collector is not False:
        try:
            usar_open = open_collector is not None or collector is None
            if usar_open:
                ativos = open_collector_svc.coletar_concursos_abertos_e_em_andamento(alvo)
                concursos_extraidos.extend(ativos)
                if hasattr(open_collector_svc, "coletar_concursos_previstos"):
                    previstos = open_collector_svc.coletar_concursos_previstos(alvo)
                    concursos_extraidos.extend(previstos)
        except Exception as exc:
            logger.warning("Coleta complementar de concursos abertos/previstos falhou: %s", exc)

    if dry_run:
        telegram_svc.enviar_resumo_diario_dou(
            data_publicacao=data_br,
            edicao=coleta.edicao,
            resumo_geral=resumo_geral_dia,
            url_pdf_completo=coleta.url_pdf_completo,
            atualizacoes_meus=[],
            radar_acre=[c for c in concursos_extraidos if c.get("tem_vaga_acre") or c.get("prova_no_acre")],
            principais_nacionais=concursos_extraidos,
            dry_run=True,
        )
        return {
            "status": "DRY_RUN_CONCLUIDO",
            "data_publicacao": data_efetiva.isoformat(),
            "edicao": coleta.edicao,
            "url_pdf_completo": coleta.url_pdf_completo,
            "materias_inspecionadas": coleta.total_materias_inspecionadas,
            "materias_filtradas": len(coleta.materias_filtradas),
            "concursos_processados": len(concursos_extraidos),
            "resumo_geral_dia": resumo_geral_dia,
        }

    if coleta.total_materias_inspecionadas == 0 and not concursos_extraidos:
        return {
            "status": "SEM_EDICAO",
            "data_publicacao": data_efetiva.isoformat(),
            "materias_inspecionadas": 0,
            "materias_filtradas": 0,
            "concursos_processados": 0,
        }

    # 4. Salva metadados da edição do DOU
    edicao_salva = db_svc.upsert_edicao_dou(
        data_publicacao=data_efetiva,
        edicao=coleta.edicao,
        url_pdf_completo=coleta.url_pdf_completo,
        resumo_geral_dia=resumo_geral_dia,
    )
    edicao_id = edicao_salva["id"]

    meus_atuais = db_svc.listar_meus_concursos()
    ids_meus_concursos = {str(m["concurso_id"]) for m in meus_atuais if m.get("concurso_id")}

    atualizacoes_meus_hoje: list[dict[str, Any]] = []
    destaques_radar_acre: list[dict[str, Any]] = []
    principais_nacionais: list[dict[str, Any]] = []
    novas_movimentacoes_criadas = 0

    # 5. Upsert dos concursos + Movimentações + Gatilhos de Colisão e Telegram
    for item_ia in concursos_extraidos:
        concurso_salvo, criado_agora, mudancas = db_svc.upsert_concurso_inteligente(
            edicao_id=edicao_id,
            dados=item_ia,
        )
        concurso_id = str(concurso_salvo["id"])
        tipo_mov = item_ia.get("tipo_movimentacao") or "NOVO_EDITAL"
        resumo_mov = item_ia.get("resumo_ia") or concurso_salvo["orgao"]

        _, mov_nova = db_svc.registrar_movimentacao(
            concurso_id=concurso_id,
            edicao_id=edicao_id,
            tipo=tipo_mov,
            data_movimentacao=data_efetiva,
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
                    titulo=f"Acre: {sigla_ou_orgao} ({tipo_mov})",
                    mensagem=resumo_mov,
                    link_referencia=concurso_salvo.get("link_edital"),
                )

        principais_nacionais.append(concurso_salvo)

        if concurso_id in ids_meus_concursos and mov_nova:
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
                    titulo=f"Colisão de Datas: {sigla_txt}",
                    mensagem=alerta_colisao_deste,
                    link_referencia=concurso_salvo.get("link_edital"),
                )

            telegram_svc.enviar_alerta_urgente_meu_concurso(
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

    # Arquiva permanentemente todos os links de cadernos e páginas filtradas do DOU
    if hasattr(db_svc, "registrar_links_permanentes"):
        links_coleta: list[dict[str, Any]] = []
        for cad in getattr(coleta, "cadernos", None) or []:
            links_coleta.append(
                {
                    "url": cad.url_leitor_completo,
                    "titulo": f"{cad.nome} ({cad.total_paginas} págs)",
                    "categoria": "CADERNO_DOU",
                    "orgao_ou_secao": f"DOU {data_br}",
                    "data_referencia": data_efetiva.isoformat(),
                }
            )
        for mat in coleta.materias_filtradas:
            links_coleta.append(
                {
                    "url": mat.url_materia,
                    "titulo": f"{mat.secao} Pág. {mat.pagina} — {mat.tipo_ato}",
                    "categoria": "ATO_DOU",
                    "orgao_ou_secao": f"{mat.secao} · Pág. {mat.pagina}",
                    "data_referencia": data_efetiva.isoformat(),
                }
            )
        db_svc.registrar_links_permanentes(links_coleta)

    if ids_meus_concursos:
        meus_finais = db_svc.listar_meus_concursos()
        if not atualizacoes_meus_hoje:
            res_col = detectar_colisoes_datas(meus_finais)
            db_svc.atualizar_alertas_colisao_em_lote(res_col.alertas_por_concurso)
        # Sincroniza automaticamente a Google Agenda via Google Cloud caso haja atualização
        if atualizacoes_meus_hoje and hasattr(db_svc, "ler_cofre_sistema"):
            try:
                GoogleCalendarCloudService().sincronizar_carteira_completa(db_svc, meus_finais)
            except Exception as exc:
                logger.warning("Aviso ao atualizar Google Agenda Cloud após retificação: %s", exc)

    if forcar_envio or novas_movimentacoes_criadas > 0 or not coleta.materias_filtradas:
        db_svc.criar_notificacao(
            tipo="DIARIO_NOVO",
            titulo=f"DOU Processado ({data_br})",
            mensagem=resumo_geral_dia,
            link_referencia=coleta.url_pdf_completo,
        )
        telegram_svc.enviar_resumo_diario_dou(
            data_publicacao=data_br,
            edicao=coleta.edicao,
            resumo_geral=resumo_geral_dia,
            url_pdf_completo=coleta.url_pdf_completo,
            atualizacoes_meus=atualizacoes_meus_hoje,
            radar_acre=destaques_radar_acre,
            principais_nacionais=principais_nacionais,
            dry_run=False,
            cadernos=cadernos_dia,
            atos_concursos=coleta.materias_filtradas,
            data_iso=data_efetiva.isoformat(),
        )

    return {
        "status": "SUCESSO",
        "data_publicacao": data_efetiva.isoformat(),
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


def _parse_args(argv: Optional[list[str]] = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Worker Diário e Sentinela Automática do Radar DOU"
    )
    parser.add_argument(
        "--data",
        type=str,
        default=None,
        help="Data alvo no formato YYYY-MM-DD (padrão: hoje / último dia útil).",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Executa coleta e IA sem gravar no Supabase ou enviar Telegram real.",
    )
    parser.add_argument(
        "--smart-sentinel",
        action="store_true",
        help="Modo Sentinela: sonda o DOU rapidamente e só roda o pipeline completo quando sair edição/extra nova.",
    )
    parser.add_argument(
        "--forcar",
        action="store_true",
        help="Força o envio do boletim diário no Telegram mesmo que a edição já tenha sido processada.",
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
        db = get_supabase_service()
        if not args.dry_run and db.is_configured:
            sincronizar_base_verificada(db)

        if args.smart_sentinel and not args.dry_run:
            res_sent = verificar_lancamento_dou(
                db=db,
                forcar_pipeline=args.forcar,
                data_alvo=data_alvo,
                executar_pipeline_callback=lambda dt_nova: executar_pipeline_diario(
                    data_alvo=dt_nova,
                    dry_run=False,
                    forcar_envio=args.forcar,
                    db=db,
                ),
            )
            logger.info("Sentinela DOU concluída: %s", res_sent.get("status_atual"))
            return 0

        executar_pipeline_diario(
            data_alvo=data_alvo,
            dry_run=args.dry_run,
            forcar_envio=args.forcar,
            db=db,
        )
        return 0
    except Exception as exc:
        logger.exception("Erro fatal durante execução do pipeline DOU: %s", exc)
        return 1


if __name__ == "__main__":
    sys.exit(main())
