// Teste de ponta a ponta: o api.js do frontend contra o Supabase real (o mesmo banco de QA e produção).
// Uso: node --env-file=frontend/.env.local --test supabase/tests/e2e.mjs
// Usa uma conta fixa (criada na 1ª execução) e apaga o grupo/placa/limpeza/clima que criar.
// O teste do clima espera o pg_cron (até ~3 min).
import { after, before, test } from "node:test";
import assert from "node:assert/strict";
import { createRequire } from "node:module";

// O supabase-js está instalado só no frontend.
const { createClient } = createRequire(new URL("../../frontend/package.json", import.meta.url))("@supabase/supabase-js");
import * as api from "../../frontend/src/lib/api.js";

const { supabase } = api;
const email = process.env.E2E_EMAIL ?? "e2e-solarvision@mailinator.com";
const senha = process.env.E2E_SENHA ?? "Solar-E2E-2026!";
const sufixo = Date.now();
let grupo;
let placa;

before(async () => {
  const login = await supabase.auth.signInWithPassword({ email, password: senha });
  if (login.error) {
    const cadastro = await supabase.auth.signUp({ email, password: senha, options: { data: { nome: "E2E SolarVision" } } });
    if (cadastro.error) throw cadastro.error;
    assert.ok(cadastro.data.session, "signUp sem sessão: desligue 'Confirm email' no Supabase Auth");
  }
});

after(async () => {
  if (grupo) await supabase.from("grupos_solares").delete().eq("id", grupo.id); // cascata: placa e limpeza
  await supabase.auth.signOut();
});

test("anônimo não lê dados (RLS)", async () => {
  const rest = (caminho, init) =>
    fetch(`${process.env.VITE_SUPABASE_URL}/rest/v1/${caminho}`, {
      ...init,
      headers: { apikey: process.env.VITE_SUPABASE_PUBLISHABLE_KEY }
    });
  assert.deepEqual(await (await rest("grupos_solares?select=id")).json(), []);
  assert.ok(!(await rest("rpc/dashboard_resumo", { method: "POST" })).ok);
  assert.ok(!(await rest("rpc/calendario_estimado", { method: "POST" })).ok);
  assert.ok(!(await rest("alertas?select=id")).ok);
});

test("perfil criado pelo trigger", async () => {
  const perfil = await api.getCurrentUser();
  assert.equal(perfil.email, email);
  assert.equal(perfil.role, "USER");
});

test("salva nome e preferências; o próprio papel não muda", async () => {
  const antes = await api.getCurrentUser();
  await api.salvarPerfil(antes.id, { nome: " E2E Editado ", alertaPrevisao: false, limiarLimpeza: 0.05, tarifaPadrao: 0.95, custoLimpezaPadrao: 30 });
  const depois = await api.getCurrentUser();
  assert.deepEqual(
    [depois.nome, depois.alertaPrevisao, depois.alertaLimpeza, depois.limiarLimpeza, depois.tarifaPadrao, depois.custoLimpezaPadrao],
    ["E2E Editado", false, antes.alertaLimpeza, 0.05, 0.95, 30]
  );
  assert.equal(await api.salvarPerfil(antes.id, { limiarLimpeza: 0.5 }).catch(api.extractErrorMessage), "Dados inválidos.");
  const { error } = await supabase.from("usuarios").update({ role: "ADMIN" }).eq("id", antes.id);
  assert.ok(error, "o usuário não pode mudar o próprio papel");
  assert.equal((await api.getCurrentUser()).role, "USER");
  await api.salvarPerfil(antes.id, antes); // a conta de teste é fixa: volta ao que era
});

