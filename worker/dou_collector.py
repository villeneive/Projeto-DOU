"""
Coletor Oficial do Diário Oficial da União (DOU - Seções 1, 2 e 3) e Pré-Filtro Regex.

Regras de Arquitetura e Economia:
1. ZERO upload de PDFs no Supabase Storage: salva apenas links diretos oficiais do
   portal da Imprensa Nacional (`in.gov.br`).
2. Leitura de PDF via PyMuPDF (`fitz`) ocorre estritamente em memória RAM (`BytesIO`),
   descartando os bytes imediatamente após extrair o texto relevante.
3. Pré-filtragem rigorosa via Regex antes de acionar o Gemini 2.5 Flash para reduzir
   consumo de tokens em mais de 95%.
"""

from __future__ import annotations

import json
import logging
import os
import re
from dataclasses import dataclass, field
from datetime import date
from typing import Any, Optional

try:
    import pymupdf as fitz  # PyMuPDF moderno sem warning de depreciação
except ImportError:  # pragma: no cover
    import fitz  # type: ignore[no-redef]
import httpx
from bs4 import BeautifulSoup
from dotenv import load_dotenv

load_dotenv()

logger = logging.getLogger(__name__)

IN_BASE_URL = "https://www.in.gov.br"
LEITURA_JORNAL_URL = f"{IN_BASE_URL}/leiturajornal"
MATERIA_WEB_URL = f"{IN_BASE_URL}/web/dou/-/"
PDF_VIEWER_OFICIAL_URL = "https://pesquisa.in.gov.br/imprensa/jsp/visualiza/index.jsp"

DEFAULT_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "pt-BR,pt;q=0.9,en-US;q=0.7,en;q=0.6",
}

# Seções oficiais do DOU: Ordinárias (do1, do2, do3) e Extras (do1e, do2e, do3e)
SECOES_ORDINARIAS = ("do1", "do2", "do3")
SECOES_EXTRAS = ("do1e", "do2e", "do3e")

# =============================================================================
# EXPRESSÕES REGULARES DE PRÉ-FILTRAGEM (ECONOMIA DE TOKENS ANTES DA IA)
# =============================================================================

REGEX_POSITIVO_CONCURSO = re.compile(
    r"("
    r"\bconcursos?\s+p[úu]blicos?\b|"
    r"\bprocessos?\s+seletivos?(?:\s+simplificados?|\s+p[úu]blicos?)?\b|"
    r"\bedital\s+de\s+(?:abertura|retifica[çc][ãa]o|homologa[çc][ãa]o|resultado|convoca[çc][ãa]o)\b|"
    r"\bretifica[çc][ãa]o\s+d[eo]\s+edital\b|"
    r"\bcomiss[ãa]o\s+(?:organizadora|examinadora|de\s+concurso|especial\s+de\s+concurso)\b|"
    r"\bautoriza(?:r|[çc][ãa]o)?\s+(?:a\s+)?realiza[çc][ãa]o\s+de\s+concurso\b|"
    r"\bprovimento\s+de\s+(?:\d+[\.\d]*\s+)?cargos?\s+efetivos?\b|"
    r"\bhomologa(?:r|[çc][ãa]o)\s+(?:o\s+)?resultado\s+final\b|"
    r"\b(?:dispensa\s+de\s+licita[çc][ãa]o|extrato\s+de\s+contrato).{0,220}?"
    r"(?:concurso\s+p[úu]blico|banca\s+organizadora|cebraspe|cesgranrio|fgv|fundação\s+getulio\s+vargas|"
    r"fcc|fundação\s+carlos\s+chagas|vunesp|ibfc|idecan|iades|quadrix|instituto\s+aocp|consulplan)\b"
    r")",
    re.IGNORECASE | re.DOTALL,
)

# Ruídos frequentes no DOU que não representam certames públicos de ingresso
REGEX_RUIDO_DESCARTAR = re.compile(
    r"("
    r"\bconcurso\s+de\s+(?:progn[óo]sticos|monografias|redação|fotografia|arte|frases|remo[çc][ãa]o)\b|"
    r"\bprocesso\s+seletivo\s+interno\s+para\s+fun[çc][ãa]o\s+gratificada\b|"
    r"\bprogress[ãa]o\s+funcional\b|"
    r"\bpromo[çc][ãa]o\s+na\s+carreira\b|"
    r"\blicen[çc]a\s+para\s+capacita[çc][ãa]o\b|"
    r"\bconceder\s+aposentadoria\b|"
    r"\bconceder\s+pens[ãa]o\b"
    r")",
    re.IGNORECASE,
)

