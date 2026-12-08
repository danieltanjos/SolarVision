import { createClient } from "@supabase/supabase-js";
import { COLUNAS_PERFIL, COLUNAS_PERFIL_BASE, colunaInexistente, perfilComPadrao, semColunasNovas } from "./perfil.js";

// No navegador o Vite injeta import.meta.env; no Node (teste e2e) as variáveis vêm de process.env.
const env = import.meta.env ?? process.env;

export const supabase = createClient(env.VITE_SUPABASE_URL, env.VITE_SUPABASE_PUBLISHABLE_KEY);

// Valores públicos (já vão no JavaScript do site), mostrados no gateway.toml de um gateway novo.
export const SUPABASE_PUBLICO = { url: env.VITE_SUPABASE_URL, apikey: env.VITE_SUPABASE_PUBLISHABLE_KEY };

// Devolve os dados da consulta ou lança o erro do Supabase.
async function unwrap(query) {
  const { data, error } = await query;
  if (error) throw error;
  return data;
}

// Os aliases (campo:coluna) mantêm o mesmo formato JSON que a API Spring Boot devolvia.
export async function listGroups() {
  const groups = await unwrap(
    supabase
      .from("grupos_solares")
      .select(
        "id, nome, status, latitude, longitude, criadoEm:criado_em, tarifaKwh:tarifa_kwh, custoLimpeza:custo_limpeza, placas(count)"
      )
      .order("id")
  );
  return groups.map(({ placas, ...group }) => ({ ...group, totalPlacas: placas[0]?.count ?? 0 }));
}

export function listPanels() {
  return unwrap(
    supabase
      .from("placas")
      .select(
        "id, modelo, status, grupoId:grupo_id, criadoEm:criado_em, potenciaWp:potencia_wp, inclinacao, azimute, " +
          "instaladaEm:instalada_em, climaHistoricoEm:clima_historico_em, perdaSujeira:perda_sujeira, " +
          "...grupos_solares(grupoNome:nome, latitude, longitude, tarifaKwh:tarifa_kwh, custoLimpeza:custo_limpeza)"
      )
      .order("id")
  );
}

export function listCleanings() {
  return unwrap(
    supabase
      .from("limpezas")
      .select("id, placaId:placa_id, dataLimpeza:data_limpeza, observacao, criadoEm:criado_em, ...placas(placaModelo:modelo)")
      .order("data_limpeza", { ascending: false })
      .order("id", { ascending: false })
  );
}

// Campos da tela -> colunas. Campo undefined some do JSON, então o update altera só o que foi informado.
const colunasGrupo = ({ nome, status, latitude, longitude, tarifaKwh, custoLimpeza }) => ({
  nome: nome?.trim(),
  status,
  latitude,
  longitude,
  tarifa_kwh: tarifaKwh,
  custo_limpeza: custoLimpeza
});

const colunasPlaca = ({ grupoId, modelo, status, potenciaWp, inclinacao, azimute, instaladaEm }) => ({
  grupo_id: grupoId,
  modelo: modelo?.trim(),
  status,
  potencia_wp: potenciaWp,
  inclinacao,
  azimute,
  instalada_em: instaladaEm
});

const colunasLimpeza = ({ placaId, dataLimpeza, observacao }) => ({
  placa_id: placaId,
  data_limpeza: dataLimpeza,
  observacao: observacao?.trim()
});

// Devolve { id } do grupo criado.
export function createGroup(grupo) {
  return unwrap(supabase.from("grupos_solares").insert(colunasGrupo(grupo)).select("id").single());
}

// Mudar latitude/longitude faz o pg_cron recarregar o clima das placas do grupo (trigger no banco).
export function updateGroup(id, grupo) {
  return unwrap(supabase.from("grupos_solares").update(colunasGrupo(grupo)).eq("id", id));
}

// Cascata: placas, limpezas e clima do grupo.
export function deleteGroup(id) {
  return unwrap(supabase.from("grupos_solares").delete().eq("id", id));
}

// Com local (no grupo), potência, inclinação e azimute, o pg_cron carrega 5 anos de clima em ~1 min.
// Devolve { id } da placa criada.
export function createPanel(placa) {
  return unwrap(supabase.from("placas").insert(colunasPlaca(placa)).select("id").single());
}

