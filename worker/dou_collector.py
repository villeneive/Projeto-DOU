"""
Coletor Oficial do Diário Oficial da União (DOU - Seções 1, 2 e 3) via `pesquisa.in.gov.br`.

Atualizado para a arquitetura oficial vigente da Imprensa Nacional:
1. Consulta textual direta nas Seções 1, 2 e 3 (`POST /imprensa/core/consulta.action`)
   com recuo automático para o último dia útil caso executado em fim de semana/feriado.
2. Download seletivo apenas das páginas certificadas ICP-Brasil (`INPDFViewer`)
   que contenham atos de concursos públicos, lendo o PDF estritamente em memória RAM
   via PyMuPDF (`fitz`) — ZERO upload no Supabase Storage.
3. Pré-filtragem Regex local para descartar ruídos antes do envio ao Gemini 2.5 Flash.
"""

from __future__ import annotations

import logging
import os
import re
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Any, Optional

try:
    import pymupdf as fitz
except ImportError:  # pragma: no cover
    import fitz  # type: ignore[no-redef]
import httpx
from bs4 import BeautifulSoup
from dotenv import load_dotenv

load_dotenv()

logger = logging.getLogger(__name__)

PESQUISA_BASE_URL = "https://pesquisa.in.gov.br/imprensa"
CONSULTA_ACTION_URL = f"{PESQUISA_BASE_URL}/core/consulta.action"
PDF_VIEWER_PAGE_URL = f"{PESQUISA_BASE_URL}/jsp/visualiza/index.jsp"
PDF_STREAM_URL = f"{PESQUISA_BASE_URL}/servlet/INPDFViewer"

# Códigos oficiais dos cadernos do DOU no sistema SGPUB / Imprensa Nacional (Seções 1, 2, 3 e Extras)
TODOS_JORNAIS_DOU = (
    "1,1000,1010,1020,515,521,522,531,535,536,523,532,"
    "2,2000,529,525,"
    "3,3000,3020,1040,526,530,"
    "600,601,602,603,604,605,606,607,608,609,610,611,612,613,614,615,"
    "616,617,618,619,620,621,622,623,624,625,626,627,628,629,630,631,"
    "632,633,634,635,636,637,638,639,640,641,642,643,644,645,646,647,"
    "648,649,650,651,652,653,654,655,656,657,658,659,660,661,662,663,"
    "664,665,666,667,668,669,670,671,672,673,674,675,676,677,701,702"
)

TERMOS_BUSCA_DOU = (
    '"edital de abertura" "concurso público"',
    '"retificação" "concurso público"',
    '"comissão organizadora" "concurso público"',
    '"homologação" "concurso público"',
    '"autoriza a realização de concurso"',
)

DEFAULT_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "pt-BR,pt;q=0.9,en-US;q=0.7,en;q=0.6",
}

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
    r"\bpl[áa]cido\s+de\s+castro\b|"
    r"\bufac\b|\bifac\b|\bpcac\b|\bpc[-\s]?ac\b|\btj[-\s]?ac\b|\bmp[-\s]?ac\b|\btce[-\s]?ac\b|\btre[-\s]?ac\b|"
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
    """Publicação oficial do DOU aprovada pelo pré-filtro Regex."""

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
    """Pacote consolidado das matérias filtradas do DOU em uma data."""

    data_publicacao: date
    edicao: str
    url_pdf_completo: str
    total_materias_inspecionadas: int = 0
    materias_filtradas: list[MateriaDOU] = field(default_factory=list)


def ultimo_dia_util(referencia: Optional[date] = None) -> date:
    """Ajusta sábados e domingos para a sexta-feira imediatamente anterior."""
    alvo = referencia or date.today()
    while alvo.weekday() >= 5:  # 5 = sábado, 6 = domingo
        alvo -= timedelta(days=1)
    return alvo


def construir_url_pdf_oficial_dou(
    data_alvo: date,
    jornal_codigo: str = "530",
    pagina: int = 1,
) -> str:
    """Gera a URL oficial direta do PDF certificado na Imprensa Nacional (`pesquisa.in.gov.br`)."""
    data_br = ultimo_dia_util(data_alvo).strftime("%d/%m/%Y")
    return (
        f"{PDF_STREAM_URL}?jornal={jornal_codigo}"
        f"&pagina={pagina}&data={data_br}&captchafield=firstAccess"
    )


def texto_passa_prefiltro_concurso(
    titulo: str,
    tipo_ato: str,
    orgao: str,
    conteudo: str,
) -> bool:
    """Aplica o pré-filtro Regex para aprovar apenas matérias de concursos públicos."""
    bloco = f"{tipo_ato} | {orgao} | {titulo}\n{conteudo}"

    if not REGEX_POSITIVO_CONCURSO.search(bloco):
        return False

    if REGEX_RUIDO_DESCARTAR.search(bloco):
        if not re.search(
            r"\b(edital\s+de\s+abertura|comiss[ãa]o\s+organizadora|banca\s+organizadora)\b",
            bloco,
            re.IGNORECASE,
        ):
            return False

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