# Detector prévio de relevância geográfica para o Acre e Região Norte
REGEX_INDICIO_ACRE = re.compile(
    r"("
    r"\bacre\b|"
    r"\brio\s+branco\b|"
    r"\bcruzeiro\s+do\s+sul\b|"
    r"\bsena\s+madureira\b|"
    r"\btarauac[áa]\b|"
    r"\bfeij[óo]\b|"
    r"\bbrasil[ée]ia\b|"
    r"\bepitaciol[âa]ndia\b|"
    r"\bxapuri\b|"
    r"\bufac\b|\bifac\b|\btj[-\s]?ac\b|\bmp[-\s]?ac\b|\btce[-\s]?ac\b|\btre[-\s]?ac\b|"
    r"(?:[/,\s\-\(])AC(?:[/,\s\-\)\.])|"
    r"\bregi[ãa]o\s+norte\b|"
    r"\btodas\s+as\s+capitais\b|"
    r"\b27\s+unidades\s+da\s+federa[çc][ãa]o\b|"
    r"\b[âa]mbito\s+nacional\b"
    r")",
    re.IGNORECASE,
)


@dataclass
class MateriaDOU:
    """Representa uma publicação do DOU aprovada pelo pré-filtro Regex."""

    secao: str
    edicao_extra: bool
    orgao_hierarquia: str
    tipo_ato: str
    titulo: str
    url_materia: str
    url_pdf_pagina: Optional[str]
    texto_limpo: str
    indicio_acre: bool = False


@dataclass
class ColetaDiariaDOU:
    """Pacote consolidado de todas as matérias filtradas do DOU em uma data."""

    data_publicacao: date
    edicao: str  # 'Ordinária', 'Extra' ou 'Ordinária e Extra'
    url_pdf_completo: str
    total_materias_inspecionadas: int = 0
    materias_filtradas: list[MateriaDOU] = field(default_factory=list)


def construir_url_pdf_oficial_dou(data_alvo: date, jornal_codigo: str = "530") -> str:
    """
    Gera a URL oficial direta do visualizador/PDF certificado da Imprensa Nacional
    (padrão Seção 3 = jornal 530, Seção 1 = 515, Seção 2 = 529).
    """
    data_br = data_alvo.strftime("%d/%m/%Y")
    return f"{PDF_VIEWER_OFICIAL_URL}?data={data_br}&jornal={jornal_codigo}&pagina=1"


def texto_passa_prefiltro_concurso(
    titulo: str,
    tipo_ato: str,
    orgao: str,
    conteudo: str,
) -> bool:
    """
    Aplica o pré-filtro Regex combinando cabeçalho e corpo da matéria.
    Descarta ruídos administrativos antes de enviar tokens para a API Gemini.
    """
    bloco = f"{tipo_ato} | {orgao} | {titulo}\n{conteudo}"

    if not REGEX_POSITIVO_CONCURSO.search(bloco):
        return False

    # Se contiver padrão explícito de ruído e NÃO for abertura/retificação/comissão clara, descarta
    if REGEX_RUIDO_DESCARTAR.search(bloco):
        if not re.search(
            r"\b(edital\s+de\s+abertura|comiss[ãa]o\s+organizadora|banca\s+organizadora)\b",
            bloco,
            re.IGNORECASE,
        ):
            return False

    # Evita pregões comuns de compras que apenas mencionam "processo seletivo" fora de contexto
    if re.search(r"\bpreg[ãa]o\s+eletr[ôo]nico\b", bloco, re.IGNORECASE):
        if not re.search(
            r"\b(concurso\s+p[úu]blico|banca\s+organizadora|organiza[çc][ãa]o\s+de\s+concurso)\b",
            bloco,
            re.IGNORECASE,
        ):
            return False

    return True


def detectar_indicio_geografico_acre(texto: str) -> bool:
    """Retorna True se o texto mencionar Acre, municípios acreanos, Região Norte ou capitais."""
    return bool(REGEX_INDICIO_ACRE.search(texto))


