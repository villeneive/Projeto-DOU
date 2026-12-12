"""
Coletor de Concursos Já Abertos e Em Andamento (Nacional, Região Norte e Acre).

Complementa a leitura diária do DOU garantindo que editais publicados em semanas
anteriores — e que continuam com inscrições abertas ou etapas em andamento —
apareçam no sistema com dados reais, salários, vagas e cronograma completo.
"""

from __future__ import annotations

import logging
import re
from datetime import date
from typing import Any, Optional

import httpx
from bs4 import BeautifulSoup

from worker.dou_collector import DEFAULT_HEADERS, detectar_indicio_geografico_acre

logger = logging.getLogger(__name__)

FONTES_CONCURSOS_ATIVOS = (
    ("NACIONAL", "https://www.pciconcursos.com.br/concursos/nacional/"),
    ("NORTE", "https://www.pciconcursos.com.br/concursos/norte/"),
)

FONTES_CONCURSOS_PREVISTOS = (
    ("AC", "https://www.acheconcursos.com.br/concursos-acre"),
    ("NACIONAL", "https://www.acheconcursos.com.br/concursos-previstos"),
)

SIGLAS_PADRONIZADAS = {
    "PCAC": "PC-AC",
    "TJAC": "TJ-AC",
    "MPAC": "MP-AC",
    "TCEAC": "TCE-AC",
    "TREAC": "TRE-AC",
    "DPEAC": "DPE-AC",
    "CRMAC": "CRM-AC",
    "CGEAC": "CGE-AC",
    "PMAC": "PM-AC",
}

MESES_PT = {
    "janeiro": 1,
    "fevereiro": 2,
    "marco": 3,
    "março": 3,
    "abril": 4,
    "maio": 5,
    "junho": 6,
    "julho": 7,
    "agosto": 8,
    "setembro": 9,
    "outubro": 10,
    "novembro": 11,
    "dezembro": 12,
}

BANCAS_CONHECIDAS = (
    "Cebraspe",
    "FGV",
    "Fundação Getulio Vargas",
    "FCC",
    "Fundação Carlos Chagas",
    "Cesgranrio",
    "IDECAN",
    "IDIB",
    "IBFC",
    "Instituto Avalia",
    "Instituto AOCP",
    "Vunesp",
    "Quadrix",
    "IADES",
    "Consulplan",
    "FADESP",
    " FGV ",
)


def _padronizar_sigla(sigla: Optional[str]) -> Optional[str]:
    if not sigla:
        return None
    limpa = sigla.strip().upper()
    compacta = re.sub(r"[^A-Z0-9]", "", limpa)
    return SIGLAS_PADRONIZADAS.get(compacta, limpa)


def _converter_data_extenso_ou_br(texto: str) -> Optional[str]:
    """Converte '24 de janeiro de 2027' ou '14/12/2026' para ISO 'YYYY-MM-DD'."""
    if not texto:
        return None

    m_br = re.search(r"\b(\d{1,2})/(\d{1,2})/(\d{4})\b", texto)
    if m_br:
        try:
            return date(
                int(m_br.group(3)), int(m_br.group(2)), int(m_br.group(1))
            ).isoformat()
        except ValueError:
            pass

    m_ext = re.search(
        r"\b(\d{1,2})\s+de\s+([a-zç]+)\s+de\s+(\d{4})\b",
        texto.lower(),
    )
    if m_ext:
        mes = MESES_PT.get(m_ext.group(2))
        if mes:
            try:
                return date(
                    int(m_ext.group(3)), mes, int(m_ext.group(1))
                ).isoformat()
            except ValueError:
                pass
    return None


def _parse_moeda_br(texto: str) -> Optional[float]:
    m = re.search(r"R\$\s*([\d\.]+,\d{2})", texto)
    if not m:
        return None
    try:
        return float(m.group(1).replace(".", "").replace(",", "."))
    except ValueError:
        return None