// Mudar inclinação, azimute ou grupo faz o pg_cron recarregar o clima da placa (trigger no banco).
export function updatePanel(id, placa) {
  return unwrap(supabase.from("placas").update(colunasPlaca(placa)).eq("id", id));
}

export function deletePanel(id) {
  return unwrap(supabase.from("placas").delete().eq("id", id));
}

// Devolve { id } da limpeza registrada.
export function createCleaning(limpeza) {
  return unwrap(supabase.from("limpezas").insert(colunasLimpeza(limpeza)).select("id").single());
}

export function updateCleaning(id, limpeza) {
  return unwrap(supabase.from("limpezas").update(colunasLimpeza(limpeza)).eq("id", id));
}

export function deleteCleaning(id) {
  return unwrap(supabase.from("limpezas").delete().eq("id", id));
}

// A RLS só devolve a linha do próprio usuário logado. Limiares em fração (0,10 = 10 %).
// Sem as colunas de migrations ainda não aplicadas (lib/perfil.js), carrega com o padrão delas.
export async function getCurrentUser() {
  const { data, error } = await supabase.from("usuarios").select(COLUNAS_PERFIL).single();
  if (!error) return data;
  if (!colunaInexistente(error)) throw error;
  return perfilComPadrao(await unwrap(supabase.from("usuarios").select(COLUNAS_PERFIL_BASE).single()));
}

// Nome e preferências do usuário logado; só os campos informados mudam. O banco recusa role e email (grant por coluna).
// Sem as colunas de migrations ainda não aplicadas, salva o resto.
export async function salvarPerfil(id, perfil) {
  const colunas = {
    nome: perfil.nome?.trim(),
    alerta_limpeza: perfil.alertaLimpeza,
    alerta_previsao: perfil.alertaPrevisao,
    alerta_desempenho: perfil.alertaDesempenho,
    alerta_deficit: perfil.alertaDeficit,
    limiar_limpeza: perfil.limiarLimpeza,
    limiar_previsao: perfil.limiarPrevisao,
    tarifa_padrao: perfil.tarifaPadrao,
    custo_limpeza_padrao: perfil.custoLimpezaPadrao,
    rastreamento: perfil.rastreamento
  };
  const { data, error } = await supabase.from("usuarios").update(colunas).eq("id", id);
  if (!error) return data;
  if (!colunaInexistente(error)) throw error;
  return unwrap(supabase.from("usuarios").update(semColunasNovas(colunas)).eq("id", id));
}

// Lote de eventos de uso (lib/tracking.js) para a tabela coletora; o datalake lê de lá. Só insert:
// nem o próprio usuário lê os eventos pela API.
// Uma exportação do datalake ('bi' ou 'mapa_calor'). A RLS só deixa ADMIN ler; sem a tabela (migration
// não aplicada), sem permissão ou sem a linha, devolve null e o app cai no arquivo local de desenvolvimento.
export async function getBiExportacao(nome) {
  const { data, error } = await supabase.from("bi_exportacoes").select("dados").eq("nome", nome).maybeSingle();
  return error ? null : (data?.dados ?? null);
}

export function enviarEventos(lote) {
  return unwrap(supabase.from("eventos_coletados").insert(lote.map((evento) => ({ evento }))));
}

export function getDashboardSummary() {
  return unwrap(supabase.rpc("dashboard_resumo"));
}

// medida = real: leituras importadas nas horas que as têm (medidaSensorWh), senão simulado (estimado menos a sujeira).
// perdaSujeiraWh: a sujeira do balde (nas horas medidas, a do modelo; não a diferença entre estimado e medido).
// grupoId/placaId opcionais: sem eles, soma todas as placas.
export function getDashboardMetrics({ granularidade, dataInicio, dataFim, grupoId = null, placaId = null }) {
  return unwrap(
    supabase.rpc("dashboard_metricas", {
      granularidade,
      data_inicio: dataInicio,
      data_fim: dataFim,
      grupo: grupoId,
      placa: placaId
    }).select("x, medida, estimada, medidaWh:medida_wh, estimadaWh:estimada_wh, medidaSensorWh:medida_sensor_wh, perdaSujeiraWh:perda_sujeira_wh")
  );
}

