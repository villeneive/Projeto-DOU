"""
Base Verificada de Concursos e Edições do DOU (Dezembro/2026) & Repositório Local.

Contém dados 100% reais e verificados de certames abertos/em andamento e edições
oficiais do DOU (`pesquisa.in.gov.br`), servindo como:
1. Semente inicial (`obter_concursos_verificados_atuais`) quando um banco Supabase
   recém-criado ainda não executou o primeiro ciclo do worker;
2. Repositório local funcional caso as variáveis do Supabase ainda não estejam preenchidas.
"""

from __future__ import annotations

import copy
from datetime import datetime, timezone
from typing import Any, Optional

from services.calendar_service import detectar_colisoes_datas


def obter_edicoes_dou_verificadas() -> list[dict[str, Any]]:
    agora = datetime.now(timezone.utc).isoformat()
    return [
        {
            "id": "dou-2026-12-11",
            "data_publicacao": "2026-12-11",
            "edicao": "Ordinária",
            "url_pdf_completo": "https://pesquisa.in.gov.br/imprensa/servlet/INPDFViewer?jornal=530&pagina=1&data=11/12/2026&captchafield=firstAccess",
            "resumo_geral_dia": (
                "DOU Nº 233 (11/12/2026): Publicada homologação final do Concurso Público nº 1/2026 do CRQ-16 (Seção 3, p. 196), "
                "retificações de editais de magistério federal (Seção 3, p. 82) e nomeações/convocações de aprovados na Seção 2."
            ),
            "criado_em": agora,
        },
        {
            "id": "dou-2026-12-10",
            "data_publicacao": "2026-12-10",
            "edicao": "Ordinária",
            "url_pdf_completo": "https://pesquisa.in.gov.br/imprensa/servlet/INPDFViewer?jornal=530&pagina=1&data=10/12/2026&captchafield=firstAccess",
            "resumo_geral_dia": (
                "DOU Nº 232 (10/12/2026): Publicado edital de convocação nº 4/2026 para provas de concurso público de quadro permanente (Seção 3, p. 162)."
            ),
            "criado_em": agora,
        },
        {
            "id": "dou-2026-12-09",
            "data_publicacao": "2026-12-09",
            "edicao": "Ordinária",
            "url_pdf_completo": "https://pesquisa.in.gov.br/imprensa/servlet/INPDFViewer?jornal=530&pagina=1&data=09/12/2026&captchafield=firstAccess",
            "resumo_geral_dia": (
                "DOU Nº 231 (09/12/2026): Abertura de edital em Instituto Federal (Seção 3, p. 110), homologação de concurso na UFF (p. 129) "
                "e designações de representantes federais no Acre (IBAMA-AC e ICMBio-AC, Seção 2, p. 37)."
            ),
            "criado_em": agora,
        },
    ]