def extrair_janela_relevante_pagina(texto_pagina: str, max_chars: int = 7500) -> str:
    """
    Como uma página do DOU contém múltiplas colunas/atos, recorta a janela
    centrada nas ocorrências de concursos/editais para economizar tokens da IA.
    """
    limpo = re.sub(r"[ \t]+", " ", texto_pagina).strip()
    if len(limpo) <= max_chars:
        return limpo

    match = REGEX_POSITIVO_CONCURSO.search(limpo)
    if not match:
        return limpo[:max_chars]

    centro = match.start()
    inicio = max(0, centro - 1800)
    fim = min(len(limpo), inicio + max_chars)
    return limpo[inicio:fim]


def extrair_texto_pdf_bytes_em_memoria(
    pdf_bytes: bytes,
    filtrar_paginas_concurso: bool = True,
) -> str:
    """Extrai texto de um PDF oficial diretamente em memória RAM usando PyMuPDF (`fitz`)."""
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
    """Coletor oficial das Seções 1, 2 e 3 do DOU via `pesquisa.in.gov.br` + PyMuPDF em RAM."""

    def __init__(
        self,
        timeout: Optional[float] = None,
        max_materias: Optional[int] = None,
    ) -> None:
        self.timeout = timeout or float(os.getenv("DOU_HTTP_TIMEOUT", "30"))
        self.max_materias = max_materias or int(
            os.getenv("DOU_MAX_MATERIAS_POR_EXECUCAO", "25")
        )

    def coletar_edicao_do_dia(
        self,
        data_alvo: Optional[date] = None,
        incluir_extras: bool = True,
    ) -> ColetaDiariaDOU:
        """
        Consulta o portal oficial de pesquisa da Imprensa Nacional na data útil alvo
        (recuando automaticamente caso seja fim de semana/feriado sem edição) e extrai
        em memória o texto certificado das páginas do DOU que contêm editais/concursos.
        """
        alvo_inicial = ultimo_dia_util(data_alvo or date.today())

        with httpx.Client(
            headers=DEFAULT_HEADERS,
            timeout=self.timeout,
            follow_redirects=True,
        ) as client:
            # Tenta a data útil alvo e, se for feriado nacional sem DOU, recua até 3 dias úteis
            for tentativa_recuo in range(4):
                candidata = ultimo_dia_util(alvo_inicial - timedelta(days=tentativa_recuo))
                coleta = self._coletar_data_especifica(client, candidata)
                if coleta.total_materias_inspecionadas > 0 or data_alvo is not None:
                    return coleta

        return ColetaDiariaDOU(
            data_publicacao=alvo_inicial,
            edicao="Ordinária",
            url_pdf_completo=construir_url_pdf_oficial_dou(alvo_inicial),
            total_materias_inspecionadas=0,
            materias_filtradas=[],
        )

    def _coletar_data_especifica(
        self,
        client: httpx.Client,
        alvo: date,
    ) -> ColetaDiariaDOU:
        dt_curta = alvo.strftime("%d/%m")
        ano_str = str(alvo.year)
        url_pdf_capa = construir_url_pdf_oficial_dou(alvo, jornal_codigo="530", pagina=1)

        paginas_candidatas: dict[tuple[str, str], dict[str, Any]] = {}
        encontrou_ordinaria = False
        encontrou_extra = False

        # Verifica se há edição publicada na data consultando termos-chave de concursos
        for termo in TERMOS_BUSCA_DOU:
            if len(paginas_candidatas) >= self.max_materias:
                break
            resultados = self._executar_consulta_pesquisa_in(
                client=client,
                termo=termo,
                dt_inicio=dt_curta,
                dt_fim=dt_curta,
                ano=ano_str,
            )
            for item in resultados:
                chave = (item["jornal"], item["pagina"])
                if chave not in paginas_candidatas:
                    paginas_candidatas[chave] = item
                if item["eh_extra"]:
                    encontrou_extra = True
                else:
                    encontrou_ordinaria = True

        # Caso nenhum termo específico tenha retornado na data, verifica se a capa da Seção 3 existe
        total_inspecionadas = len(paginas_candidatas)
        if total_inspecionadas == 0:
            existe_edicao = self._verificar_existencia_caderno(client, alvo)
            if existe_edicao:
                total_inspecionadas = 1
                encontrou_ordinaria = True

        materias_aprovadas: list[MateriaDOU] = []
        for (jornal, pagina), meta in list(paginas_candidatas.items())[: self.max_materias]:
            url_pdf_pag = construir_url_pdf_oficial_dou(
                alvo, jornal_codigo=jornal, pagina=int(pagina)
            )
            texto_pag = self._baixar_texto_pagina_pdf_em_ram(
                client, url_pdf_pag, fallback_snippet=meta["trecho"]
            )
            texto_recortado = extrair_janela_relevante_pagina(texto_pag)

            if not texto_passa_prefiltro_concurso(
                titulo=meta["titulo"],
                tipo_ato="Publicação DOU",
                orgao=meta["secao_rotulo"],
                conteudo=texto_recortado,
            ):
                continue

            materias_aprovadas.append(
                MateriaDOU(
                    secao=meta["secao_codigo"],
                    edicao_extra=meta["eh_extra"],
                    orgao_hierarquia=meta["secao_rotulo"],
                    tipo_ato="Publicação Oficial DOU",
                    titulo=meta["titulo"],
                    url_materia=url_pdf_pag,
                    url_pdf_pagina=url_pdf_pag,
                    texto_limpo=texto_recortado,
                    indicio_acre=detectar_indicio_geografico_acre(texto_recortado),
                )
            )

        if encontrou_ordinaria and encontrou_extra:
            tipo_edicao = "Ordinária e Extra"
        elif encontrou_extra and not encontrou_ordinaria:
            tipo_edicao = "Extra"
        else:
            tipo_edicao = "Ordinária"

        logger.info(
            "DOU %s (%s): %d páginas relevantes inspecionadas -> %d aprovadas.",
            alvo.isoformat(),
            tipo_edicao,
            total_inspecionadas,
            len(materias_aprovadas),
        )

        return ColetaDiariaDOU(
            data_publicacao=alvo,
            edicao=tipo_edicao,
            url_pdf_completo=url_pdf_capa,
            total_materias_inspecionadas=total_inspecionadas,
            materias_filtradas=materias_aprovadas,
        )

    def _executar_consulta_pesquisa_in(
        self,
        client: httpx.Client,
        termo: str,
        dt_inicio: str,
        dt_fim: str,
        ano: str,
    ) -> list[dict[str, Any]]:
        """Executa busca oficial no `pesquisa.in.gov.br/imprensa/core/consulta.action`."""
        try:
            resp = client.post(
                CONSULTA_ACTION_URL,
                data={
                    "edicao.txtPesquisa": termo,
                    "edicao.jornal_hidden": TODOS_JORNAIS_DOU,
                    "edicao.jornal": TODOS_JORNAIS_DOU,
                    "edicao.fonetica": "null",
                    "edicao.dtInicio": dt_inicio,
                    "edicao.dtFim": dt_fim,
                    "edicao.ano": ano,
                },
            )
            if resp.status_code != 200:
                return []
        except httpx.HTTPError as exc:
            logger.warning("Falha de rede em consulta.action (%s): %s", termo, exc)
            return []

        soup = BeautifulSoup(resp.text, "html.parser")
        achados: list[dict[str, Any]] = []

        for link in soup.select('a[href*="visualiza/index.jsp"]'):
            href = str(link.get("href") or "")
            m_jornal = re.search(r"jornal=(\d+)", href)
            m_pag = re.search(r"pagina=(\d+)", href)
            if not (m_jornal and m_pag):
                continue

            jornal = m_jornal.group(1)
            pagina = m_pag.group(1)
            titulo = link.get_text(" ", strip=True)
            tr = link.find_parent("tr")
            trecho = tr.get_text(" ", strip=True) if tr else titulo

            eh_extra = "extra" in titulo.lower() or int(jornal) >= 600
            if "seção 1" in titulo.lower() or jornal == "515":
                secao_cod = "DO1"
            elif "seção 2" in titulo.lower() or jornal == "529":
                secao_cod = "DO2"
            else:
                secao_cod = "DO3"

            achados.append(
                {
                    "jornal": jornal,
                    "pagina": pagina,
                    "titulo": titulo,
                    "trecho": trecho,
                    "secao_codigo": secao_cod,
                    "secao_rotulo": f"{titulo} (Pág. {pagina})",
                    "eh_extra": eh_extra,
                }
            )

        return achados

    @staticmethod
    def _verificar_existencia_caderno(client: httpx.Client, alvo: date) -> bool:
        """Confirma se houve publicação de DOU na data verificando a página 1 da Seção 3."""
        url = construir_url_pdf_oficial_dou(alvo, jornal_codigo="530", pagina=1)
        try:
            resp = client.get(url)
            return resp.status_code == 200 and resp.content[:4] == b"%PDF"
        except httpx.HTTPError:
            return False

    @staticmethod
    def _baixar_texto_pagina_pdf_em_ram(
        client: httpx.Client,
        url_pdf: str,
        fallback_snippet: str = "",
    ) -> str:
        """Baixa 1 página certificada do DOU em RAM, extrai o texto via PyMuPDF e descarta os bytes."""
        try:
            resp = client.get(url_pdf)
            if resp.status_code == 200 and resp.content[:4] == b"%PDF":
                texto = extrair_texto_pdf_bytes_em_memoria(
                    resp.content, filtrar_paginas_concurso=False
                )
                if texto.strip():
                    return texto
        except Exception as exc:
            logger.debug("Fallback para snippet em %s: %s", url_pdf, exc)
        return fallback_snippet