// Energia estimada por dia (só o clima), para o Calendário de geração: leve o bastante para um ano inteiro.
// Sem a função no banco (migration ainda não aplicada), cai no dashboard_metricas, mais pesado.
export async function getCalendarioEstimado({ dataInicio, dataFim, grupoId = null, placaId = null }) {
  const { data, error } = await supabase
    .rpc("calendario_estimado", { data_inicio: dataInicio, data_fim: dataFim, grupo: grupoId, placa: placaId })
    .select("x, estimadaWh:estimada_wh");
  if (error?.code === "PGRST202") return getDashboardMetrics({ granularidade: "dia", dataInicio, dataFim, grupoId, placaId });
  if (error) throw error;
  return data;
}

// Grava um lote de leituras { dataHora, watts } de uma placa; reimportar o mesmo instante atualiza em vez de duplicar.
export function salvarLeituras(placaId, leituras) {
  return unwrap(
    supabase.from("leituras_energia").upsert(
      leituras.map(({ dataHora, watts }) => ({ placa_id: placaId, data_hora: dataHora, wats_gerados: watts })),
      { onConflict: "placa_id,data_hora" }
    )
  );
}

// Gateways dos grupos visíveis, com os canais (portas de microinversor) de cada um. O hash do token nunca sai do banco.
// Sem as tabelas (migration ainda não aplicada), devolve null e a seção não aparece.
export async function listGateways() {
  const { data, error } = await supabase
    .from("gateways")
    .select(
      "id, nome, grupoId:grupo_id, software, ultimaAmostra:ultima_amostra, ultimoEnvio:ultimo_envio, criadoEm:criado_em, " +
        "canais(id, sn, porta, idStr:id_str, fabricante, modelo, placaId:placa_id, ultimaLeitura:ultima_leitura, ultimoEstado:ultimo_estado)"
    )
    .order("id");
  if (error?.code === "42P01" || error?.code === "PGRST205") return null;
  if (error) throw error;
  return data;
}

// Cria o gateway do grupo e devolve o token 'svg_...': ele aparece uma vez só (o banco guarda o hash).
export function criarGateway(grupoId, nome) {
  return unwrap(supabase.rpc("criar_gateway", { grupo: grupoId, nome }));
}

// Troca o token (perdido ou vazado): o antigo para de valer na hora; canais e leituras continuam.
export function novoTokenGateway(id) {
  return unwrap(supabase.rpc("novo_token_gateway", { gateway: id }));
}

// Cascata: canais, amostras e leituras medidas do gateway (as horas voltam ao estimado).
export function excluirGateway(id) {
  return unwrap(supabase.from("gateways").delete().eq("id", id));
}

// Liga a porta a uma placa do mesmo grupo (null desliga); o banco recalcula a energia medida do equipamento.
export function vincularCanal(canalId, placaId) {
  return unwrap(supabase.from("canais").update({ placa_id: placaId }).eq("id", canalId));
}

// Procura falha (sem geração com sol) e queda repentina nas leituras do período, no grupo da placa;
// grava os alertas no sino e devolve quantos são novos.
export function verificarDeficit(placaId, { dataInicio, dataFim }) {
  return unwrap(supabase.rpc("gerar_alertas_deficit", { data_inicio: dataInicio, data_fim: dataFim, placa: placaId }));
}

// kWh/kWp e desempenho (real ÷ estimado) de cada placa no período; anomalia = mais de 10 p.p. abaixo da mediana do grupo.
export function getRankingPlacas({ dataInicio, dataFim, grupoId = null }) {
  return unwrap(
    supabase.rpc("ranking_placas", { data_inicio: dataInicio, data_fim: dataFim, grupo: grupoId }).select(
      "placaId:placa_id, realWh:real_wh, estimadaWh:estimada_wh, kwhKwp:kwh_kwp, desempenho, desempenhoGrupo:desempenho_grupo, anomalia"
    )
  );
}

// Valores do período: realWh, estimadaWh (das horas com real), economia (R$), perdaSujeiraWh, perdaSujeira (R$) e placasSemTarifa.
export function getFinanceiro({ dataInicio, dataFim, grupoId = null, placaId = null }) {
  return unwrap(
    supabase.rpc("dashboard_financeiro", { data_inicio: dataInicio, data_fim: dataFim, grupo: grupoId, placa: placaId })
  );
}

