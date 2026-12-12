"""
Cliente e Repositório de Dados Supabase (PostgreSQL).

Responsável por todas as operações CRUD, Full-Text Search, upsert inteligente
de concursos (preservando dados anteriores em retificações parciais) e gestão
das tabelas `edicoes_dou`, `concursos`, `movimentacoes_concurso`,
`meus_concursos` e `notificacoes_sistema`.
"""

from __future__ import annotations

import logging
import os
import re
import unicodedata
from datetime import date, datetime, timezone
from typing import Any, Optional

from dotenv import load_dotenv
from supabase import Client, create_client

load_dotenv()

logger = logging.getLogger(__name__)

CHAVE_COFRE_SISTEMA = "__radardou_system_vault__"
_COFRE_MEMORIA_LOCAL: dict[str, Any] = {}


def normalizar_slug(texto: Optional[str]) -> str:
    """Remove acentos, caracteres especiais e padroniza string para chave única."""
    if not texto:
        return ""
    sem_acento = (
        unicodedata.normalize("NFKD", texto)
        .encode("ascii", "ignore")
        .decode("ascii")
        .lower()
    )
    limpo = re.sub(r"[^a-z0-9]+", "-", sem_acento).strip("-")
    # Remove stopwords institucionais redundantes no início para melhorar match
    limpo = re.sub(r"^(concurso-publico-|processo-seletivo-|edital-)", "", limpo)
    return limpo


def gerar_chave_unica_concurso(orgao: str, sigla: Optional[str] = None) -> str:
    """
    Gera identificador determinístico de um órgão/certame para permitir upsert
    confiável quando saem retificações, resultados ou homologações posteriores.
    """
    slug_orgao = normalizar_slug(orgao)
    slug_sigla = normalizar_slug(sigla)
    if slug_sigla and slug_orgao:
        if slug_orgao == slug_sigla:
            return slug_orgao
        return f"{slug_sigla}__{slug_orgao[:70]}"
    return slug_orgao[:85] or slug_sigla or "concurso-indefinido"


def mesclar_cronogramas(
    cronograma_atual: Optional[list[dict[str, Any]]],
    cronograma_novo: Optional[list[dict[str, Any]]],
) -> list[dict[str, Any]]:
    """
    Mescla o cronograma existente com novos marcos extraídos (ex: em retificações).
    Eventos com o mesmo nome normalizado têm suas datas atualizadas sem apagar
    as demais etapas já cadastradas do edital original.
    """
    mapa: dict[str, dict[str, Any]] = {}

    for item in cronograma_atual or []:
        if not isinstance(item, dict) or not item.get("evento"):
            continue
        chave = normalizar_slug(str(item["evento"]))
        if chave:
            mapa[chave] = dict(item)

    for item in cronograma_novo or []:
        if not isinstance(item, dict) or not item.get("evento"):
            continue
        chave = normalizar_slug(str(item["evento"]))
        if not chave:
            continue
        if chave in mapa:
            acumulado = mapa[chave]
            for campo in ("evento", "data_inicio", "data_fim", "descricao"):
                valor = item.get(campo)
                if valor:
                    acumulado[campo] = valor
        else:
            mapa[chave] = dict(item)

    resultado = list(mapa.values())
    resultado.sort(key=lambda x: str(x.get("data_inicio") or "9999-12-31"))
    return resultado


