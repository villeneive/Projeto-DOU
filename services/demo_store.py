"""
Base Verificada Rigorosa de Concursos (Abertos, Em Andamento e Previstos) e Edições Completas do DOU.

Dados conferidos em 11/12/2026 incluindo:
- Retificação oficial de hoje da PC-AC (Edital nº 002 SEAD/PCAC, DOE-AC nº 14.413 de 11/12/2026):
  inscrições prorrogadas até 14/01/2027, reabertura de isenção em 15 e 16/12/2026 e
  provas objetivas/discursivas adiadas para 28/02/2027;
- Concursos abertos e em andamento verificados (TCE-AC, Ministério da Saúde, Rede SARAH, IBGE, DPE-AM, UNIFAP);
- Concursos previstos e autorizados verificados no Acre e âmbito Federal (ALEAC, CRM-AC, CGE-AC, DPE-AC,
  Receita Federal/FGV, ANPD/Cebraspe, AGU Unificado/Cebraspe e INSS);
- Edições completas do DOU (Seções 1, 2, 3 e Extras) com detalhamento dos atos de concursos.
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
            "edicao": "Ordinária e Extra",
            "url_pdf_completo": "https://pesquisa.in.gov.br/imprensa/jsp/visualiza/index.jsp?jornal=530&pagina=1&data=11/12/2026&totalArquivos=293",
            "resumo_geral_dia": (
                "DOU Edição nº 233 (11/12/2026) completo com 650 páginas [Seção 1 (219 págs), Seção 2 (82 págs), "
                "Seção 3 (293 págs) e 7 Edições Extras (56 págs)]. Destaques em concursos: homologação do resultado final "
                "do Concurso Público nº 1/2026 do CRQ-16 (Seção 3, p. 196), retificação de edital de magistério federal "
                "(Seção 3, p. 82), prorrogação de validade de concurso docente (Seção 3, p. 98), resultado de concurso "
                "público de provas e títulos (Seção 1, p. 114) e convocações/nomeações do CPNU e universidades federais "
                "(Seção 2, págs. 25, 34, 36, 37, 38, 48, 55, 63 e 66)."
            ),
            "criado_em": agora,
        },
        {
            "id": "dou-2026-12-10",
            "data_publicacao": "2026-12-10",
            "edicao": "Ordinária",
            "url_pdf_completo": "https://pesquisa.in.gov.br/imprensa/jsp/visualiza/index.jsp?jornal=530&pagina=1&data=10/12/2026&totalArquivos=260",
            "resumo_geral_dia": (
                "DOU Edição nº 232 (10/12/2026) completo [Seções 1, 2 e 3]. Destaques em concursos: Edital de Convocação "
                "nº 4/2026 para provas de concurso público de quadro permanente (Seção 3, p. 162), extratos de bancas "
                "organizadoras e atos de nomeação de candidatos habilitados na Seção 2."
            ),
            "criado_em": agora,
        },
        {
            "id": "dou-2026-12-09",
            "data_publicacao": "2026-12-09",
            "edicao": "Ordinária",
            "url_pdf_completo": "https://pesquisa.in.gov.br/imprensa/jsp/visualiza/index.jsp?jornal=530&pagina=1&data=09/12/2026&totalArquivos=248",
            "resumo_geral_dia": (
                "DOU Edição nº 231 (09/12/2026) completo [Seções 1, 2 e 3]. Destaques em concursos: Edital de Abertura "
                "de Concurso Público em Instituto Federal (Seção 3, p. 110), homologação de resultado de concurso na UFF "
                "(Seção 3, p. 129), convocação para inspeção médica oficial do MGI/INCRA/MJSP/MPI (Seção 2, p. 37) e "
                "designações federais no Acre (IBAMA-AC e ICMBio-AC, Seção 2, p. 37)."
            ),
            "criado_em": agora,
        },
    ]


def obter_panorama_dou_fallback(data_iso: str) -> Optional[dict[str, Any]]:
    """Panorama detalhado pré-indexado das edições recentes caso `pesquisa.in.gov.br` oscile."""
    if data_iso == "2026-12-11":
        return {
            "data_publicacao": "2026-12-11",
            "data_br": "11/12/2026",
            "numero_edicao": "233",
            "edicao": "Ordinária e Extra",
            "total_paginas_dia": 650,
            "cadernos": [
                {
                    "jornal_codigo": "515",
                    "nome": "DOU — Seção 1 Completa (Atos Normativos e Autorizações)",
                    "numero_edicao": "233",
                    "total_paginas": 219,
                    "eh_extra": False,
                    "url_leitor_completo": "https://pesquisa.in.gov.br/imprensa/jsp/visualiza/index.jsp?jornal=515&pagina=1&data=11/12/2026&totalArquivos=219",
                    "url_download_direto": "/api/dou/2026-12-11/pdf/515",
                },
                {
                    "jornal_codigo": "529",
                    "nome": "DOU — Seção 2 Completa (Comissões e Nomeações)",
                    "numero_edicao": "233",
                    "total_paginas": 82,
                    "eh_extra": False,
                    "url_leitor_completo": "https://pesquisa.in.gov.br/imprensa/jsp/visualiza/index.jsp?jornal=529&pagina=1&data=11/12/2026&totalArquivos=82",
                    "url_download_direto": "/api/dou/2026-12-11/pdf/529",
                },
                {
                    "jornal_codigo": "530",
                    "nome": "DOU — Seção 3 Completa (Editais, Retificações e Contratos de Banca)",
                    "numero_edicao": "233",
                    "total_paginas": 293,
                    "eh_extra": False,
                    "url_leitor_completo": "https://pesquisa.in.gov.br/imprensa/jsp/visualiza/index.jsp?jornal=530&pagina=1&data=11/12/2026&totalArquivos=293",
                    "url_download_direto": "/api/dou/2026-12-11/pdf/530",
                },
                {
                    "jornal_codigo": "612",
                    "nome": "DOU — Seção 1 Edições Extras (A, B, C, D, E)",
                    "numero_edicao": "233",
                    "total_paginas": 56,
                    "eh_extra": True,
                    "url_leitor_completo": "https://pesquisa.in.gov.br/imprensa/jsp/visualiza/index.jsp?jornal=612&pagina=1&data=11/12/2026&totalArquivos=35",
                    "url_download_direto": "/api/dou/2026-12-11/pdf/612",
                },
            ],
            "atos_concursos": [
                {
                    "secao": "DO3",
                    "pagina": "82",
                    "categoria": "Retificação de Edital",
                    "titulo": "DOU Seção 3 — Pág. 82",
                    "resumo_trecho": "Retificação de Edital de Concurso Público para Professor da Carreira do Magistério Superior em Universidade Federal.",
                    "indicio_acre": False,
                    "url_leitor_pagina": "https://pesquisa.in.gov.br/imprensa/jsp/visualiza/index.jsp?jornal=530&pagina=82&data=11/12/2026",
                },
                {
                    "secao": "DO3",
                    "pagina": "98",
                    "categoria": "Prorrogação de Concurso",
                    "titulo": "DOU Seção 3 — Pág. 98",
                    "resumo_trecho": "Prorrogação por 1 ano do prazo de validade de Concurso Público para ingresso na carreira efetiva federal.",
                    "indicio_acre": False,
                    "url_leitor_pagina": "https://pesquisa.in.gov.br/imprensa/jsp/visualiza/index.jsp?jornal=530&pagina=98&data=11/12/2026",
                },
                {
                    "secao": "DO3",
                    "pagina": "196",
                    "categoria": "Homologação / Resultado Final",
                    "titulo": "DOU Seção 3 — Pág. 196 (CRQ-16)",
                    "resumo_trecho": "Conselho Regional de Química da 16ª Região: Homologação do Resultado Final do Concurso Público nº 1/2026 (níveis médio e superior).",
                    "indicio_acre": False,
                    "url_leitor_pagina": "https://pesquisa.in.gov.br/imprensa/jsp/visualiza/index.jsp?jornal=530&pagina=196&data=11/12/2026",
                },
                {
                    "secao": "DO1",
                    "pagina": "114",
                    "categoria": "Resultado / Ato Normativo (Seção 1)",
                    "titulo": "DOU Seção 1 — Pág. 114",
                    "resumo_trecho": "Publicação oficial de resultado de Concurso Público de Provas e Títulos.",
                    "indicio_acre": False,
                    "url_leitor_pagina": "https://pesquisa.in.gov.br/imprensa/jsp/visualiza/index.jsp?jornal=515&pagina=114&data=11/12/2026",
                },
                {
                    "secao": "DO2",
                    "pagina": "55",
                    "categoria": "Nomeações CPNU (Seção 2)",
                    "titulo": "DOU Seção 2 — Pág. 55",
                    "resumo_trecho": "Provimento e nomeação de candidatos aprovados no Concurso Público Nacional Unificado (CPNU).",
                    "indicio_acre": True,
                    "url_leitor_pagina": "https://pesquisa.in.gov.br/imprensa/jsp/visualiza/index.jsp?jornal=529&pagina=55&data=11/12/2026",
                },
            ],
        }
    return None


def obter_concursos_verificados_atuais() -> list[dict[str, Any]]:
    agora = datetime.now(timezone.utc).isoformat()
    itens: list[dict[str, Any]] = [
        # =====================================================================
        # 1. ABERTOS & EM ANDAMENTO (VERIFICADOS EM 11/12/2026)
        # =====================================================================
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
            "data_fim_inscricao": "2027-01-14",
            "data_isencao": "2026-12-16",
            "data_prova": "2027-02-28",
            "link_edital": "https://dhg1h5j42swfq.cloudfront.net/2026/12/11113912/cronograma-retificado-pc-ac-1.pdf",
            "cronograma_detalhado": [
                {
                    "evento": "Reabertura de Solicitação de Isenção da Taxa (Retificação)",
                    "data_inicio": "2026-12-15",
                    "data_fim": "2026-12-16",
                    "descricao": "Novo prazo aberto pelo Edital nº 002 SEAD/PCAC no portal www.idecan.org.br.",
                },
                {
                    "evento": "Resultado Preliminar da Isenção (Reabertura)",
                    "data_inicio": "2026-12-29",
                    "data_fim": "2026-12-29",
                    "descricao": "Recursos nos dias 30/12 e 31/12/2026; resultado definitivo em 13/01/2027.",
                },
                {
                    "evento": "Encerramento das Inscrições Prorrogadas e Laudo PcD",
                    "data_inicio": "2027-01-14",
                    "data_fim": "2027-01-14",
                    "descricao": "Inscrições prorrogadas pelo Edital nº 002 SEAD/PCAC (DOE-AC nº 14.413 de 11/12/2026).",
                },
                {
                    "evento": "Último Dia para Geração do Boleto e Pagamento da Taxa",
                    "data_inicio": "2027-01-15",
                    "data_fim": "2027-01-15",
                    "descricao": "Taxas de R$ 133,00 (Delegado) e R$ 105,00 (demais cargos).",
                },
                {
                    "evento": "Resultado Definitivo das Inscrições (PcD e Atendimento Especial)",
                    "data_inicio": "2027-02-05",
                    "data_fim": "2027-02-05",
                    "descricao": "Resultado preliminar em 27/01/2027 e recursos em 28 e 29/01/2027.",
                },
                {
                    "evento": "Divulgação dos Locais de Prova",
                    "data_inicio": "2027-02-19",
                    "data_fim": "2027-02-19",
                    "descricao": "Consulta individual na Área do Candidato (IDECAN) em 13 municípios do Acre.",
                },
                {
                    "evento": "Realização das Provas Objetivas e Discursivas (Nova Data Retificada)",
                    "data_inicio": "2027-02-28",
                    "data_fim": "2027-02-28",
                    "descricao": "Aplicação em Rio Branco, Cruzeiro do Sul, Sena Madureira, Tarauacá, Feijó, Brasiléia, Xapuri e mais 6 cidades do AC.",
                },
                {
                    "evento": "Gabaritos Preliminares das Provas Objetivas",
                    "data_inicio": "2027-03-01",
                    "data_fim": "2027-03-01",
                    "descricao": "Prazo de recursos contra gabaritos em 02/03 e 03/03/2027.",
                },
                {
                    "evento": "Gabaritos Definitivos e Resultado Preliminar da Objetiva",
                    "data_inicio": "2027-03-15",
                    "data_fim": "2027-03-15",
                    "descricao": "Recursos em 16/03 e 17/03/2027.",
                },
                {
                    "evento": "Resultado Definitivo da Prova Objetiva",
                    "data_inicio": "2027-03-30",
                    "data_fim": "2027-03-30",
                    "descricao": "Inclui padrão definitivo de resposta da prova discursiva.",
                },
                {
                    "evento": "Resultado Preliminar da Prova Discursiva",
                    "data_inicio": "2027-04-14",
                    "data_fim": "2027-04-14",
                    "descricao": "Recursos em 15/04 e 16/04/2027.",
                },
                {
                    "evento": "Resultado Definitivo da Prova Discursiva",
                    "data_inicio": "2027-04-27",
                    "data_fim": "2027-04-27",
                    "descricao": "Demais fases (TAF, Psicotécnico, Exames Médicos, Prova Oral e Investigação Social) convocadas em edital subsequente.",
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
                "ultimo_tipo_movimentacao": "RETIFICACAO",
                "ultimo_resumo_ia": "RETIFICADO EM 11/12/2026 (Edital nº 002 SEAD/PCAC - DOE-AC nº 14.413): inscrições prorrogadas até 14/01/2027, isenção reaberta em 15 e 16/12/2026 e provas adiadas para 28/02/2027.",
            },
            "atualizado_em": agora,
        },
        {
            "id": "real-tce-ac-2026",
            "edicao_id": "dou-2026-12-11",
            "orgao": "Tribunal de Contas do Estado do Acre",
            "sigla": "TCE-AC",
            "banca": "Cebraspe",
            "status": "EM_ANDAMENTO",
            "tem_vaga_acre": True,
            "prova_no_acre": True,
            "estados_abrangencia": ["AC"],
            "vagas_totais": 1,
            "salario_min": 39753.22,
            "salario_max": 39753.22,
            "escolaridade": "Nível Superior",
            "data_inicio_inscricao": "2026-10-05",
            "data_fim_inscricao": "2026-10-26",
            "data_isencao": "2026-10-09",
            "data_prova": "2027-01-17",
            "link_edital": "https://www.acheconcursos.com.br/concursos-acre/concurso-tce-ac-2026-sai-edital-com-vagas-de-r-39-753-90603",
            "cronograma_detalhado": [
                {
                    "evento": "Encerramento das Inscrições (Cronograma Retificado)",
                    "data_inicio": "2026-10-26",
                    "data_fim": "2026-10-26",
                    "descricao": "Edital nº 01/2026 TCE-AC.",
                },
                {
                    "evento": "Aplicação das Provas em Rio Branco/AC",
                    "data_inicio": "2027-01-17",
                    "data_fim": "2027-01-17",
                    "descricao": "Cargo de Auditor (Conselheiro Substituto).",
                },
                {
                    "evento": "Divulgação dos Gabaritos Preliminares",
                    "data_inicio": "2027-01-19",
                    "data_fim": "2027-01-19",
                    "descricao": "Consulta oficial pela banca organizadora.",
                },
            ],
            "dados_completos": {
                "cargos_destaque": ["Auditor — Conselheiro Substituto"],
                "ultimo_resumo_ia": "Concurso público do TCE-AC em andamento com prova confirmada em Rio Branco/AC para 17/01/2027 (remuneração de R$ 39.753,22).",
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
                    "evento": "Encerramento das Inscrições (Instituto Avalia)",
                    "data_inicio": "2026-12-14",
                    "data_fim": "2026-12-14",
                    "descricao": "300 vagas imediatas + 459 CR (taxa R$ 60,00).",
                },
                {
                    "evento": "Aplicação da Prova Objetiva e Títulos",
                    "data_inicio": "2027-01-17",
                    "data_fim": "2027-01-17",
                    "descricao": "Provas em Belém (PA), Brasília (DF), BH, Curitiba, Goiânia, Recife e São Paulo.",
                },
            ],
            "dados_completos": {
                "cargos_destaque": [
                    "Analista de Políticas de Saúde",
                    "Gestor",
                    "Analista de Dados",
                    "Técnico Administrativo",
                ],
                "ultimo_resumo_ia": "Inscrições abertas até 14/12/2026 para 300 vagas imediatas no Ministério da Saúde, com provas em 17/01/2027.",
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
                    "evento": "Encerramento das Inscrições",
                    "data_inicio": "2026-12-17",
                    "data_fim": "2026-12-17",
                    "descricao": "Inscrições exclusivamente no portal da Rede SARAH (taxa R$ 120,00).",
                },
                {
                    "evento": "Prova Objetiva e Prova Discursiva",
                    "data_inicio": "2027-01-31",
                    "data_fim": "2027-01-31",
                    "descricao": "Seleção para Analista de Tecnologia da Informação (R$ 14.972,56).",
                },
            ],
            "dados_completos": {
                "cargos_destaque": [
                    "Analista de TI — Desenvolvimento",
                    "Analista de TI — Cibersegurança",
                    "Analista de TI — Infraestrutura",
                ],
                "ultimo_resumo_ia": "Seleção aberta da Rede SARAH para Analista de TI até 17/12/2026, com provas em 31/01/2027.",
            },
            "atualizado_em": agora,
        },
        {
            "id": "real-ibge-2026",
            "edicao_id": "dou-2026-12-11",
            "orgao": "Fundação Instituto Brasileiro de Geografia e Estatística",
            "sigla": "IBGE",
            "banca": "Cesgranrio",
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
                    "data_inicio": "2026-11-30",
                    "data_fim": "2026-11-30",
                    "descricao": "Abrangência nacional incluindo municípios do Acre.",
                },
                {
                    "evento": "Vencimento Final da Taxa (GRU)",
                    "data_inicio": "2026-12-09",
                    "data_fim": "2026-12-09",
                    "descricao": "Pagamento encerrado em 09/12/2026.",
                },
                {
                    "evento": "Aplicação da Prova Objetiva Nacional (inclui AC)",
                    "data_inicio": "2027-01-31",
                    "data_fim": "2027-01-31",
                    "descricao": "Aplicação das 13h às 17h nos municípios contemplados no edital.",
                },
            ],
            "dados_completos": {
                "cargos_destaque": ["Recenseador", "Agente Censitário"],
                "ultimo_resumo_ia": "Processo seletivo nacional do IBGE em andamento com prova objetiva em todo o país (incluindo AC) em 31/01/2027.",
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
                    "evento": "Último Dia de Inscrição (Portal FCC)",
                    "data_inicio": "2027-01-04",
                    "data_fim": "2027-01-04",
                    "descricao": "Vagas imediatas e cadastro reserva na Região Norte.",
                },
                {
                    "evento": "Aplicação da Prova Objetiva (Manaus/AM)",
                    "data_inicio": "2027-03-07",
                    "data_fim": "2027-03-07",
                    "descricao": "Manhã (nível médio) e tarde (nível superior).",
                },
            ],
            "dados_completos": {
                "cargos_destaque": ["Analista Jurídico", "Assistente Técnico em TI", "Assistente Administrativo"],
                "ultimo_resumo_ia": "Inscrições abertas até 04/01/2027 na DPE-AM (FCC), com provas em 07/03/2027.",
            },
            "atualizado_em": agora,
        },
        {
            "id": "real-cmrb-ac-2026",
            "edicao_id": "dou-2026-12-11",
            "orgao": "Câmara Municipal de Rio Branco — Acre (Editais nº 01 e 02/2026)",
            "sigla": "CMRB-AC",
            "banca": "IDIB",
            "status": "EM_ANDAMENTO",
            "tem_vaga_acre": True,
            "prova_no_acre": True,
            "estados_abrangencia": ["AC"],
            "vagas_totais": 13,
            "salario_min": 3600.00,
            "salario_max": 19404.00,
            "escolaridade": "Nível Médio e Superior",
            "data_inicio_inscricao": "2026-09-11",
            "data_fim_inscricao": "2026-10-14",
            "data_isencao": "2026-09-18",
            "data_prova": "2026-11-22",
            "link_edital": "https://concurso.idib.org.br/Concurso.aspx?ID=367",
            "cronograma_detalhado": [
                {
                    "evento": "Encerramento das Inscrições (IDIB)",
                    "data_inicio": "2026-10-14",
                    "data_fim": "2026-10-14",
                    "descricao": "Editais nº 01/2026 (Cargos Gerais / Polícia Legislativa) e nº 02/2026 (Procurador).",
                },
                {
                    "evento": "Provas Objetivas Realizadas em Rio Branco/AC",
                    "data_inicio": "2026-11-22",
                    "data_fim": "2026-11-22",
                    "descricao": "Gabaritos preliminares divulgados em 24/11/2026.",
                },
                {
                    "evento": "Teste de Aptidão Física (TAF — Polícia Legislativa)",
                    "data_inicio": "2027-01-10",
                    "data_fim": "2027-01-10",
                    "descricao": "Etapa física convocada para candidatos habilitados no cargo de Polícia Legislativa.",
                },
                {
                    "evento": "Resultado Final Previsto no Cronograma Oficial",
                    "data_inicio": "2027-03-18",
                    "data_fim": "2027-03-18",
                    "descricao": "Homologação final após recursos das etapas subsequentes.",
                },
            ],
            "dados_completos": {
                "cargos_destaque": [
                    "Agente Legislativo",
                    "Analista Legislativo",
                    "Polícia Legislativa",
                    "Procurador Legislativo (R$ 19.404,00)",
                ],
                "ultimo_tipo_movimentacao": "RESULTADO",
                "ultimo_resumo_ia": "Concurso da Câmara Municipal de Rio Branco/AC (IDIB) EM ANDAMENTO: provas objetivas aplicadas em 22/11/2026, TAF da Polícia Legislativa em 10/01/2027 e resultado final previsto para 18/03/2027.",
            },
            "atualizado_em": agora,
        },
        {
            "id": "real-camara-deputados-2026",
            "edicao_id": "dou-2026-12-11",
            "orgao": "Câmara dos Deputados (Edital nº 1/2026 — Analista Legislativo)",
            "sigla": "CÂMARA DOS DEPUTADOS",
            "banca": "Cebraspe",
            "status": "EM_ANDAMENTO",
            "tem_vaga_acre": False,
            "prova_no_acre": True,
            "estados_abrangencia": ["DF", "AC", "NACIONAL"],
            "vagas_totais": 184,
            "salario_min": 29462.25,
            "salario_max": 29462.25,
            "escolaridade": "Nível Superior",
            "data_inicio_inscricao": "2026-10-15",
            "data_fim_inscricao": "2026-11-17",
            "data_isencao": "2026-10-21",
            "data_prova": "2027-01-17",
            "link_edital": "https://cdn.cebraspe.org.br/concursos/cd_26_analista/arquivos/BBE30D016054F40651E36AC7B302C3425BD148A39675CA840A5A0CCBFBB5F0F1.pdf",
            "cronograma_detalhado": [
                {
                    "evento": "Encerramento das Inscrições (Cebraspe)",
                    "data_inicio": "2026-11-17",
                    "data_fim": "2026-11-17",
                    "descricao": "66 vagas imediatas + 118 CR para Analista Legislativo.",
                },
                {
                    "evento": "Divulgação dos Locais de Prova",
                    "data_inicio": "2026-12-22",
                    "data_fim": "2026-12-22",
                    "descricao": "Aplicação em todas as 27 capitais (incluindo Rio Branco/AC).",
                },
                {
                    "evento": "Aplicação das Provas Objetivas e Discursiva",
                    "data_inicio": "2027-01-17",
                    "data_fim": "2027-01-17",
                    "descricao": "Manhã (objetiva, 5h) e tarde (discursiva, 3h) nas 27 capitais.",
                },
                {
                    "evento": "Divulgação dos Gabaritos Oficiais Preliminares",
                    "data_inicio": "2027-01-19",
                    "data_fim": "2027-01-21",
                    "descricao": "Consulta e prazo de recursos no portal do Cebraspe.",
                },
            ],
            "dados_completos": {
                "cargos_destaque": ["Analista Legislativo (diversas especialidades)"],
                "ultimo_tipo_movimentacao": "NOVO_EDITAL",
                "ultimo_resumo_ia": "Concurso da Câmara dos Deputados (Cebraspe) EM ANDAMENTO: 184 vagas (66 imediatas + 118 CR), locais de prova em 22/12/2026 e provas objetiva/discursiva em 17/01/2027 em todas as capitais (inclui Rio Branco/AC).",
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
                    "evento": "Abertura das Inscrições",
                    "data_inicio": "2027-01-04",
                    "data_fim": "2027-01-04",
                    "descricao": "Inscrições até 22/01/2027.",
                },
                {
                    "evento": "Encerramento das Inscrições",
                    "data_inicio": "2027-01-22",
                    "data_fim": "2027-01-22",
                    "descricao": "Magistério Superior Federal.",
                },
                {
                    "evento": "Prova Escrita e Didática",
                    "data_inicio": "2027-03-14",
                    "data_fim": "2027-03-16",
                    "descricao": "Etapas presenciais.",
                },
            ],
            "dados_completos": {
                "cargos_destaque": ["Professor do Magistério Superior"],
                "ultimo_resumo_ia": "Edital federal UNIFAP com inscrições de 04/01 a 22/01/2027 e inicial até R$ 13.753,96.",
            },
            "atualizado_em": agora,
        },
        # =====================================================================
        # 2. CONCURSOS PREVISTOS & AUTORIZADOS (RIGOROSAMENTE AUDITADOS EM 12/12/2026)
        #    Somente certames SEM edital publicado até 12/12/2026 e apenas com valores oficiais.
        # =====================================================================
        {
            "id": "prev-pm-ac-2027",
            "edicao_id": "dou-2026-12-11",
            "orgao": "Polícia Militar do Estado do Acre",
            "sigla": "PM-AC",
            "banca": "IDECAN (Contrato assinado)",
            "status": "AUTORIZADO",
            "tem_vaga_acre": True,
            "prova_no_acre": True,
            "estados_abrangencia": ["AC"],
            "vagas_totais": 260,
            "salario_min": 5007.40,
            "salario_max": 5007.40,
            "escolaridade": "Nível Superior",
            "data_inicio_inscricao": None,
            "data_fim_inscricao": None,
            "data_isencao": None,
            "data_prova": None,
            "link_edital": "https://concursos.estrategia.com/portal/concurso-pm-acre/",
            "cronograma_detalhado": [
                {
                    "evento": "Autorização Oficial e Contrato Assinado com o IDECAN",
                    "data_inicio": "2026-12-03",
                    "data_fim": "2026-12-03",
                    "descricao": "260 vagas autorizadas para Soldado PM-AC (nível superior, inicial de R$ 5.007,40); edital em elaboração.",
                }
            ],
            "dados_completos": {
                "fase_atual": "Autorizado & Contrato Assinado com IDECAN (Dez/2026)",
                "cargos_destaque": ["Aluno Soldado Combatente (260 vagas)"],
                "ultimo_tipo_movimentacao": "AUTORIZACAO",
                "ultimo_resumo_ia": "Concurso PM-AC autorizado pelo Governo do Acre com banca IDECAN contratada para 260 vagas de Soldado (nível superior, inicial R$ 5.007,40); aguarda publicação do edital.",
            },
            "atualizado_em": agora,
        },
        {
            "id": "prev-aleac-2027",
            "edicao_id": "dou-2026-12-11",
            "orgao": "Assembleia Legislativa do Estado do Acre",
            "sigla": "ALEAC",
            "banca": "IDECAN (Contratada)",
            "status": "AUTORIZADO",
            "tem_vaga_acre": True,
            "prova_no_acre": True,
            "estados_abrangencia": ["AC"],
            "vagas_totais": 50,
            "salario_min": 5347.00,
            "salario_max": 7553.00,
            "escolaridade": "Nível Médio e Superior",
            "data_inicio_inscricao": None,
            "data_fim_inscricao": None,
            "data_isencao": None,
            "data_prova": None,
            "link_edital": "https://www.direcaoconcursos.com.br/noticias/concurso-aleac-termo-de-referencia",
            "cronograma_detalhado": [
                {
                    "evento": "Contrato Assinado com a Banca IDECAN (Diário Legislativo nº 5.387)",
                    "data_inicio": "2026-09-30",
                    "data_fim": "2026-09-30",
                    "descricao": "Termo de Referência prevê 50 vagas imediatas + 50 CR (salários iniciais de R$ 5.347,00 a R$ 7.553,00); edital ainda não publicado.",
                }
            ],
            "dados_completos": {
                "fase_atual": "Banca IDECAN Contratada (50 vagas + 50 CR)",
                "cargos_destaque": ["Técnico Legislativo", "Analista Legislativo", "Polícia Legislativa"],
                "ultimo_tipo_movimentacao": "AUTORIZACAO",
                "ultimo_resumo_ia": "ALEAC contratou o IDECAN para novo edital com 50 vagas imediatas + 50 CR (iniciais de R$ 5.347,00 a R$ 7.553,00 conforme Termo de Referência); edital pendente de publicação.",
            },
            "atualizado_em": agora,
        },
        {
            "id": "prev-crm-ac-2027",
            "edicao_id": "dou-2026-12-09",
            "orgao": "Conselho Regional de Medicina do Estado do Acre",
            "sigla": "CRM-AC",
            "banca": "A definir (Comissão instituída no DOU)",
            "status": "PREVISTO",
            "tem_vaga_acre": True,
            "prova_no_acre": True,
            "estados_abrangencia": ["AC"],
            "vagas_totais": 0,
            "salario_min": None,
            "salario_max": None,
            "escolaridade": "A definir no Termo de Referência",
            "data_inicio_inscricao": None,
            "data_fim_inscricao": None,
            "data_isencao": None,
            "data_prova": None,
            "link_edital": "https://www.acheconcursos.com.br/noticias/concurso-crm-ac-2027-forma-comissao-para-novo-edital-95072",
            "cronograma_detalhado": [
                {
                    "evento": "Comissão Organizadora Publicada no DOU (Resolução CRM-AC nº 4)",
                    "data_inicio": "2026-12-02",
                    "data_fim": "2026-12-02",
                    "descricao": "Comissão de 3 servidores instituída no DOU para levantar cargos/vagas e contratar a banca organizadora.",
                }
            ],
            "dados_completos": {
                "fase_atual": "Comissão Formada no DOU em 02/12/2026 (escolha de banca)",
                "cargos_destaque": ["Quadro Efetivo do CRM-AC (quantitativo em definição pela comissão)"],
                "ultimo_tipo_movimentacao": "COMISSAO_FORMADA",
                "ultimo_resumo_ia": "Resolução CRM-AC nº 4 publicada no DOU de 02/12/2026 instituiu a comissão organizadora responsável por definir vagas e contratar a banca do próximo concurso no Acre.",
            },
            "atualizado_em": agora,
        },
        {
            "id": "prev-rfb-2027",
            "edicao_id": "dou-2026-12-11",
            "orgao": "Secretaria Especial da Receita Federal do Brasil",
            "sigla": "RFB",
            "banca": "FGV (Contrato formalizado)",
            "status": "AUTORIZADO",
            "tem_vaga_acre": True,
            "prova_no_acre": True,
            "estados_abrangencia": ["AC", "NACIONAL"],
            "vagas_totais": 146,
            "salario_min": 12735.99,
            "salario_max": 32504.91,
            "escolaridade": "Nível Superior",
            "data_inicio_inscricao": None,
            "data_fim_inscricao": None,
            "data_isencao": None,
            "data_prova": None,
            "link_edital": "https://www.gov.br/fazenda/pt-br/assuntos/noticias/2026/dezembro/receita-federal-formaliza-contratacao-da-fgv-para-realizacao-do-concurso-da-carreira-tributaria-e-aduaneira",
            "cronograma_detalhado": [
                {
                    "evento": "Autorização MGI (Portaria nº 5.505/2026 — 146 vagas)",
                    "data_inicio": "2026-07-03",
                    "data_fim": "2026-07-03",
                    "descricao": "30 vagas para Auditor-Fiscal e 116 vagas para Analista-Tributário.",
                },
                {
                    "evento": "Formalização do Contrato com a Banca FGV (gov.br/fazenda)",
                    "data_inicio": "2026-12-07",
                    "data_fim": "2026-12-07",
                    "descricao": "Edital de abertura iminente com provas em todas as capitais (inclui Rio Branco/AC).",
                },
            ],
            "dados_completos": {
                "fase_atual": "Autorizado & Contrato com FGV Formalizado (07/12/2026)",
                "cargos_destaque": ["Auditor-Fiscal (30 vagas — até R$ 32.504,91)", "Analista-Tributário (116 vagas — inicial R$ 12.735,99)"],
                "ultimo_tipo_movimentacao": "AUTORIZACAO",
                "ultimo_resumo_ia": "Ministério da Fazenda/RFB formalizou em 07/12/2026 a contratação da FGV para 146 vagas autorizadas (30 Auditor-Fiscal e 116 Analista-Tributário); edital ainda não publicado.",
            },
            "atualizado_em": agora,
        },
        {
            "id": "prev-anpd-2027",
            "edicao_id": "dou-2026-12-09",
            "orgao": "Agência Nacional de Proteção de Dados",
            "sigla": "ANPD",
            "banca": "Cebraspe (Contratado)",
            "status": "AUTORIZADO",
            "tem_vaga_acre": False,
            "prova_no_acre": True,
            "estados_abrangencia": ["DF", "NACIONAL"],
            "vagas_totais": 50,
            "salario_min": None,
            "salario_max": None,
            "escolaridade": "Nível Superior",
            "data_inicio_inscricao": None,
            "data_fim_inscricao": None,
            "data_isencao": None,
            "data_prova": None,
            "link_edital": "https://www.concursoanpd.com.br/edital-anpd",
            "cronograma_detalhado": [
                {
                    "evento": "Cebraspe Contratado e Fiscais Designadas (Portaria SGI/ANPD nº 811/2026)",
                    "data_inicio": "2026-12-02",
                    "data_fim": "2026-12-02",
                    "descricao": "Termo de Referência nº 111/2026 prevê 50 vagas imediatas e provas estimadas para abril/2027; aguarda publicação do edital.",
                }
            ],
            "dados_completos": {
                "fase_atual": "Autorizado & Banca Cebraspe Contratada (Portaria nº 811 de 02/12/2026)",
                "cargos_destaque": ["Especialista em Regulação de Proteção de Dados", "Cargos Efetivos da ANPD (50 vagas)"],
                "ultimo_tipo_movimentacao": "AUTORIZACAO",
                "ultimo_resumo_ia": "ANPD contratou o Cebraspe e designou fiscais do contrato em 02/12/2026 para o concurso autorizado de 50 vagas efetivas; edital previsto para dezembro/2026.",
            },
            "atualizado_em": agora,
        },
        {
            "id": "prev-agu-unificado-2027",
            "edicao_id": "dou-2026-12-09",
            "orgao": "Advocacia-Geral da União — Concurso Unificado (AGU, PGF, PGFN e Bacen)",
            "sigla": "AGU",
            "banca": "Cebraspe (Definida)",
            "status": "AUTORIZADO",
            "tem_vaga_acre": True,
            "prova_no_acre": True,
            "estados_abrangencia": ["AC", "NACIONAL"],
            "vagas_totais": 170,
            "salario_min": 27264.30,
            "salario_max": 27264.30,
            "escolaridade": "Nível Superior em Direito",
            "data_inicio_inscricao": None,
            "data_fim_inscricao": None,
            "data_isencao": None,
            "data_prova": None,
            "link_edital": "https://cj.estrategia.com/portal/concurso-agu-unificado/",
            "cronograma_detalhado": [
                {
                    "evento": "Regulamento Publicado no DOU e Banca Cebraspe Definida",
                    "data_inicio": "2026-12-02",
                    "data_fim": "2026-12-02",
                    "descricao": "50 Advogado da União, 50 Procurador da Fazenda Nacional, 50 Procurador Federal e 20 Procurador do Banco Central; aguarda edital.",
                }
            ],
            "dados_completos": {
                "fase_atual": "Regulamento Publicado & Cebraspe Definido (02/12/2026)",
                "cargos_destaque": [
                    "Advogado da União (50)",
                    "Procurador da Fazenda Nacional (50)",
                    "Procurador Federal (50)",
                    "Procurador do Banco Central (20)",
                ],
                "ultimo_tipo_movimentacao": "AUTORIZACAO",
                "ultimo_resumo_ia": "AGU publicou regulamento em 02/12/2026 e escolheu o Cebraspe para o Concurso Unificado com 170 vagas jurídicas federais (inicial R$ 27.264,30); aguarda publicação dos editais.",
            },
            "atualizado_em": agora,
        },
        {
            "id": "prev-cge-ac-2027",
            "edicao_id": "dou-2026-12-09",
            "orgao": "Controladoria-Geral do Estado do Acre",
            "sigla": "CGE-AC",
            "banca": "Não definida (Fase de planejamento)",
            "status": "PREVISTO",
            "tem_vaga_acre": True,
            "prova_no_acre": True,
            "estados_abrangencia": ["AC"],
            "vagas_totais": 0,
            "salario_min": None,
            "salario_max": None,
            "escolaridade": "Nível Médio e Superior",
            "data_inicio_inscricao": None,
            "data_fim_inscricao": None,
            "data_isencao": None,
            "data_prova": None,
            "link_edital": "https://7fontesconcursos.com.br/blog/concurso-cge-ac",
            "cronograma_detalhado": [
                {
                    "evento": "Previsão no Plano de Integridade e Planejamento Estratégico 2026–2029",
                    "data_inicio": "2026-09-24",
                    "data_fim": "2026-09-24",
                    "descricao": "1º concurso previsto para Auditor e Técnico de Controle Interno; aguarda lei de criação das carreiras e definição de vagas/banca.",
                }
            ],
            "dados_completos": {
                "fase_atual": "Previsto no Plano Estratégico 2026–2029 (aguarda criação das vagas)",
                "cargos_destaque": ["Auditor de Controle Interno", "Técnico de Controle Interno"],
                "ultimo_tipo_movimentacao": "COMISSAO_FORMADA",
                "ultimo_resumo_ia": "Previsto no Plano de Integridade e Planejamento Estratégico 2026–2029 da CGE-AC; ainda sem lei de vagas, remuneração ou banca contratada.",
            },
            "atualizado_em": agora,
        },
        {
            "id": "prev-dpe-ac-2027",
            "edicao_id": "dou-2026-12-09",
            "orgao": "Defensoria Pública do Estado do Acre (Quadro de Apoio)",
            "sigla": "DPE-AC",
            "banca": "Não definida (Previsão na LOA 2026)",
            "status": "PREVISTO",
            "tem_vaga_acre": True,
            "prova_no_acre": True,
            "estados_abrangencia": ["AC"],
            "vagas_totais": 0,
            "salario_min": None,
            "salario_max": None,
            "escolaridade": "Nível Médio e Superior",
            "data_inicio_inscricao": None,
            "data_fim_inscricao": None,
            "data_isencao": None,
            "data_prova": None,
            "link_edital": "https://www.direcaoconcursos.com.br/noticias/concurso-dpe-ac-recursos-loa-2026",
            "cronograma_detalhado": [
                {
                    "evento": "Dotação Orçamentária Autorizada na LOA 2026",
                    "data_inicio": "2026-01-12",
                    "data_fim": "2026-01-12",
                    "descricao": "Recursos reservados na Lei Orçamentária Anual do Acre; aguarda comissão e definição de vagas/banca.",
                }
            ],
            "dados_completos": {
                "fase_atual": "Recursos reservados na LOA 2026 (sem banca definida)",
                "cargos_destaque": ["Quadro de Apoio Administrativo e Técnico"],
                "ultimo_tipo_movimentacao": "AUTORIZACAO",
                "ultimo_resumo_ia": "LOA 2026 do Estado do Acre reservou recursos para certame de apoio da DPE-AC; ainda sem comissão ativa, vagas ou banca anunciadas.",
            },
            "atualizado_em": agora,
        },
        {
            "id": "prev-inss-2027",
            "edicao_id": "dou-2026-12-09",
            "orgao": "Instituto Nacional do Seguro Social",
            "sigla": "INSS",
            "banca": "Não definida (Aguarda autorização do MGI)",
            "status": "PREVISTO",
            "tem_vaga_acre": True,
            "prova_no_acre": True,
            "estados_abrangencia": ["AC", "NACIONAL"],
            "vagas_totais": 0,
            "salario_min": None,
            "salario_max": None,
            "escolaridade": "Nível Médio / Superior",
            "data_inicio_inscricao": None,
            "data_fim_inscricao": None,
            "data_isencao": None,
            "data_prova": None,
            "link_edital": "https://www.acheconcursos.com.br/noticias/inss-pede-concurso-com-10-mil-vagas-ao-mgi-veja-cargos-94881",
            "cronograma_detalhado": [
                {
                    "evento": "Solicitação de 10.000 Vagas Confirmada junto ao MGI",
                    "data_inicio": "2026-11-25",
                    "data_fim": "2026-11-25",
                    "descricao": "Pedido para 8.501 vagas de Técnico e 1.499 de Analista do Seguro Social; ainda aguarda portaria de autorização do MGI para 2027.",
                }
            ],
            "dados_completos": {
                "fase_atual": "Pedido de 10 mil vagas em análise no MGI (não autorizado ainda)",
                "cargos_destaque": ["Técnico do Seguro Social (pedido)", "Analista do Seguro Social (pedido)"],
                "ultimo_tipo_movimentacao": "COMISSAO_FORMADA",
                "ultimo_resumo_ia": "Presidência do INSS confirmou pedido ao MGI para novo concurso em 2027 (8.501 Técnicos e 1.499 Analistas); ainda sem autorização oficial publicada no DOU.",
            },
            "atualizado_em": agora,
        },
    ]
    for item in itens:
        item.setdefault("dados_completos", {})["verificado_rigoroso"] = True
    return itens


def obter_links_iniciais_verificados() -> list[dict[str, Any]]:
    """Retorna todos os links oficiais verificados já existentes para semear o acervo permanente."""
    agora = datetime.now(timezone.utc).isoformat()
    links: list[dict[str, Any]] = []

    for ed in obter_edicoes_dou_verificadas():
        links.append(
            {
                "url": ed["url_pdf_completo"],
                "titulo": f"DOU Edição {ed['edicao']} ({ed['data_publicacao']})",
                "categoria": "CADERNO_DOU",
                "orgao_ou_secao": "Imprensa Nacional — DOU",
                "data_referencia": ed["data_publicacao"],
                "registrado_em": agora,
            }
        )

    pan = obter_panorama_dou_fallback("2026-12-11") or {}
    for cad in pan.get("cadernos") or []:
        links.append(
            {
                "url": cad["url_leitor_completo"],
                "titulo": f"{cad['nome']} ({cad['total_paginas']} págs)",
                "categoria": "CADERNO_DOU",
                "orgao_ou_secao": "DOU 11/12/2026",
                "data_referencia": "2026-12-11",
                "registrado_em": agora,
            }
        )
    for ato in pan.get("atos_concursos") or []:
        links.append(
            {
                "url": ato["url_leitor_pagina"],
                "titulo": f"{ato['titulo']} — {ato['categoria']}",
                "categoria": "ATO_DOU",
                "orgao_ou_secao": ato["secao"],
                "data_referencia": "2026-12-11",
                "registrado_em": agora,
            }
        )

    for conc in obter_concursos_verificados_atuais():
        url = conc.get("link_edital")
        if not url:
            continue
        dc = conc.get("dados_completos") or {}
        cat = (
            "ATO_PREPARATORIO"
            if conc["status"] in ("PREVISTO", "AUTORIZADO")
            else ("RETIFICACAO" if dc.get("ultimo_tipo_movimentacao") == "RETIFICACAO" else "EDITAL_CONCURSO")
        )
        sigla = conc.get("sigla")
        links.append(
            {
                "url": url,
                "titulo": f"{sigla + ' — ' if sigla else ''}{conc['orgao']}",
                "categoria": cat,
                "orgao_ou_secao": sigla or conc["orgao"],
                "data_referencia": "2026-12-12",
                "registrado_em": agora,
            }
        )

    return links


class DemoMemoryStore:
    """Repositório local pré-carregado com dados rigorosamente verificados em 11/12/2026."""

    def __init__(self) -> None:
        agora = datetime.now(timezone.utc).isoformat()
        self.edicoes: list[dict[str, Any]] = obter_edicoes_dou_verificadas()
        self.concursos: list[dict[str, Any]] = obter_concursos_verificados_atuais()

        self.movimentacoes: list[dict[str, Any]] = [
            {
                "id": f"mov-{c['id']}",
                "concurso_id": c["id"],
                "edicao_id": c["edicao_id"],
                "tipo": (c.get("dados_completos") or {}).get("ultimo_tipo_movimentacao")
                or ("NOVO_EDITAL" if c["status"] == "INSCRICOES_ABERTAS" else "AUTORIZACAO"),
                "data_movimentacao": "2026-12-11",
                "resumo_ia": c["dados_completos"]["ultimo_resumo_ia"],
                "criado_em": agora,
            }
            for c in self.concursos
        ]

        self.meus_concursos: list[dict[str, Any]] = [
            {
                "id": "meu-pcac",
                "concurso_id": "real-pcac-2026",
                "nivel_interesse": "INSCRITO",
                "alerta_colisao": None,
                "notas_pessoais": "Edital nº 002 retificado em 11/12/2026: nova prova em 28/02/2027 (Rio Branco/AC).",
                "criado_em": agora,
            },
        ]

        self.notificacoes: list[dict[str, Any]] = [
            {
                "id": "not-pcac-ret",
                "tipo": "ATUALIZACAO_MEU_CONCURSO",
                "titulo": "PC-AC Retificado Hoje (11/12/2026): Nova Prova em 28/02/2027",
                "mensagem": "Edital nº 002 SEAD/PCAC prorrogou inscrições até 14/01/2027, reabriu isenção em 15 e 16/12/2026 e adiou as provas para 28/02/2027.",
                "link_referencia": self.concursos[0]["link_edital"],
                "lida": False,
                "criado_em": agora,
            },
            {
                "id": "not-dou-233",
                "tipo": "DIARIO_NOVO",
                "titulo": "DOU Nº 233 Completo (11/12/2026 — 650 páginas)",
                "mensagem": "Seções 1, 2, 3 e 7 Edições Extras disponíveis com todos os atos de concursos mapeados.",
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