test("cadastra grupo, placa e limpeza no formato da API antiga", async () => {
  await api.createGroup({ nome: `  Grupo E2E ${sufixo} `, status: "ATIVO", latitude: -27.59, longitude: -48.55 });
  grupo = (await api.listGroups()).find((g) => g.nome === `Grupo E2E ${sufixo}`);
  assert.equal(grupo.totalPlacas, 0);

  await api.createPanel({ grupoId: grupo.id, modelo: "Placa E2E", status: "ATIVA", potenciaWp: 3000, inclinacao: 27, azimute: 0 });
  placa = (await api.listPanels()).find((p) => p.grupoId === grupo.id);
  assert.equal(placa.grupoNome, grupo.nome);
  assert.equal(placa.potenciaWp, 3000);
  assert.equal(placa.latitude, -27.59);
  assert.equal((await api.listGroups()).find((g) => g.id === grupo.id).totalPlacas, 1);

  await api.createCleaning({ placaId: placa.id, dataLimpeza: new Date().toISOString(), observacao: " e2e " });
  const limpeza = (await api.listCleanings()).find((l) => l.placaId === placa.id);
  assert.equal(limpeza.placaModelo, "Placa E2E");
  assert.equal(limpeza.observacao, "e2e");
});

test("outro usuário não vê nem apaga o grupo (RLS por dono)", async () => {
  const outro = createClient(process.env.VITE_SUPABASE_URL, process.env.VITE_SUPABASE_PUBLISHABLE_KEY, {
    auth: { persistSession: false }
  });
  const conta = { email: email.replace("@", "-2@"), password: senha };
  if ((await outro.auth.signInWithPassword(conta)).error) {
    const cadastro = await outro.auth.signUp({ ...conta, options: { data: { nome: "E2E SolarVision 2" } } });
    if (cadastro.error) throw cadastro.error;
  }
  const { data: visiveis } = await outro.from("grupos_solares").select("id").eq("id", grupo.id);
  assert.deepEqual(visiveis, []);
  await outro.from("grupos_solares").delete().eq("id", grupo.id);
  assert.ok((await api.listGroups()).some((g) => g.id === grupo.id), "o grupo foi apagado por outro usuário");
  const leitura = await outro.from("leituras_energia").insert({ placa_id: placa.id, data_hora: new Date().toISOString(), wats_gerados: 1 });
  assert.ok(leitura.error, "outro usuário não deve gravar leituras na placa");
  await outro.auth.signOut();
});

