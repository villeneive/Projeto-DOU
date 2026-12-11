"""
Serviço de Notificação WhatsApp via CallMeBot API (100% Gratuito).

Realiza o envio HTTP formatado para o número pessoal configurado no `.env`
(`CALLMEBOT_PHONE` e `CALLMEBOT_APIKEY`), com encoding seguro (`urllib.parse.quote`)
e quebra inteligente de mensagens longas respeitando quebras de linha.
"""

from __future__ import annotations

import logging
import os
import re
import time
import urllib.parse
from typing import Any, Optional

import httpx
from dotenv import load_dotenv

load_dotenv()

logger = logging.getLogger(__name__)

CALLMEBOT_ENDPOINT = "https://api.callmebot.com/whatsapp.php"


def quebrar_mensagem_longa(texto: str, tamanho_maximo: int = 1350) -> list[str]:
    """
    Divide mensagens extensas em blocos menores sem cortar palavras ou linhas
    ao meio, evitando truncamento por limite de query string HTTP na API CallMeBot.
    """
    texto_limpo = texto.strip()
    if not texto_limpo:
        return []
    if len(texto_limpo) <= tamanho_maximo:
        return [texto_limpo]

    partes: list[str] = []
    buffer_linhas: list[str] = []
    tamanho_atual = 0

    for linha in texto_limpo.splitlines():
        # Caso uma única linha exceda o limite, fatia em blocos seguros
        if len(linha) > tamanho_maximo:
            if buffer_linhas:
                partes.append("\n".join(buffer_linhas).strip())
                buffer_linhas = []
                tamanho_atual = 0
            for inicio in range(0, len(linha), tamanho_maximo - 40):
                partes.append(linha[inicio : inicio + tamanho_maximo - 40])
            continue

        acrescimo = len(linha) + (1 if buffer_linhas else 0)
        if tamanho_atual + acrescimo > tamanho_maximo and buffer_linhas:
            partes.append("\n".join(buffer_linhas).strip())
            buffer_linhas = [linha]
            tamanho_atual = len(linha)
        else:
            buffer_linhas.append(linha)
            tamanho_atual += acrescimo

    if buffer_linhas:
        partes.append("\n".join(buffer_linhas).strip())

    if len(partes) > 1:
        total = len(partes)
        partes = [
            f"📲 *Parte {idx}/{total}*\n\n{conteudo}"
            for idx, conteudo in enumerate(partes, start=1)
        ]

    return partes