def extrair_cronograma_do_texto(
    texto_artigo: str,
    dt_ini_insc: Optional[str],
    dt_fim_insc: Optional[str],
    dt_isencao: Optional[str],
    dt_prova: Optional[str],
) -> list[dict[str, Optional[str]]]:
    """Constrói o cronograma completo a partir das datas reais identificadas no edital/notícia."""
    etapas: list[dict[str, Optional[str]]] = []

    if dt_ini_insc or dt_fim_insc:
        etapas.append(
            {
                "evento": "Período de Inscrições",
                "data_inicio": dt_ini_insc or dt_fim_insc,
                "data_fim": dt_fim_insc or dt_ini_insc,
                "descricao": "Inscrições abertas exclusivamente pela internet no portal da banca/órgão.",
            }
        )

    if dt_isencao:
        etapas.append(
            {
                "evento": "Solicitação de Isenção de Taxa",
                "data_inicio": dt_isencao,
                "data_fim": dt_isencao,
                "descricao": "Prazo regulamentar para requerimento de isenção (CadÚnico / doadores).",
            }
        )

    # Busca data limite de pagamento de taxa no texto
    m_pag = re.search(
        r"paga(?:mento)?\s+at[ée]\s+(\d{1,2}\s+de\s+[a-zç]+\s+de\s+\d{4}|\d{1,2}/\d{1,2}/\d{4})",
        texto_artigo,
        re.IGNORECASE,
    )
    dt_pag = _converter_data_extenso_ou_br(m_pag.group(1)) if m_pag else None
    if dt_pag:
        etapas.append(
            {
                "evento": "Vencimento da Taxa de Inscrição",
                "data_inicio": dt_pag,
                "data_fim": dt_pag,
                "descricao": "Último dia para quitação da GRU/boleto bancário.",
            }
        )

    if dt_prova:
        tem_discursiva = bool(re.search(r"\bdiscursiva", texto_artigo, re.IGNORECASE))
        titulo_prova = (
            "Aplicação das Provas Objetiva e Discursiva"
            if tem_discursiva
            else "Aplicação da Prova Objetiva"
        )
        etapas.append(
            {
                "evento": titulo_prova,
                "data_inicio": dt_prova,
                "data_fim": dt_prova,
                "descricao": "Etapa presencial eliminatória e classificatória.",
            }
        )

    # Etapas subsequentes previstas no texto do certame (TAF, Títulos, Oral, Heteroidentificação)
    etapas_extras = [
        (r"\bprova\s+de\s+t[íi]tulos\b", "Avaliação de Títulos", "Convocação após resultado da prova objetiva/discursiva."),
        (r"\baptid[ãa]o\s+f[íi]sica|\btaf\b", "Teste de Aptidão Física (TAF)", "Exame físico para candidatos habilitados nas provas escritas."),
        (r"\bpsicot[ée]cnico|avalia[çc][ãa]o\s+psicol[óo]gica", "Avaliação Psicológica / Psicotécnico", "Etapa eliminatória conforme cronograma oficial da banca."),
        (r"\bprova\s+oral\b", "Prova Oral", "Exame oral para cargos específicos previstos no edital."),
        (r"\bheteroidentifica[çc][ãa]o|autodeclara[çc][ãa]o", "Procedimento de Heteroidentificação e Perícia PcD", "Verificação das vagas reservadas."),
    ]
    for padrao, nome_etapa, desc_etapa in etapas_extras:
        if re.search(padrao, texto_artigo, re.IGNORECASE):
            etapas.append(
                {
                    "evento": nome_etapa,
                    "data_inicio": None,
                    "data_fim": None,
                    "descricao": desc_etapa,
                }
            )

    etapas.sort(key=lambda e: str(e.get("data_inicio") or "9999-12-31"))
    return etapas