def limpar_html_texto(html_ou_texto: str, limite_chars: int = 12000) -> str:
    """Remove tags HTML, normaliza espaços e limita tamanho máximo por matéria."""
    if not html_ou_texto:
        return ""
    soup = BeautifulSoup(html_ou_texto, "html.parser")
    for tag_inutil in soup(["script", "style", "noscript", "header", "footer", "nav"]):
        tag_inutil.decompose()
    texto = soup.get_text(separator="\n")
    linhas = [re.sub(r"[ \t]+", " ", ln).strip() for ln in texto.splitlines()]
    texto_compacto = "\n".join(ln for ln in linhas if ln)
    if len(texto_compacto) > limite_chars:
        # Preserva início (cabeçalho, cargos, vagas, salários) e final (cronograma e assinaturas)
        meio = limite_chars // 2
        texto_compacto = (
            texto_compacto[:meio]
            + "\n\n[... TRECHO INTERMEDIÁRIO OMITIDO PARA ECONOMIA DE TOKENS ...]\n\n"
            + texto_compacto[-meio:]
        )
    return texto_compacto


def extrair_texto_pdf_bytes_em_memoria(
    pdf_bytes: bytes,
    filtrar_paginas_concurso: bool = True,
) -> str:
    """
    Extrai texto de um PDF oficial diretamente na memória RAM usando PyMuPDF (`fitz`).
    Nenhum arquivo temporário ou objeto no Supabase Storage é criado.
    """
    if not pdf_bytes:
        return ""

    trechos: list[str] = []
    with fitz.open(stream=pdf_bytes, filetype="pdf") as doc:
        for num_pagina, pagina in enumerate(doc, start=1):
            texto_pag = pagina.get_text("text") or ""
            if not texto_pag.strip():
                continue
            if filtrar_paginas_concurso and not REGEX_POSITIVO_CONCURSO.search(texto_pag):
                continue
            trechos.append(f"--- [Página PDF {num_pagina}] ---\n{texto_pag.strip()}")

    return "\n\n".join(trechos)