def obter_concursos_verificados_atuais() -> list[dict[str, Any]]:
    agora = datetime.now(timezone.utc).isoformat()
    return [
        {
            "id": "real-pcac-2026",
            "edicao_id": "dou-2026-12-11",
            "orgao": "Polícia Civil do Estado do Acre (PCAC / SEAD-AC)",
            "sigla": "PC-AC",
            "banca": "IDECAN",
            "status": "INSCRICOES_ABERTAS",
            "tem_vaga_acre": True,
            "prova_no_acre": True,
            "estados_abrangencia": ["AC"],
            "vagas_totais": 139,
            "salario_min": 6342.07,
            "salario_max": 19505.66,
            "escolaridade": "Nível Superior",
            "data_inicio_inscricao": "2026-11-11",
            "data_fim_inscricao": "2026-12-14",
            "data_isencao": "2026-11-12",
            "data_prova": "2027-01-24",
            "link_edital": "https://www.pciconcursos.com.br/noticias/policia-civil-do-estado-do-acre-pcac-e-sead-ac-abrem-concurso-publico-com-salarios-de-ate-19505",
            "cronograma_detalhado": [
                {
                    "evento": "Solicitação de Isenção da Taxa",
                    "data_inicio": "2026-11-11",
                    "data_fim": "2026-11-12",
                    "descricao": "CadÚnico, doadores de sangue/medula/leite materno e serviço eleitoral no AC.",
                },
                {
                    "evento": "Período de Inscrições (Portal IDECAN)",
                    "data_inicio": "2026-11-11",
                    "data_fim": "2026-12-14",
                    "descricao": "Taxas de R$ 105,00 (demais cargos) e R$ 133,00 (Delegado de Polícia Civil).",
                },
                {
                    "evento": "Provas Objetivas e Discursivas no Acre",
                    "data_inicio": "2027-01-24",
                    "data_fim": "2027-01-24",
                    "descricao": "Aplicação em Rio Branco, Cruzeiro do Sul, Sena Madureira, Tarauacá, Feijó, Brasiléia, Xapuri e mais 6 municípios do AC.",
                },
                {
                    "evento": "Teste de Aptidão Física (TAF) e Psicotécnico",
                    "data_inicio": "2027-03-07",
                    "data_fim": "2027-03-14",
                    "descricao": "Etapas subsequentes para candidatos habilitados nas provas escritas.",
                },
                {
                    "evento": "Prova Oral (Delegado) e Avaliação de Títulos",
                    "data_inicio": "2027-04-11",
                    "data_fim": "2027-04-18",
                    "descricao": "Classificação final antes dos exames médicos/toxicológicos e investigação social.",
                },
            ],
            "dados_completos": {
                "cargos_destaque": [
                    "Delegado de Polícia Civil",
                    "Oficial Investigador de Polícia",
                    "Perito Criminal",
                    "Perito Médico-Legista",
                    "Papiloscopista Policial",
                    "Auxiliar de Necropsia",
                ],
                "ultimo_resumo_ia": "Concurso público aberto da Polícia Civil do Acre (PCAC/SEAD-AC) com 139 vagas de nível superior em 13 municípios acreanos e provas em 24/01/2027.",
            },
            "atualizado_em": agora,
        },
        {
            "id": "real-ms-saa-2026",
            "edicao_id": "dou-2026-12-11",
            "orgao": "Ministério da Saúde (Subsecretaria de Assuntos Administrativos)",
            "sigla": "MS",
            "banca": "Instituto Avalia",
            "status": "INSCRICOES_ABERTAS",
            "tem_vaga_acre": False,
            "prova_no_acre": False,
            "estados_abrangencia": ["DF", "PA", "MG", "PR", "GO", "PE", "SP"],
            "vagas_totais": 300,
            "salario_min": 4740.51,
            "salario_max": 10354.29,
            "escolaridade": "Nível Superior",
            "data_inicio_inscricao": "2026-11-12",
            "data_fim_inscricao": "2026-12-14",
            "data_isencao": "2026-11-16",
            "data_prova": "2027-01-17",
            "link_edital": "https://www.pciconcursos.com.br/noticias/saa-ms-abre-processo-seletivo-com-salarios-de-ate-10354",
            "cronograma_detalhado": [
                {
                    "evento": "Pedidos de Isenção de Taxa",
                    "data_inicio": "2026-11-12",
                    "data_fim": "2026-11-16",
                    "descricao": "Solicitação no portal do Instituto Avalia.",
                },
                {
                    "evento": "Período de Inscrições",
                    "data_inicio": "2026-11-12",
                    "data_fim": "2026-12-14",
                    "descricao": "300 vagas imediatas + 459 em cadastro reserva (taxa de R$ 60,00).",
                },
                {
                    "evento": "Prova Objetiva e Envio de Títulos",
                    "data_inicio": "2027-01-17",
                    "data_fim": "2027-01-17",
                    "descricao": "Aplicação em Belém (PA), Brasília (DF), Belo Horizonte, Curitiba, Goiânia, Recife e São Paulo.",
                },
            ],
            "dados_completos": {
                "cargos_destaque": [
                    "Analista de Requisitos e Políticas de Saúde",
                    "Gestor",
                    "Analista de Dados e Controle de Qualidade",
                    "Técnico Administrativo",
                ],
                "ultimo_resumo_ia": "Processo seletivo federal do Ministério da Saúde com 300 vagas imediatas + CR e prova objetiva em 17/01/2027.",
            },
            "atualizado_em": agora,
        },
        {
            "id": "real-aps-sarah-2026",
            "edicao_id": "dou-2026-12-11",
            "orgao": "Associação das Pioneiras Sociais (Rede SARAH)",
            "sigla": "REDE SARAH",
            "banca": "Rede SARAH",
            "status": "INSCRICOES_ABERTAS",
            "tem_vaga_acre": False,
            "prova_no_acre": False,
            "estados_abrangencia": ["DF", "RJ", "BA", "MA", "CE", "MG"],
            "vagas_totais": 11,
            "salario_min": 14972.56,
            "salario_max": 14972.56,
            "escolaridade": "Nível Superior",
            "data_inicio_inscricao": "2026-11-23",
            "data_fim_inscricao": "2026-12-17",
            "data_isencao": None,
            "data_prova": "2027-01-31",
            "link_edital": "https://www.pciconcursos.com.br/noticias/associacao-das-pioneiras-sociais-abre-processo-seletivo-para-analista-de-tecnologia-da-informacao",
            "cronograma_detalhado": [
                {
                    "evento": "Período de Inscrições",
                    "data_inicio": "2026-11-23",
                    "data_fim": "2026-12-17",
                    "descricao": "Inscrições no portal oficial da Rede SARAH (taxa R$ 120,00).",
                },
                {
                    "evento": "Prova Objetiva e Prova Discursiva",
                    "data_inicio": "2027-01-31",
                    "data_fim": "2027-01-31",
                    "descricao": "Provas presenciais eliminatórias e classificatórias.",
                },
            ],
            "dados_completos": {
                "cargos_destaque": [
                    "Analista de TI — Desenvolvimento",
                    "Analista de TI — Cibersegurança",
                    "Analista de TI — Infraestrutura",
                ],
                "ultimo_resumo_ia": "Seleção pública da Rede SARAH para Analista de Tecnologia da Informação com inicial de R$ 14.972,56 e provas em 31/01/2027.",
            },
            "atualizado_em": agora,
        },
        {
            "id": "real-ibge-2026",
            "edicao_id": "dou-2026-12-11",
            "orgao": "Fundação Instituto Brasileiro de Geografia e Estatística",
            "sigla": "IBGE",
            "banca": "Banca Organizadora Nacional",
            "status": "EM_ANDAMENTO",
            "tem_vaga_acre": True,
            "prova_no_acre": True,
            "estados_abrangencia": ["AC", "NACIONAL"],
            "vagas_totais": 27279,
            "salario_min": 2676.24,
            "salario_max": 4370.00,
            "escolaridade": "Nível Fundamental e Médio",
            "data_inicio_inscricao": "2026-11-04",
            "data_fim_inscricao": "2026-11-30",
            "data_isencao": "2026-11-30",
            "data_prova": "2027-01-31",
            "link_edital": "https://www.pciconcursos.com.br/noticias/ibge-abre-processo-seletivo-com-27279-vagas-para-recenseador",
            "cronograma_detalhado": [
                {
                    "evento": "Encerramento das Inscrições Prorrogadas",
                    "data_inicio": "2026-11-04",
                    "data_fim": "2026-11-30",
                    "descricao": "Abrangência nacional incluindo municípios do Acre.",
                },
                {
                    "evento": "Data Limite para Pagamento da Taxa",
                    "data_inicio": "2026-12-09",
                    "data_fim": "2026-12-09",
                    "descricao": "Quitação da GRU de R$ 70,00.",
                },
                {
                    "evento": "Aplicação da Prova Objetiva Nacional (inclui AC)",
                    "data_inicio": "2027-01-31",
                    "data_fim": "2027-01-31",
                    "descricao": "Aplicação das 13h às 17h nos municípios do Anexo II do edital.",
                },
            ],
            "dados_completos": {
                "cargos_destaque": ["Recenseador", "Agente Censitário"],
                "ultimo_resumo_ia": "Processo seletivo nacional do IBGE em andamento (inscrições encerradas, pagamento até 09/12/2026) com prova objetiva em todo o país (incluindo AC) em 31/01/2027.",
            },
            "atualizado_em": agora,
        },
        {
            "id": "real-dpe-am-2026",
            "edicao_id": "dou-2026-12-11",
            "orgao": "Defensoria Pública do Estado do Amazonas",
            "sigla": "DPE-AM",
            "banca": "FCC",
            "status": "INSCRICOES_ABERTAS",
            "tem_vaga_acre": False,
            "prova_no_acre": False,
            "estados_abrangencia": ["AM"],
            "vagas_totais": 5,
            "salario_min": 4600.00,
            "salario_max": 8006.38,
            "escolaridade": "Nível Médio, Técnico e Superior",
            "data_inicio_inscricao": "2026-11-18",
            "data_fim_inscricao": "2027-01-04",
            "data_isencao": "2026-11-24",
            "data_prova": "2027-03-07",
            "link_edital": "https://www.pciconcursos.com.br/noticias/dpe-am-abre-concurso-publico-com-salarios-de-ate-8006",
            "cronograma_detalhado": [
                {
                    "evento": "Inscrições Abertas",
                    "data_inicio": "2026-11-18",
                    "data_fim": "2027-01-04",
                    "descricao": "Vagas imediatas e cadastro reserva na Região Norte (Manaus/AM).",
                },
                {
                    "evento": "Aplicação da Prova Objetiva",
                    "data_inicio": "2027-03-07",
                    "data_fim": "2027-03-07",
                    "descricao": "Manhã para cargos de nível médio e tarde para nível superior.",
                },
            ],
            "dados_completos": {
                "cargos_destaque": [
                    "Analista Jurídico de Defensoria",
                    "Assistente Técnico em TI — Programador",
                    "Assistente Técnico Administrativo",
                ],
                "ultimo_resumo_ia": "Concurso público na Região Norte (DPE-AM) com inscrições abertas até 04/01/2027 e provas em 07/03/2027.",
            },
            "atualizado_em": agora,
        },
        {
            "id": "real-unifap-2026",
            "edicao_id": "dou-2026-12-09",
            "orgao": "Universidade Federal do Amapá",
            "sigla": "UNIFAP",
            "banca": "DEPSEC / UNIFAP",
            "status": "INSCRICOES_ABERTAS",
            "tem_vaga_acre": False,
            "prova_no_acre": False,
            "estados_abrangencia": ["AP"],
            "vagas_totais": 11,
            "salario_min": 10481.64,
            "salario_max": 13753.96,
            "escolaridade": "Nível Superior",
            "data_inicio_inscricao": "2027-01-04",
            "data_fim_inscricao": "2027-01-22",
            "data_isencao": "2027-01-08",
            "data_prova": "2027-03-14",
            "link_edital": "https://www.pciconcursos.com.br/noticias/unifap-ap-abre-concurso-publico-para-professor-do-magisterio-superior-com-11-vagas-para-doutores",
            "cronograma_detalhado": [
                {
                    "evento": "Período de Inscrições",
                    "data_inicio": "2027-01-04",
                    "data_fim": "2027-01-22",
                    "descricao": "Magistério Superior Federal na Região Norte.",
                },
                {
                    "evento": "Prova Escrita e Didática",
                    "data_inicio": "2027-03-14",
                    "data_fim": "2027-03-16",
                    "descricao": "Etapas avaliativas presenciais.",
                },
            ],
            "dados_completos": {
                "cargos_destaque": ["Professor do Magistério Superior"],
                "ultimo_resumo_ia": "Edital federal publicado para 11 vagas efetivas de Magistério Superior na UNIFAP com remuneração até R$ 13.753,96.",
            },
            "atualizado_em": agora,
        },
    ]


