"""
Analisador Inteligente do DOU com Google Gemini (`gemini-2.5-flash`).

Utiliza o SDK oficial `google-genai` com Structured Outputs (Pydantic) para
transformar matérias pré-filtradas do DOU em registros padronizados de concursos,
retificações, comissões organizadoras, autorizações e cronogramas detalhados.
"""

from __future__ import annotations

import logging
import os
import re
import time
from datetime import date
from typing import Literal, Optional

from dotenv import load_dotenv
from google import genai
from google.genai import types
from pydantic import BaseModel, Field

from worker.dou_collector import MateriaDOU, detectar_indicio_geografico_acre

load_dotenv()

logger = logging.getLogger(__name__)

StatusConcursoLiteral = Literal[
    "PREVISTO",
    "AUTORIZADO",
    "INSCRICOES_ABERTAS",
    "EM_ANDAMENTO",
    "ENCERRADO",
]

TipoMovimentacaoLiteral = Literal[
    "NOVO_EDITAL",
    "RETIFICACAO",
    "COMISSAO_FORMADA",
    "AUTORIZACAO",
    "HOMOLOGACAO",
    "RESULTADO",
]

UFS_VALIDAS = {
    "AC", "AL", "AP", "AM", "BA", "CE", "DF", "ES", "GO",
    "MA", "MT", "MS", "MG", "PA", "PB", "PR", "PE", "PI",
    "RJ", "RN", "RS", "RO", "RR", "SC", "SP", "SE", "TO",
    "NACIONAL",
}

UFS_NORTE = {"AC", "AM", "AP", "PA", "RO", "RR", "TO"}


# =============================================================================
# SCHEMAS PYDANTIC PARA STRUCTURED OUTPUTS DO GEMINI 2.5 FLASH
# =============================================================================


class ItemCronogramaSchema(BaseModel):
    """Marco temporal do cronograma do concurso."""

    evento: str = Field(
        description="Nome claro da etapa (ex: 'Início das Inscrições', 'Solicitação de Isenção', 'Prova Objetiva', 'Prova Discursiva', 'TAF', 'Resultado Final')."
    )
    data_inicio: Optional[str] = Field(
        default=None,
        description="Data inicial no formato ISO YYYY-MM-DD (ex: '2026-11-22') ou null se não informada.",
    )
    data_fim: Optional[str] = Field(
        default=None,
        description="Data final no formato ISO YYYY-MM-DD caso seja um período; se for dia único, repita data_inicio ou deixe null.",
    )
    descricao: Optional[str] = Field(
        default=None,
        description="Observação curta opcional sobre horário ou regra da etapa.",
    )