class DOUCollector:
    """Coletor resiliente das Seções 1, 2 e 3 do Diário Oficial da União (`in.gov.br`)."""

    def __init__(
        self,
        timeout: Optional[float] = None,
        max_materias: Optional[int] = None,
    ) -> None:
        self.timeout = timeout or float(os.getenv("DOU_HTTP_TIMEOUT", "35"))
        self.max_materias = max_materias or int(
            os.getenv("DOU_MAX_MATERIAS_POR_EXECUCAO", "60")
        )

    def coletar_edicao_do_dia(
        self,
        data_alvo: Optional[date] = None,
        incluir_extras: bool = True,
    ) -> ColetaDiariaDOU:
        """
        Percorre as Seções 1, 2 e 3 (ordinárias e extras) do DOU na data alvo,
        baixa o texto integral apenas das matérias candidatas e aplica o pré-filtro Regex.
        """
        alvo = data_alvo or date.today()
        data_param = alvo.strftime("%d-%m-%Y")
        url_pdf_completo = construir_url_pdf_oficial_dou(alvo, jornal_codigo="530")

        secoes = list(SECOES_ORDINARIAS)
        if incluir_extras:
            secoes.extend(SECOES_EXTRAS)

        encontrou_ordinaria = False
        encontrou_extra = False
        total_inspecionadas = 0
        materias_aprovadas: list[MateriaDOU] = []
        urls_vistas: set[str] = set()

        with httpx.Client(
            headers=DEFAULT_HEADERS,
            timeout=self.timeout,
            follow_redirects=True,
        ) as client:
            # Tenta descobrir link direto do PDF completo caso publicado na capa do portal
            link_pdf_descoberto = self._descobrir_url_pdf_completo(client, alvo)
            if link_pdf_descoberto:
                url_pdf_completo = link_pdf_descoberto

            for secao in secoes:
                if len(materias_aprovadas) >= self.max_materias:
                    logger.info(
                        "Limite de %d matérias filtradas atingido para proteção de cota.",
                        self.max_materias,
                    )
                    break

                eh_extra = secao.endswith("e")
                itens_indice = self._buscar_indice_secao(client, data_param, secao)
                if not itens_indice:
                    continue

                if eh_extra:
                    encontrou_extra = True
                else:
                    encontrou_ordinaria = True

                total_inspecionadas += len(itens_indice)
                logger.info(
                    "DOU %s [%s]: %d matérias listadas no índice.",
                    data_param,
                    secao.upper(),
                    len(itens_indice),
                )

                for item in itens_indice:
                    if len(materias_aprovadas) >= self.max_materias:
                        break

                    url_materia = item["url_materia"]
                    if url_materia in urls_vistas:
                        continue

                    titulo = item.get("titulo", "")
                    tipo_ato = item.get("tipo_ato", "")
                    orgao = item.get("orgao", "")
                    resumo_previo = item.get("resumo_previo", "")

                    # Triagem rápida no sumário/título antes de requisitar a página completa
                    cabecalho_combinado = f"{tipo_ato} {orgao} {titulo} {resumo_previo}"
                    eh_candidato_forte = texto_passa_prefiltro_concurso(
                        titulo, tipo_ato, orgao, resumo_previo
                    )
                    eh_edital_generico = bool(
                        re.search(
                            r"\b(edital|retifica[çc][ãa]o|concurso|seletivo|comiss[ãa]o)\b",
                            cabecalho_combinado,
                            re.IGNORECASE,
                        )
                    )

                    if not (eh_candidato_forte or eh_edital_generico):
                        continue

                    urls_vistas.add(url_materia)

                    # Busca o conteúdo completo da matéria em in.gov.br
                    texto_completo, url_pdf_pag = self._baixar_texto_integral_materia(
                        client,
                        url_materia,
                        fallback_texto=resumo_previo,
                        fallback_pdf=item.get("url_pdf_pagina"),
                    )

                    if not texto_passa_prefiltro_concurso(
                        titulo, tipo_ato, orgao, texto_completo
                    ):
                        continue

                    indicio_ac = detectar_indicio_geografico_acre(
                        f"{orgao}\n{titulo}\n{texto_completo}"
                    )

                    materias_aprovadas.append(
                        MateriaDOU(
                            secao=secao.upper(),
                            edicao_extra=eh_extra,
                            orgao_hierarquia=orgao,
                            tipo_ato=tipo_ato,
                            titulo=titulo,
                            url_materia=url_materia,
                            url_pdf_pagina=url_pdf_pag,
                            texto_limpo=texto_completo,
                            indicio_acre=indicio_ac,
                        )
                    )

        if encontrou_ordinaria and encontrou_extra:
            tipo_edicao = "Ordinária e Extra"
        elif encontrou_extra and not encontrou_ordinaria:
            tipo_edicao = "Extra"
        else:
            tipo_edicao = "Ordinária"

        logger.info(
            "Coleta DOU (%s) concluída: %d inspecionadas -> %d aprovadas pelo pré-filtro Regex.",
            alvo.isoformat(),
            total_inspecionadas,
            len(materias_aprovadas),
        )

        return ColetaDiariaDOU(
            data_publicacao=alvo,
            edicao=tipo_edicao,
            url_pdf_completo=url_pdf_completo,
            total_materias_inspecionadas=total_inspecionadas,
            materias_filtradas=materias_aprovadas,
        )

    def _descobrir_url_pdf_completo(
        self, client: httpx.Client, data_alvo: date
    ) -> Optional[str]:
        """
        Verifica se a página de leitura do jornal expõe link direto para o caderno PDF
        completo em `in.gov.br`; caso contrário utiliza a URL certificada `pesquisa.in.gov.br`.
        """
        data_param = data_alvo.strftime("%d-%m-%Y")
        try:
            resp = client.get(
                LEITURA_JORNAL_URL,
                params={"data": data_param, "secao": "do3"},
            )
            if resp.status_code != 200:
                return None
            soup = BeautifulSoup(resp.text, "html.parser")
            for link in soup.find_all("a", href=True):
                href = str(link["href"]).strip()
                if "in.gov.br" in href and (
                    href.lower().endswith(".pdf") or "INPDFViewer" in href or "visualiza/index.jsp" in href
                ):
                    return href if href.startswith("http") else f"{IN_BASE_URL}{href}"
        except httpx.HTTPError:
            return None
        return None

    def _buscar_indice_secao(
        self,
        client: httpx.Client,
        data_dd_mm_yyyy: str,
        secao: str,
    ) -> list[dict[str, Any]]:
        """
        Extrai a lista de matérias do portal `in.gov.br/leiturajornal`.
        Suporta tanto o JSON estruturado embutido pelo Liferay (`<script id="params">`)
        quanto fallback via parsing HTML direto dos cards de matérias.
        """
        try:
            resp = client.get(
                LEITURA_JORNAL_URL,
                params={"data": data_dd_mm_yyyy, "secao": secao},
            )
            if resp.status_code != 200:
                logger.warning(
                    "Status HTTP %s ao consultar seção %s (%s).",
                    resp.status_code,
                    secao,
                    data_dd_mm_yyyy,
                )
                return []
        except httpx.HTTPError as exc:
            logger.error("Erro HTTP ao acessar DOU seção %s: %s", secao, exc)
            return []

        soup = BeautifulSoup(resp.text, "html.parser")
        itens: list[dict[str, Any]] = []

        # Estratégia 1: JSON estruturado do portal Liferay (<script id="params" type="application/json">)
        script_params = soup.find("script", {"id": "params"})
        if script_params and script_params.string:
            try:
                dados_json = json.loads(script_params.string)
                json_array = dados_json.get("jsonArray") or []
                for reg in json_array:
                    url_title = reg.get("urlTitle")
                    if not url_title:
                        continue
                    hierarquia = reg.get("hierarchyStr") or " / ".join(
                        reg.get("hierarchyList") or []
                    )
                    pdf_page = reg.get("pdfPage")
                    itens.append(
                        {
                            "titulo": str(reg.get("title") or "").strip(),
                            "tipo_ato": str(reg.get("artType") or "").strip(),
                            "orgao": str(hierarquia).strip(),
                            "resumo_previo": limpar_html_texto(
                                str(reg.get("content") or ""), limite_chars=1500
                            ),
                            "url_materia": f"{MATERIA_WEB_URL}{url_title}",
                            "url_pdf_pagina": str(pdf_page) if pdf_page else None,
                        }
                    )
                if itens:
                    return itens
            except (json.JSONDecodeError, TypeError) as exc:
                logger.debug("Falha ao decodificar script#params (%s), tentando HTML.", exc)

        # Estratégia 2: Fallback HTML direto caso o portal renderize âncoras /web/dou/-/
        for link in soup.select('a[href*="/web/dou/-/"]'):
            href = str(link.get("href") or "").strip()
            if not href:
                continue
            url_completa = href if href.startswith("http") else f"{IN_BASE_URL}{href}"
            titulo = link.get_text(" ", strip=True)
            container = link.find_parent(["li", "article", "div"])
            resumo = container.get_text(" ", strip=True) if container else ""
            itens.append(
                {
                    "titulo": titulo,
                    "tipo_ato": "Publicação DOU",
                    "orgao": "",
                    "resumo_previo": resumo[:1200],
                    "url_materia": url_completa,
                    "url_pdf_pagina": None,
                }
            )

        return itens

    def _baixar_texto_integral_materia(
        self,
        client: httpx.Client,
        url_materia: str,
        fallback_texto: str = "",
        fallback_pdf: Optional[str] = None,
    ) -> tuple[str, Optional[str]]:
        """
        Acessa a página individual da matéria no DOU para extrair o texto integral
        (`.texto-dou`) e o link oficial da versão certificada em PDF.
        Caso a URL aponte diretamente para um PDF em `in.gov.br`, extrai em RAM com PyMuPDF.
        """
        try:
            resp = client.get(url_materia)
            if resp.status_code != 200:
                return fallback_texto, fallback_pdf

            content_type = resp.headers.get("content-type", "").lower()
            if "application/pdf" in content_type or url_materia.lower().endswith(".pdf"):
                texto_pdf = extrair_texto_pdf_bytes_em_memoria(
                    resp.content, filtrar_paginas_concurso=False
                )
                return limpar_html_texto(texto_pdf) or fallback_texto, url_materia

            soup = BeautifulSoup(resp.text, "html.parser")

            # Localiza link oficial da Versão Certificada (PDF Imprensa Nacional)
            url_pdf_certificado = fallback_pdf
            link_pdf = soup.select_one(
                'a[href*="pesquisa.in.gov.br"], a[href*="INPDFViewer"], a#versao-certificada'
            )
            if link_pdf and link_pdf.get("href"):
                href_pdf = str(link_pdf["href"]).strip()
                url_pdf_certificado = (
                    href_pdf if href_pdf.startswith("http") else f"{IN_BASE_URL}{href_pdf}"
                )

            # Extrai corpo oficial da publicação
            corpo = (
                soup.select_one("div.texto-dou")
                or soup.select_one("article#materia")
                or soup.select_one("div.dou-body")
            )
            if corpo:
                cabecalho_orgao = soup.select_one("p.identifica, span.orgao-dou-data")
                prefixo = cabecalho_orgao.get_text(" ", strip=True) + "\n" if cabecalho_orgao else ""
                texto_limpo = limpar_html_texto(prefixo + str(corpo))
                if texto_limpo:
                    return texto_limpo, url_pdf_certificado

            return limpar_html_texto(resp.text) or fallback_texto, url_pdf_certificado
        except Exception as exc:
            logger.warning("Falha ao obter matéria integral %s: %s", url_materia, exc)
            return fallback_texto, fallback_pdf
