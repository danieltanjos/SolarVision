// Colunas do perfil que vêm de migrations novas e podem ainda não existir no banco: no preview de um PR e na
// janela do deploy da qa, antes de o CI aplicar as migrations. Sem elas (erro 42703), o perfil carrega com o
// padrão da migration, para o app não perder o usuário e o papel (ADMIN), e o salvar ignora essas colunas.
//   rastreamento: 20261125090000_coletor_eventos.sql
//   alerta_deficit: 20261124120000_deficit_energetico.sql
export const COLUNAS_NOVAS = { rastreamento: "rastreamento", alerta_deficit: "alertaDeficit" };
export const PADRAO_COLUNAS_NOVAS = { rastreamento: true, alertaDeficit: true };

export const COLUNAS_PERFIL_BASE =
  "id, nome, email, role, criadoEm:criado_em, alertaLimpeza:alerta_limpeza, alertaPrevisao:alerta_previsao, " +
  "alertaDesempenho:alerta_desempenho, limiarLimpeza:limiar_limpeza, limiarPrevisao:limiar_previsao, " +
  "tarifaPadrao:tarifa_padrao, custoLimpezaPadrao:custo_limpeza_padrao";

export const COLUNAS_PERFIL =
  COLUNAS_PERFIL_BASE +
  Object.entries(COLUNAS_NOVAS)
    .map(([coluna, campo]) => (coluna === campo ? `, ${coluna}` : `, ${campo}:${coluna}`))
    .join("");

export function colunaInexistente(error) {
  return error?.code === "42703";
}

// Perfil lido só com as colunas base, completado com o padrão das colunas novas.
export function perfilComPadrao(perfil) {
  return { ...PADRAO_COLUNAS_NOVAS, ...perfil };
}

// As colunas do update sem as que vêm de migrations novas.
export function semColunasNovas(colunas) {
  return Object.fromEntries(Object.entries(colunas).filter(([coluna]) => !(coluna in COLUNAS_NOVAS)));
}