test("pg_cron carrega 5 anos de clima da placa nova e o dashboard estima a geração", { timeout: 240000 }, async () => {
  // o job roda a cada minuto; espera até ~3 min
  for (let tentativa = 0; tentativa < 18 && !placa.climaHistoricoEm; tentativa += 1) {
    await new Promise((resolve) => setTimeout(resolve, 10000));
    placa = (await api.listPanels()).find((p) => p.id === placa.id);
  }
  assert.ok(placa.climaHistoricoEm, "o histórico de clima não foi carregado em 3 min");

  const anoPassado = await api.getDashboardMetrics({
    granularidade: "mes",
    dataInicio: new Date(Date.now() - 4 * 365 * 864e5).toISOString(),
    dataFim: new Date(Date.now() - 3 * 365 * 864e5).toISOString()
  });
  assert.ok(anoPassado.filter((p) => p.estimada > 0).length >= 11, "esperava ~12 meses de estimativa de 3–4 anos atrás");

  // Filtros do Monitoramento: o grupo E2E só tem esta placa, então grupo e placa dão a mesma série.
  const mes = { granularidade: "dia", dataInicio: new Date(Date.now() - 30 * 864e5).toISOString(), dataFim: new Date().toISOString() };
  const daPlaca = await api.getDashboardMetrics({ ...mes, placaId: placa.id });
  assert.ok(daPlaca.length >= 30 && daPlaca.some((p) => p.estimadaWh > 0), "sem energia estimada da placa no último mês");
  assert.deepEqual(await api.getDashboardMetrics({ ...mes, grupoId: grupo.id }), daPlaca);
  assert.deepEqual(await api.getDashboardMetrics({ ...mes, placaId: -1 }), []);

  // Calendário de geração: a mesma energia estimada por dia, pela função leve (calendario_estimado).
  const calendario = await api.getCalendarioEstimado({ dataInicio: mes.dataInicio, dataFim: mes.dataFim, placaId: placa.id });
  assert.deepEqual(calendario.map((p) => p.x), daPlaca.map((p) => p.x));
  assert.ok(calendario.every((p, i) => Math.abs(p.estimadaWh - daPlaca[i].estimadaWh) <= 0.02), "calendário difere do dashboard");
  assert.deepEqual(await api.getCalendarioEstimado({ dataInicio: mes.dataInicio, dataFim: mes.dataFim, placaId: -1 }), []);

  // Real simulado = estimado menos a sujeira além dos 2% do PR (até 18%; a chuva também limpa), antes da limpeza registrada agora há pouco.
  const antesDaLimpeza = daPlaca.filter((p) => new Date(p.x) < Date.now() - 2 * 864e5 && p.estimadaWh > 0);
  assert.ok(
    antesDaLimpeza.length > 0 && antesDaLimpeza.every((p) => p.medidaWh <= p.estimadaWh + 0.05 && p.medidaWh >= 0.82 * p.estimadaWh - 0.05),
    "real deveria ficar entre 82% e 100% do estimado"
  );
  placa = (await api.listPanels()).find((p) => p.id === placa.id);
  assert.ok(placa.perdaSujeira < 0.001, "placa recém-limpa deveria estar sem perda");

  // Valores do mês: grupo sem tarifa (R$ 0, conta a placa sem tarifa).
  const financeiro = await api.getFinanceiro({ dataInicio: mes.dataInicio, dataFim: mes.dataFim, placaId: placa.id });
  assert.equal(financeiro.placasSemTarifa, 1);
  assert.equal(financeiro.economia, 0);
  assert.ok(financeiro.realWh > 0 && financeiro.perdaSujeiraWh >= 0);
  const recomendacao = (await api.getRecomendacoesLimpeza()).find((r) => r.placaId === placa.id);
  assert.equal(recomendacao.limpar, false, "placa recém-limpa não precisa de limpeza");
  assert.match(recomendacao.motivo, /ainda não precisa limpar/);

  // Estimado com a previsão do tempo (7 dias); real nunca no futuro.
  const proximos = await api.getDashboardMetrics({
    granularidade: "dia",
    dataInicio: new Date(Date.now() + 864e5).toISOString(),
    dataFim: new Date(Date.now() + 8 * 864e5).toISOString(),
    placaId: placa.id
  });
  assert.ok(proximos.filter((p) => p.estimadaWh > 0).length >= 5, "esperava previsão para os próximos dias");
  assert.ok(proximos.every((p) => p.medidaWh == null), "real não pode existir no futuro");

  const resumo = await api.getDashboardSummary();
  assert.ok(resumo.placasAtivas >= 1);
  assert.ok(resumo.previsaoAmanha > 0, "sem previsão para amanhã");
  assert.ok(resumo.totalGeradoHoje >= 0);

  // Leituras importadas viram o real medido da hora: 2 leituras de 1200 W espaçadas de 30 min = 1200 Wh.
  // Importar de novo (upsert) não duplica.
  const hora = new Date(Date.now() - 2 * 864e5);
  hora.setUTCHours(15, 0, 0, 0); // 12h em São Paulo
  const leituras = [0, 30].map((min) => ({ dataHora: new Date(hora.getTime() + min * 6e4).toISOString(), watts: 1200 }));
  await api.salvarLeituras(placa.id, leituras);
  await api.salvarLeituras(placa.id, leituras);
  const intervalo = { granularidade: "hora", dataInicio: hora.toISOString(), dataFim: hora.toISOString(), placaId: placa.id };
  const [medida] = await api.getDashboardMetrics(intervalo);
  assert.equal(medida.medidaWh, 1200);
  assert.equal(medida.medidaSensorWh, 1200);
  // Na hora medida, o perdido com sujeira é a sujeira do modelo (no máximo 18% do estimado), não estimado − medido.
  const valoresDaHora = await api.getFinanceiro({ dataInicio: hora.toISOString(), dataFim: hora.toISOString(), placaId: placa.id });
  assert.equal(valoresDaHora.realWh, 1200);
  assert.equal(valoresDaHora.estimadaWh, medida.estimadaWh);
  assert.ok(valoresDaHora.perdaSujeiraWh >= 0 && valoresDaHora.perdaSujeiraWh <= 0.18 * medida.estimadaWh + 0.01,
    `sujeira ${valoresDaHora.perdaSujeiraWh} Wh com estimado ${medida.estimadaWh} Wh`);
  assert.equal(medida.perdaSujeiraWh, valoresDaHora.perdaSujeiraWh);
  const [ranking] = await api.getRankingPlacas({ ...intervalo, grupoId: grupo.id });
  assert.equal(ranking.kwhKwp, 0.4); // 1200 Wh ÷ 3000 Wp
  assert.equal(ranking.anomalia, false); // grupo de uma placa só
});

