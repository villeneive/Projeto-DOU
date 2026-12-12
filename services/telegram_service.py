"""
Serviço Oficial de Notificações via Telegram Bot API (100% Gratuito e Estável).

Substitui o CallMeBot utilizando a API oficial do Telegram (`api.telegram.org`),
com suporte a autodescoberta do `chat_id` via `getUpdates`, formatação HTML segura
e quebra automática de mensagens longas.
"""

from __future__ import annotations

import html
import logging
import os
from typing import Any, Optional

import httpx
from dotenv import load_dotenv

load_dotenv()

logger = logging.getLogger(__name__)

TELEGRAM_API_BASE = "https://api.telegram.org"


def quebrar_mensagem_telegram(texto: str, tamanho_maximo: int = 3800) -> list[str]:
    """Divide textos longos respeitando quebras de linha dentro do limite de 4096 chars do Telegram."""
    texto_limpo = texto.strip()
    if not texto_limpo:
        return []
    if len(texto_limpo) <= tamanho_maximo:
        return [texto_limpo]

    partes: list[str] = []
    buffer_linhas: list[str] = []
    tamanho_atual = 0

    for linha in texto_limpo.splitlines():
        if len(linha) > tamanho_maximo:
            if buffer_linhas:
                partes.append("\n".join(buffer_linhas).strip())
                buffer_linhas = []
                tamanho_atual = 0
            for ini in range(0, len(linha), tamanho_maximo - 40):
                partes.append(linha[ini : ini + tamanho_maximo - 40])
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

    return partes


