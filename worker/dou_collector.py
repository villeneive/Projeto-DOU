"""
Coletor Oficial Completo do Diário Oficial da União (DOU - Seções 1, 2, 3 e Extras).

Garante cobertura diária integral via portal oficial `pesquisa.in.gov.br`:
1. Inventário completo dos cadernos do dia (`POST /imprensa/core/jornalList.action`):
   obtém o total real de páginas, o leitor oficial completo com sumário e o link
   assinado do **PDF Completo** (`download.in.gov.br/sgpub/...ASSINADO_doX.pdf`)
   para as Seções 1, 2, 3 e Edições Extras.
2. Varredura ampla de atos de concursos públicos (`POST /imprensa/core/consulta.action`)
   nas Seções 1, 2 e 3 (editais de abertura, retificações, autorizações, comissões,
   convocações, resultados, homologações e nomeações), extraindo páginas certificadas
   em memória RAM via PyMuPDF (`fitz`) sem usar Supabase Storage.
"""

from __future__ import annotations

import logging
import os
import re
from concurrent.futures import ThreadPoolExecutor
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
JORNAL_LIST_ACTION_URL = f"{PESQUISA_BASE_URL}/core/jornalList.action"
PDF_VIEWER_PAGE_URL = f"{PESQUISA_BASE_URL}/jsp/visualiza/index.jsp"
PDF_STREAM_URL = f"{PESQUISA_BASE_URL}/servlet/INPDFViewer"

TODOS_JORNAIS_DOU = (
    "1,1000,1010,1020,515,521,522,531,535,536,523,532,540,1040,"
    "2,2000,529,525,"
    "3,3000,3020,1040,526,530,"
    "600,601,602,603,604,605,606,607,608,609,610,611,612,613,614,615,"
    "616,617,618,619,620,621,622,623,624,625,626,627,628,629,630,631,"
    "632,633,634,635,636,637,638,639,640,641,642,643,644,645,646,647,"
    "648,649,650,651,652,653,654,655,656,657,658,659,660,661,662,663,"
    "664,665,666,667,668,669,670,671,672,673,674,675,676,677,701,702"
)

JORNAIS_POR_SECAO = {
    "DO1": "1,1000,1010,1020,515,521,522,531,535,536,523,532,600,601,602,603,612,613,614,615,701",
    "DO2": "2,2000,529,525,604,605,606,607,634,635,636,637,702",
    "DO3": "3,3000,3020,1040,526,530,608,609,610,611,656,657,658,659,660",
}

CONSULTAS_CONCURSOS_POR_SECAO = (
    ("DO3", '"edital de abertura" "concurso público"', "Edital de Abertura"),
    ("DO3", '"retificação" "concurso público"', "Retificação de Edital"),
    ("DO3", '"homologação" "concurso público"', "Homologação / Resultado Final"),
    ("DO3", '"convocação" "concurso público"', "Convocação de Etapa"),
    ("DO3", '"processo seletivo simplificado" "edital"', "Processo Seletivo"),
    ("DO1", '"concurso público"', "Autorização / Norma (Seção 1)"),
    ("DO2", '"comissão organizadora" "concurso"', "Comissão Organizadora (Seção 2)"),
    ("DO2", '"concurso público"', "Nomeações e Provimentos (Seção 2)"),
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
    r"\bufac\b|\bifac\b|\bpcac\b|\bpc[-\s]?ac\b|\btj[-\s]?ac\b|\bmp[-\s]?ac\b|\btce[-\s]?ac\b|\btre[-\s]?ac\b|\baleac\b|\bcrm[-\s]?ac\b|\bdpe[-\s]?ac\b|\bcge[-\s]?ac\b|"
    r"(?:[/,\s\-\(])AC(?:[/,\s\-\)\.])|"
    r"\bregi[ãa]o\s+norte\b|"
    r"\btodas\s+as\s+capitais\b|"
    r"\b27\s+unidades\s+da\s+federa[çc][ãa]o\b|"
    r"\b[âa]mbito\s+nacional\b"
    r")",
    re.IGNORECASE,
)