test("média de 5 anos alinhada ao gráfico e acerto da previsão", async () => {
  const semana = { granularidade: "dia", dataInicio: new Date(Date.now() - 7 * 864e5).toISOString(), dataFim: new Date().toISOString(), placaId: placa.id };
  const [metricas, historico] = await Promise.all([api.getDashboardMetrics(semana), api.getDashboardHistorico(semana)]);
  assert.deepEqual(historico.map((h) => h.x), metricas.map((m) => m.x));
  assert.ok(historico.every((h) => h.anos >= 4 && h.minWh <= h.mediaWh && h.mediaWh <= h.maxWh), "média fora do mínimo/máximo");
  assert.deepEqual(await api.getAcertoPrevisao({ placaId: placa.id }), []); // a previsão só é guardada às 21:00
});

test("alertas: lista e marca como lido; só lido_em é alterável", async () => {
  // O pg_cron gera às 07:00; a conta de teste costuma não ter alertas, e marcar todos funciona mesmo assim.
  assert.ok(Array.isArray(await api.listAlertas()));
  await api.marcarAlertasLidos();
  assert.ok((await api.listAlertas()).every((a) => a.lidoEm));
  const { error } = await supabase.from("alertas").update({ mensagem: "x" }).eq("id", 0);
  assert.ok(error, "o dono não pode alterar a mensagem");

  // Déficit: o dono verifica a própria placa (a leitura de 1200 W do teste anterior não é falha);
  // varrer todos os grupos é só do pg_cron, e placa de outro dono (ou inexistente) é recusada.
  const periodo = { dataInicio: new Date(Date.now() - 3 * 864e5).toISOString(), dataFim: new Date().toISOString() };
  assert.equal(typeof (await api.verificarDeficit(placa.id, periodo)), "number");
  assert.ok((await supabase.rpc("gerar_alertas_deficit", { data_inicio: periodo.dataInicio, data_fim: periodo.dataFim })).error);
  await assert.rejects(api.verificarDeficit(-1, periodo));
});

test("erros chegam traduzidos", async () => {
  const granularidade = await api.getDashboardMetrics({ granularidade: "ano" }).catch(api.extractErrorMessage);
  assert.match(granularidade, /Granularidade inválida/);
  const nomeEmBranco = await api.createGroup({ nome: "   ", status: "ATIVO" }).catch(api.extractErrorMessage);
  assert.equal(nomeEmBranco, "Dados inválidos.");
});

test("eventos de uso: o app só grava, ninguém lê pela API, e o opt-out fica no perfil", async () => {
  // event_name fora do catálogo de propósito: se o coletor levar este evento, a Silver o rejeita.
  const evento = { event_id: `e2e-${sufixo}`, event_name: "e2e_teste", event_ts: new Date().toISOString(), params: {}, items: [] };
  await api.enviarEventos([evento]);
  const lidos = await supabase.from("eventos_coletados").select("id").limit(1);
  assert.ok(lidos.error || lidos.data.length === 0);

  const anonimo = await fetch(`${process.env.VITE_SUPABASE_URL}/rest/v1/eventos_coletados`, {
    method: "POST",
    headers: { apikey: process.env.VITE_SUPABASE_PUBLISHABLE_KEY, "Content-Type": "application/json", Prefer: "return=minimal" },
    body: JSON.stringify([{ evento: { ...evento, event_id: `e2e-anon-${sufixo}` } }])
  });
  assert.equal(anonimo.status, 201); // as telas de login e de criar conta enviam sem sessão
  await assert.rejects(api.enviarEventos([{ event_name: "page_view" }])); // sem event_id: não é evento

  const perfil = await api.getCurrentUser();
  assert.equal(perfil.rastreamento, true);
  await api.salvarPerfil(perfil.id, { rastreamento: false });
  assert.equal((await api.getCurrentUser()).rastreamento, false);
  await api.salvarPerfil(perfil.id, { rastreamento: true });
});