class ConcursoExtraidoSchema(BaseModel):
    """Estrutura completa extraída pela IA para cada concurso ou movimentação relevante."""

    orgao: str = Field(
        description="Nome oficial completo e limpo do órgão ou entidade pública (ex: 'Polícia Federal', 'Instituto Brasileiro do Meio Ambiente e dos Recursos Naturais Renováveis', 'Universidade Federal do Acre')."
    )
    sigla: Optional[str] = Field(
        default=None,
        description="Sigla oficial usual do órgão em letras maiúsculas (ex: 'PF', 'IBAMA', 'UFAC', 'INSS').",
    )
    banca: Optional[str] = Field(
        default=None,
        description="Nome da banca organizadora se mencionada (ex: 'Cebraspe', 'FGV', 'FCC', 'Cesgranrio', 'IBFC') ou null.",
    )
    tipo_movimentacao: TipoMovimentacaoLiteral = Field(
        description=(
            "Classificação exata da publicação no DOU: "
            "NOVO_EDITAL (abertura de inscrições/certame), "
            "RETIFICACAO (alteração de datas, vagas ou itens de edital existente), "
            "COMISSAO_FORMADA (portaria designando comissão organizadora ou contratação de banca), "
            "AUTORIZACAO (autorização oficial de vagas/concurso), "
            "RESULTADO (convocação de etapa ou resultado preliminar/final), "
            "HOMOLOGACAO (homologação final ou prorrogação de validade)."
        )
    )
    status: StatusConcursoLiteral = Field(
        description=(
            "Status atual do concurso decorrente desta publicação: "
            "PREVISTO (comissão formada ou banca contratada antes do edital), "
            "AUTORIZADO (concurso oficialmente autorizado aguardando edital), "
            "INSCRICOES_ABERTAS (edital de abertura publicado ou período de inscrição vigente/futuro), "
            "EM_ANDAMENTO (inscrições encerradas, provas/resultados/retificações em curso), "
            "ENCERRADO (homologado ou finalizado)."
        )
    )
    tem_vaga_acre: bool = Field(
        description="TRUE se houver vagas diretas/cadastro reserva para o Acre (AC), Rio Branco, municípios acreanos, Região Norte ou lotação de abrangência Nacional."
    )
    prova_no_acre: bool = Field(
        description="TRUE se houver aplicação de provas em Rio Branco/AC, outros municípios do Acre, ou em todas as capitais do país."
    )
    estados_abrangencia: list[str] = Field(
        default_factory=list,
        description="Lista de siglas UF abrangidas (ex: ['AC', 'RO', 'AM'] ou ['NACIONAL'] quando abranger todo o país/todas as capitais).",
    )
    vagas_totais: Optional[int] = Field(
        default=None,
        description="Soma total de vagas imediatas + cadastro reserva (se especificado numericamente), ou null.",
    )
    salario_min: Optional[float] = Field(
        default=None,
        description="Menor remuneração inicial em reais (apenas número decimal, ex: 5480.50) ou null.",
    )
    salario_max: Optional[float] = Field(
        default=None,
        description="Maior remuneração inicial em reais (apenas número decimal, ex: 21500.00) ou null.",
    )
    escolaridade: Optional[str] = Field(
        default=None,
        description="Nível de escolaridade exigido (ex: 'Nível Superior', 'Nível Médio', 'Nível Médio e Superior', 'Técnico').",
    )
    data_inicio_inscricao: Optional[str] = Field(
        default=None,
        description="Data de início das inscrições no formato YYYY-MM-DD ou null.",
    )
    data_fim_inscricao: Optional[str] = Field(
        default=None,
        description="Data final das inscrições no formato YYYY-MM-DD ou null.",
    )
    data_isencao: Optional[str] = Field(
        default=None,
        description="Data limite ou data inicial para pedido de isenção de taxa no formato YYYY-MM-DD ou null.",
    )
    data_prova: Optional[str] = Field(
        default=None,
        description="Data principal da prova objetiva no formato YYYY-MM-DD ou null.",
    )
    link_edital: Optional[str] = Field(
        default=None,
        description="URL oficial da matéria no DOU (in.gov.br) fornecida no bloco de entrada.",
    )
    cargos_destaque: list[str] = Field(
        default_factory=list,
        description="Lista resumida dos principais cargos contemplados (até 8 itens).",
    )
    cronograma_detalhado: list[ItemCronogramaSchema] = Field(
        default_factory=list,
        description="Lista ordenada de datas e etapas relevantes extraídas do texto.",
    )
    resumo_ia: str = Field(
        description="Resumo executivo, objetivo e fiel em português (2 a 4 frases) explicando exatamente o que foi publicado ou retificado no DOU."
    )


class AnaliseLoteDOUSchema(BaseModel):
    """Schema raiz retornado pelo Gemini para um lote de matérias do DOU."""

    resumo_parcial_lote: str = Field(
        description="Síntese executiva em 2 a 3 frases dos principais destaques deste lote do DOU."
    )
    concursos: list[ConcursoExtraidoSchema] = Field(
        default_factory=list,
        description="Lista apenas de concursos públicos e processos seletivos legítimos identificados. Deixe vazia caso nenhum item seja relevante.",
    )


def sanitizar_data_iso(valor: Optional[str]) -> Optional[str]:
    """Garante que strings de data estejam rigorosamente em `YYYY-MM-DD` válido."""
    if not valor:
        return None
    texto = str(valor).strip()
    match_iso = re.match(r"^(\d{4})-(\d{2})-(\d{2})", texto)
    if match_iso:
        try:
            d = date(
                int(match_iso.group(1)),
                int(match_iso.group(2)),
                int(match_iso.group(3)),
            )
            return d.isoformat()
        except ValueError:
            return None

    match_br = re.match(r"^(\d{2})/(\d{2})/(\d{4})$", texto)
    if match_br:
        try:
            d = date(
                int(match_br.group(3)),
                int(match_br.group(2)),
                int(match_br.group(1)),
            )
            return d.isoformat()
        except ValueError:
            return None

    return None


