import { test } from "node:test";
import assert from "node:assert/strict";
import {
  COLUNAS_PERFIL,
  COLUNAS_PERFIL_BASE,
  colunaInexistente,
  perfilComPadrao,
  semColunasNovas
} from "../src/lib/perfil.js";

test("PERFIL-COLUNAS: o select completo pede as colunas novas; o base, não", () => {
  assert.ok(COLUNAS_PERFIL.startsWith(COLUNAS_PERFIL_BASE));
  assert.match(COLUNAS_PERFIL, /, rastreamento(,|$)/);
  assert.match(COLUNAS_PERFIL, /alertaDeficit:alerta_deficit/);
  assert.doesNotMatch(COLUNAS_PERFIL_BASE, /rastreamento|alerta_deficit/);
  assert.match(COLUNAS_PERFIL_BASE, /\brole\b/);
});

test("PERFIL-42703: só o erro de coluna inexistente aciona o plano B", () => {
  assert.equal(colunaInexistente({ code: "42703" }), true);
  assert.equal(colunaInexistente({ code: "PGRST116" }), false);
  assert.equal(colunaInexistente(null), false);
});

test("PERFIL-PADRAO: sem as colunas novas, o ADMIN continua ADMIN e os padrões são os da migration", () => {
  const perfil = perfilComPadrao({ id: "1", nome: "Demo Admin", role: "ADMIN" });
  assert.equal(perfil.role, "ADMIN");
  assert.equal(perfil.nome, "Demo Admin");
  assert.equal(perfil.rastreamento, true);
  assert.equal(perfil.alertaDeficit, true);
  assert.equal(perfilComPadrao({ rastreamento: false }).rastreamento, false);
});

test("PERFIL-SALVAR: o update de plano B tira só as colunas novas", () => {
  const colunas = { nome: "Ana", alerta_limpeza: false, alerta_deficit: false, rastreamento: false };
  assert.deepEqual(semColunasNovas(colunas), { nome: "Ana", alerta_limpeza: false });
});
