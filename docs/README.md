# Documentação - SolarVision

Índice da documentação técnica do projeto (versão Supabase + Vercel).

| Documento | Conteúdo |
|---|---|
| [ARQUITETURA.md](ARQUITETURA.md) | Arquitetura do sistema: visão de implantação (Vercel + Supabase), camadas, fluxo de consulta, segurança (Auth + RLS por dono do grupo), geração estimada e real, análises, stack e decisões de projeto. |
| [MODELO-DE-CLASSES.md](MODELO-DE-CLASSES.md) | Modelo de domínio: diagrama das tabelas, colunas, domínios de valores, relacionamentos e índices. |
| [FUNCIONALIDADES.md](FUNCIONALIDADES.md) | Compilado das funcionalidades por módulo, com as tabelas e funções RPC usadas por cada tela. |
| [DECISOES-TECNICAS.md](DECISOES-TECNICAS.md) | Justificativa das escolhas (plataforma, framework x ferramenta x biblioteca, dimensões técnica/legal/institucional/ética, migração para Supabase + Vercel, clima pelo Open-Meteo, análises e trade-offs). |
| [FEATURES-INCOMPLETAS.md](FEATURES-INCOMPLETAS.md) | Funcionalidades parciais ou ainda não implementadas (perfil/senha, tela de ADMIN, QA separado, sensor/inversor, limites do modelo e das análises, alertas etc.), priorizadas, e o que a rodada de análises resolveu. |
| [PREDICAO-E-SENSORES.md](PREDICAO-E-SENSORES.md) | De onde vem cada dado (datasheet, inversor, estação), o que cada camada permite afirmar, o cenário com estação solarimétrica (normas, composição, integração, schema proposto, qualidade do sensor, piloto) e o resumo do plano de predição sem estação. |
| [INTEGRACAO-LEITURAS.md](INTEGRACAO-LEITURAS.md) | Leitura da geração de cada módulo em quase tempo real: microinversores (Hoymiles DTU, APsystems ECU) lidos por SunSpec Modbus, o que a especificação define (mapa, modelos 1, 101 a 103 e 160, "não implementado"), o gateway SolarVision e o contrato v1 de amostras SunSpec, com o [JSON Schema](contrato/leituras-v1.schema.json) e a regra que transforma acumuladores em energia. |
| [VIABILIDADE-MVP.md](VIABILIDADE-MVP.md) | Viabilidade (técnica, econômica, legal/LGPD, social), riscos, impacto esperado e métricas do MVP de BI do uso da plataforma (datalake + Spark ML). |
| [../datalake/](../datalake/README.md) | Datalake de uso: [enunciado](../datalake/docs/ENUNCIADO.md), [contrato do evento](../datalake/docs/CONTRATO_EVENTO.md), [pipeline](../datalake/pipeline/README.md) e [relatório com a qualidade do dado](../datalake/RELATORIO.md). |
| [validacao/RESULTADO.md](validacao/RESULTADO.md) | Validação do modelo de geração estimada contra 5 anos de leituras reais (Fotovoltaica-UFSC), com o script `validar-modelo.mjs`. |

## Histórico (versão Spring Boot/Docker)

Documentos produzidos antes da migração, mantidos como registro:

| Documento | Conteúdo |
|---|---|
| [QUALIDADE-E-TESTES.md](QUALIDADE-E-TESTES.md) | Estratégia, riscos, casos automatizados e funcionais, resultados e limitações. |
| [Relatório PDF](../SolarVision_Qualidade_e_Testes.pdf) | Relatório acadêmico de qualidade e testes, seguindo a apresentação do exemplo fornecido. |
| [evidencias/](evidencias/) e [testes-integrados.cjs](testes-integrados.cjs) | Resultados das execuções e roteiro funcional integrado. |