def reforcar_flags_geograficas(
    item: ConcursoExtraidoSchema,
    texto_referencia: str = "",
) -> ConcursoExtraidoSchema:
    """
    Valida e normaliza `estados_abrangencia`, `tem_vaga_acre` e `prova_no_acre`
    combinando a extração da IA com regras determinísticas sobre UFs e capitais.
    """
    ufs_limpas: set[str] = set()
    for uf in item.estados_abrangencia or []:
        uf_up = uf.strip().upper()
        if uf_up in ("BR", "BRASIL", "TODAS", "TODOS", "NACIONAL"):
            ufs_limpas.add("NACIONAL")
        elif uf_up in UFS_VALIDAS:
            ufs_limpas.add(uf_up)

    bloco_busca = f"{item.orgao} {item.sigla or ''} {item.resumo_ia} {texto_referencia}"

    if re.search(r"\b(acre|rio\s+branco|cruzeiro\s+do\s+sul|ufac|ifac)\b", bloco_busca, re.IGNORECASE):
        ufs_limpas.add("AC")
        item.tem_vaga_acre = True
        item.prova_no_acre = True

    if "AC" in ufs_limpas:
        item.tem_vaga_acre = True
        item.prova_no_acre = True

    if "NACIONAL" in ufs_limpas:
        if re.search(r"\b(todas\s+as\s+capitais|27\s+unidades|capitais\s+dos\s+estados)\b", bloco_busca, re.IGNORECASE):
            item.prova_no_acre = True

    if re.search(r"\bregi[ãa]o\s+norte\b", bloco_busca, re.IGNORECASE):
        ufs_limpas.update(UFS_NORTE)
        item.tem_vaga_acre = True

    if (item.tem_vaga_acre or item.prova_no_acre) and not ufs_limpas:
        ufs_limpas.add("AC")

    item.estados_abrangencia = sorted(ufs_limpas)

    # Sanitização das datas principais e do cronograma
    item.data_inicio_inscricao = sanitizar_data_iso(item.data_inicio_inscricao)
    item.data_fim_inscricao = sanitizar_data_iso(item.data_fim_inscricao)
    item.data_isencao = sanitizar_data_iso(item.data_isencao)
    item.data_prova = sanitizar_data_iso(item.data_prova)

    cronograma_valido: list[ItemCronogramaSchema] = []
    for marco in item.cronograma_detalhado or []:
        marco.data_inicio = sanitizar_data_iso(marco.data_inicio)
        marco.data_fim = sanitizar_data_iso(marco.data_fim)
        if marco.evento and (marco.data_inicio or marco.descricao):
            cronograma_valido.append(marco)
    item.cronograma_detalhado = cronograma_valido

    return item


SYSTEM_INSTRUCTION_DOU = """Você é um Analista Jurídico Sênior especialista em Diário Oficial da União (DOU) e Concursos Públicos Brasileiros.

Sua missão é analisar matérias oficiais do DOU e extrair APENAS informações verídicas sobre concursos públicos e processos seletivos de ingresso de pessoal:
1. Novos editais de abertura (NOVO_EDITAL -> status INSCRICOES_ABERTAS).
2. Retificações de editais existentes (RETIFICACAO -> extraia rigorosamente as NOVAS datas retificadas de inscrição, isenção, prova e cronograma para atualizar o banco com precisão).
3. Atos preparatórios: formação de comissão organizadora ou contratação/dispensa de licitação de banca examinadora (COMISSAO_FORMADA -> status PREVISTO) e portarias/decretos de autorização de vagas (AUTORIZACAO -> status AUTORIZADO).
4. Resultados relevantes de etapas (RESULTADO -> status EM_ANDAMENTO) e homologações finais (HOMOLOGACAO -> status ENCERRADO).

REGRAS ESTRITAS:
- Ignore licitações comuns de bens/obras, nomeações individuais isoladas de servidores ou atos internos sem relação com certames públicos.
- NUNCA invente datas, salários ou número de vagas. Se o extrato publicado no DOU não informar um campo, retorne null.
- Converta todas as datas explícitas para o formato ISO YYYY-MM-DD.
- FOCO GEOGRÁFICO ESPECIAL NO ACRE (AC):
  - Marque `tem_vaga_acre = true` se houver vagas ou cadastro reserva para o Acre (AC), Rio Branco, municípios acreanos, Região Norte ou lotação Nacional sem restrição que exclua o AC.
  - Marque `prova_no_acre = true` se houver aplicação de provas em Rio Branco/AC, municípios do Acre ou em todas as capitais brasileiras.
- Preserve em `link_edital` exatamente a URL oficial da matéria (`in.gov.br`) informada no cabeçalho do bloco."""