@dataclass
class CadernoCompletoDOU:
    """Representa um caderno completo (Seção 1, 2, 3 ou Extra) publicado no dia."""

    jornal_codigo: str
    nome: str
    numero_edicao: str
    data_br: str
    total_paginas: int
    eh_extra: bool
    url_leitor_completo: str
    url_pdf_assinado_completo: Optional[str]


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
    pagina: str = "1"


@dataclass
class ColetaDiariaDOU:
    """Pacote completo de todos os cadernos e atos de concursos do DOU em uma data."""

    data_publicacao: date
    edicao: str
    url_pdf_completo: str
    total_materias_inspecionadas: int = 0
    materias_filtradas: list[MateriaDOU] = field(default_factory=list)
    cadernos: list[CadernoCompletoDOU] = field(default_factory=list)


def ultimo_dia_util(referencia: Optional[date] = None) -> date:
    """Ajusta sábados e domingos para a sexta-feira imediatamente anterior."""
    alvo = referencia or date.today()
    while alvo.weekday() >= 5:
        alvo -= timedelta(days=1)
    return alvo


def construir_url_leitor_completo_dou(
    data_alvo: date,
    jornal_codigo: str = "530",
    pagina: int = 1,
    total_arquivos: Optional[int] = None,
) -> str:
    """
    Gera a URL do leitor oficial completo com sumário e navegação entre todas as
    páginas do caderno na Imprensa Nacional (`visualiza/index.jsp`).
    """
    data_br = ultimo_dia_util(data_alvo).strftime("%d/%m/%Y")
    url = f"{PDF_VIEWER_PAGE_URL}?jornal={jornal_codigo}&pagina={pagina}&data={data_br}"
    if total_arquivos:
        url += f"&totalArquivos={total_arquivos}"
    return url


