"""
Serviço de Google Agenda (.ics Dinâmico Zero-OAuth) e Detector de Colisão de Datas.

Gera um feed RFC 5545 (`text/calendar`) em tempo real a partir dos concursos
marcados em `meus_concursos` e identifica conflitos diretos de datas de prova
ou etapas presenciais entre certames acompanhados pelo candidato.
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from typing import Any, Optional

from icalendar import Alarm, Calendar, Event

# Termos que caracterizam etapas presenciais/críticas passíveis de colisão de agenda
REGEX_ETAPA_CRITICA = re.compile(
    r"\b("
    r"prova|objetiva|discursiva|redacao|redação|taf|aptidao\s+fisica|aptidão\s+física|"
    r"exame\s+oral|prova\s+pratica|prova\s+prática|heteroidentificacao|heteroidentificação|"
    r"biopsicossocial|pericia\s+medica|perícia\s+médica|avaliacao\s+psicologica|avaliação\s+psicológica|"
    r"curso\s+de\s+formacao|curso\s+de\s+formação"
    r")\b",
    re.IGNORECASE,
)

REGEX_IGNORAR_COLISAO = re.compile(
    r"\b(inscricao|inscrição|inscricoes|inscrições|isencao|isenção|boleto|pagamento|recurso|gabarito|resultado|edital)\b",
    re.IGNORECASE,
)


def parse_data_segura(valor: Any) -> Optional[date]:
    """Converte string ISO (YYYY-MM-DD ou timestamp) ou objeto date em `datetime.date`."""
    if not valor:
        return None
    if isinstance(valor, date) and not isinstance(valor, datetime):
        return valor
    if isinstance(valor, datetime):
        return valor.date()

    texto = str(valor).strip()
    if not texto:
        return None

    # Suporta YYYY-MM-DD (ou prefixo de timestamp ISO)
    match_iso = re.match(r"^(\d{4})-(\d{2})-(\d{2})", texto)
    if match_iso:
        try:
            return date(
                int(match_iso.group(1)),
                int(match_iso.group(2)),
                int(match_iso.group(3)),
            )
        except ValueError:
            return None

    # Suporta DD/MM/YYYY caso venha em formato brasileiro
    match_br = re.match(r"^(\d{2})/(\d{2})/(\d{4})$", texto)
    if match_br:
        try:
            return date(
                int(match_br.group(3)),
                int(match_br.group(2)),
                int(match_br.group(1)),
            )
        except ValueError:
            return None

    return None


def formatar_data_br(d: date) -> str:
    return d.strftime("%d/%m/%Y")


def slug_uid(texto: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", texto.lower()).strip("-")[:50] or "evento"


@dataclass
class MarcoPresencial:
    """Representa uma prova ou etapa presencial extraída de um concurso monitorado."""

    concurso_id: str
    nome_curto: str
    orgao: str
    etapa: str
    data_inicio: date
    data_fim: date
    estados: set[str] = field(default_factory=set)
    prova_no_acre: bool = False


@dataclass
class ResultadoColisoes:
    """Resultado consolidado da verificação de conflitos em `meus_concursos`."""

    alertas_por_concurso: dict[str, Optional[str]]
    conflitos_detalhados: list[dict[str, Any]]

    @property
    def possui_colisoes(self) -> bool:
        return len(self.conflitos_detalhados) > 0


def extrair_marcos_presenciais(item_meu_concurso: dict[str, Any]) -> list[MarcoPresencial]:
    """
    Extrai todas as datas de prova e etapas presenciais de um registro de `meus_concursos`.
    Aceita tanto estrutura aninhada `item['concursos']` quanto dicionário plano.
    """
    concurso = item_meu_concurso.get("concursos") or item_meu_concurso
    concurso_id = str(item_meu_concurso.get("concurso_id") or concurso.get("id") or "")
    if not concurso_id:
        return []

    orgao = str(concurso.get("orgao") or "Concurso")
    sigla = str(concurso.get("sigla") or "").strip()
    nome_curto = f"{sigla} ({orgao})" if sigla and sigla.lower() not in orgao.lower() else (sigla or orgao)

    estados = {str(uf).upper() for uf in (concurso.get("estados_abrangencia") or []) if uf}
    prova_no_acre = bool(concurso.get("prova_no_acre") or concurso.get("tem_vaga_acre"))
    if prova_no_acre:
        estados.add("AC")

    marcos: list[MarcoPresencial] = []
    datas_ja_registradas: set[tuple[date, date]] = set()

    # 1. Data principal da prova objetiva
    data_prova = parse_data_segura(concurso.get("data_prova"))
    if data_prova:
        marcos.append(
            MarcoPresencial(
                concurso_id=concurso_id,
                nome_curto=nome_curto,
                orgao=orgao,
                etapa="Prova Objetiva",
                data_inicio=data_prova,
                data_fim=data_prova,
                estados=estados,
                prova_no_acre=prova_no_acre,
            )
        )
        datas_ja_registradas.add((data_prova, data_prova))

    # 2. Etapas presenciais adicionais do cronograma_detalhado
    cronograma = concurso.get("cronograma_detalhado") or []
    if isinstance(cronograma, list):
        for etapa_raw in cronograma:
            if not isinstance(etapa_raw, dict):
                continue
            titulo_etapa = str(etapa_raw.get("evento") or "").strip()
            if not titulo_etapa:
                continue
            if REGEX_IGNORAR_COLISAO.search(titulo_etapa):
                continue
            if not REGEX_ETAPA_CRITICA.search(titulo_etapa):
                continue

            dt_ini = parse_data_segura(etapa_raw.get("data_inicio"))
            if not dt_ini:
                continue
            dt_fim = parse_data_segura(etapa_raw.get("data_fim")) or dt_ini
            if dt_fim < dt_ini:
                dt_fim = dt_ini

            # Evita duplicar a mesma prova principal já adicionada
            if (dt_ini, dt_fim) in datas_ja_registradas:
                continue

            # Ignora janelas muito longas (> 10 dias, ex: curso de formação de 3 meses) na colisão diária de provas
            if (dt_fim - dt_ini).days > 10:
                continue

            marcos.append(
                MarcoPresencial(
                    concurso_id=concurso_id,
                    nome_curto=nome_curto,
                    orgao=orgao,
                    etapa=titulo_etapa,
                    data_inicio=dt_ini,
                    data_fim=dt_fim,
                    estados=estados,
                    prova_no_acre=prova_no_acre,
                )
            )
            datas_ja_registradas.add((dt_ini, dt_fim))

    return marcos


def detectar_colisoes_datas(
    meus_concursos: list[dict[str, Any]],
) -> ResultadoColisoes:
    """
    Compara todos os concursos salvos em `meus_concursos` entre si para detectar:
      1. Colisão direta (mesma data ou sobreposição de datas de prova/etapa).
      2. Colisão logística (provas em dias consecutivos sem UF em comum).

    Retorna um dicionário `{concurso_id: mensagem_alerta_ou_None}` pronto para
    atualizar a coluna `meus_concursos.alerta_colisao`.
    """
    alertas_acumulados: dict[str, list[str]] = {}
    conflitos_detalhados: list[dict[str, Any]] = []

    todos_marcos: list[MarcoPresencial] = []
    for item in meus_concursos:
        concurso = item.get("concursos") or item
        cid = str(item.get("concurso_id") or concurso.get("id") or "")
        if cid:
            alertas_acumulados.setdefault(cid, [])
            todos_marcos.extend(extrair_marcos_presenciais(item))

    pares_registrados: set[tuple[str, str, date]] = set()

    for i in range(len(todos_marcos)):
        for j in range(i + 1, len(todos_marcos)):
            m1 = todos_marcos[i]
            m2 = todos_marcos[j]
            if m1.concurso_id == m2.concurso_id:
                continue

            par_ids = tuple(sorted([m1.concurso_id, m2.concurso_id]))

            # 1. Sobreposição direta de datas (mesmo dia ou intervalo sobreposto)
            ha_sobreposicao = (
                m1.data_inicio <= m2.data_fim and m2.data_inicio <= m1.data_fim
            )
            if ha_sobreposicao:
                data_ref = max(m1.data_inicio, m2.data_inicio)
                chave_par = (par_ids[0], par_ids[1], data_ref)
                if chave_par in pares_registrados:
                    continue
                pares_registrados.add(chave_par)

                data_str = formatar_data_br(data_ref)
                msg_m1 = (
                    f"COLISÃO DE DATA ({data_str}): {m1.etapa} coincide com "
                    f"{m2.etapa} de {m2.nome_curto}."
                )
                msg_m2 = (
                    f"COLISÃO DE DATA ({data_str}): {m2.etapa} coincide com "
                    f"{m1.etapa} de {m1.nome_curto}."
                )
                alertas_acumulados[m1.concurso_id].append(msg_m1)
                alertas_acumulados[m2.concurso_id].append(msg_m2)

                conflitos_detalhados.append(
                    {
                        "severidade": "CRITICA",
                        "data": data_ref.isoformat(),
                        "data_formatada": data_str,
                        "concurso_a_id": m1.concurso_id,
                        "concurso_a_nome": m1.nome_curto,
                        "etapa_a": m1.etapa,
                        "concurso_b_id": m2.concurso_id,
                        "concurso_b_nome": m2.nome_curto,
                        "etapa_b": m2.etapa,
                        "descricao": (
                            f"Conflito direto em {data_str}: {m1.nome_curto} ({m1.etapa}) "
                            f"x {m2.nome_curto} ({m2.etapa})."
                        ),
                    }
                )
                continue

            # 2. Provas em dias imediatamente consecutivos (diferença de 1 dia) em UFs distintas
            distancia_dias = min(
                abs((m1.data_inicio - m2.data_fim).days),
                abs((m2.data_inicio - m1.data_fim).days),
            )
            if distancia_dias == 1:
                ambos_no_acre = m1.prova_no_acre and m2.prova_no_acre
                ufs_comuns = (m1.estados & m2.estados) or (
                    "NACIONAL" in m1.estados or "NACIONAL" in m2.estados
                )
                if not ambos_no_acre and not ufs_comuns and m1.estados and m2.estados:
                    data_ref = min(m1.data_inicio, m2.data_inicio)
                    chave_par = (par_ids[0], par_ids[1], data_ref)
                    if chave_par in pares_registrados:
                        continue
                    pares_registrados.add(chave_par)

                    msg_m1 = (
                        f"ALERTA DE DESLOCAMENTO: {m1.etapa} ({formatar_data_br(m1.data_inicio)}) "
                        f"ocorre a 24h de {m2.nome_curto} ({formatar_data_br(m2.data_inicio)}) em estados distintos."
                    )
                    msg_m2 = (
                        f"ALERTA DE DESLOCAMENTO: {m2.etapa} ({formatar_data_br(m2.data_inicio)}) "
                        f"ocorre a 24h de {m1.nome_curto} ({formatar_data_br(m1.data_inicio)}) em estados distintos."
                    )
                    alertas_acumulados[m1.concurso_id].append(msg_m1)
                    alertas_acumulados[m2.concurso_id].append(msg_m2)

                    conflitos_detalhados.append(
                        {
                            "severidade": "LOGISTICA",
                            "data": data_ref.isoformat(),
                            "data_formatada": formatar_data_br(data_ref),
                            "concurso_a_id": m1.concurso_id,
                            "concurso_a_nome": m1.nome_curto,
                            "etapa_a": m1.etapa,
                            "concurso_b_id": m2.concurso_id,
                            "concurso_b_nome": m2.nome_curto,
                            "etapa_b": m2.etapa,
                            "descricao": (
                                f"Conflito de deslocamento (24h entre provas em UFs distintas): "
                                f"{m1.nome_curto} ({formatar_data_br(m1.data_inicio)}) x "
                                f"{m2.nome_curto} ({formatar_data_br(m2.data_inicio)})."
                            ),
                        }
                    )

    alertas_finais: dict[str, Optional[str]] = {
        cid: (" | ".join(msgs) if msgs else None)
        for cid, msgs in alertas_acumulados.items()
    }

    return ResultadoColisoes(
        alertas_por_concurso=alertas_finais,
        conflitos_detalhados=conflitos_detalhados,
    )


def _adicionar_alarme(evento: Event, dias_antes: int, descricao: str) -> None:
    """Adiciona lembrete `VALARM` compatível com Google Calendar e Apple Calendar."""
    alarme = Alarm()
    alarme.add("action", "DISPLAY")
    alarme.add("description", descricao)
    alarme.add("trigger", timedelta(days=-dias_antes))
    evento.add_component(alarme)


def gerar_feed_ics_meus_concursos(
    meus_concursos: list[dict[str, Any]],
    timezone_nome: Optional[str] = None,
) -> bytes:
    """
    Gera o arquivo `.ics` completo (RFC 5545) com todos os marcos dos concursos
    marcados pelo usuário em `meus_concursos`:
      - Início e Fim das Inscrições
      - Prazo de Isenção
      - Data da Prova (com alerta de colisão caso exista)
      - Demais etapas do `cronograma_detalhado`

    Sempre que uma retificação atualiza datas no Supabase, os UIDs determinísticos
    mantêm o mesmo evento no Google Agenda atualizando apenas as datas.
    """
    tz = timezone_nome or os.getenv("APP_TIMEZONE", "America/Rio_Branco")

    cal = Calendar()
    cal.add("prodid", "-//Radar DOU & Gestor de Concursos//PT-BR")
    cal.add("version", "2.0")
    cal.add("calscale", "GREGORIAN")
    cal.add("method", "PUBLISH")
    cal.add("x-wr-calname", "Radar DOU - Meus Concursos")
    cal.add(
        "x-wr-caldesc",
        "Cronograma dinâmico de inscrições, isenções, provas e etapas dos seus concursos monitorados no DOU.",
    )
    cal.add("x-wr-timezone", tz)
    # Sugere atualização periódica para leitores de calendário compatíveis
    cal.add("x-published-ttl", "PT6H")

    agora_utc = datetime.now(timezone.utc)

    for item in meus_concursos:
        concurso = item.get("concursos") or item
        if not concurso:
            continue

        cid = str(item.get("concurso_id") or concurso.get("id") or "")
        orgao = str(concurso.get("orgao") or "Concurso Público")
        sigla = str(concurso.get("sigla") or "").strip()
        rotulo = f"{sigla} - {orgao}" if sigla else orgao
        banca = concurso.get("banca") or "A definir"
        link_edital = concurso.get("link_edital") or "https://pesquisa.in.gov.br/imprensa"
        nivel = item.get("nivel_interesse") or "ACOMPANHANDO"
        notas = item.get("notas_pessoais") or ""
        alerta_colisao = item.get("alerta_colisao")

        atualizado_raw = concurso.get("atualizado_em")
        dt_mod = agora_utc
        if atualizado_raw:
            try:
                dt_mod = datetime.fromisoformat(
                    str(atualizado_raw).replace("Z", "+00:00")
                )
                if dt_mod.tzinfo is None:
                    dt_mod = dt_mod.replace(tzinfo=timezone.utc)
            except ValueError:
                dt_mod = agora_utc

        rodape_descricao = (
            f"Órgão: {orgao}\n"
            f"Banca: {banca}\n"
            f"Meu Status: {nivel}\n"
            f"Edital / Publicação Oficial: {link_edital}"
        )
        if notas:
            rodape_descricao += f"\nNotas Pessoais: {notas}"
        if alerta_colisao:
            rodape_descricao = f"ATENÇÃO — {alerta_colisao}\n\n" + rodape_descricao

        def criar_evento(
            sufixo_uid: str,
            titulo: str,
            dt_ini: date,
            dt_fim: Optional[date] = None,
            detalhe_extra: str = "",
            alarmes_dias: tuple[int, ...] = (),
        ) -> None:
            fim_efetivo = dt_fim if (dt_fim and dt_fim >= dt_ini) else dt_ini
            ev = Event()
            ev.add("uid", f"radardou-{cid}-{sufixo_uid}@radardou.gov.local")
            ev.add("dtstamp", agora_utc)
            ev.add("last-modified", dt_mod)
            ev.add("summary", titulo)
            ev.add("status", "CONFIRMED")
            ev.add("transp", "TRANSPARENT")
            # Em RFC 5545 para eventos de dia inteiro (VALUE=DATE), DTEND é exclusivo (+1 dia)
            ev.add("dtstart", dt_ini)
            ev.add("dtend", fim_efetivo + timedelta(days=1))

            desc = f"{detalhe_extra}\n\n{rodape_descricao}".strip()
            ev.add("description", desc)
            if link_edital:
                ev.add("url", link_edital)
            if concurso.get("prova_no_acre"):
                ev.add("location", "Rio Branco / Acre (AC)")
            elif concurso.get("estados_abrangencia"):
                ev.add("location", ", ".join(concurso["estados_abrangencia"]))

            for dias_ant in alarmes_dias:
                _adicionar_alarme(ev, dias_ant, titulo)

            cal.add_component(ev)

        # 1. Início das Inscrições
        dt_ini_insc = parse_data_segura(concurso.get("data_inicio_inscricao"))
        dt_fim_insc = parse_data_segura(concurso.get("data_fim_inscricao"))
        if dt_ini_insc:
            criar_evento(
                sufixo_uid="inicio-inscricao",
                titulo=f"[Início Inscrições] {sigla or orgao}",
                dt_ini=dt_ini_insc,
                detalhe_extra=f"Abertura do período de inscrições para {rotulo}.",
                alarmes_dias=(1,),
            )

        # 2. Encerramento das Inscrições
        if dt_fim_insc:
            criar_evento(
                sufixo_uid="fim-inscricao",
                titulo=f"[Último Dia Inscrição] {sigla or orgao}",
                dt_ini=dt_fim_insc,
                detalhe_extra=f"Encerramento das inscrições para {rotulo}. Verifique pagamento da GRU/boleto.",
                alarmes_dias=(2, 1),
            )

        # 3. Prazo de Isenção de Taxa
        dt_isencao = parse_data_segura(concurso.get("data_isencao"))
        if dt_isencao:
            criar_evento(
                sufixo_uid="isencao",
                titulo=f"[Isenção de Taxa] {sigla or orgao}",
                dt_ini=dt_isencao,
                detalhe_extra=f"Prazo de solicitação de isenção de taxa de inscrição para {rotulo}.",
                alarmes_dias=(1,),
            )

        # 4. Data Principal da Prova
        dt_prova = parse_data_segura(concurso.get("data_prova"))
        if dt_prova:
            prefixo_prova = "[PROVA - COLISÃO] " if alerta_colisao else "[PROVA] "
            criar_evento(
                sufixo_uid="data-prova-principal",
                titulo=f"{prefixo_prova}{sigla or orgao}",
                dt_ini=dt_prova,
                detalhe_extra=f"Aplicação da prova do concurso {rotulo}.",
                alarmes_dias=(7, 2, 1),
            )

        # 5. Etapas adicionais do cronograma_detalhado
        datas_principais = {
            d for d in (dt_ini_insc, dt_fim_insc, dt_isencao, dt_prova) if d is not None
        }
        cronograma = concurso.get("cronograma_detalhado") or []
        if isinstance(cronograma, list):
            for marco in cronograma:
                if not isinstance(marco, dict):
                    continue
                nome_evento = str(marco.get("evento") or "").strip()
                dt_m_ini = parse_data_segura(marco.get("data_inicio"))
                if not nome_evento or not dt_m_ini:
                    continue
                dt_m_fim = parse_data_segura(marco.get("data_fim")) or dt_m_ini
                if dt_m_fim < dt_m_ini:
                    dt_m_fim = dt_m_ini

                # Evita duplicar os 4 marcos canônicos já emitidos acima
                if dt_m_ini == dt_m_fim and dt_m_ini in datas_principais:
                    nome_low = nome_evento.lower()
                    if any(
                        p in nome_low
                        for p in (
                            "prova objetiva",
                            "provas objetivas",
                            "início das inscri",
                            "fim das inscri",
                            "encerramento das inscri",
                            "último dia de inscri",
                            "isenção",
                            "isencao",
                        )
                    ):
                        continue

                # Janelas longas (> 5 dias, ex: 60 dias de inscrição) viram marcos pontuais de início/fim
                if (dt_m_fim - dt_m_ini).days > 5:
                    if dt_m_ini not in datas_principais:
                        criar_evento(
                            sufixo_uid=f"etapa-ini-{slug_uid(nome_evento)}-{dt_m_ini.isoformat()}",
                            titulo=f"[{sigla or orgao}] Início: {nome_evento}",
                            dt_ini=dt_m_ini,
                            dt_fim=dt_m_ini,
                            detalhe_extra=str(marco.get("descricao") or nome_evento),
                            alarmes_dias=(1,),
                        )
                    if dt_m_fim not in datas_principais:
                        criar_evento(
                            sufixo_uid=f"etapa-fim-{slug_uid(nome_evento)}-{dt_m_fim.isoformat()}",
                            titulo=f"[{sigla or orgao}] Prazo Final: {nome_evento}",
                            dt_ini=dt_m_fim,
                            dt_fim=dt_m_fim,
                            detalhe_extra=str(marco.get("descricao") or nome_evento),
                            alarmes_dias=(2, 1),
                        )
                    continue

                uid_marco = f"etapa-{slug_uid(nome_evento)}-{dt_m_ini.isoformat()}"
                criar_evento(
                    sufixo_uid=uid_marco,
                    titulo=f"[{sigla or orgao}] {nome_evento}",
                    dt_ini=dt_m_ini,
                    dt_fim=dt_m_fim,
                    detalhe_extra=str(marco.get("descricao") or nome_evento),
                    alarmes_dias=(1,),
                )

    return cal.to_ical()


def construir_url_assinatura_google_1clique(ics_url: str) -> str:
    """
    Gera link oficial de 1 clique (`calendar.google.com/calendar/r?cid=webcal://...`)
    que abre diretamente o diálogo 'Adicionar agenda' dentro do Google Agenda.
    """
    import urllib.parse

    webcal_url = re.sub(r"^https?://", "webcal://", ics_url.strip())
    return "https://calendar.google.com/calendar/r?cid=" + urllib.parse.quote(webcal_url, safe="")


def gerar_link_google_calendar_evento(
    titulo: str,
    dt_inicio: date,
    dt_fim: Optional[date] = None,
    descricao: str = "",
    local: str = "",
) -> str:
    """
    Gera link oficial direto (`calendar.google.com/calendar/render?action=TEMPLATE`)
    para adicionar uma etapa ao Google Agenda em 1 clique, sem depender de OAuth.
    """
    import urllib.parse

    fim_efetivo = dt_fim if (dt_fim and dt_fim >= dt_inicio) else dt_inicio
    datas_param = (
        f"{dt_inicio.strftime('%Y%m%d')}/"
        f"{(fim_efetivo + timedelta(days=1)).strftime('%Y%m%d')}"
    )
    params = {
        "action": "TEMPLATE",
        "text": titulo,
        "dates": datas_param,
        "details": descricao.strip(),
    }
    if local:
        params["location"] = local
    return "https://calendar.google.com/calendar/render?" + urllib.parse.urlencode(params)


def enriquecer_cronograma_para_agenda(concurso: dict[str, Any]) -> list[dict[str, Any]]:
    """
    Devolve a lista completa de etapas de um concurso enriquecida com links
    diretos de 1 clique para o Google Agenda (`google_calendar_url`).
    """
    sigla = str(concurso.get("sigla") or "").strip()
    orgao = str(concurso.get("orgao") or "Concurso")
    prefixo = sigla or orgao
    local = (
        "Rio Branco / Acre (AC)"
        if concurso.get("prova_no_acre")
        else ", ".join(concurso.get("estados_abrangencia") or [])
    )
    link_edital = concurso.get("link_edital") or ""

    bruto = list(concurso.get("cronograma_detalhado") or [])
    saida: list[dict[str, Any]] = []

    for item in bruto:
        if not isinstance(item, dict) or not item.get("evento"):
            continue
        copia = dict(item)
        d1 = parse_data_segura(copia.get("data_inicio"))
        d2 = parse_data_segura(copia.get("data_fim")) or d1
        if d1:
            d_fim = d2 if (d2 and d2 >= d1) else d1
            # Para janelas longas (> 5 dias), agenda o marco do prazo final no link de 1 clique
            if (d_fim - d1).days > 5:
                d_agendar_ini = d_fim
                d_agendar_fim = d_fim
                titulo_gcal = f"[{prefixo}] Prazo Final: {copia['evento']}"
            else:
                d_agendar_ini = d1
                d_agendar_fim = d_fim
                titulo_gcal = f"[{prefixo}] {copia['evento']}"

            desc = (
                f"{copia.get('descricao') or ''}\n"
                f"Órgão: {orgao}\n"
                f"Banca: {concurso.get('banca') or 'A definir'}\n"
                f"Edital: {link_edital}"
            ).strip()
            copia["google_calendar_url"] = gerar_link_google_calendar_evento(
                titulo=titulo_gcal,
                dt_inicio=d_agendar_ini,
                dt_fim=d_agendar_fim,
                descricao=desc,
                local=local,
            )
        else:
            copia["google_calendar_url"] = None
        saida.append(copia)

    return saida


def gerar_ics_concurso_individual(
    concurso: dict[str, Any],
    nivel_interesse: str = "ESTUDANDO",
    alerta_colisao: Optional[str] = None,
) -> bytes:
    """Gera um arquivo `.ics` completo contendo todas as etapas verificadas de um único concurso."""
    envelope = [
        {
            "concurso_id": concurso.get("id"),
            "nivel_interesse": nivel_interesse,
            "alerta_colisao": alerta_colisao,
            "concursos": concurso,
        }
    ]
    return gerar_feed_ics_meus_concursos(envelope)