class WhatsAppService:
    """Cliente HTTP para disparo de alertas pessoais via CallMeBot WhatsApp API."""

    def __init__(
        self,
        phone: Optional[str] = None,
        apikey: Optional[str] = None,
        timeout: float = 20.0,
    ) -> None:
        raw_phone = (phone or os.getenv("CALLMEBOT_PHONE") or "").strip()
        # Mantém apenas dígitos (ex: +55 (68) 99999-9999 -> 5568999999999)
        self.phone = re.sub(r"\D", "", raw_phone)
        self.apikey = (apikey or os.getenv("CALLMEBOT_APIKEY") or "").strip()
        self.timeout = timeout

    @property
    def is_configured(self) -> bool:
        if not self.phone or not self.apikey:
            return False
        if self.phone.endswith("999999999") or self.apikey == "123456":
            return False
        return len(self.phone) >= 10

    def enviar_mensagem(self, texto: str, dry_run: bool = False) -> bool:
        """
        Envia mensagem (ou múltiplas partes se for longa) via CallMeBot.
        Retorna `True` se todos os blocos foram entregues com sucesso.
        """
        blocos = quebrar_mensagem_longa(texto)
        if not blocos:
            return False

        if dry_run or not self.is_configured:
            motivo = "DRY-RUN" if dry_run else "CallMeBot não configurado no .env"
            logger.info(
                "[WhatsApp - %s] Mensagem simulada (%d parte(s)):\n%s",
                motivo,
                len(blocos),
                texto,
            )
            return False

        sucesso_total = True
        with httpx.Client(timeout=self.timeout, follow_redirects=True) as client:
            for idx, bloco in enumerate(blocos):
                texto_encoded = urllib.parse.quote(bloco, safe="")
                phone_encoded = urllib.parse.quote(self.phone, safe="")
                apikey_encoded = urllib.parse.quote(self.apikey, safe="")

                url = (
                    f"{CALLMEBOT_ENDPOINT}"
                    f"?phone={phone_encoded}"
                    f"&text={texto_encoded}"
                    f"&apikey={apikey_encoded}"
                )

                try:
                    resp = client.get(url)
                    if resp.status_code >= 400:
                        logger.error(
                            "Erro CallMeBot HTTP %s na parte %d: %s",
                            resp.status_code,
                            idx + 1,
                            resp.text[:200],
                        )
                        sucesso_total = False
                    else:
                        logger.info(
                            "Mensagem WhatsApp enviada com sucesso (%d/%d).",
                            idx + 1,
                            len(blocos),
                        )
                except httpx.HTTPError as exc:
                    logger.error("Falha de rede ao contatar CallMeBot: %s", exc)
                    sucesso_total = False

                # Pausa curta entre blocos para respeitar rate-limit gratuito do CallMeBot
                if idx < len(blocos) - 1:
                    time.sleep(2.0)

        return sucesso_total

    def enviar_alerta_urgente_meu_concurso(
        self,
        concurso: dict[str, Any],
        tipo_movimentacao: str,
        resumo_ia: str,
        mudancas: Optional[list[str]] = None,
        alerta_colisao: Optional[str] = None,
        dry_run: bool = False,
    ) -> bool:
        """Dispara alerta imediato quando um concurso salvo em `meus_concursos` sofre atualização."""
        sigla = concurso.get("sigla") or ""
        orgao = concurso.get("orgao") or "Concurso Monitorado"
        titulo = f"{sigla} - {orgao}" if sigla else orgao

        linhas = [
            "🚨 *ALERTA URGENTE: MEUS CONCURSOS*",
            f"🏛️ *{titulo}*",
            f"📌 *Tipo no DOU:* `{tipo_movimentacao}`",
            "",
            f"📝 *Resumo:* {resumo_ia}",
        ]

        if mudancas:
            linhas.append("")
            linhas.append("🔄 *Alterações aplicadas automaticamente:*")
            for mud in mudancas:
                linhas.append(f"• {mud}")

        if alerta_colisao:
            linhas.append("")
            linhas.append(f"⚠️ *ATENÇÃO - COLISÃO DE DATAS:*\n{alerta_colisao}")

        if concurso.get("link_edital"):
            linhas.append("")
            linhas.append(f"🔗 *Publicação Oficial:* {concurso['link_edital']}")

        linhas.append("")
        linhas.append("📅 _Seu feed .ics do Google Agenda já foi atualizado._")

        return self.enviar_mensagem("\n".join(linhas), dry_run=dry_run)

    def enviar_resumo_diario_dou(
        self,
        data_publicacao: str,
        edicao: str,
        resumo_geral: str,
        url_pdf_completo: str,
        atualizacoes_meus: list[dict[str, Any]],
        radar_acre: list[dict[str, Any]],
        principais_nacionais: list[dict[str, Any]],
        dry_run: bool = False,
    ) -> bool:
        """
        Envia o boletim consolidado ao término da execução do Worker Diário destacando:
        (a) Atualizações nos Meus Concursos
        (b) Radar Acre
        (c) Principais Concursos Nacionais do dia
        (d) Link direto para o PDF completo do DOU
        """
        linhas = [
            f"📰 *RADAR DOU - RESUMO DIÁRIO ({data_publicacao})*",
            f"📘 Edição: *{edicao}*",
            "",
            f"💡 _{resumo_geral}_",
            "",
            "━━━━━━━━━━━━━━━━━━━━",
            "🎯 *1. ATUALIZAÇÕES NOS MEUS CONCURSOS*",
        ]

        if atualizacoes_meus:
            for item in atualizacoes_meus:
                sigla = item.get("sigla") or item.get("orgao")
                tipo = item.get("tipo_movimentacao", "ATUALIZAÇÃO")
                resumo = item.get("resumo_curto") or ""
                linhas.append(f"• *{sigla}* [{tipo}]: {resumo}")
        else:
            linhas.append("• Nenhuma movimentação nos seus concursos hoje.")

        linhas.extend(
            [
                "",
                "🌿 *2. RADAR ACRE (Vagas ou Provas no AC)*",
            ]
        )
        if radar_acre:
            for ac in radar_acre[:6]:
                sigla = ac.get("sigla") or ac.get("orgao")
                status = ac.get("status", "")
                vagas = ac.get("vagas_totais")
                info_vagas = f" | {vagas} vagas" if vagas else ""
                flags = []
                if ac.get("tem_vaga_acre"):
                    flags.append("Vagas AC")
                if ac.get("prova_no_acre"):
                    flags.append("Prova AC")
                tag_ac = "/".join(flags) or "AC"
                linhas.append(f"• *{sigla}* ({tag_ac} - {status}{info_vagas})")
        else:
            linhas.append("• Nenhum novo destaque específico para o Acre hoje.")

        linhas.extend(
            [
                "",
                "🇧🇷 *3. PRINCIPAIS CONCURSOS NACIONAIS DO DIA*",
            ]
        )
        if principais_nacionais:
            for nac in principais_nacionais[:8]:
                sigla = nac.get("sigla") or nac.get("orgao")
                status = nac.get("status", "")
                vagas = nac.get("vagas_totais")
                vagas_txt = f" - {vagas} vagas" if vagas else ""
                linhas.append(f"• *{sigla}* [{status}]{vagas_txt}")
        else:
            linhas.append("• Sem novos editais nacionais relevantes nesta edição.")

        linhas.extend(
            [
                "",
                "━━━━━━━━━━━━━━━━━━━━",
                f"📄 *PDF Oficial do DOU (in.gov.br):*\n{url_pdf_completo}",
            ]
        )

        return self.enviar_mensagem("\n".join(linhas), dry_run=dry_run)