class TelegramService:
    """Cliente direto para envio de alertas pessoais no Telegram via `@BotFather`."""

    def __init__(
        self,
        bot_token: Optional[str] = None,
        chat_id: Optional[str] = None,
        timeout: float = 15.0,
    ) -> None:
        self.bot_token = (bot_token or os.getenv("TELEGRAM_BOT_TOKEN") or "").strip()
        self.chat_id = (chat_id or os.getenv("TELEGRAM_CHAT_ID") or "").strip()
        self.timeout = timeout

    @property
    def has_token(self) -> bool:
        return bool(
            self.bot_token
            and ":" in self.bot_token
            and "seu_token" not in self.bot_token.lower()
        )

    @property
    def is_configured(self) -> bool:
        return bool(
            self.has_token
            and self.chat_id
            and "seu_chat_id" not in self.chat_id.lower()
            and self.chat_id != "0"
        )

    def descobrir_chat_id_com_diagnostico(self) -> tuple[Optional[str], Optional[str]]:
        """
        Consulta `getUpdates` do bot para descobrir o `chat_id` e retorna
        também o motivo legível caso a API do Telegram recuse o token ou não haja mensagens.
        """
        if not self.has_token:
            return None, "Token do bot inválido. Informe o token completo gerado pelo @BotFather."
        url = f"{TELEGRAM_API_BASE}/bot{self.bot_token}/getUpdates"
        try:
            with httpx.Client(timeout=self.timeout) as client:
                resp = client.get(url, params={"limit": 20})
                if resp.status_code in (401, 404):
                    return (
                        None,
                        "Token do bot recusado pelo Telegram (HTTP "
                        f"{resp.status_code}). Confira no @BotFather se o token foi copiado por inteiro e sem duplicação.",
                    )
                if resp.status_code == 409:
                    return (
                        None,
                        "Este bot possui um webhook ativo impedindo a leitura automática. Informe seu Chat ID manualmente (use @userinfobot no Telegram).",
                    )
                if resp.status_code != 200:
                    return None, f"Erro HTTP {resp.status_code} ao consultar a API do Telegram."
                dados = resp.json()
                resultados = dados.get("result") or []
                for item in reversed(resultados):
                    msg = (
                        item.get("message")
                        or item.get("edited_message")
                        or item.get("channel_post")
                        or item.get("my_chat_member")
                        or {}
                    )
                    chat = msg.get("chat") or {}
                    cid = chat.get("id")
                    if cid is not None:
                        self.chat_id = str(cid)
                        return self.chat_id, None
                return (
                    None,
                    "O Telegram não encontrou nenhuma mensagem recebida por este bot. "
                    "Confira se você abriu o bot certo (pelo link t.me/... do @BotFather), enviou /start e tente novamente.",
                )
        except Exception as exc:
            logger.warning("Não foi possível autodescobrir TELEGRAM_CHAT_ID: %s", exc)
            return None, "Falha de rede ao consultar o Telegram. Tente novamente em instantes."

    def descobrir_chat_id(self) -> Optional[str]:
        """
        Consulta `getUpdates` do bot para descobrir automaticamente o `chat_id`
        da última conversa iniciada pelo usuário (basta ter enviado `/start` ao bot).
        """
        cid, _ = self.descobrir_chat_id_com_diagnostico()
        return cid

    def enviar_mensagem(self, texto_html: str, dry_run: bool = False) -> bool:
        """Envia mensagem formatada em HTML para o chat configurado no Telegram."""
        blocos = quebrar_mensagem_telegram(texto_html)
        if not blocos:
            return False

        if not self.chat_id and self.has_token and not dry_run:
            self.descobrir_chat_id()

        if dry_run or not self.is_configured:
            motivo = "DRY-RUN" if dry_run else "Telegram não configurado no .env"
            logger.info("[Telegram - %s] Mensagem (%d bloco(s)):\n%s", motivo, len(blocos), texto_html)
            return False

        url = f"{TELEGRAM_API_BASE}/bot{self.bot_token}/sendMessage"
        sucesso = True

        with httpx.Client(timeout=self.timeout) as client:
            for bloco in blocos:
                try:
                    resp = client.post(
                        url,
                        json={
                            "chat_id": self.chat_id,
                            "text": bloco,
                            "parse_mode": "HTML",
                            "disable_web_page_preview": True,
                        },
                    )
                    if resp.status_code >= 400:
                        logger.error("Erro Telegram HTTP %s: %s", resp.status_code, resp.text[:250])
                        sucesso = False
                except httpx.HTTPError as exc:
                    logger.error("Falha de rede ao enviar Telegram: %s", exc)
                    sucesso = False

        return sucesso

    def enviar_confirmacao_programacao(
        self,
        concurso: dict[str, Any],
        cronograma: list[dict[str, Any]],
        alerta_colisao: Optional[str] = None,
        dry_run: bool = False,
    ) -> bool:
        """Notifica no Telegram quando o usuário programa um concurso completo com IA."""
        sigla = html.escape(str(concurso.get("sigla") or ""))
        orgao = html.escape(str(concurso.get("orgao") or "Concurso"))
        titulo = f"{sigla} — {orgao}" if sigla else orgao

        linhas = [
            "<b>Concurso Programado na Agenda</b>",
            f"<b>{titulo}</b>",
            "",
            "<b>Datas verificadas e agendadas:</b>",
        ]
        for etapa in cronograma[:10]:
            ev = html.escape(str(etapa.get("evento") or "Etapa"))
            d1 = etapa.get("data_inicio") or "A definir"
            d2 = etapa.get("data_fim")
            periodo = f"{d1} a {d2}" if (d2 and d2 != d1) else d1
            linhas.append(f"• {ev}: <code>{html.escape(str(periodo))}</code>")

        if alerta_colisao:
            linhas.extend(["", f"<b>ATENÇÃO — CONFLITO DE PROVA:</b>\n{html.escape(alerta_colisao)}"])

        return self.enviar_mensagem("\n".join(linhas), dry_run=dry_run)

    def enviar_alerta_urgente_meu_concurso(
        self,
        concurso: dict[str, Any],
        tipo_movimentacao: str,
        resumo_ia: str,
        mudancas: Optional[list[str]] = None,
        alerta_colisao: Optional[str] = None,
        dry_run: bool = False,
    ) -> bool:
        """Dispara alerta imediato quando um concurso programado sofre retificação ou atualização no DOU."""
        sigla = html.escape(str(concurso.get("sigla") or ""))
        orgao = html.escape(str(concurso.get("orgao") or "Concurso"))
        titulo = f"{sigla} — {orgao}" if sigla else orgao

        linhas = [
            f"<b>ATUALIZAÇÃO EM CONCURSO PROGRAMADO [{html.escape(tipo_movimentacao)}]</b>",
            f"<b>{titulo}</b>",
            "",
            html.escape(resumo_ia),
        ]

        if mudancas:
            linhas.append("")
            linhas.append("<b>Alterações aplicadas:</b>")
            for mud in mudancas:
                linhas.append(f"• {html.escape(mud)}")

        if alerta_colisao:
            linhas.append("")
            linhas.append(f"<b>COLISÃO DE DATAS:</b>\n{html.escape(alerta_colisao)}")

        if concurso.get("link_edital"):
            link = html.escape(str(concurso["link_edital"]))
            linhas.extend(["", f'<a href="{link}">Abrir publicação oficial</a>'])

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
        """Envia o boletim diário consolidado no Telegram."""
        linhas = [
            f"<b>RADAR DOU — {html.escape(data_publicacao)} ({html.escape(edicao)})</b>",
            html.escape(resumo_geral),
            "",
            "<b>1. Meus Concursos Programados</b>",
        ]

        if atualizacoes_meus:
            for item in atualizacoes_meus:
                nome = html.escape(str(item.get("sigla") or item.get("orgao")))
                tipo = html.escape(str(item.get("tipo_movimentacao", "ATUALIZAÇÃO")))
                res = html.escape(str(item.get("resumo_curto") or ""))
                linhas.append(f"• <b>{nome}</b> [{tipo}]: {res}")
        else:
            linhas.append("• Sem retificações hoje.")

        linhas.extend(["", "<b>2. Destaques Acre (AC)</b>"])
        if radar_acre:
            for ac in radar_acre[:6]:
                nome = html.escape(str(ac.get("sigla") or ac.get("orgao")))
                vagas = f" ({ac['vagas_totais']} vagas)" if ac.get("vagas_totais") else ""
                linhas.append(f"• <b>{nome}</b>{vagas} — {html.escape(str(ac.get('status', '')))}")
        else:
            linhas.append("• Nenhum novo edital específico do AC nesta edição.")

        linhas.extend(["", "<b>3. Abertos &amp; Nacionais</b>"])
        if principais_nacionais:
            for nac in principais_nacionais[:8]:
                nome = html.escape(str(nac.get("sigla") or nac.get("orgao")))
                vagas = f" — {nac['vagas_totais']} vagas" if nac.get("vagas_totais") else ""
                linhas.append(f"• <b>{nome}</b> [{html.escape(str(nac.get('status', '')))}]{vagas}")
        else:
            linhas.append("• Sem novos destaques.")

        link_pdf = html.escape(url_pdf_completo)
        linhas.extend(["", f'<a href="{link_pdf}">Abrir PDF Oficial do DOU (Imprensa Nacional)</a>'])

        return self.enviar_mensagem("\n".join(linhas), dry_run=dry_run)