class OpenConcursosCollector:
    """Coleta editais reais atualmente abertos e em andamento no Brasil, Região Norte e Acre."""

    def __init__(self, timeout: float = 20.0, limite_por_fonte: int = 12) -> None:
        self.timeout = timeout
        self.limite_por_fonte = limite_por_fonte

    def coletar_concursos_abertos_e_em_andamento(
        self,
        data_referencia: Optional[date] = None,
    ) -> list[dict[str, Any]]:
        hoje = data_referencia or date.today()
        coletados: list[dict[str, Any]] = []
        urls_vistas: set[str] = set()

        with httpx.Client(
            headers=DEFAULT_HEADERS,
            timeout=self.timeout,
            follow_redirects=True,
        ) as client:
            for escopo, url_lista in FONTES_CONCURSOS_ATIVOS:
                try:
                    resp = client.get(url_lista)
                    if resp.status_code != 200:
                        continue
                except httpx.HTTPError as exc:
                    logger.warning("Erro ao consultar fonte ativa %s: %s", url_lista, exc)
                    continue

                soup = BeautifulSoup(resp.text, "html.parser")
                cards = soup.select("div.ca")

                # Prioriza sempre itens do Acre (AC) primeiro na Região Norte
                if escopo == "NORTE":
                    cards.sort(
                        key=lambda d: (
                            0
                            if (
                                (d.select_one("div.cc") and d.select_one("div.cc").get_text(strip=True) == "AC")
                                or "acre" in d.get_text(" ", strip=True).lower()
                            )
                            else 1
                        )
                    )

                contador_fonte = 0
                for card in cards:
                    if contador_fonte >= self.limite_por_fonte:
                        break
                    link_tag = card.find("a", href=True)
                    if not link_tag:
                        continue
                    url_noticia = str(link_tag["href"]).strip()
                    if url_noticia in urls_vistas:
                        continue
                    urls_vistas.add(url_noticia)

                    registro = self._extrair_concurso_de_card(
                        client, card, url_noticia, escopo, hoje
                    )
                    if registro:
                        coletados.append(registro)
                        contador_fonte += 1

        logger.info(
            "Coleta de concursos ativos finalizada: %d certames reais abertos/em andamento.",
            len(coletados),
        )
        return coletados

    def _extrair_concurso_de_card(
        self,
        client: httpx.Client,
        card: Any,
        url_noticia: str,
        escopo: str,
        hoje: date,
    ) -> Optional[dict[str, Any]]:
        link_tag = card.find("a")
        titulo_card = link_tag.get_text(" ", strip=True) if link_tag else ""
        if not titulo_card:
            return None

        # Separa sigla e nome do órgão quando no formato "PCAC - Polícia Civil..."
        sigla: Optional[str] = None
        orgao = titulo_card
        if " - " in titulo_card:
            partes = titulo_card.split(" - ", 1)
            if len(partes[0].strip()) <= 14:
                sigla = _padronizar_sigla(partes[0])
                orgao = partes[1].strip()

        uf_raw = (
            card.select_one("div.cc").get_text(" ", strip=True).upper()
            if card.select_one("div.cc")
            else ""
        )
        bloco_cd = (
            card.select_one("div.cd").get_text(" | ", strip=True)
            if card.select_one("div.cd")
            else ""
        )
        bloco_ce = (
            card.select_one("div.ce").get_text(" ", strip=True)
            if card.select_one("div.ce")
            else ""
        )

        m_vagas = re.search(r"(\d[\d\.]*)\s*vagas?", bloco_cd, re.IGNORECASE)
        vagas = int(m_vagas.group(1).replace(".", "")) if m_vagas else None
        salario_max = _parse_moeda_br(bloco_cd)

        partes_cd = [p.strip() for p in bloco_cd.split("|") if p.strip()]
        escolaridade = partes_cd[-1] if len(partes_cd) >= 2 else None
        cargos_card = [partes_cd[1]] if len(partes_cd) >= 3 else []

        dt_fim_insc = _converter_data_extenso_ou_br(bloco_ce)

        # Baixa o texto completo da notícia para extrair banca, início, isenção, prova e cronograma
        texto_artigo = ""
        try:
            r_art = client.get(url_noticia)
            if r_art.status_code == 200:
                s_art = BeautifulSoup(r_art.text, "html.parser")
                el = s_art.select_one("#noticia") or s_art.select_one("article")
                if el:
                    texto_artigo = el.get_text("\n", strip=True)
        except httpx.HTTPError:
            texto_artigo = ""

        banca: Optional[str] = None
        for b_nome in BANCAS_CONHECIDAS:
            if re.search(rf"\b{re.escape(b_nome.strip())}\b", texto_artigo, re.IGNORECASE):
                banca = b_nome.strip()
                break

        # Salário mínimo quando o texto informa "varia de R$ X a R$ Y"
        salario_min = salario_max
        m_faixa = re.search(
            r"(?:varia|vai)\s+de\s+R\$\s*([\d\.]+,\d{2})\s+a\s+R\$\s*([\d\.]+,\d{2})",
            texto_artigo,
            re.IGNORECASE,
        )
        if m_faixa:
            try:
                salario_min = float(m_faixa.group(1).replace(".", "").replace(",", "."))
                salario_max = float(m_faixa.group(2).replace(".", "").replace(",", "."))
            except ValueError:
                pass

        # Datas detalhadas de início de inscrição, isenção e prova objetiva
        dt_ini_insc: Optional[str] = None
        m_insc = re.search(
            r"inscri[çc][õo]es[^\.]{0,90}?de\s+(\d{1,2}\s+de\s+[a-zç]+\s+de\s+\d{4}|\d{1,2}/\d{1,2}/\d{4})\s+a\s+(\d{1,2}\s+de\s+[a-zç]+\s+de\s+\d{4}|\d{1,2}/\d{1,2}/\d{4})",
            texto_artigo,
            re.IGNORECASE,
        )
        if m_insc:
            dt_ini_insc = _converter_data_extenso_ou_br(m_insc.group(1))
            dt_fim_insc = _converter_data_extenso_ou_br(m_insc.group(2)) or dt_fim_insc

        dt_isencao: Optional[str] = None
        m_isen = re.search(
            r"isen[çc][ãa]o[^\.]{0,90}?(?:de|em)\s+(\d{1,2}\s+de\s+[a-zç]+\s+de\s+\d{4}|\d{1,2}\s+a\s+\d{1,2}\s+de\s+[a-zç]+\s+de\s+\d{4}|\d{1,2}/\d{1,2}/\d{4})",
            texto_artigo,
            re.IGNORECASE,
        )
        if m_isen:
            trecho_isen = m_isen.group(1)
            m_isen_duplo = re.match(r"(\d{1,2})\s+a\s+(\d{1,2}\s+de\s+[a-zç]+\s+de\s+\d{4})", trecho_isen, re.IGNORECASE)
            if m_isen_duplo:
                dt_isencao = _converter_data_extenso_ou_br(m_isen_duplo.group(2))
            else:
                dt_isencao = _converter_data_extenso_ou_br(trecho_isen)

        dt_prova: Optional[str] = None
        m_prova = re.search(
            r"provas?[^\.]{0,110}?(?:previstas?\s+para|em|dia)\s+(\d{1,2}\s+de\s+[a-zç]+\s+de\s+\d{4}|\d{1,2}/\d{1,2}/\d{4})",
            texto_artigo,
            re.IGNORECASE,
        )
        if m_prova:
            dt_prova = _converter_data_extenso_ou_br(m_prova.group(1))

        # Determina se ainda está com inscrições abertas ou já em andamento (pós-inscrição aguardando prova)
        status = "INSCRICOES_ABERTAS"
        if dt_fim_insc and dt_fim_insc < hoje.isoformat():
            status = "EM_ANDAMENTO"

        ufs: list[str] = []
        if uf_raw and len(uf_raw) == 2:
            ufs.append(uf_raw)
        elif escopo == "NACIONAL":
            ufs.append("NACIONAL")

        bloco_geo = f"{orgao} {sigla or ''} {uf_raw} {texto_artigo[:2500]}"
        tem_vaga_ac = uf_raw == "AC" or bool(
            re.search(r"\b(acre|rio\s+branco|cruzeiro\s+do\s+sul|pcac|ufac|ifac)\b", bloco_geo, re.IGNORECASE)
        )
        prova_no_ac = tem_vaga_ac or bool(
            escopo == "NACIONAL"
            and detectar_indicio_geografico_acre(texto_artigo)
        )
        if tem_vaga_ac and "AC" not in ufs:
            ufs.append("AC")

        cronograma = extrair_cronograma_do_texto(
            texto_artigo=texto_artigo,
            dt_ini_insc=dt_ini_insc,
            dt_fim_insc=dt_fim_insc,
            dt_isencao=dt_isencao,
            dt_prova=dt_prova,
        )

        resumo = (
            f"{orgao} ({sigla or escopo}): {vagas or 'várias'} vagas"
            + (f", remuneração até R$ {salario_max:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".") if salario_max else "")
            + (f", inscrições até {dt_fim_insc}" if dt_fim_insc else "")
            + (f", prova prevista para {dt_prova}." if dt_prova else ".")
        )

        return {
            "orgao": orgao,
            "sigla": sigla,
            "banca": banca,
            "status": status,
            "tipo_movimentacao": "NOVO_EDITAL",
            "tem_vaga_acre": tem_vaga_ac,
            "prova_no_acre": prova_no_ac,
            "estados_abrangencia": sorted(set(ufs)),
            "vagas_totais": vagas or 0,
            "salario_min": salario_min,
            "salario_max": salario_max,
            "escolaridade": escolaridade,
            "data_inicio_inscricao": dt_ini_insc,
            "data_fim_inscricao": dt_fim_insc,
            "data_isencao": dt_isencao,
            "data_prova": dt_prova,
            "link_edital": url_noticia,
            "cronograma_detalhado": cronograma,
            "dados_completos": {
                "cargos_destaque": cargos_card,
                "fonte_coleta": "PORTAL_CONCURSOS_ATIVOS",
                "ultimo_resumo_ia": resumo,
            },
            "resumo_ia": resumo,
        }

    def coletar_concursos_previstos(
        self,
        data_referencia: Optional[date] = None,
        limite_por_fonte: int = 8,
    ) -> list[dict[str, Any]]:
        """Coleta concursos previstos, autorizados, com comissão formada ou banca definida."""
        hoje = data_referencia or date.today()
        previstos: list[dict[str, Any]] = []
        urls_vistas: set[str] = set()

        regex_previsto = re.compile(
            r"\b(comiss[ãa]o|banca|autorizad[oa]|previst[oa]|edital\s+(?:em\s+breve|pode\s+sair|iminente)|contratad[oa]|pode\s+abrir)\b",
            re.IGNORECASE,
        )

        with httpx.Client(
            headers=DEFAULT_HEADERS,
            timeout=self.timeout,
            follow_redirects=True,
        ) as client:
            for escopo_uf, url_fonte in FONTES_CONCURSOS_PREVISTOS:
                try:
                    resp = client.get(url_fonte)
                    if resp.status_code != 200:
                        continue
                except httpx.HTTPError as exc:
                    logger.warning("Erro ao consultar previstos %s: %s", url_fonte, exc)
                    continue

                soup = BeautifulSoup(resp.text, "html.parser")
                cont = 0
                for a in soup.select("main a[href*='/noticias/concurso-'], article a[href*='/noticias/concurso-'], li a[href*='/noticias/concurso-'], h2 a[href*='/noticias/concurso-'], h3 a[href*='/noticias/concurso-']"):
                    if cont >= limite_por_fonte:
                        break
                    manchete = a.get_text(" ", strip=True)
                    href = str(a.get("href") or "").strip()
                    if not manchete or len(manchete) < 18 or not regex_previsto.search(manchete):
                        continue
                    if href.startswith("/"):
                        href = "https://www.acheconcursos.com.br" + href
                    if href in urls_vistas:
                        continue
                    urls_vistas.add(href)

                    # Verifica a data real da notícia antes de aceitar como PREVISTO (descarta notícias velhas pré-edital > 30 dias)
                    try:
                        r_art = client.get(href)
                        if r_art.status_code == 200:
                            s_art = BeautifulSoup(r_art.text, "html.parser")
                            corpo = (s_art.select_one("article") or s_art.select_one("main") or s_art).get_text(" ", strip=True)[:1800]
                            m_dt_pub = re.search(r"\b(\d{2})/(\d{2})/(\d{4})\s+\d{2}:\d{2}\b", corpo)
                            if m_dt_pub:
                                dt_pub = date(int(m_dt_pub.group(3)), int(m_dt_pub.group(2)), int(m_dt_pub.group(1)))
                                if (hoje - dt_pub).days > 30:
                                    continue
                            if re.search(r"\b(edital\s+publicado|saiu\s+o\s+edital|inscri[çc][õo]es\s+abertas|gabarito\s+preliminar)\b", corpo, re.IGNORECASE):
                                continue
                    except httpx.HTTPError:
                        continue

                    item_prev = self._extrair_previsto_de_manchete(
                        manchete=manchete,
                        url_noticia=href,
                        escopo_uf=escopo_uf,
                        hoje=hoje,
                    )
                    if item_prev:
                        previstos.append(item_prev)
                        cont += 1

        logger.info("Coleta de previstos finalizada: %d concursos previstos/autorizados.", len(previstos))
        return previstos

    def _extrair_previsto_de_manchete(
        self,
        manchete: str,
        url_noticia: str,
        escopo_uf: str,
        hoje: date,
    ) -> Optional[dict[str, Any]]:
        limpa = re.sub(r"^Concursos?:\s*", "", manchete, flags=re.IGNORECASE).strip()
        if "," in limpa and "abrem inscrições" in limpa.lower():
            return None

        m_org = re.match(
            r"^(?:Concurso\s+(?:da|do|de)?\s*)?([A-ZÀ-Ú0-9][A-Za-zÀ-ú0-9\-\s/\(\)]{2,65}?)(?:\s+202[678]|\s*[:—\-]\s*|\s+(?:forma|tem|define|terá|pode|é\s+contratad|autoriza))",
            manchete,
            re.IGNORECASE,
        )
        nome_bruto = (m_org.group(1) if m_org else limpa.split(":")[0]).strip(" -:")
        if len(nome_bruto) < 3:
            return None

        m_sigla = re.search(r"\b([A-Z]{2,8}(?:-[A-Z]{2})?)\b", nome_bruto)
        sigla = _padronizar_sigla(m_sigla.group(1)) if m_sigla else None

        banca: Optional[str] = None
        for b_nome in BANCAS_CONHECIDAS:
            if re.search(rf"\b{re.escape(b_nome.strip())}\b", manchete, re.IGNORECASE):
                banca = f"{b_nome.strip()} (Definida)"
                break

        eh_autorizado = bool(re.search(r"\b(autorizad[oa]|banca|contratad[oa])\b", manchete, re.IGNORECASE))
        status = "AUTORIZADO" if eh_autorizado else "PREVISTO"
        tipo_mov = "AUTORIZACAO" if eh_autorizado else "COMISSAO_FORMADA"

        if banca:
            fase = f"Banca Definida: {banca.replace(' (Definida)', '')}"
        elif "comissão" in manchete.lower() or "comissao" in manchete.lower():
            fase = "Comissão Organizadora Formada"
        elif eh_autorizado:
            fase = "Concurso Autorizado"
        else:
            fase = "Edital Previsto"

        m_vagas = re.search(r"(\d[\d\.]*)\s*vagas?", manchete, re.IGNORECASE)
        vagas = int(m_vagas.group(1).replace(".", "")) if m_vagas else 0
        salario = _parse_moeda_br(manchete)
        if not salario:
            m_mil = re.search(r"R\$\s*(\d+(?:,\d+)?)\s*mil", manchete, re.IGNORECASE)
            if m_mil:
                salario = float(m_mil.group(1).replace(",", ".")) * 1000.0

        tem_ac = escopo_uf == "AC" or detectar_indicio_geografico_acre(manchete)
        ufs = ["AC"] if tem_ac else (["NACIONAL"] if escopo_uf == "NACIONAL" else [])
        m_uf = re.search(r"[-/\s](AC|AL|AM|AP|BA|CE|DF|ES|GO|MA|MG|MS|MT|PA|PB|PE|PI|PR|RJ|RN|RO|RR|RS|SC|SE|SP|TO)\b", nome_bruto)
        if m_uf and m_uf.group(1) not in ufs:
            ufs = [m_uf.group(1)]

        return {
            "orgao": nome_bruto,
            "sigla": sigla,
            "banca": banca or f"Em definição ({fase})",
            "status": status,
            "tipo_movimentacao": tipo_mov,
            "tem_vaga_acre": tem_ac,
            "prova_no_acre": tem_ac,
            "estados_abrangencia": ufs,
            "vagas_totais": vagas,
            "salario_min": salario,
            "salario_max": salario,
            "escolaridade": "Nível Médio / Superior",
            "data_inicio_inscricao": None,
            "data_fim_inscricao": None,
            "data_isencao": None,
            "data_prova": None,
            "link_edital": url_noticia,
            "cronograma_detalhado": [
                {
                    "evento": fase,
                    "data_inicio": hoje.isoformat(),
                    "data_fim": hoje.isoformat(),
                    "descricao": manchete,
                }
            ],
            "dados_completos": {
                "fase_atual": fase,
                "fonte_coleta": "PORTAL_CONCURSOS_PREVISTOS",
                "ultimo_tipo_movimentacao": tipo_mov,
                "ultimo_resumo_ia": manchete,
            },
            "resumo_ia": manchete,
        }