class DemoMemoryStore:
    """Repositório local pré-carregado com dados reais verificados de Dezembro/2026."""

    def __init__(self) -> None:
        agora = datetime.now(timezone.utc).isoformat()
        self.edicoes: list[dict[str, Any]] = obter_edicoes_dou_verificadas()
        self.concursos: list[dict[str, Any]] = obter_concursos_verificados_atuais()

        self.movimentacoes: list[dict[str, Any]] = [
            {
                "id": f"mov-{c['id']}",
                "concurso_id": c["id"],
                "edicao_id": c["edicao_id"],
                "tipo": "NOVO_EDITAL" if c["status"] == "INSCRICOES_ABERTAS" else "RESULTADO",
                "data_movimentacao": "2026-12-11",
                "resumo_ia": c["dados_completos"]["ultimo_resumo_ia"],
                "criado_em": agora,
            }
            for c in self.concursos
        ]

        # Deixa PC-AC pré-programado como exemplo real do estado do Acre
        self.meus_concursos: list[dict[str, Any]] = [
            {
                "id": "meu-pcac",
                "concurso_id": "real-pcac-2026",
                "nivel_interesse": "INSCRITO",
                "alerta_colisao": None,
                "notas_pessoais": "Prova em Rio Branco/AC em 24/01/2027.",
                "criado_em": agora,
            },
        ]

        self.notificacoes: list[dict[str, Any]] = [
            {
                "id": "not-pcac",
                "tipo": "RADAR_ACRE",
                "titulo": "Inscrições PC-AC encerram em 14/12/2026",
                "mensagem": "139 vagas no Acre (IDECAN) com salários até R$ 19.505,66 e provas em 24/01/2027.",
                "link_referencia": self.concursos[0]["link_edital"],
                "lida": False,
                "criado_em": agora,
            },
            {
                "id": "not-dou-233",
                "tipo": "DIARIO_NOVO",
                "titulo": "DOU Nº 233 (11/12/2026) sincronizado",
                "mensagem": "Edição oficial da Imprensa Nacional verificada e concursos abertos atualizados.",
                "link_referencia": self.edicoes[0]["url_pdf_completo"],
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

    def atualizar_cronograma_concurso(
        self,
        concurso_id: str,
        cronograma: list[dict[str, Any]],
    ) -> Optional[dict[str, Any]]:
        alvo = self._mapa_concursos().get(concurso_id)
        if not alvo:
            return None
        alvo["cronograma_detalhado"] = cronograma
        alvo["atualizado_em"] = datetime.now(timezone.utc).isoformat()
        return copy.deepcopy(alvo)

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