test("BI do datalake: só ADMIN lê bi_exportacoes", async () => {
  // a conta do teste é USER: a RLS devolve vazio, e o anônimo nem tem permissão
  const { data, error } = await supabase.from("bi_exportacoes").select("nome");
  assert.ifError(error);
  assert.deepEqual(data, []);
  assert.equal(await api.getBiExportacao("bi"), null);
  const anonimo = await fetch(`${process.env.VITE_SUPABASE_URL}/rest/v1/bi_exportacoes?select=nome`, {
    headers: { apikey: process.env.VITE_SUPABASE_PUBLISHABLE_KEY }
  });
  assert.ok(!anonimo.ok);
});

test("BI do datalake: ADMIN lê (com E2E_ADMIN_EMAIL e E2E_ADMIN_SENHA)", { skip: !process.env.E2E_ADMIN_EMAIL }, async () => {
  const admin = createClient(process.env.VITE_SUPABASE_URL, process.env.VITE_SUPABASE_PUBLISHABLE_KEY,
    { auth: { persistSession: false } });
  const login = await admin.auth.signInWithPassword({ email: process.env.E2E_ADMIN_EMAIL, password: process.env.E2E_ADMIN_SENHA });
  assert.ifError(login.error);
  // a conta é mesmo ADMIN: sem isso, o select abaixo também passaria para um USER (que lê vazio, sem erro)
  const perfil = await admin.from("usuarios").select("role").single();
  assert.ifError(perfil.error);
  assert.equal(perfil.data.role, "ADMIN");
  const { data, error } = await admin.from("bi_exportacoes").select("nome, gerado_em");
  assert.ifError(error);
  // o que existe aparece para o ADMIN: depois da primeira execução do datalake, 'bi' e 'mapa_calor'
  assert.ok(data.every((linha) => ["bi", "mapa_calor"].includes(linha.nome)));
  await admin.auth.signOut();
});

test("gateway SunSpec: token do dono, lote do gateway, canal ligado à placa (regras em ingestao.sql)", async () => {
  // O gateway chama a RPC como o gateway/ faz: publishable key + token no cabeçalho, sem sessão.
  const enviar = (lote, token) =>
    fetch(`${process.env.VITE_SUPABASE_URL}/rest/v1/rpc/ingerir_leituras`, {
      method: "POST",
      headers: { apikey: process.env.VITE_SUPABASE_PUBLISHABLE_KEY, "x-sv-token": token, "Content-Type": "application/json" },
      body: JSON.stringify({ lote })
    });
  const sn = `E2E${sufixo}`;
  const amostra = (minutosAtras, wh) => ({
    lido_em: new Date(Date.now() - minutosAtras * 60000).toISOString(),
    fonte: { endereco: "127.0.0.1:502", unidade: 1, base: 40000 },
    modelos: {
      1: { Mn: "Hoymiles", Md: "HMS-2000-4T", SN: sn },
      101: { W: 300, W_SF: 0, WH: 1000 + wh, WH_SF: 0, St: 4 },
      160: { DCW_SF: 0, DCWH_SF: 0, N: 1, module: [{ ID: 1, IDStr: "PV1", DCW: 310, DCWH: 5000 + wh, DCSt: 4 }] }
    }
  });
  const nome = `e2e-${sufixo}`;
  const lote = { versao: "1.0", gateway: { id: nome, software: "sv-gateway-sunspec@0.1.0" }, amostras: [amostra(10, 0), amostra(5, 25)] };

  const token = await api.criarGateway(grupo.id, nome);
  assert.match(token, /^svg_[0-9a-f]{64}$/);
  assert.equal((await enviar(lote, `svg_${"0".repeat(64)}`)).status, 401);

  const resposta = await enviar(lote, token);
  assert.equal(resposta.status, 200);
  assert.deepEqual(await resposta.json(), { aceitas: 2, repetidas: 0, rejeitadas: [], canais_sem_placa: [`${sn}:1`] });

  const [gateway] = (await api.listGateways()).filter((g) => g.nome === nome);
  assert.equal(gateway.grupoId, grupo.id);
  assert.equal(gateway.canais.length, 1);
  assert.equal("token_hash" in gateway, false);
  await api.vincularCanal(gateway.canais[0].id, placa.id);
  // 25 Wh DC × eficiência do intervalo (25 Wh AC ÷ 25 Wh DC = 1); o banco recalcula ao ligar o canal.
  const { data: leituras } = await supabase.from("leituras_medidas").select("energia_wh, metodo").eq("canal_id", gateway.canais[0].id);
  assert.equal(leituras.reduce((soma, l) => soma + l.energia_wh, 0), 25);
  assert.ok(leituras.every((l) => l.metodo === "ACUMULADOR"));

  // o anônimo não lê nada do gateway; trocar o token derruba o antigo
  const anonimo = await fetch(`${process.env.VITE_SUPABASE_URL}/rest/v1/leituras_medidas?select=canal_id`, {
    headers: { apikey: process.env.VITE_SUPABASE_PUBLISHABLE_KEY }
  });
  assert.ok(!anonimo.ok);
  await api.novoTokenGateway(gateway.id);
  assert.equal((await enviar(lote, token)).status, 401);
  await api.excluirGateway(gateway.id);
  assert.ok(!(await api.listGateways()).some((g) => g.id === gateway.id));
});