class SupabaseService:
    """Camada de acesso a dados encapsulando o cliente oficial `supabase-py`."""

    def __init__(
        self,
        supabase_url: Optional[str] = None,
        supabase_key: Optional[str] = None,
    ) -> None:
        self.url = (supabase_url or os.getenv("SUPABASE_URL") or "").strip()
        self.key = (supabase_key or os.getenv("SUPABASE_KEY") or "").strip()
        self._client: Optional[Client] = None

        if self.is_configured:
            try:
                self._client = create_client(self.url, self.key)
            except Exception as exc:
                logger.error("Falha ao inicializar cliente Supabase: %s", exc)
                self._client = None

    @property
    def is_configured(self) -> bool:
        """Verifica se as credenciais reais do Supabase foram preenchidas."""
        if not self.url or not self.key:
            return False
        if "seu-projeto-id" in self.url or "sua_supabase" in self.key:
            return False
        return self.url.startswith("http")

    @property
    def client(self) -> Client:
        if not self._client:
            raise RuntimeError(
                "Supabase não está configurado. Defina SUPABASE_URL e SUPABASE_KEY no arquivo .env."
            )
        return self._client

    # =========================================================================
    # 1. EDIÇÕES DO DOU (`edicoes_dou`)
    # =========================================================================

    def upsert_edicao_dou(
        self,
        data_publicacao: date | str,
        edicao: str,
        url_pdf_completo: str,
        resumo_geral_dia: str,
    ) -> dict[str, Any]:
        """Cria ou atualiza o registro diário do DOU (sem armazenar PDFs no banco)."""
        data_iso = (
            data_publicacao.isoformat()
            if isinstance(data_publicacao, date)
            else str(data_publicacao)
        )
        edicao_valida = (
            edicao
            if edicao in ("Ordinária", "Extra", "Ordinária e Extra")
            else "Ordinária"
        )

        existente = self.obter_edicao_por_data(data_iso)
        if existente:
            edicao_anterior = existente.get("edicao", "Ordinária")
            if edicao_anterior != edicao_valida and "e Extra" not in edicao_anterior:
                edicao_valida = "Ordinária e Extra"

        payload = {
            "data_publicacao": data_iso,
            "edicao": edicao_valida,
            "url_pdf_completo": url_pdf_completo,
            "resumo_geral_dia": resumo_geral_dia,
        }

        resp = (
            self.client.table("edicoes_dou")
            .upsert(payload, on_conflict="data_publicacao")
            .execute()
        )
        salvo = resp.data[0]
        self.registrar_links_permanentes(
            [
                {
                    "url": url_pdf_completo,
                    "titulo": f"DOU Edição {edicao_valida} ({data_iso})",
                    "categoria": "CADERNO_DOU",
                    "orgao_ou_secao": "Imprensa Nacional — DOU",
                    "data_referencia": data_iso,
                }
            ]
        )
        return salvo

    def obter_edicao_por_data(self, data_iso: str) -> Optional[dict[str, Any]]:
        if not self.is_configured:
            return None
        resp = (
            self.client.table("edicoes_dou")
            .select("*")
            .eq("data_publicacao", data_iso)
            .limit(1)
            .execute()
        )
        return resp.data[0] if resp.data else None

    def obter_ultima_edicao_dou(self) -> Optional[dict[str, Any]]:
        if not self.is_configured:
            return None
        resp = (
            self.client.table("edicoes_dou")
            .select("*")
            .order("data_publicacao", desc=True)
            .limit(1)
            .execute()
        )
        return resp.data[0] if resp.data else None

    def listar_edicoes_dou(
        self,
        busca: Optional[str] = None,
        limite: int = 45,
    ) -> list[dict[str, Any]]:
        if not self.is_configured:
            return []
        query = self.client.table("edicoes_dou").select("*")
        if busca and busca.strip():
            termo = busca.strip()
            query = query.ilike("resumo_geral_dia", f"%{termo}%")
        resp = query.order("data_publicacao", desc=True).limit(limite).execute()
        return resp.data or []

    # =========================================================================
    # 2. CONCURSOS (`concursos`) & UPSERT INTELIGENTE EM RETIFICAÇÕES
    # =========================================================================

    def localizar_concurso_existente(
        self,
        orgao: str,
        sigla: Optional[str],
    ) -> Optional[dict[str, Any]]:
        """
        Localiza um concurso já registrado no banco por chave única normalizada,
        sigla+órgão (incluindo variações com/sem hífen como PCAC vs PC-AC) ou nome do órgão.
        """
        chave = gerar_chave_unica_concurso(orgao, sigla)

        # 1. Busca direta por chave_unica
        resp = (
            self.client.table("concursos")
            .select("*")
            .eq("chave_unica", chave)
            .limit(1)
            .execute()
        )
        if resp.data:
            return resp.data[0]

        # 2. Busca por nome exato do órgão (case-insensitive)
        resp_orgao = (
            self.client.table("concursos")
            .select("*")
            .ilike("orgao", orgao.strip())
            .order("atualizado_em", desc=True)
            .limit(1)
            .execute()
        )
        if resp_orgao.data:
            return resp_orgao.data[0]

        # 3. Busca por sigla (incluindo variante com/sem hífen: PCAC <-> PC-AC)
        if sigla and len(sigla.strip()) >= 2:
            sigla_limpa = sigla.strip().upper()
            sigla_compacta = re.sub(r"[^A-Z0-9]", "", sigla_limpa)
            variantes = {sigla_limpa, sigla_compacta}
            if len(sigla_compacta) >= 4 and sigla_compacta.endswith("AC") and "-" not in sigla_limpa:
                variantes.add(f"{sigla_compacta[:-2]}-AC")

            candidatos: list[dict[str, Any]] = []
            for var in variantes:
                r_var = (
                    self.client.table("concursos")
                    .select("*")
                    .ilike("sigla", var)
                    .order("atualizado_em", desc=True)
                    .limit(5)
                    .execute()
                )
                candidatos.extend(r_var.data or [])

            slug_alvo = re.sub(r"-(pcac|sead-ac|ac)$", "", normalizar_slug(orgao))
            for candidato in candidatos:
                sigla_cand_comp = re.sub(r"[^A-Z0-9]", "", str(candidato.get("sigla") or "").upper())
                slug_cand = normalizar_slug(candidato.get("orgao"))
                if sigla_cand_comp and sigla_cand_comp == sigla_compacta and len(sigla_compacta) >= 3:
                    if not slug_alvo or not slug_cand or slug_alvo[:18] in slug_cand or slug_cand[:18] in slug_alvo:
                        return candidato

        return None

    def upsert_concurso_inteligente(
        self,
        edicao_id: Optional[str],
        dados: dict[str, Any],
    ) -> tuple[dict[str, Any], bool, list[str]]:
        """
        Insere novo concurso ou atualiza concurso existente preservando campos
        anteriores e blindando retificações contra regressão por notícias antigas de abertura.
        """
        orgao = (dados.get("orgao") or "").strip()
        sigla = (dados.get("sigla") or "").strip() or None
        chave_unica = gerar_chave_unica_concurso(orgao, sigla)

        existente = self.localizar_concurso_existente(orgao, sigla)
        mudancas: list[str] = []

        if not existente:
            dados_comp_novo = dict(dados.get("dados_completos") or {})
            if dados.get("link_edital"):
                dados_comp_novo["historico_links"] = [
                    {
                        "url": dados["link_edital"],
                        "rotulo": dados.get("tipo_movimentacao") or "EDITAL_OFICIAL",
                        "registrado_em": datetime.now(timezone.utc).isoformat(),
                    }
                ]
            payload_novo = {
                "edicao_id": edicao_id,
                "chave_unica": chave_unica,
                "orgao": orgao,
                "sigla": sigla,
                "banca": dados.get("banca"),
                "status": dados.get("status") or "PREVISTO",
                "tem_vaga_acre": bool(dados.get("tem_vaga_acre", False)),
                "prova_no_acre": bool(dados.get("prova_no_acre", False)),
                "estados_abrangencia": dados.get("estados_abrangencia") or [],
                "vagas_totais": dados.get("vagas_totais") or 0,
                "salario_min": dados.get("salario_min"),
                "salario_max": dados.get("salario_max"),
                "escolaridade": dados.get("escolaridade"),
                "data_inicio_inscricao": dados.get("data_inicio_inscricao"),
                "data_fim_inscricao": dados.get("data_fim_inscricao"),
                "data_isencao": dados.get("data_isencao"),
                "data_prova": dados.get("data_prova"),
                "link_edital": dados.get("link_edital"),
                "cronograma_detalhado": dados.get("cronograma_detalhado") or [],
                "dados_completos": dados_comp_novo,
            }
            resp = self.client.table("concursos").insert(payload_novo).execute()
            criado_reg = resp.data[0]
            if dados.get("link_edital"):
                cat_link = (
                    "ATO_PREPARATORIO"
                    if payload_novo["status"] in ("PREVISTO", "AUTORIZADO")
                    else ("RETIFICACAO" if dados.get("tipo_movimentacao") == "RETIFICACAO" else "EDITAL_CONCURSO")
                )
                self.registrar_links_permanentes(
                    [
                        {
                            "url": str(dados["link_edital"]),
                            "titulo": f"{sigla + ' — ' if sigla else ''}{orgao}",
                            "categoria": cat_link,
                            "orgao_ou_secao": sigla or orgao,
                            "data_referencia": date.today().isoformat(),
                        }
                    ]
                )
            return criado_reg, True, ["Novo concurso registrado no Radar DOU"]

        dados_antigos = dict(existente.get("dados_completos") or {})
        dados_novos = dict(dados.get("dados_completos") or {})
        eh_verificado = bool(dados_novos.get("verificado_rigoroso"))

        fonte_portal_abertura = (
            dados_novos.get("fonte_coleta") == "PORTAL_CONCURSOS_ATIVOS"
            and dados.get("tipo_movimentacao") != "RETIFICACAO"
            and not eh_verificado
        )
        fonte_portal_previsto = (
            dados_novos.get("fonte_coleta") == "PORTAL_CONCURSOS_PREVISTOS"
            and not eh_verificado
        )
        existente_retificado = (
            dados_antigos.get("ultimo_tipo_movimentacao") == "RETIFICACAO"
            or bool(dados_antigos.get("verificado_rigoroso"))
        )

        campos_monitorados = {
            "status": "Status",
            "banca": "Banca organizadora",
            "vagas_totais": "Vagas totais",
            "data_inicio_inscricao": "Início das inscrições",
            "data_fim_inscricao": "Fim das inscrições",
            "data_isencao": "Prazo de isenção",
            "data_prova": "Data da prova",
        }

        payload_update: dict[str, Any] = {
            "edicao_id": edicao_id or existente.get("edicao_id"),
            "chave_unica": chave_unica if eh_verificado else (existente.get("chave_unica") or chave_unica),
            "atualizado_em": datetime.now(timezone.utc).isoformat(),
        }
        if eh_verificado and orgao:
            payload_update["orgao"] = orgao

        campos_atualizaveis = [
            "sigla",
            "banca",
            "status",
            "vagas_totais",
            "salario_min",
            "salario_max",
            "escolaridade",
            "data_inicio_inscricao",
            "data_fim_inscricao",
            "data_isencao",
            "data_prova",
            "link_edital",
        ]

        campos_datas_prorrogaveis = {"data_fim_inscricao", "data_isencao", "data_prova"}
        status_antigo = str(existente.get("status") or "")

        for campo in campos_atualizaveis:
            novo_valor = dados.get(campo)
            valor_antigo = existente.get(campo)

            # Em auditoria rigorosa, permite limpar salários/vagas antes estimados não oficiais
            if eh_verificado and campo in ("salario_min", "salario_max", "vagas_totais") and campo in dados:
                if novo_valor != valor_antigo:
                    payload_update[campo] = novo_valor
                continue

            if novo_valor is None or novo_valor == "" or novo_valor == 0:
                continue

            # Impede que notícia pré-edital rebaixe concurso que já tem edital aberto ou em andamento
            if not eh_verificado and campo == "status":
                if status_antigo in ("INSCRICOES_ABERTAS", "EM_ANDAMENTO", "ENCERRADO") and novo_valor in ("PREVISTO", "AUTORIZADO"):
                    continue

            if fonte_portal_previsto and status_antigo in ("INSCRICOES_ABERTAS", "EM_ANDAMENTO", "ENCERRADO"):
                continue

            if fonte_portal_abertura:
                if campo in campos_datas_prorrogaveis and valor_antigo and str(novo_valor) < str(valor_antigo):
                    continue
                if existente_retificado and campo in ("link_edital", "sigla", "status", "data_prova", "data_fim_inscricao", "data_isencao"):
                    continue

            if str(novo_valor) != str(valor_antigo):
                if campo in campos_monitorados:
                    rotulo = campos_monitorados[campo]
                    ant_fmt = valor_antigo if valor_antigo not in (None, "") else "não definido"
                    mudancas.append(f"{rotulo}: {ant_fmt} -> {novo_valor}")
                payload_update[campo] = novo_valor

        novo_vaga_ac = bool(existente.get("tem_vaga_acre")) or bool(dados.get("tem_vaga_acre"))
        novo_prova_ac = bool(existente.get("prova_no_acre")) or bool(dados.get("prova_no_acre"))
        if novo_vaga_ac != bool(existente.get("tem_vaga_acre")):
            mudancas.append("Confirmadas vagas para o Acre (AC)")
        if novo_prova_ac != bool(existente.get("prova_no_acre")):
            mudancas.append("Confirmada aplicação de provas no Acre (AC)")
        payload_update["tem_vaga_acre"] = novo_vaga_ac
        payload_update["prova_no_acre"] = novo_prova_ac

        ufs_atuais = set(existente.get("estados_abrangencia") or [])
        ufs_novas = set(dados.get("estados_abrangencia") or [])
        payload_update["estados_abrangencia"] = sorted(ufs_atuais | ufs_novas)

        if eh_verificado and dados.get("cronograma_detalhado"):
            payload_update["cronograma_detalhado"] = list(dados["cronograma_detalhado"])
        elif (fonte_portal_abertura or fonte_portal_previsto) and existente_retificado:
            payload_update["cronograma_detalhado"] = list(existente.get("cronograma_detalhado") or [])
        else:
            payload_update["cronograma_detalhado"] = mesclar_cronogramas(
                existente.get("cronograma_detalhado"),
                dados.get("cronograma_detalhado"),
            )

        # Preserva histórico permanente de todos os links já associados ao concurso
        hist_links: list[dict[str, Any]] = list(dados_antigos.get("historico_links") or [])
        urls_hist = {str(item.get("url")) for item in hist_links if isinstance(item, dict) and item.get("url")}
        for url_cand, rotulo_cand in (
            (existente.get("link_edital"), "PUBLICACAO_ANTERIOR"),
            (dados.get("link_edital"), dados.get("tipo_movimentacao") or "PUBLICACAO_ATUAL"),
        ):
            if url_cand and str(url_cand) not in urls_hist:
                hist_links.append(
                    {
                        "url": str(url_cand),
                        "rotulo": str(rotulo_cand),
                        "registrado_em": datetime.now(timezone.utc).isoformat(),
                    }
                )
                urls_hist.add(str(url_cand))

        if (fonte_portal_abertura or fonte_portal_previsto) and existente_retificado:
            for k, v in dados_novos.items():
                if v is not None and k not in ("ultimo_resumo_ia", "ultimo_tipo_movimentacao"):
                    dados_antigos.setdefault(k, v)
        else:
            dados_antigos.update({k: v for k, v in dados_novos.items() if v is not None})
        dados_antigos["historico_links"] = hist_links
        payload_update["dados_completos"] = dados_antigos

        resp = (
            self.client.table("concursos")
            .update(payload_update)
            .eq("id", existente["id"])
            .execute()
        )
        atualizado_reg = resp.data[0]

        if dados.get("link_edital"):
            st_final = payload_update.get("status") or status_antigo
            cat_link = (
                "ATO_PREPARATORIO"
                if st_final in ("PREVISTO", "AUTORIZADO")
                else ("RETIFICACAO" if dados.get("tipo_movimentacao") == "RETIFICACAO" else "EDITAL_CONCURSO")
            )
            self.registrar_links_permanentes(
                [
                    {
                        "url": str(dados["link_edital"]),
                        "titulo": f"{(sigla or existente.get('sigla') or '') + ' — ' if (sigla or existente.get('sigla')) else ''}{orgao}",
                        "categoria": cat_link,
                        "orgao_ou_secao": sigla or existente.get("sigla") or orgao,
                        "data_referencia": date.today().isoformat(),
                    }
                ]
            )

        return atualizado_reg, False, mudancas

    def atualizar_cronograma_concurso(
        self,
        concurso_id: str,
        cronograma_detalhado: list[dict[str, Any]],
    ) -> Optional[dict[str, Any]]:
        """Atualiza o cronograma completo auditado pela IA ao programar um concurso."""
        if not self.is_configured:
            return None
        resp = (
            self.client.table("concursos")
            .update(
                {
                    "cronograma_detalhado": cronograma_detalhado,
                    "atualizado_em": datetime.now(timezone.utc).isoformat(),
                }
            )
            .eq("id", concurso_id)
            .execute()
        )
        return resp.data[0] if resp.data else None

    def listar_concursos(
        self,
        busca: Optional[str] = None,
        uf: Optional[str] = None,
        banca: Optional[str] = None,
        escolaridade: Optional[str] = None,
        status: Optional[str] = None,
        apenas_acre: bool = False,
        aba: Optional[str] = None,
        limite: int = 120,
    ) -> list[dict[str, Any]]:
        """Consulta concursos com suporte a Full-Text Search e múltiplos filtros."""
        if not self.is_configured:
            return []

        def aplicar_filtros(q: Any, usar_fts: bool = True) -> Any:
            q = q.neq("chave_unica", CHAVE_COFRE_SISTEMA)
            if apenas_acre or aba == "radar_acre":
                q = q.or_("tem_vaga_acre.eq.true,prova_no_acre.eq.true")

            if aba == "em_andamento":
                q = q.in_("status", ["INSCRICOES_ABERTAS", "EM_ANDAMENTO"])
            elif aba == "previstos":
                q = q.in_("status", ["PREVISTO", "AUTORIZADO"])

            if status and status.strip():
                q = q.eq("status", status.strip().upper())

            if uf and uf.strip():
                uf_upper = uf.strip().upper()
                if uf_upper == "AC":
                    q = q.or_(
                        "tem_vaga_acre.eq.true,prova_no_acre.eq.true,estados_abrangencia.cs.{AC},estados_abrangencia.cs.{NACIONAL}"
                    )
                else:
                    q = q.or_(
                        f"estados_abrangencia.cs.{{{uf_upper}}},estados_abrangencia.cs.{{NACIONAL}}"
                    )

            if banca and banca.strip():
                q = q.ilike("banca", f"%{banca.strip()}%")

            if escolaridade and escolaridade.strip():
                q = q.ilike("escolaridade", f"%{escolaridade.strip()}%")

            if busca and busca.strip():
                termo = busca.strip()
                if usar_fts:
                    q = q.text_search(
                        "fts_busca",
                        termo,
                        options={"config": "portuguese", "type": "websearch"},
                    )
                else:
                    termo_limpo = re.sub(r"[,()]", " ", termo).strip()
                    q = q.or_(
                        f"orgao.ilike.%{termo_limpo}%,sigla.ilike.%{termo_limpo}%,banca.ilike.%{termo_limpo}%"
                    )
            return q

        try:
            query = aplicar_filtros(
                self.client.table("concursos").select("*"),
                usar_fts=bool(busca and len(busca.strip()) >= 3),
            )
            resp = query.order("atualizado_em", desc=True).limit(limite).execute()
            resultados = resp.data or []
            # Se FTS não encontrou correspondência exata (ex: prefixo curto), faz fallback ILIKE
            if not resultados and busca and busca.strip():
                query_fb = aplicar_filtros(
                    self.client.table("concursos").select("*"),
                    usar_fts=False,
                )
                resp_fb = query_fb.order("atualizado_em", desc=True).limit(limite).execute()
                resultados = resp_fb.data or []
            return resultados
        except Exception as exc:
            logger.warning("Fallback de busca em listar_concursos (%s)", exc)
            query_fb = aplicar_filtros(
                self.client.table("concursos").select("*"),
                usar_fts=False,
            )
            resp_fb = query_fb.order("atualizado_em", desc=True).limit(limite).execute()
            return resp_fb.data or []

    def obter_concurso_detalhado(self, concurso_id: str) -> Optional[dict[str, Any]]:
        """Retorna os dados do concurso enriquecidos com histórico de movimentações e vínculo pessoal."""
        if not self.is_configured:
            return None

        resp = (
            self.client.table("concursos")
            .select("*")
            .eq("id", concurso_id)
            .limit(1)
            .execute()
        )
        if not resp.data:
            return None

        concurso = dict(resp.data[0])
        movs = (
            self.client.table("movimentacoes_concurso")
            .select("*")
            .eq("concurso_id", concurso_id)
            .order("data_movimentacao", desc=True)
            .order("criado_em", desc=True)
            .execute()
        )
        concurso["movimentacoes"] = movs.data or []

        meu = self.obter_meu_concurso_por_concurso_id(concurso_id)
        concurso["meu_concurso"] = meu
        return concurso

    # =========================================================================
    # 3. MOVIMENTAÇÕES DO CONCURSO (`movimentacoes_concurso`)
    # =========================================================================

    def registrar_movimentacao(
        self,
        concurso_id: str,
        edicao_id: Optional[str],
        tipo: str,
        data_movimentacao: date | str,
        resumo_ia: str,
    ) -> tuple[dict[str, Any], bool]:
        """
        Registra uma movimentação (edital, retificação, comissão, etc.) evitando
        duplicatas idênticas na mesma edição/data quando o worker roda 2x ao dia.
        """
        data_iso = (
            data_movimentacao.isoformat()
            if isinstance(data_movimentacao, date)
            else str(data_movimentacao)
        )

        # Verifica idempotência no mesmo dia para o mesmo concurso e tipo
        existentes = (
            self.client.table("movimentacoes_concurso")
            .select("*")
            .eq("concurso_id", concurso_id)
            .eq("tipo", tipo)
            .eq("data_movimentacao", data_iso)
            .execute()
        )
        for mov in existentes.data or []:
            if normalizar_slug(mov.get("resumo_ia", "")[:90]) == normalizar_slug(resumo_ia[:90]):
                return mov, False

        payload = {
            "concurso_id": concurso_id,
            "edicao_id": edicao_id,
            "tipo": tipo,
            "data_movimentacao": data_iso,
            "resumo_ia": resumo_ia,
        }
        resp = self.client.table("movimentacoes_concurso").insert(payload).execute()
        return resp.data[0], True

    def listar_movimentacoes_recentes(self, limite: int = 20) -> list[dict[str, Any]]:
        if not self.is_configured:
            return []
        resp = (
            self.client.table("movimentacoes_concurso")
            .select("*, concursos(id, orgao, sigla, status, tem_vaga_acre, prova_no_acre)")
            .order("data_movimentacao", desc=True)
            .order("criado_em", desc=True)
            .limit(limite)
            .execute()
        )
        return resp.data or []

    # =========================================================================
    # 4. MEUS CONCURSOS (`meus_concursos`)
    # =========================================================================

    def listar_meus_concursos(self) -> list[dict[str, Any]]:
        """Lista todos os concursos salvos pelo usuário junto com dados completos e histórico."""
        if not self.is_configured:
            return []

        resp = (
            self.client.table("meus_concursos")
            .select("*, concursos(*)")
            .order("criado_em", desc=True)
            .execute()
        )
        itens = resp.data or []
        concurso_ids = [item["concurso_id"] for item in itens if item.get("concurso_id")]

        mapa_movs: dict[str, list[dict[str, Any]]] = {cid: [] for cid in concurso_ids}
        if concurso_ids:
            movs_resp = (
                self.client.table("movimentacoes_concurso")
                .select("*")
                .in_("concurso_id", concurso_ids)
                .order("data_movimentacao", desc=True)
                .order("criado_em", desc=True)
                .execute()
            )
            for mov in movs_resp.data or []:
                cid = mov.get("concurso_id")
                if cid in mapa_movs:
                    mapa_movs[cid].append(mov)

        for item in itens:
            cid = item.get("concurso_id")
            item["movimentacoes"] = mapa_movs.get(cid, [])

        return itens

    def obter_meu_concurso_por_concurso_id(
        self, concurso_id: str
    ) -> Optional[dict[str, Any]]:
        if not self.is_configured:
            return None
        resp = (
            self.client.table("meus_concursos")
            .select("*")
            .eq("concurso_id", concurso_id)
            .limit(1)
            .execute()
        )
        return resp.data[0] if resp.data else None

    def adicionar_meu_concurso(
        self,
        concurso_id: str,
        nivel_interesse: str = "ESTUDANDO",
        notas_pessoais: Optional[str] = None,
    ) -> dict[str, Any]:
        payload = {
            "concurso_id": concurso_id,
            "nivel_interesse": nivel_interesse,
            "notas_pessoais": notas_pessoais,
        }
        resp = (
            self.client.table("meus_concursos")
            .upsert(payload, on_conflict="concurso_id")
            .execute()
        )
        return resp.data[0]

    def atualizar_meu_concurso(
        self,
        concurso_id: str,
        nivel_interesse: Optional[str] = None,
        notas_pessoais: Optional[str] = None,
    ) -> Optional[dict[str, Any]]:
        payload: dict[str, Any] = {}
        if nivel_interesse is not None:
            payload["nivel_interesse"] = nivel_interesse
        if notas_pessoais is not None:
            payload["notas_pessoais"] = notas_pessoais

        if not payload:
            return self.obter_meu_concurso_por_concurso_id(concurso_id)

        resp = (
            self.client.table("meus_concursos")
            .update(payload)
            .eq("concurso_id", concurso_id)
            .execute()
        )
        return resp.data[0] if resp.data else None

    def atualizar_alertas_colisao_em_lote(
        self, mapa_alertas: dict[str, Optional[str]]
    ) -> None:
        """Sincroniza o campo `alerta_colisao` para todos os itens de `meus_concursos`."""
        if not self.is_configured:
            return
        for concurso_id, texto_alerta in mapa_alertas.items():
            self.client.table("meus_concursos").update(
                {"alerta_colisao": texto_alerta}
            ).eq("concurso_id", concurso_id).execute()

    def remover_meu_concurso(self, concurso_id: str) -> bool:
        resp = (
            self.client.table("meus_concursos")
            .delete()
            .eq("concurso_id", concurso_id)
            .execute()
        )
        return bool(resp.data)

    # =========================================================================
    # 5. NOTIFICAÇÕES DO SISTEMA (`notificacoes_sistema`)
    # =========================================================================

    def criar_notificacao(
        self,
        tipo: str,
        titulo: str,
        mensagem: str,
        link_referencia: Optional[str] = None,
    ) -> dict[str, Any]:
        payload = {
            "tipo": tipo,
            "titulo": titulo,
            "mensagem": mensagem,
            "link_referencia": link_referencia,
            "lida": False,
        }
        resp = self.client.table("notificacoes_sistema").insert(payload).execute()
        return resp.data[0]

    def listar_notificacoes(
        self,
        apenas_nao_lidas: bool = False,
        limite: int = 30,
    ) -> list[dict[str, Any]]:
        if not self.is_configured:
            return []
        query = self.client.table("notificacoes_sistema").select("*")
        if apenas_nao_lidas:
            query = query.eq("lida", False)
        resp = query.order("criado_em", desc=True).limit(limite).execute()
        return resp.data or []

    def contar_notificacoes_nao_lidas(self) -> int:
        if not self.is_configured:
            return 0
        resp = (
            self.client.table("notificacoes_sistema")
            .select("id", count="exact")
            .eq("lida", False)
            .execute()
        )
        return int(resp.count or 0)

    def marcar_notificacao_lida(self, notificacao_id: str) -> Optional[dict[str, Any]]:
        resp = (
            self.client.table("notificacoes_sistema")
            .update({"lida": True})
            .eq("id", notificacao_id)
            .execute()
        )
        return resp.data[0] if resp.data else None

    def marcar_todas_notificacoes_lidas(self) -> int:
        resp = (
            self.client.table("notificacoes_sistema")
            .update({"lida": True})
            .eq("lida", False)
            .execute()
        )
        return len(resp.data or [])

    # =========================================================================
    # 6. MÉTRICAS CONSOLIDADAS DO DASHBOARD
    # =========================================================================

    def obter_metricas_dashboard(self) -> dict[str, Any]:
        """Calcula indicadores rápidos para o cabeçalho do painel web."""
        if not self.is_configured:
            return {
                "total_concursos": 0,
                "inscricoes_abertas": 0,
                "previstos_autorizados": 0,
                "radar_acre": 0,
                "meus_concursos": 0,
                "colisoes_ativas": 0,
                "notificacoes_nao_lidas": 0,
            }

        todos = (
            self.client.table("concursos")
            .select("id, chave_unica, status, tem_vaga_acre, prova_no_acre")
            .neq("chave_unica", CHAVE_COFRE_SISTEMA)
            .execute()
            .data
            or []
        )
        meus = (
            self.client.table("meus_concursos")
            .select("id, alerta_colisao")
            .execute()
            .data
            or []
        )

        inscricoes_abertas = sum(
            1 for c in todos if c.get("status") in ("INSCRICOES_ABERTAS", "EM_ANDAMENTO")
        )
        previstos = sum(
            1 for c in todos if c.get("status") in ("PREVISTO", "AUTORIZADO")
        )
        radar_acre = sum(
            1 for c in todos if c.get("tem_vaga_acre") or c.get("prova_no_acre")
        )
        colisoes = sum(1 for m in meus if m.get("alerta_colisao"))

        return {
            "total_concursos": len(todos),
            "inscricoes_abertas": inscricoes_abertas,
            "previstos_autorizados": previstos,
            "radar_acre": radar_acre,
            "meus_concursos": len(meus),
            "colisoes_ativas": colisoes,
            "notificacoes_nao_lidas": self.contar_notificacoes_nao_lidas(),
        }

    # =========================================================================
    # 7. COFRE PERSISTENTE (GOOGLE CLOUD OAUTH, SENTINELA DOU & ACERVO DE LINKS)
    # =========================================================================

    def ler_cofre_sistema(self) -> dict[str, Any]:
        """
        Lê configurações persistentes (tokens OAuth2 do Google Cloud, estado da
        Sentinela DOU e acervo permanente de links) direto do PostgreSQL sem exigir
        migração manual em bancos já criados.
        """
        if not self.is_configured or not self._client:
            return dict(_COFRE_MEMORIA_LOCAL)

        try:
            resp = (
                self.client.table("concursos")
                .select("id, dados_completos")
                .eq("chave_unica", CHAVE_COFRE_SISTEMA)
                .limit(1)
                .execute()
            )
            if resp.data:
                return dict(resp.data[0].get("dados_completos") or {})
        except Exception as exc:
            logger.debug("Fallback memória ao ler cofre do sistema: %s", exc)

        return dict(_COFRE_MEMORIA_LOCAL)

    def salvar_cofre_sistema(self, dados_parciais: dict[str, Any]) -> dict[str, Any]:
        """Mescla e persiste estado no cofre JSONB do PostgreSQL (e cache local)."""
        atual = self.ler_cofre_sistema()
        atual.update(dados_parciais)
        _COFRE_MEMORIA_LOCAL.update(atual)

        if not self.is_configured or not self._client:
            return atual

        try:
            resp = (
                self.client.table("concursos")
                .select("id")
                .eq("chave_unica", CHAVE_COFRE_SISTEMA)
                .limit(1)
                .execute()
            )
            if resp.data:
                self.client.table("concursos").update(
                    {
                        "dados_completos": atual,
                        "atualizado_em": datetime.now(timezone.utc).isoformat(),
                    }
                ).eq("id", resp.data[0]["id"]).execute()
            else:
                self.client.table("concursos").insert(
                    {
                        "chave_unica": CHAVE_COFRE_SISTEMA,
                        "orgao": "Cofre Interno Radar DOU",
                        "sigla": "SYS",
                        "status": "ENCERRADO",
                        "dados_completos": atual,
                    }
                ).execute()
        except Exception as exc:
            logger.warning("Aviso ao persistir cofre do sistema no Supabase: %s", exc)

        return atual

    def registrar_links_permanentes(self, novos_links: list[dict[str, Any]]) -> int:
        """
        Grava links de forma permanente e cumulativa (append-only por URL) para
        garantir que todo link registrado de hoje em diante continue sempre disponível.
        """
        if not novos_links:
            return 0

        try:
            cofre = self.ler_cofre_sistema()
            acervo_atual: list[dict[str, Any]] = list(cofre.get("acervo_links") or [])
            mapa_por_url: dict[str, dict[str, Any]] = {
                str(x.get("url")).strip(): x
                for x in acervo_atual
                if isinstance(x, dict) and x.get("url")
            }

            adicionados = 0
            agora_iso = datetime.now(timezone.utc).isoformat()
            hoje_iso = date.today().isoformat()

            for item in novos_links:
                url = str(item.get("url") or "").strip()
                if not url or not (url.startswith("http") or url.startswith("/api/dou/")):
                    continue
                if url in mapa_por_url:
                    continue

                registro = {
                    "url": url,
                    "titulo": str(item.get("titulo") or url).strip(),
                    "categoria": str(item.get("categoria") or "EDITAL_CONCURSO").strip(),
                    "orgao_ou_secao": str(item.get("orgao_ou_secao") or "DOU").strip(),
                    "data_referencia": str(item.get("data_referencia") or hoje_iso)[:10],
                    "registrado_em": str(item.get("registrado_em") or agora_iso),
                }
                acervo_atual.append(registro)
                mapa_por_url[url] = registro
                adicionados += 1

            if adicionados > 0:
                self.salvar_cofre_sistema({"acervo_links": acervo_atual})
            return adicionados
        except Exception as exc:
            logger.debug("Registro de links ignorado em mock/teste: %s", exc)
            return 0

    def listar_links_permanentes(
        self,
        busca: Optional[str] = None,
        categoria: Optional[str] = None,
        limite: int = 400,
    ) -> list[dict[str, Any]]:
        cofre = self.ler_cofre_sistema()
        lista: list[dict[str, Any]] = list(cofre.get("acervo_links") or [])

        if categoria and categoria.strip() and categoria.upper() != "TODAS":
            cat_up = categoria.strip().upper()
            lista = [x for x in lista if str(x.get("categoria") or "").upper() == cat_up]

        if busca and busca.strip():
            termo = normalizar_slug(busca).replace("-", " ")
            filtrada = []
            for x in lista:
                alvo = normalizar_slug(
                    f"{x.get('titulo', '')} {x.get('orgao_ou_secao', '')} {x.get('data_referencia', '')} {x.get('categoria', '')}"
                ).replace("-", " ")
                if termo in alvo:
                    filtrada.append(x)
            lista = filtrada

        lista.sort(
            key=lambda x: (
                str(x.get("data_referencia") or ""),
                str(x.get("registrado_em") or ""),
            ),
            reverse=True,
        )
        return lista[:limite]


_instancia_padrao: Optional[SupabaseService] = None


def get_supabase_service() -> SupabaseService:
    """Retorna instância singleton reutilizável do SupabaseService."""
    global _instancia_padrao
    if _instancia_padrao is None:
        _instancia_padrao = SupabaseService()
    return _instancia_padrao