// Por placa visível: perda, quanto se perde na semana sem limpar, chuva prevista e se vale limpar agora (motivo).
export function getRecomendacoesLimpeza() {
  return unwrap(
    supabase
      .rpc("recomendacoes_limpeza")
      .select(
        "placaId:placa_id, perda, perdaKwhSemana:perda_kwh_semana, perdaRsSemana:perda_rs_semana, custoLimpeza:custo_limpeza, " +
          "chuvaPrevistaEm:chuva_prevista_em, diasParaCompensar:dias_para_compensar, limpar, motivo"
      )
  );
}

// Previsão do modelo do datalake (previsoes_ml) por placa e dia, nas placas que a RLS deixa ver. Sem a tabela
// (migration não aplicada) ou sem previsão, devolve [] e o card fica só com a estimativa física.
export async function getPrevisaoMl({ dataInicio, dataFim, grupoId = null, placaId = null }) {
  let consulta = supabase
    .from("previsoes_ml")
    .select("dia, estimadaWh:estimada_wh, previstaWh:prevista_wh, p10Wh:p10_wh, p90Wh:p90_wh, modelo, placas!inner(grupo_id)")
    .gte("dia", dataInicio)
    .lte("dia", dataFim);
  if (placaId) consulta = consulta.eq("placa_id", placaId);
  else if (grupoId) consulta = consulta.eq("placas.grupo_id", grupoId);
  const { data, error } = await consulta;
  return error ? [] : data;
}

// Estimado (só o clima) da mesma janela nos 5 anos anteriores, com os mesmos x de getDashboardMetrics.
export function getDashboardHistorico({ granularidade, dataInicio, dataFim, grupoId = null, placaId = null }) {
  return unwrap(
    supabase.rpc("dashboard_historico", {
      granularidade,
      data_inicio: dataInicio,
      data_fim: dataFim,
      grupo: grupoId,
      placa: placaId
    }).select("x, mediaW:media_w, mediaWh:media_wh, minWh:min_wh, maxWh:max_wh, anos")
  );
}

// Por dia encerrado: a previsão guardada na véspera (21:00) x o estimado com o clima que aconteceu.
export function getAcertoPrevisao({ dias = 7, grupoId = null, placaId = null } = {}) {
  return unwrap(
    supabase.rpc("acerto_previsao", { dias, grupo: grupoId, placa: placaId })
      .select("dia, previstoWh:previsto_wh, ocorridoWh:ocorrido_wh")
  );
}

// Alertas dos grupos visíveis (gerados pelo pg_cron às 07:00), mais recentes primeiro; placaModelo null = alerta do grupo.
export function listAlertas() {
  return unwrap(
    supabase
      .from("alertas")
      .select(
        "id, tipo, mensagem, grupoId:grupo_id, placaId:placa_id, criadoEm:criado_em, lidoEm:lido_em, " +
          "...grupos_solares(grupoNome:nome), ...placas(placaModelo:modelo)"
      )
      .order("criado_em", { ascending: false })
      .order("id", { ascending: false })
      .limit(20)
  );
}

// Marca um alerta (id) ou todos os não lidos; o banco só deixa o dono alterar lido_em.
export function marcarAlertasLidos(id = null) {
  const query = supabase.from("alertas").update({ lido_em: new Date().toISOString() }).is("lido_em", null);
  return unwrap(id ? query.eq("id", id) : query);
}

const MENSAGENS = {
  "Invalid login credentials": "Credenciais inválidas.",
  "User already registered": "Já existe um usuário cadastrado com este email.",
  "Email not confirmed": "Confirme seu e-mail antes de entrar.",
  "New password should be different from the old password.": "A nova senha deve ser diferente da atual."
};

export function extractErrorMessage(error) {
  const message = error?.message ?? "";

  // Sem resposta do servidor (rede fora do ar / Supabase indisponível)
  if (error?.name === "AuthRetryableFetchError" || /failed to fetch|network/i.test(message)) {
    return "Não foi possível conectar ao servidor. Tente novamente em instantes.";
  }

  // Violação de CHECK no banco (ex.: nome só com espaços)
  if (error?.code === "23514") {
    return "Dados inválidos.";
  }

  return MENSAGENS[message] || message || "Não foi possível concluir a operação.";
}