test("edita e exclui grupo, placa e limpeza", async () => {
  // Update parcial: só os campos informados mudam (o local continua).
  await api.updateGroup(grupo.id, { nome: ` Grupo E2E ${sufixo} editado `, tarifaKwh: 0.95, custoLimpeza: 30 });
  const editado = (await api.listGroups()).find((g) => g.id === grupo.id);
  assert.equal(editado.nome, `Grupo E2E ${sufixo} editado`);
  assert.deepEqual([editado.tarifaKwh, editado.custoLimpeza, editado.latitude], [0.95, 30, -27.59]);

  // Mudar a inclinação devolve a placa à fila do pg_cron para recarregar o clima (trigger da migration 20261008100000).
  await api.updatePanel(placa.id, { modelo: " Placa E2E editada ", inclinacao: 30, instaladaEm: "2024-01-15" });
  placa = (await api.listPanels()).find((p) => p.id === placa.id);
  assert.deepEqual([placa.modelo, placa.inclinacao, placa.instaladaEm, placa.potenciaWp], ["Placa E2E editada", 30, "2024-01-15", 3000]);
  assert.equal(placa.climaHistoricoEm, null, "mudar a inclinação deveria recarregar o clima");

  await api.createPanel({ grupoId: grupo.id, modelo: "Placa E2E 2", status: "ATIVA", instaladaEm: "2025-03-01" });
  const segunda = (await api.listPanels()).find((p) => p.grupoId === grupo.id && p.id !== placa.id);
  assert.equal(segunda.instaladaEm, "2025-03-01");
  await api.deletePanel(segunda.id);
  assert.equal((await api.listGroups()).find((g) => g.id === grupo.id).totalPlacas, 1);

  const limpeza = (await api.listCleanings()).find((l) => l.placaId === placa.id);
  await api.updateCleaning(limpeza.id, { observacao: " editada " });
  assert.equal((await api.listCleanings()).find((l) => l.id === limpeza.id).observacao, "editada");
  await api.deleteCleaning(limpeza.id);
  assert.ok(!(await api.listCleanings()).some((l) => l.id === limpeza.id));

  await api.deleteGroup(grupo.id); // cascata: placa e clima
  assert.ok(!(await api.listGroups()).some((g) => g.id === grupo.id));
  assert.ok(!(await api.listPanels()).some((p) => p.id === placa.id));
  grupo = null; // nada para o after() apagar
});
