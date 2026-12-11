"""
Armazenamento Interativo de Demonstração em Memória.

Ativado automaticamente APENAS enquanto `SUPABASE_URL` e `SUPABASE_KEY` ainda
não foram preenchidos no `.env`. Permite navegar, filtrar, adicionar/remover
concursos, testar colisão de datas, notificações e feed `.ics` imediatamente ao
abrir o painel pela primeira vez. Assim que o Supabase é configurado, este
módulo deixa de ser utilizado e 100% dos dados vêm do banco real.
"""

from __future__ import annotations

import copy
from datetime import date, datetime, timezone
from typing import Any, Optional

from services.calendar_service import detectar_colisoes_datas
from worker.dou_collector import construir_url_pdf_oficial_dou


class DemoMemoryStore:
    """Repositório em memória espelhando os métodos de leitura/interação do painel."""

    def __init__(self) -> None:
        hoje = date.today().isoformat()
        agora = datetime.now(timezone.utc).isoformat()
        url_pdf_hoje = construir_url_pdf_oficial_dou(date.today())

        self.edicoes: list[dict[str, Any]] = [
            {
                "id": "demo-ed-1",
                "data_publicacao": hoje,
                "edicao": "Ordinária",
                "url_pdf_completo": url_pdf_hoje,
                "resumo_geral_dia": (
                    "Modo Demonstração Interativo: 4 movimentações de destaque simuladas "
                    "(Edital UFAC com vagas em Rio Branco/AC, Retificação de cronograma do IBAMA "
                    "com provas em todas as capitais incluindo AC, Autorização da Polícia Federal e Comissão do IFAC)."
                ),
                "criado_em": agora,
            }
        ]

        self.concursos: list[dict[str, Any]] = [
            {
                "id": "demo-ufac",
                "edicao_id": "demo-ed-1",
                "orgao": "Universidade Federal do Acre",
                "sigla": "UFAC",
                "banca": "Cebraspe",
                "status": "INSCRICOES_ABERTAS",
                "tem_vaga_acre": True,
                "prova_no_acre": True,
                "estados_abrangencia": ["AC"],
                "vagas_totais": 65,
                "salario_min": 4556.92,
                "salario_max": 10481.64,
                "escolaridade": "Nível Médio e Superior",
                "data_inicio_inscricao": "2027-01-10",
                "data_fim_inscricao": "2027-02-05",
                "data_isencao": "2027-01-15",
                "data_prova": "2027-04-18",
                "link_edital": url_pdf_hoje,
                "cronograma_detalhado": [
                    {"evento": "Período de Inscrições", "data_inicio": "2027-01-10", "data_fim": "2027-02-05"},
                    {"evento": "Solicitação de Isenção", "data_inicio": "2027-01-10", "data_fim": "2027-01-15"},
                    {"evento": "Prova Objetiva e Discursiva", "data_inicio": "2027-04-18", "data_fim": "2027-04-18"},
                ],
                "dados_completos": {
                    "cargos_destaque": ["Analista de TI", "Administrador", "Assistente em Administração"],
                },
                "atualizado_em": agora,
            },
            {
                "id": "demo-ibama",
                "edicao_id": "demo-ed-1",
                "orgao": "Instituto Brasileiro do Meio Ambiente e dos Recursos Naturais Renováveis",
                "sigla": "IBAMA",
                "banca": "Cebraspe",
                "status": "INSCRICOES_ABERTAS",
                "tem_vaga_acre": True,
                "prova_no_acre": True,
                "estados_abrangencia": ["AC", "AM", "PA", "RO", "NACIONAL"],
                "vagas_totais": 460,
                "salario_min": 9994.60,
                "salario_max": 9994.60,
                "escolaridade": "Nível Superior",
                "data_inicio_inscricao": "2027-01-20",
                "data_fim_inscricao": "2027-02-18",
                "data_isencao": "2027-01-25",
                "data_prova": "2027-04-18",
                "link_edital": url_pdf_hoje,
                "cronograma_detalhado": [
                    {"evento": "Inscrições", "data_inicio": "2027-01-20", "data_fim": "2027-02-18"},
                    {"evento": "Prova Objetiva (Rio Branco e Capitais)", "data_inicio": "2027-04-18", "data_fim": "2027-04-18"},
                ],
                "dados_completos": {
                    "cargos_destaque": ["Analista Ambiental", "Analista Administrativo"],
                },
                "atualizado_em": agora,
            },
            {
                "id": "demo-pf",
                "edicao_id": "demo-ed-1",
                "orgao": "Polícia Federal",
                "sigla": "PF",
                "banca": "A definir",
                "status": "AUTORIZADO",
                "tem_vaga_acre": True,
                "prova_no_acre": True,
                "estados_abrangencia": ["NACIONAL", "AC"],
                "vagas_totais": 1000,
                "salario_min": 13900.54,
                "salario_max": 26300.00,
                "escolaridade": "Nível Superior",
                "data_inicio_inscricao": None,
                "data_fim_inscricao": None,
                "data_isencao": None,
                "data_prova": None,
                "link_edital": url_pdf_hoje,
                "cronograma_detalhado": [
                    {"evento": "Publicação da Portaria Autorizativa no DOU", "data_inicio": hoje, "data_fim": hoje},
                ],
                "dados_completos": {
                    "cargos_destaque": ["Agente de Polícia Federal", "Escrivão", "Delegado", "Perito Criminal"],
                },
                "atualizado_em": agora,
            },
            {
                "id": "demo-ifac",
                "edicao_id": "demo-ed-1",
                "orgao": "Instituto Federal de Educação, Ciência e Tecnologia do Acre",
                "sigla": "IFAC",
                "banca": "IDECAN",
                "status": "PREVISTO",
                "tem_vaga_acre": True,
                "prova_no_acre": True,
                "estados_abrangencia": ["AC"],
                "vagas_totais": 38,
                "salario_min": 3660.00,
                "salario_max": 11500.00,
                "escolaridade": "Nível Médio, Técnico e Superior",
                "data_inicio_inscricao": None,
                "data_fim_inscricao": None,
                "data_isencao": None,
                "data_prova": None,
                "link_edital": url_pdf_hoje,
                "cronograma_detalhado": [
                    {"evento": "Comissão Organizadora Designada no DOU", "data_inicio": hoje, "data_fim": hoje},
                ],
                "dados_completos": {
                    "cargos_destaque": ["Professor EBTT", "Técnico de Laboratório", "Técnico de TI"],
                },
                "atualizado_em": agora,
            },
        ]

        self.movimentacoes: list[dict[str, Any]] = [
            {
                "id": "demo-mov-1",
                "concurso_id": "demo-ufac",
                "edicao_id": "demo-ed-1",
                "tipo": "NOVO_EDITAL",
                "data_movimentacao": hoje,
                "resumo_ia": "Publicado edital de abertura para Técnico-Administrativos da UFAC com 65 vagas em Rio Branco e Cruzeiro do Sul (provas em 18/04/2027).",
                "criado_em": agora,
            },
            {
                "id": "demo-mov-2",
                "concurso_id": "demo-ibama",
                "edicao_id": "demo-ed-1",
                "tipo": "RETIFICACAO",
                "data_movimentacao": hoje,
                "resumo_ia": "Retificação do cronograma nacional do IBAMA alterando a aplicação das provas objetivas em todas as capitais (incluindo Rio Branco/AC) para 18/04/2027.",
                "criado_em": agora,
            },
            {
                "id": "demo-mov-3",
                "concurso_id": "demo-pf",
                "edicao_id": "demo-ed-1",
                "tipo": "AUTORIZACAO",
                "data_movimentacao": hoje,
                "resumo_ia": "Portaria conjunta autoriza provimento de 1.000 vagas efetivas na Polícia Federal com lotação preferencial na Amazônia Legal e fronteiras (incluindo AC).",
                "criado_em": agora,
            },
            {
                "id": "demo-mov-4",
                "concurso_id": "demo-ifac",
                "edicao_id": "demo-ed-1",
                "tipo": "COMISSAO_FORMADA",
                "data_movimentacao": hoje,
                "resumo_ia": "Designada comissão organizadora para novo concurso de docentes e técnicos do IFAC nos campi do Acre.",
                "criado_em": agora,
            },
        ]

        self.meus_concursos: list[dict[str, Any]] = [
            {
                "id": "demo-meu-1",
                "concurso_id": "demo-ufac",
                "nivel_interesse": "INSCRITO",
                "alerta_colisao": None,
                "notas_pessoais": "Foco no cargo de Analista de TI (Rio Branco/AC).",
                "criado_em": agora,
            },
            {
                "id": "demo-meu-2",
                "concurso_id": "demo-ibama",
                "nivel_interesse": "ESTUDANDO",
                "alerta_colisao": None,
                "notas_pessoais": "Revisar legislação ambiental e AFO.",
                "criado_em": agora,
            },
        ]

        self.notificacoes: list[dict[str, Any]] = [
            {
                "id": "demo-not-1",
                "tipo": "COLISAO_DATAS",
                "titulo": "Colisão de Datas Detectada: UFAC x IBAMA",
                "mensagem": "A retificação do IBAMA alterou a prova para 18/04/2027, coincidindo com a Prova Objetiva da UFAC.",
                "link_referencia": url_pdf_hoje,
                "lida": False,
                "criado_em": agora,
            },
            {
                "id": "demo-not-2",
                "tipo": "RADAR_ACRE",
                "titulo": "Radar Acre: Novo Edital UFAC (65 vagas)",
                "mensagem": "Inscrições de 10/01/2027 a 05/02/2027 com vagas diretas e provas no Acre.",
                "link_referencia": url_pdf_hoje,
                "lida": False,
                "criado_em": agora,
            },
        ]

        self.recalcular_colisoes()

    def _mapa_concursos(self) -> dict[str, dict[str, Any]]:
        return {c["id"]: c for c in self.concursos}

    def recalcular_colisoes(self) -> dict[str, Any]:
        itens = self.listar_meus_concursos()
        res = detectar_colisoes_datas(itens)
        for m in self.meus_concursos:
            m["alerta_colisao"] = res.alertas_por_concurso.get(m["concurso_id"])
        return {
            "itens": self.listar_meus_concursos(),
            "conflitos": res.conflitos_detalhados,
            "possui_colisoes": res.possui_colisoes,
        }

    def listar_concursos(
        self,
        busca: Optional[str] = None,
        uf: Optional[str] = None,
        banca: Optional[str] = None,
        escolaridade: Optional[str] = None,
        status: Optional[str] = None,
        apenas_acre: bool = False,
        aba: Optional[str] = None,
    ) -> list[dict[str, Any]]:
        resultado: list[dict[str, Any]] = []
        for c in self.concursos:
            if (apenas_acre or aba == "radar_acre") and not (
                c["tem_vaga_acre"] or c["prova_no_acre"]
            ):
                continue
            if aba == "em_andamento" and c["status"] not in (
                "INSCRICOES_ABERTAS",
                "EM_ANDAMENTO",
            ):
                continue
            if aba == "previstos" and c["status"] not in ("PREVISTO", "AUTORIZADO"):
                continue
            if status and c["status"] != status.upper():
                continue
            if uf:
                uf_up = uf.upper()
                ufs_c = set(c.get("estados_abrangencia") or [])
                if uf_up == "AC" and not (
                    c["tem_vaga_acre"] or c["prova_no_acre"] or "AC" in ufs_c or "NACIONAL" in ufs_c
                ):
                    continue
                elif uf_up != "AC" and uf_up not in ufs_c and "NACIONAL" not in ufs_c:
                    continue
            if banca and banca.lower() not in (c.get("banca") or "").lower():
                continue
            if escolaridade and escolaridade.lower() not in (
                c.get("escolaridade") or ""
            ).lower():
                continue
            if busca:
                termo = busca.lower()
                alvo = f"{c['orgao']} {c.get('sigla') or ''} {c.get('banca') or ''}".lower()
                if termo not in alvo:
                    continue
            resultado.append(copy.deepcopy(c))
        return resultado

    def obter_concurso_detalhado(self, concurso_id: str) -> Optional[dict[str, Any]]:
        c = self._mapa_concursos().get(concurso_id)
        if not c:
            return None
        copia = copy.deepcopy(c)
        copia["movimentacoes"] = [
            copy.deepcopy(m)
            for m in self.movimentacoes
            if m["concurso_id"] == concurso_id
        ]
        meu = next(
            (copy.deepcopy(m) for m in self.meus_concursos if m["concurso_id"] == concurso_id),
            None,
        )
        copia["meu_concurso"] = meu
        return copia

    def listar_meus_concursos(self) -> list[dict[str, Any]]:
        mapa = self._mapa_concursos()
        saida: list[dict[str, Any]] = []
        for m in self.meus_concursos:
            item = copy.deepcopy(m)
            item["concursos"] = copy.deepcopy(mapa.get(m["concurso_id"], {}))
            item["movimentacoes"] = [
                copy.deepcopy(mov)
                for mov in self.movimentacoes
                if mov["concurso_id"] == m["concurso_id"]
            ]
            saida.append(item)
        return saida

    def listar_movimentacoes_recentes(self) -> list[dict[str, Any]]:
        mapa = self._mapa_concursos()
        saida: list[dict[str, Any]] = []
        for mov in self.movimentacoes:
            item = copy.deepcopy(mov)
            item["concursos"] = copy.deepcopy(mapa.get(mov["concurso_id"], {}))
            saida.append(item)
        return saida

    def obter_metricas(self) -> dict[str, Any]:
        return {
            "total_concursos": len(self.concursos),
            "inscricoes_abertas": sum(
                1
                for c in self.concursos
                if c["status"] in ("INSCRICOES_ABERTAS", "EM_ANDAMENTO")
            ),
            "previstos_autorizados": sum(
                1 for c in self.concursos if c["status"] in ("PREVISTO", "AUTORIZADO")
            ),
            "radar_acre": sum(
                1
                for c in self.concursos
                if c["tem_vaga_acre"] or c["prova_no_acre"]
            ),
            "meus_concursos": len(self.meus_concursos),
            "colisoes_ativas": sum(
                1 for m in self.meus_concursos if m.get("alerta_colisao")
            ),
            "notificacoes_nao_lidas": sum(
                1 for n in self.notificacoes if not n.get("lida")
            ),
        }


_demo_singleton: Optional[DemoMemoryStore] = None


def get_demo_store() -> DemoMemoryStore:
    global _demo_singleton
    if _demo_singleton is None:
        _demo_singleton = DemoMemoryStore()
    return _demo_singleton