class GeminiDOUAnalyzer:
    """Serviço de extração estruturada via SDK oficial `google-genai` (`gemini-2.5-flash`)."""

    def __init__(
        self,
        api_key: Optional[str] = None,
        model_name: Optional[str] = None,
        tamanho_lote: int = 8,
    ) -> None:
        self.api_key = (api_key or os.getenv("GEMINI_API_KEY") or "").strip()
        self.model_name = (
            model_name or os.getenv("GEMINI_MODEL") or "gemini-3.5-flash-lite"
        ).strip()
        self.tamanho_lote = max(1, tamanho_lote)
        self._client: Optional[genai.Client] = None

        if self.is_configured:
            self._client = genai.Client(api_key=self.api_key)

    @property
    def is_configured(self) -> bool:
        if not self.api_key:
            return False
        if "sua_chave_gemini" in self.api_key:
            return False
        return True

    @property
    def client(self) -> genai.Client:
        if not self._client:
            raise RuntimeError(
                "GEMINI_API_KEY não configurada. Obtenha gratuitamente em https://aistudio.google.com/apikey e defina no .env."
            )
        return self._client

    def analisar_materias_do_dia(
        self,
        data_publicacao: date,
        materias: list[MateriaDOU],
    ) -> tuple[str, list[dict]]:
        """
        Processa todas as matérias pré-filtradas em lotes estruturados no Gemini 2.5 Flash.

        Retorna:
            (resumo_geral_dia, lista_de_dicionarios_prontos_para_upsert)
        """
        if not materias:
            resumo_vazio = (
                f"Nenhuma publicação referente a editais, retificações ou autorizações "
                f"de concursos públicos foi identificada no DOU de {data_publicacao.strftime('%d/%m/%Y')}."
            )
            return resumo_vazio, []

        resumos_lotes: list[str] = []
        concursos_extraidos: list[dict] = []

        total_lotes = (len(materias) + self.tamanho_lote - 1) // self.tamanho_lote

        for indice_lote in range(total_lotes):
            inicio = indice_lote * self.tamanho_lote
            lote = materias[inicio : inicio + self.tamanho_lote]
            logger.info(
                "Analisando lote %d/%d com %s (%d matérias)...",
                indice_lote + 1,
                total_lotes,
                self.model_name,
                len(lote),
            )

            resultado_lote = self._analisar_lote_com_retry(data_publicacao, lote)
            if resultado_lote.resumo_parcial_lote:
                resumos_lotes.append(resultado_lote.resumo_parcial_lote.strip())

            texto_lote_concat = "\n".join(m.texto_limpo for m in lote)
            mapa_urls_lote = {m.url_materia: m for m in lote}
            url_padrao_lote = lote[0].url_materia if len(lote) == 1 else None

            for item in resultado_lote.concursos:
                if not item.link_edital and url_padrao_lote:
                    item.link_edital = url_padrao_lote

                materia_origem = mapa_urls_lote.get(item.link_edital or "")
                texto_ref = (
                    f"{materia_origem.orgao_hierarquia}\n{materia_origem.titulo}\n{materia_origem.texto_limpo}"
                    if materia_origem
                    else texto_lote_concat[:3000]
                )

                if materia_origem and materia_origem.indicio_acre:
                    if detectar_indicio_geografico_acre(texto_ref):
                        # Se a matéria de origem tinha indício explícito de Acre/Nacional, reforça verificação
                        item = reforcar_flags_geograficas(item, texto_ref)
                else:
                    item = reforcar_flags_geograficas(item, texto_ref)

                concursos_extraidos.append(self._converter_para_payload_banco(item, materia_origem))

            # Respeita limites gratuitos de RPM do Google AI Studio entre lotes
            if indice_lote < total_lotes - 1:
                time.sleep(4.0)

        resumo_consolidado = self._consolidar_resumo_dia(
            data_publicacao, resumos_lotes, concursos_extraidos
        )
        return resumo_consolidado, concursos_extraidos

    def _montar_prompt_lote(
        self, data_publicacao: date, lote: list[MateriaDOU]
    ) -> str:
        blocos: list[str] = [
            f"DATA DA EDIÇÃO DO DOU: {data_publicacao.isoformat()} ({data_publicacao.strftime('%d/%m/%Y')})",
            f"QUANTIDADE DE MATÉRIAS NESTE LOTE: {len(lote)}",
            "Analise cada matéria abaixo e extraia os concursos públicos pertinentes:\n",
        ]

        for idx, mat in enumerate(lote, start=1):
            dica_acre = (
                "SIM (Verifique cuidadosamente vagas/provas no Acre, Região Norte ou capitais nacionais)"
                if mat.indicio_acre
                else "Verificar no texto"
            )
            blocos.append(
                f"=== MATÉRIA #{idx} ===\n"
                f"Seção DOU: {mat.secao} {'(Edição Extra)' if mat.edicao_extra else '(Ordinária)'}\n"
                f"Órgão / Hierarquia: {mat.orgao_hierarquia}\n"
                f"Tipo de Ato: {mat.tipo_ato}\n"
                f"Título: {mat.titulo}\n"
                f"URL Oficial DOU (usar em link_edital): {mat.url_materia}\n"
                f"URL Página PDF Oficial: {mat.url_pdf_pagina or 'N/A'}\n"
                f"Indício Geográfico Acre/Norte/Nacional: {dica_acre}\n"
                f"Texto da Publicação:\n{mat.texto_limpo}\n"
            )

        return "\n".join(blocos)

    def _analisar_lote_com_retry(
        self,
        data_publicacao: date,
        lote: list[MateriaDOU],
        max_tentativas: int = 3,
    ) -> AnaliseLoteDOUSchema:
        prompt = self._montar_prompt_lote(data_publicacao, lote)

        config = types.GenerateContentConfig(
            system_instruction=SYSTEM_INSTRUCTION_DOU,
            response_mime_type="application/json",
            response_schema=AnaliseLoteDOUSchema,
            temperature=0.1,
        )

        modelos_tentativa = [self.model_name]
        for candidato in ("gemini-3.5-flash-lite", "gemini-2.5-flash-lite", "gemini-2.0-flash"):
            if candidato not in modelos_tentativa:
                modelos_tentativa.append(candidato)
        indice_modelo = 0

        ultimo_erro: Optional[Exception] = None
        for tentativa in range(1, max_tentativas + 1):
            modelo_atual = modelos_tentativa[min(indice_modelo, len(modelos_tentativa) - 1)]
            try:
                response = self.client.models.generate_content(
                    model=modelo_atual,
                    contents=prompt,
                    config=config,
                )
                self.model_name = modelo_atual
                if getattr(response, "parsed", None) is not None and isinstance(
                    response.parsed, AnaliseLoteDOUSchema
                ):
                    return response.parsed

                texto_json = (response.text or "").strip()
                return AnaliseLoteDOUSchema.model_validate_json(texto_json)
            except Exception as exc:
                ultimo_erro = exc
                msg_erro = str(exc)
                if ("404" in msg_erro or "NOT_FOUND" in msg_erro) and indice_modelo + 1 < len(modelos_tentativa):
                    indice_modelo += 1
                    logger.warning(
                        "Modelo %s indisponível (404). Alternando automaticamente para %s...",
                        modelo_atual,
                        modelos_tentativa[indice_modelo],
                    )
                    continue
                espera = 6.0 * tentativa
                logger.warning(
                    "Tentativa %d/%d no Gemini falhou (%s). Aguardando %.1fs...",
                    tentativa,
                    max_tentativas,
                    exc,
                    espera,
                )
                time.sleep(espera)

        logger.error("Falha definitiva ao analisar lote no Gemini: %s", ultimo_erro)
        return AnaliseLoteDOUSchema(
            resumo_parcial_lote="Parte das matérias não pôde ser processada pela IA nesta execução.",
            concursos=[],
        )

    @staticmethod
    def _converter_para_payload_banco(
        item: ConcursoExtraidoSchema,
        materia_origem: Optional[MateriaDOU],
    ) -> dict:
        """Formata o objeto validado pelo Pydantic para as tabelas `concursos` e `movimentacoes_concurso`."""
        cronograma_dicts = [m.model_dump() for m in item.cronograma_detalhado]
        dados_completos = {
            "cargos_destaque": item.cargos_destaque,
            "ultimo_resumo_ia": item.resumo_ia,
            "ultimo_tipo_movimentacao": item.tipo_movimentacao,
            "secao_dou": materia_origem.secao if materia_origem else None,
            "titulo_publicacao_dou": materia_origem.titulo if materia_origem else None,
            "url_pdf_pagina_dou": (
                materia_origem.url_pdf_pagina if materia_origem else None
            ),
        }

        return {
            "orgao": item.orgao,
            "sigla": item.sigla,
            "banca": item.banca,
            "status": item.status,
            "tipo_movimentacao": item.tipo_movimentacao,
            "tem_vaga_acre": item.tem_vaga_acre,
            "prova_no_acre": item.prova_no_acre,
            "estados_abrangencia": item.estados_abrangencia,
            "vagas_totais": item.vagas_totais,
            "salario_min": item.salario_min,
            "salario_max": item.salario_max,
            "escolaridade": item.escolaridade,
            "data_inicio_inscricao": item.data_inicio_inscricao,
            "data_fim_inscricao": item.data_fim_inscricao,
            "data_isencao": item.data_isencao,
            "data_prova": item.data_prova,
            "link_edital": item.link_edital,
            "cronograma_detalhado": cronograma_dicts,
            "dados_completos": dados_completos,
            "resumo_ia": item.resumo_ia,
        }

    @staticmethod
    def _consolidar_resumo_dia(
        data_publicacao: date,
        resumos_lotes: list[str],
        concursos: list[dict],
    ) -> str:
        if not concursos:
            return (
                f"Edição de {data_publicacao.strftime('%d/%m/%Y')} processada: "
                f"nenhum novo edital, retificação ou autorização relevante de concurso público foi publicado hoje."
            )

        qtd_novos = sum(1 for c in concursos if c["tipo_movimentacao"] == "NOVO_EDITAL")
        qtd_ret = sum(1 for c in concursos if c["tipo_movimentacao"] == "RETIFICACAO")
        qtd_prev = sum(
            1
            for c in concursos
            if c["tipo_movimentacao"] in ("COMISSAO_FORMADA", "AUTORIZACAO")
        )
        qtd_acre = sum(
            1 for c in concursos if c.get("tem_vaga_acre") or c.get("prova_no_acre")
        )

        cabecalho = (
            f"Foram identificadas {len(concursos)} movimentações de concursos públicos no DOU "
            f"({qtd_novos} novo(s) edital(is), {qtd_ret} retificação(ões), {qtd_prev} ato(s) preparatório(s)/autorização "
            f"e {qtd_acre} destaque(s) no Radar Acre)."
        )
        detalhe = " ".join(resumos_lotes[:3]).strip()
        return f"{cabecalho} {detalhe}".strip()

    def auditar_cronograma_concurso(
        self,
        concurso: dict,
        texto_extra_edital: str = "",
    ) -> list[dict]:
        """
        Verifica e estrutura todas as datas do cronograma de um concurso para a
        ação 'Programar Concurso'. Combina datas canônicas do registro, cronograma
        existente e extração via `gemini-2.5-flash` caso configurada.
        """
        from services.supabase_client import mesclar_cronogramas

        # 1. Garante que as 4 datas canônicas estejam presentes na linha do tempo base
        base_canonic: list[dict] = []
        dt_ini = sanitizar_data_iso(concurso.get("data_inicio_inscricao"))
        dt_fim = sanitizar_data_iso(concurso.get("data_fim_inscricao"))
        dt_ise = sanitizar_data_iso(concurso.get("data_isencao"))
        dt_prv = sanitizar_data_iso(concurso.get("data_prova"))

        if dt_ise:
            base_canonic.append(
                {
                    "evento": "Solicitação de Isenção de Taxa",
                    "data_inicio": dt_ise,
                    "data_fim": dt_ise,
                    "descricao": "Prazo limite para pedido de isenção da taxa de inscrição.",
                }
            )
        if dt_ini or dt_fim:
            base_canonic.append(
                {
                    "evento": "Período de Inscrições",
                    "data_inicio": dt_ini or dt_fim,
                    "data_fim": dt_fim or dt_ini,
                    "descricao": f"Inscrições junto à banca {concurso.get('banca') or 'organizadora'}.",
                }
            )
        if dt_fim:
            base_canonic.append(
                {
                    "evento": "Último Dia de Inscrição e Conferência de Boleto/GRU",
                    "data_inicio": dt_fim,
                    "data_fim": dt_fim,
                    "descricao": "Encerramento das inscrições; verifique o vencimento da taxa.",
                }
            )
        if dt_prv:
            base_canonic.append(
                {
                    "evento": "Aplicação da Prova Objetiva",
                    "data_inicio": dt_prv,
                    "data_fim": dt_prv,
                    "descricao": "Data principal de aplicação das provas presenciais.",
                }
            )

        cronograma_acumulado = mesclar_cronogramas(
            base_canonic,
            concurso.get("cronograma_detalhado") or [],
        )

        # 2. Se Gemini estiver configurado e houver texto adicional ou poucas etapas, audita com IA
        if self.is_configured and (texto_extra_edital.strip() or len(cronograma_acumulado) < 3):
            class AuditoriaCronogramaSchema(BaseModel):
                etapas: list[ItemCronogramaSchema] = Field(default_factory=list)

            prompt = (
                "Extraia e audite TODAS as datas e etapas verídicas do cronograma deste concurso público "
                "(inscrições, isenção, pagamento da taxa, locais de prova, prova objetiva, discursiva, "
                "gabarito, recursos, TAF/títulos/heteroidentificação e resultado final). "
                "NUNCA invente datas não mencionadas; use formato ISO YYYY-MM-DD.\n\n"
                f"Órgão: {concurso.get('orgao')} ({concurso.get('sigla') or ''})\n"
                f"Banca: {concurso.get('banca') or 'N/A'}\n"
                f"Datas conhecidas: início={dt_ini}, isenção={dt_ise}, fim={dt_fim}, prova={dt_prv}\n"
                f"Cronograma já registrado: {cronograma_acumulado}\n"
                f"Texto da publicação/edital:\n{texto_extra_edital[:9000]}"
            )
            try:
                resp = self.client.models.generate_content(
                    model=self.model_name,
                    contents=prompt,
                    config=types.GenerateContentConfig(
                        response_mime_type="application/json",
                        response_schema=AuditoriaCronogramaSchema,
                        temperature=0.0,
                    ),
                )
                parsed = (
                    resp.parsed
                    if isinstance(getattr(resp, "parsed", None), AuditoriaCronogramaSchema)
                    else AuditoriaCronogramaSchema.model_validate_json(resp.text or "{}")
                )
                novas_etapas = []
                for et in parsed.etapas:
                    d1 = sanitizar_data_iso(et.data_inicio)
                    d2 = sanitizar_data_iso(et.data_fim)
                    if et.evento and (d1 or et.descricao):
                        novas_etapas.append(
                            {
                                "evento": et.evento,
                                "data_inicio": d1,
                                "data_fim": d2 or d1,
                                "descricao": et.descricao,
                            }
                        )
                if novas_etapas:
                    cronograma_acumulado = mesclar_cronogramas(
                        cronograma_acumulado, novas_etapas
                    )
            except Exception as exc:
                logger.warning("Auditoria IA de cronograma usou base determinística: %s", exc)

        return cronograma_acumulado