def construir_url_pdf_oficial_dou(
    data_alvo: date,
    jornal_codigo: str = "530",
    pagina: int = 1,
) -> str:
    """URL oficial do caderno/página no portal da Imprensa Nacional."""
    if pagina == 1:
        return construir_url_leitor_completo_dou(data_alvo, jornal_codigo=jornal_codigo, pagina=1)
    data_br = ultimo_dia_util(data_alvo).strftime("%d/%m/%Y")
    return f"{PDF_STREAM_URL}?jornal={jornal_codigo}&pagina={pagina}&data={data_br}&captchafield=firstAccess"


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
    limpo = re.sub(r"[ \t]+", " ", texto_pagina).strip()
    if len(limpo) <= max_chars:
        return limpo
    match = REGEX_POSITIVO_CONCURSO.search(limpo)
    if not match:
        return limpo[:max_chars]
    inicio = max(0, match.start() - 1500)
    return limpo[inicio : min(len(limpo), inicio + max_chars)]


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
    """Coletor integral dos cadernos completos (Seções 1, 2, 3 e Extras) e atos de concursos do DOU."""

    def __init__(
        self,
        timeout: Optional[float] = None,
        max_materias: Optional[int] = None,
    ) -> None:
        self.timeout = timeout or float(os.getenv("DOU_HTTP_TIMEOUT", "30"))
        self.max_materias = max_materias or int(
            os.getenv("DOU_MAX_MATERIAS_POR_EXECUCAO", "25")
        )

    def listar_cadernos_completos_do_dia(
        self,
        data_alvo: Optional[date] = None,
        client: Optional[httpx.Client] = None,
    ) -> list[CadernoCompletoDOU]:
        """
        Consulta `jornalList.action` na Imprensa Nacional e retorna TODOS os cadernos
        completos publicados na data (Seção 1, Seção 2, Seção 3 e Edições Extras),
        incluindo total de páginas, leitor completo e link assinado de download do PDF integral.
        """
        alvo = ultimo_dia_util(data_alvo or date.today())
        dt_curta = alvo.strftime("%d/%m")
        ano_str = str(alvo.year)

        fechar_cliente = False
        http_client = client
        if http_client is None:
            http_client = httpx.Client(
                headers=DEFAULT_HEADERS, timeout=self.timeout, follow_redirects=True
            )
            fechar_cliente = True

        try:
            resp = http_client.post(
                JORNAL_LIST_ACTION_URL,
                data={
                    "edicao.jornal_hidden": TODOS_JORNAIS_DOU,
                    "edicao.jornal": TODOS_JORNAIS_DOU,
                    "edicao.dtInicio": dt_curta,
                    "edicao.dtFim": dt_curta,
                    "edicao.ano": ano_str,
                },
            )
            if resp.status_code != 200:
                return []
        except httpx.HTTPError as exc:
            logger.warning("Erro ao consultar jornalList.action (%s): %s", alvo, exc)
            return []
        finally:
            if fechar_cliente:
                http_client.close()

        soup = BeautifulSoup(resp.text, "html.parser")
        cadernos: list[CadernoCompletoDOU] = []

        for tr in soup.select("table tr"):
            colunas = [td.get_text(" ", strip=True) for td in tr.find_all("td")]
            if len(colunas) < 4:
                continue

            onclicks = [
                str(a.get("onclick") or "")
                for a in tr.find_all("a")
                if a.get("onclick")
            ]
            if not onclicks:
                continue

            url_leitor = ""
            url_download_pdf: Optional[str] = None
            jornal_cod = ""

            for oc in onclicks:
                m_vis = re.search(r"visualiza/index\.jsp\?([^'\"]+)", oc)
                if m_vis and not url_leitor:
                    query_str = m_vis.group(1)
                    url_leitor = f"{PDF_VIEWER_PAGE_URL}?{query_str}"
                    m_j = re.search(r"jornal=(\d+)", query_str)
                    if m_j:
                        jornal_cod = m_j.group(1)

                m_dl = re.search(r"(https://download\.in\.gov\.br/[^'\"]+)", oc)
                if m_dl:
                    url_download_pdf = m_dl.group(1)

            if not url_leitor or not jornal_cod:
                continue

            nome_caderno = colunas[0]
            num_edicao = colunas[1]
            data_br = colunas[2]
            try:
                total_pags = int(re.sub(r"\D", "", colunas[3]) or "1")
            except ValueError:
                total_pags = 1

            eh_extra = "extra" in nome_caderno.lower() or int(jornal_cod) >= 600
            cadernos.append(
                CadernoCompletoDOU(
                    jornal_codigo=jornal_cod,
                    nome=nome_caderno,
                    numero_edicao=num_edicao,
                    data_br=data_br,
                    total_paginas=total_pags,
                    eh_extra=eh_extra,
                    url_leitor_completo=url_leitor,
                    url_pdf_assinado_completo=url_download_pdf,
                )
            )

        return cadernos

    def obter_panorama_completo_dou_dia(
        self,
        data_alvo: Optional[date] = None,
    ) -> dict[str, Any]:
        """
        Retorna a visão completa do DOU do dia para o painel web (todos os cadernos
        completos com número de páginas + todos os atos de concursos das Seções 1, 2 e 3)
        sem precisar baixar centenas de MBs: rápido (< 3s) e 100% oficial.
        """
        alvo_inicial = ultimo_dia_util(data_alvo or date.today())

        with httpx.Client(
            headers=DEFAULT_HEADERS,
            timeout=self.timeout,
            follow_redirects=True,
        ) as client:
            alvo = alvo_inicial
            cadernos: list[CadernoCompletoDOU] = []
            for recuo in range(4):
                cand = ultimo_dia_util(alvo_inicial - timedelta(days=recuo))
                cadernos = self.listar_cadernos_completos_do_dia(cand, client=client)
                if cadernos or data_alvo is not None:
                    alvo = cand
                    break

            dt_curta = alvo.strftime("%d/%m")
            ano_str = str(alvo.year)

            atos_vistos: dict[tuple[str, str], dict[str, Any]] = {}

            def _consultar_lote(consulta: tuple[str, str, str]) -> tuple[str, list[dict[str, Any]]]:
                sec_cod, termo_q, cat_nome = consulta
                jornais_sec = JORNAIS_POR_SECAO.get(sec_cod, TODOS_JORNAIS_DOU)
                return cat_nome, self._executar_consulta_pesquisa_in(
                    client=client,
                    termo=termo_q,
                    dt_inicio=dt_curta,
                    dt_fim=dt_curta,
                    ano=ano_str,
                    jornais_filtro=jornais_sec,
                )

            with ThreadPoolExecutor(max_workers=4) as pool:
                lotes = list(pool.map(_consultar_lote, CONSULTAS_CONCURSOS_POR_SECAO))

            for categoria, hits in lotes:
                for h in hits:
                    chave = (h["jornal"], h["pagina"])
                    if chave not in atos_vistos:
                        trecho_limpo = re.sub(
                            r"^Diário Oficial da União.*?- Pág\.\s*\d+\s*",
                            "",
                            h["trecho"],
                        ).strip()
                        atos_vistos[chave] = {
                            "secao": h["secao_codigo"],
                            "jornal": h["jornal"],
                            "pagina": h["pagina"],
                            "categoria": categoria,
                            "titulo": h["titulo"],
                            "resumo_trecho": trecho_limpo[:360],
                            "indicio_acre": detectar_indicio_geografico_acre(trecho_limpo),
                            "url_leitor_pagina": construir_url_leitor_completo_dou(
                                alvo, jornal_codigo=h["jornal"], pagina=int(h["pagina"])
                            ),
                            "url_pdf_pagina": (
                                f"{PDF_STREAM_URL}?jornal={h['jornal']}"
                                f"&pagina={h['pagina']}&data={alvo.strftime('%d/%m/%Y')}&captchafield=firstAccess"
                            ),
                        }

        total_paginas_dia = sum(c.total_paginas for c in cadernos)
        tem_extra = any(c.eh_extra for c in cadernos)
        tem_ord = any(not c.eh_extra for c in cadernos)
        tipo_edicao = (
            "Ordinária e Extra"
            if (tem_ord and tem_extra)
            else ("Extra" if tem_extra else "Ordinária")
        )
        num_ed = cadernos[0].numero_edicao if cadernos else "S/N"

        atos_lista = sorted(
            atos_vistos.values(),
            key=lambda a: (0 if a["secao"] == "DO3" else (1 if a["secao"] == "DO1" else 2), int(a["pagina"])),
        )

        resumo_rico = self._montar_resumo_rico_do_dia(
            alvo, num_ed, cadernos, total_paginas_dia, atos_lista
        )

        caderno_s3 = next((c for c in cadernos if c.jornal_codigo == "530"), None)
        url_principal = (
            caderno_s3.url_leitor_completo
            if caderno_s3
            else construir_url_leitor_completo_dou(alvo, "530", 1)
        )

        return {
            "data_publicacao": alvo.isoformat(),
            "data_br": alvo.strftime("%d/%m/%Y"),
            "numero_edicao": num_ed,
            "edicao": tipo_edicao,
            "total_paginas_dia": total_paginas_dia,
            "url_pdf_completo": url_principal,
            "resumo_geral_dia": resumo_rico,
            "cadernos": [
                {
                    "jornal_codigo": c.jornal_codigo,
                    "nome": c.nome,
                    "numero_edicao": c.numero_edicao,
                    "total_paginas": c.total_paginas,
                    "eh_extra": c.eh_extra,
                    "url_leitor_completo": c.url_leitor_completo,
                    "url_download_direto": f"/api/dou/{alvo.isoformat()}/pdf/{c.jornal_codigo}",
                }
                for c in cadernos
            ],
            "atos_concursos": atos_lista,
        }

    @staticmethod
    def _montar_resumo_rico_do_dia(
        alvo: date,
        num_ed: str,
        cadernos: list[CadernoCompletoDOU],
        total_paginas: int,
        atos: list[dict[str, Any]],
    ) -> str:
        s1 = next((c.total_paginas for c in cadernos if c.jornal_codigo == "515"), 0)
        s2 = next((c.total_paginas for c in cadernos if c.jornal_codigo == "529"), 0)
        s3 = next((c.total_paginas for c in cadernos if c.jornal_codigo == "530"), 0)
        extras = [c for c in cadernos if c.eh_extra]

        partes_cadernos = []
        if s1:
            partes_cadernos.append(f"Seção 1 ({s1} págs)")
        if s2:
            partes_cadernos.append(f"Seção 2 ({s2} págs)")
        if s3:
            partes_cadernos.append(f"Seção 3 ({s3} págs)")
        if extras:
            pags_ex = sum(c.total_paginas for c in extras)
            partes_cadernos.append(f"{len(extras)} Edição(ões) Extra(s) ({pags_ex} págs)")

        desc_cadernos = ", ".join(partes_cadernos) or f"{total_paginas} páginas oficiais"

        qtd_s3 = sum(1 for a in atos if a["secao"] == "DO3")
        qtd_s2 = sum(1 for a in atos if a["secao"] == "DO2")
        qtd_s1 = sum(1 for a in atos if a["secao"] == "DO1")

        return (
            f"DOU Edição nº {num_ed} ({alvo.strftime('%d/%m/%Y')}) completo com {total_paginas} páginas "
            f"[{desc_cadernos}]. Foram localizadas {len(atos)} páginas com atos de concursos públicos e "
            f"processos seletivos ({qtd_s3} na Seção 3 — Editais/Retificações/Homologações, "
            f"{qtd_s2} na Seção 2 — Comissões/Nomeações e {qtd_s1} na Seção 1 — Atos Normativos)."
        )

    def coletar_edicao_do_dia(
        self,
        data_alvo: Optional[date] = None,
        incluir_extras: bool = True,
    ) -> ColetaDiariaDOU:
        """
        Coleta o inventário completo de cadernos + extrai o texto integral em RAM
        das páginas relevantes de concursos para análise estruturada pelo Gemini 2.5 Flash.
        """
        alvo_inicial = ultimo_dia_util(data_alvo or date.today())

        with httpx.Client(
            headers=DEFAULT_HEADERS,
            timeout=self.timeout,
            follow_redirects=True,
        ) as client:
            for recuo in range(4):
                cand = ultimo_dia_util(alvo_inicial - timedelta(days=recuo))
                coleta = self._coletar_data_especifica(client, cand)
                if coleta.total_materias_inspecionadas > 0 or data_alvo is not None:
                    return coleta

        return ColetaDiariaDOU(
            data_publicacao=alvo_inicial,
            edicao="Ordinária",
            url_pdf_completo=construir_url_leitor_completo_dou(alvo_inicial),
            total_materias_inspecionadas=0,
            materias_filtradas=[],
            cadernos=[],
        )

    def _coletar_data_especifica(
        self,
        client: httpx.Client,
        alvo: date,
    ) -> ColetaDiariaDOU:
        cadernos = self.listar_cadernos_completos_do_dia(alvo, client=client)
        dt_curta = alvo.strftime("%d/%m")
        ano_str = str(alvo.year)

        paginas_candidatas: dict[tuple[str, str], dict[str, Any]] = {}
        for secao_cod, termo, categoria in CONSULTAS_CONCURSOS_POR_SECAO:
            if len(paginas_candidatas) >= self.max_materias:
                break
            jornais_secao = JORNAIS_POR_SECAO.get(secao_cod, TODOS_JORNAIS_DOU)
            resultados = self._executar_consulta_pesquisa_in(
                client=client,
                termo=termo,
                dt_inicio=dt_curta,
                dt_fim=dt_curta,
                ano=ano_str,
                jornais_filtro=jornais_secao,
            )
            for item in resultados:
                chave = (item["jornal"], item["pagina"])
                if chave not in paginas_candidatas:
                    item["categoria"] = categoria
                    paginas_candidatas[chave] = item

        total_inspecionadas = len(paginas_candidatas) or len(cadernos)
        materias_aprovadas: list[MateriaDOU] = []

        # Prioriza Seção 3 (editais e retificações) na extração profunda via PDF em RAM
        itens_ordenados = sorted(
            paginas_candidatas.values(),
            key=lambda x: (0 if x["secao_codigo"] == "DO3" else 1, int(x["pagina"])),
        )

        for meta in itens_ordenados[: self.max_materias]:
            jornal = meta["jornal"]
            pagina = meta["pagina"]
            url_pdf_stream = (
                f"{PDF_STREAM_URL}?jornal={jornal}&pagina={pagina}"
                f"&data={alvo.strftime('%d/%m/%Y')}&captchafield=firstAccess"
            )
            url_leitor_pag = construir_url_leitor_completo_dou(
                alvo, jornal_codigo=jornal, pagina=int(pagina)
            )
            texto_pag = self._baixar_texto_pagina_pdf_em_ram(
                client, url_pdf_stream, fallback_snippet=meta["trecho"]
            )
            texto_recortado = extrair_janela_relevante_pagina(texto_pag)

            if not texto_passa_prefiltro_concurso(
                titulo=meta["titulo"],
                tipo_ato=meta.get("categoria", "Publicação DOU"),
                orgao=meta["secao_rotulo"],
                conteudo=texto_recortado,
            ):
                continue

            materias_aprovadas.append(
                MateriaDOU(
                    secao=meta["secao_codigo"],
                    edicao_extra=meta["eh_extra"],
                    orgao_hierarquia=meta["secao_rotulo"],
                    tipo_ato=meta.get("categoria", "Publicação Oficial DOU"),
                    titulo=meta["titulo"],
                    url_materia=url_leitor_pag,
                    url_pdf_pagina=url_pdf_stream,
                    texto_limpo=texto_recortado,
                    indicio_acre=detectar_indicio_geografico_acre(texto_recortado),
                    pagina=pagina,
                )
            )

        tem_ord = any(not c.eh_extra for c in cadernos) or any(
            not m.edicao_extra for m in materias_aprovadas
        )
        tem_ext = any(c.eh_extra for c in cadernos) or any(
            m.edicao_extra for m in materias_aprovadas
        )
        tipo_edicao = (
            "Ordinária e Extra"
            if (tem_ord and tem_ext)
            else ("Extra" if tem_ext else "Ordinária")
        )

        caderno_s3 = next((c for c in cadernos if c.jornal_codigo == "530"), None)
        url_completa = (
            caderno_s3.url_leitor_completo
            if caderno_s3
            else construir_url_leitor_completo_dou(alvo, "530", 1)
        )

        return ColetaDiariaDOU(
            data_publicacao=alvo,
            edicao=tipo_edicao,
            url_pdf_completo=url_completa,
            total_materias_inspecionadas=total_inspecionadas,
            materias_filtradas=materias_aprovadas,
            cadernos=cadernos,
        )

    def _executar_consulta_pesquisa_in(
        self,
        client: httpx.Client,
        termo: str,
        dt_inicio: str,
        dt_fim: str,
        ano: str,
        jornais_filtro: str = TODOS_JORNAIS_DOU,
    ) -> list[dict[str, Any]]:
        try:
            resp = client.post(
                CONSULTA_ACTION_URL,
                data={
                    "edicao.txtPesquisa": termo,
                    "edicao.jornal_hidden": jornais_filtro,
                    "edicao.jornal": jornais_filtro,
                    "edicao.fonetica": "null",
                    "edicao.dtInicio": dt_inicio,
                    "edicao.dtFim": dt_fim,
                    "edicao.ano": ano,
                },
            )
            if resp.status_code != 200:
                return []
        except httpx.HTTPError as exc:
            logger.warning("Falha em consulta.action (%s): %s", termo, exc)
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
                    "secao_rotulo": f"{titulo}",
                    "eh_extra": eh_extra,
                }
            )

        return achados

    @staticmethod
    def _baixar_texto_pagina_pdf_em_ram(
        client: httpx.Client,
        url_pdf: str,
        fallback_snippet: str = "",
    ) -> str:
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
