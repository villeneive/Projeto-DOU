"""
Integração Direta com Google Calendar API v3 via Google Cloud Console (OAuth 2.0).

Permite sincronização 100% automática e silenciosa na conta Google Agenda do usuário:
- Ao conectar uma única vez via OAuth 2.0 (`/auth/google/login` -> `/auth/google/callback`),
  o `refresh_token` é salvo de forma segura no cofre do PostgreSQL (Supabase).
- Cria automaticamente uma agenda dedicada "Radar DOU — Meus Concursos".
- Sempre que o usuário clica em "Programar Concurso" ou quando o Worker/Sentinela DOU
  detecta uma retificação de datas, os eventos são criados/atualizados diretamente via
  Google Calendar REST API (`PUT`/`POST` com IDs determinísticos, sem duplicatas).
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone
import hashlib
import hmac
import logging
import os
import urllib.parse
from typing import Any, Optional

import httpx

from services.calendar_service import parse_data_segura
from services.supabase_client import SupabaseService

logger = logging.getLogger(__name__)

GOOGLE_AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
GOOGLE_TOKEN_URL = "https://oauth2.googleapis.com/token"
GOOGLE_CALENDAR_API = "https://www.googleapis.com/calendar/v3"
GOOGLE_CALENDAR_SCOPE = "https://www.googleapis.com/auth/calendar"
NOME_AGENDA_DEDICADA = "Radar DOU — Meus Concursos"


def gerar_event_id_google(concurso_id: str, sufixo: str) -> str:
    """
    Gera um Event ID compatível com a regra base32hex do Google Calendar API
    (apenas caracteres `a-v` e `0-9`, tamanho entre 5 e 1024).
    """
    digest = hashlib.sha256(f"radardou:{concurso_id}:{sufixo}".encode("utf-8")).hexdigest()[:28]
    return f"rdou{digest}"


def extrair_eventos_agendaveis_concurso(item_meu_ou_concurso: dict[str, Any]) -> list[dict[str, Any]]:
    """
    Constrói a lista padronizada de eventos de calendário (com `event_id` determinístico)
    para gravação direta na Google Calendar API v3.
    """
    concurso = item_meu_ou_concurso.get("concursos") or item_meu_ou_concurso
    if not concurso:
        return []

    cid = str(item_meu_ou_concurso.get("concurso_id") or concurso.get("id") or "")
    if not cid:
        return []

    orgao = str(concurso.get("orgao") or "Concurso Público")
    sigla = str(concurso.get("sigla") or "").strip()
    prefixo = sigla or orgao
    rotulo = f"{sigla} — {orgao}" if sigla else orgao
    banca = concurso.get("banca") or "A definir"
    link_edital = concurso.get("link_edital") or "https://pesquisa.in.gov.br/imprensa"
    alerta_colisao = item_meu_ou_concurso.get("alerta_colisao")
    notas = item_meu_ou_concurso.get("notas_pessoais") or ""

    local = (
        "Rio Branco / Acre (AC)"
        if concurso.get("prova_no_acre")
        else ", ".join(concurso.get("estados_abrangencia") or [])
    )

    rodape = f"Órgão: {orgao}\nBanca: {banca}\nEdital / Fonte: {link_edital}"
    if notas:
        rodape += f"\nNotas: {notas}"
    if alerta_colisao:
        rodape = f"ATENÇÃO — {alerta_colisao}\n\n{rodape}"

    eventos: list[dict[str, Any]] = []

    def adicionar(sufixo: str, titulo: str, dt_ini: date, dt_fim: Optional[date], detalhe: str) -> None:
        fim_ef = dt_fim if (dt_fim and dt_fim >= dt_ini) else dt_ini
        eventos.append(
            {
                "event_id": gerar_event_id_google(cid, sufixo),
                "summary": titulo,
                "description": f"{detalhe}\n\n{rodape}".strip(),
                "location": local,
                "dt_inicio": dt_ini,
                "dt_fim_exclusivo": fim_ef + timedelta(days=1),
            }
        )

    dt_ini_insc = parse_data_segura(concurso.get("data_inicio_inscricao"))
    dt_fim_insc = parse_data_segura(concurso.get("data_fim_inscricao"))
    dt_isencao = parse_data_segura(concurso.get("data_isencao"))
    dt_prova = parse_data_segura(concurso.get("data_prova"))

    if dt_ini_insc:
        adicionar("inicio-inscricao", f"[Início Inscrições] {prefixo}", dt_ini_insc, dt_ini_insc, f"Abertura das inscrições para {rotulo}.")
    if dt_fim_insc:
        adicionar("fim-inscricao", f"[Último Dia Inscrição] {prefixo}", dt_fim_insc, dt_fim_insc, f"Encerramento das inscrições para {rotulo}.")
    if dt_isencao:
        adicionar("isencao", f"[Isenção de Taxa] {prefixo}", dt_isencao, dt_isencao, f"Prazo de isenção de taxa para {rotulo}.")
    if dt_prova:
        pref_p = "[PROVA - COLISÃO] " if alerta_colisao else "[PROVA] "
        adicionar("prova-principal", f"{pref_p}{prefixo}", dt_prova, dt_prova, f"Aplicação da prova de {rotulo}.")

    datas_principais = {d for d in (dt_ini_insc, dt_fim_insc, dt_isencao, dt_prova) if d is not None}
    for idx, marco in enumerate(concurso.get("cronograma_detalhado") or []):
        if not isinstance(marco, dict):
            continue
        nome = str(marco.get("evento") or "").strip()
        d1 = parse_data_segura(marco.get("data_inicio"))
        if not nome or not d1:
            continue
        d2 = parse_data_segura(marco.get("data_fim")) or d1
        if d2 < d1:
            d2 = d1

        if d1 == d2 and d1 in datas_principais:
            low = nome.lower()
            if any(p in low for p in ("prova objetiva", "provas objetivas", "início das inscri", "fim das inscri", "encerramento das inscri", "último dia de inscri", "isenção", "isencao")):
                continue

        desc_m = str(marco.get("descricao") or nome)
        if (d2 - d1).days > 5:
            if d1 not in datas_principais:
                adicionar(f"etapa-ini-{idx}-{d1.isoformat()}", f"[{prefixo}] Início: {nome}", d1, d1, desc_m)
            if d2 not in datas_principais:
                adicionar(f"etapa-fim-{idx}-{d2.isoformat()}", f"[{prefixo}] Prazo Final: {nome}", d2, d2, desc_m)
            continue

        adicionar(f"etapa-{idx}-{d1.isoformat()}", f"[{prefixo}] {nome}", d1, d2, desc_m)

    return eventos


class GoogleCalendarCloudService:
    """Cliente OAuth 2.0 + Google Calendar API v3 para sincronização automática via Google Cloud."""

    def __init__(
        self,
        client_id: Optional[str] = None,
        client_secret: Optional[str] = None,
        redirect_uri: Optional[str] = None,
    ) -> None:
        self.client_id = (client_id if client_id is not None else (os.getenv("GOOGLE_CLIENT_ID") or "")).strip()
        self.client_secret = (client_secret if client_secret is not None else (os.getenv("GOOGLE_CLIENT_SECRET") or "")).strip()
        self.redirect_uri_env = (redirect_uri if redirect_uri is not None else (os.getenv("GOOGLE_REDIRECT_URI") or "")).strip()

    @property
    def is_configured(self) -> bool:
        return bool(self.client_id and self.client_secret and "seu_client_id" not in self.client_id)

    def resolver_redirect_uri(self, base_host_url: str) -> str:
        if self.redirect_uri_env:
            return self.redirect_uri_env
        base = (os.getenv("APP_BASE_URL") or "").strip().rstrip("/")
        if not base or "localhost" in base or "127.0.0.1" in base:
            base = base_host_url.rstrip("/")
        return f"{base}/auth/google/callback"

    @staticmethod
    def assinar_state(segredo: str, nonce: str) -> str:
        assinatura = hmac.new(segredo.encode("utf-8"), nonce.encode("utf-8"), hashlib.sha256).hexdigest()[:24]
        return f"{nonce}.{assinatura}"

    @staticmethod
    def validar_state(segredo: str, state_recebido: str, nonce_cookie: str) -> bool:
        if not state_recebido or not nonce_cookie or "." not in state_recebido:
            return False
        esperado = GoogleCalendarCloudService.assinar_state(segredo, nonce_cookie)
        return hmac.compare_digest(state_recebido, esperado)

    def gerar_url_autorizacao(self, redirect_uri: str, state: str) -> str:
        params = {
            "client_id": self.client_id,
            "redirect_uri": redirect_uri,
            "response_type": "code",
            "scope": GOOGLE_CALENDAR_SCOPE,
            "access_type": "offline",
            "prompt": "consent",
            "include_granted_scopes": "true",
            "state": state,
        }
        return f"{GOOGLE_AUTH_URL}?{urllib.parse.urlencode(params)}"

    def obter_status_conexao(self, db: SupabaseService, base_host_url: str) -> dict[str, Any]:
        cofre = db.ler_cofre_sistema()
        oauth = dict(cofre.get("google_oauth") or {})
        conectado = bool(self.is_configured and oauth.get("refresh_token"))
        return {
            "configured": self.is_configured,
            "connected": conectado,
            "redirect_uri": self.resolver_redirect_uri(base_host_url),
            "calendar_id": oauth.get("calendar_id") if conectado else None,
            "calendar_summary": oauth.get("calendar_summary") or NOME_AGENDA_DEDICADA,
            "conectado_em": oauth.get("conectado_em"),
            "ultima_sincronizacao": oauth.get("ultima_sincronizacao"),
            "total_eventos_sincronizados": oauth.get("total_eventos_sincronizados", 0),
        }

    def trocar_codigo_e_conectar(
        self,
        code: str,
        redirect_uri: str,
        db: SupabaseService,
    ) -> dict[str, Any]:
        with httpx.Client(timeout=20.0) as client:
            resp = client.post(
                GOOGLE_TOKEN_URL,
                data={
                    "code": code,
                    "client_id": self.client_id,
                    "client_secret": self.client_secret,
                    "redirect_uri": redirect_uri,
                    "grant_type": "authorization_code",
                },
            )
            if resp.status_code != 200:
                raise RuntimeError(f"Falha ao obter token OAuth do Google ({resp.status_code}): {resp.text[:200]}")
            dados_tok = resp.json()

            access_token = dados_tok["access_token"]
            cofre_antigo = dict((db.ler_cofre_sistema().get("google_oauth")) or {})
            refresh_token = dados_tok.get("refresh_token") or cofre_antigo.get("refresh_token")
            if not refresh_token:
                raise RuntimeError("Google não retornou refresh_token. Tente conectar novamente aprovando o acesso.")

            cal_id, cal_nome = self._garantir_agenda_dedicada(
                client=client,
                access_token=access_token,
                calendar_id_existente=cofre_antigo.get("calendar_id"),
            )

        agora = datetime.now(timezone.utc).isoformat()
        info_oauth = {
            "refresh_token": refresh_token,
            "calendar_id": cal_id,
            "calendar_summary": cal_nome,
            "conectado_em": cofre_antigo.get("conectado_em") or agora,
            "ultima_sincronizacao": agora,
            "total_eventos_sincronizados": cofre_antigo.get("total_eventos_sincronizados", 0),
        }
        db.salvar_cofre_sistema({"google_oauth": info_oauth})
        return info_oauth

    def desconectar(self, db: SupabaseService) -> None:
        db.salvar_cofre_sistema({"google_oauth": {}})

    def _obter_access_token_e_agenda(
        self,
        client: httpx.Client,
        db: SupabaseService,
    ) -> Optional[tuple[str, str, dict[str, Any]]]:
        if not self.is_configured:
            return None
        oauth = dict((db.ler_cofre_sistema().get("google_oauth")) or {})
        refresh_token = oauth.get("refresh_token")
        if not refresh_token:
            return None

        resp = client.post(
            GOOGLE_TOKEN_URL,
            data={
                "client_id": self.client_id,
                "client_secret": self.client_secret,
                "refresh_token": refresh_token,
                "grant_type": "refresh_token",
            },
        )
        if resp.status_code != 200:
            logger.warning("Falha ao renovar access_token Google Calendar (%s): %s", resp.status_code, resp.text[:180])
            return None

        access_token = resp.json().get("access_token")
        if not access_token:
            return None

        cal_id, cal_nome = self._garantir_agenda_dedicada(
            client=client,
            access_token=access_token,
            calendar_id_existente=oauth.get("calendar_id"),
        )
        oauth["calendar_id"] = cal_id
        oauth["calendar_summary"] = cal_nome
        return access_token, cal_id, oauth

    def _garantir_agenda_dedicada(
        self,
        client: httpx.Client,
        access_token: str,
        calendar_id_existente: Optional[str] = None,
    ) -> tuple[str, str]:
        headers = {"Authorization": f"Bearer {access_token}"}
        tz = os.getenv("APP_TIMEZONE", "America/Rio_Branco")

        if calendar_id_existente:
            r_check = client.get(
                f"{GOOGLE_CALENDAR_API}/calendars/{urllib.parse.quote(calendar_id_existente, safe='')}",
                headers=headers,
            )
            if r_check.status_code == 200:
                d = r_check.json()
                return d["id"], d.get("summary") or NOME_AGENDA_DEDICADA

        r_list = client.get(f"{GOOGLE_CALENDAR_API}/users/me/calendarList", headers=headers)
        if r_list.status_code == 200:
            for item in r_list.json().get("items") or []:
                if item.get("summary") == NOME_AGENDA_DEDICADA and item.get("accessRole") in ("owner", "writer"):
                    return item["id"], item["summary"]

        r_create = client.post(
            f"{GOOGLE_CALENDAR_API}/calendars",
            headers=headers,
            json={
                "summary": NOME_AGENDA_DEDICADA,
                "description": "Cronograma automático de inscrições, isenções, retificações e provas sincronizado pelo Radar DOU.",
                "timeZone": tz,
            },
        )
        if r_create.status_code in (200, 201):
            criado = r_create.json()
            return criado["id"], criado.get("summary") or NOME_AGENDA_DEDICADA

        return "primary", "Agenda Principal"

    @staticmethod
    def _upsert_evento_api(
        client: httpx.Client,
        access_token: str,
        calendar_id: str,
        ev: dict[str, Any],
    ) -> bool:
        headers = {"Authorization": f"Bearer {access_token}"}
        cal_enc = urllib.parse.quote(calendar_id, safe="")
        event_id = ev["event_id"]

        corpo = {
            "id": event_id,
            "summary": ev["summary"],
            "description": ev["description"],
            "status": "confirmed",
            "transparency": "transparent",
            "start": {"date": ev["dt_inicio"].isoformat()},
            "end": {"date": ev["dt_fim_exclusivo"].isoformat()},
            "reminders": {
                "useDefault": False,
                "overrides": [
                    {"method": "popup", "minutes": 540},
                    {"method": "popup", "minutes": 1440},
                ],
            },
        }
        if ev.get("location"):
            corpo["location"] = ev["location"]

        r_put = client.put(
            f"{GOOGLE_CALENDAR_API}/calendars/{cal_enc}/events/{event_id}",
            headers=headers,
            json=corpo,
        )
        if r_put.status_code in (200, 201):
            return True

        if r_put.status_code == 404:
            r_post = client.post(
                f"{GOOGLE_CALENDAR_API}/calendars/{cal_enc}/events",
                headers=headers,
                json=corpo,
            )
            return r_post.status_code in (200, 201, 409)

        logger.warning("Aviso Google Calendar PUT evento %s (%s): %s", event_id, r_put.status_code, r_put.text[:160])
        return False

    def sincronizar_carteira_completa(
        self,
        db: SupabaseService,
        meus_concursos: list[dict[str, Any]],
    ) -> dict[str, Any]:
        """Sincroniza todos os eventos de todos os concursos programados direto na Google Calendar API."""
        with httpx.Client(timeout=25.0) as client:
            ctx = self._obter_access_token_e_agenda(client, db)
            if not ctx:
                return {"sincronizado": False, "eventos_gravados": 0}

            access_token, cal_id, oauth = ctx
            todos_eventos: list[dict[str, Any]] = []
            for item in meus_concursos:
                todos_eventos.extend(extrair_eventos_agendaveis_concurso(item))

            if not todos_eventos:
                return {"sincronizado": True, "eventos_gravados": 0, "calendar_summary": oauth.get("calendar_summary")}

            with ThreadPoolExecutor(max_workers=5) as pool:
                resultados = list(
                    pool.map(
                        lambda ev: self._upsert_evento_api(client, access_token, cal_id, ev),
                        todos_eventos,
                    )
                )

        gravados = sum(1 for ok in resultados if ok)
        oauth["ultima_sincronizacao"] = datetime.now(timezone.utc).isoformat()
        oauth["total_eventos_sincronizados"] = gravados
        db.salvar_cofre_sistema({"google_oauth": oauth})
        return {
            "sincronizado": True,
            "eventos_gravados": gravados,
            "calendar_summary": oauth.get("calendar_summary") or NOME_AGENDA_DEDICADA,
        }

    def remover_concurso_da_agenda_google(
        self,
        db: SupabaseService,
        concurso: dict[str, Any],
    ) -> int:
        """Remove os eventos de um concurso específico da agenda do Google quando o usuário o exclui."""
        eventos = extrair_eventos_agendaveis_concurso(concurso)
        if not eventos:
            return 0

        removidos = 0
        with httpx.Client(timeout=18.0) as client:
            ctx = self._obter_access_token_e_agenda(client, db)
            if not ctx:
                return 0
            access_token, cal_id, _ = ctx
            headers = {"Authorization": f"Bearer {access_token}"}
            cal_enc = urllib.parse.quote(cal_id, safe="")
            for ev in eventos:
                r_del = client.delete(
                    f"{GOOGLE_CALENDAR_API}/calendars/{cal_enc}/events/{ev['event_id']}",
                    headers=headers,
                )
                if r_del.status_code in (200, 204, 410):
                    removidos += 1
        return removidos
