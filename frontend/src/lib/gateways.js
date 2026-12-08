// Gateway SolarVision (gateway/ no repositório): lê os microinversores por SunSpec Modbus e envia a cada 5 min.
// Regras da tela de gateways e canais; o contrato e a ingestão estão em docs/INTEGRACAO-LEITURAS.md.

// O mesmo padrão de gateway.id do contrato (docs/contrato/leituras-v1.schema.json) e da tabela gateways.
export const NOME_GATEWAY = /^[a-z0-9][a-z0-9-]{0,39}$/;

// "Telhado Norte" -> "telhado-norte": minúsculo, sem acento, hífen no lugar de espaço e símbolo.
export function nomeGateway(texto) {
  return texto
    .normalize("NFD")
    .replace(/[̀-ͯ]/g, "")
    .toLowerCase()
    .trim()
    .replace(/[^a-z0-9]+/g, "-")
    .replace(/^-+|-+$/g, "")
    .slice(0, 40)
    .replace(/-+$/, "");
}

// O DTU renova os dados a cada 5 min (ou 15 min com mais de 60 módulos): sem amostra nova há mais de 20 min,
// o gateway está parado, sem rede ou sem acesso ao DTU.
const ATRASO_MAX_MS = 20 * 60 * 1000;

export function estadoGateway(gateway, agora = Date.now()) {
  if (!gateway.ultimaAmostra) return { texto: "Aguardando o primeiro envio", ok: false, aguardando: true };
  const atraso = agora - new Date(gateway.ultimaAmostra).getTime();
  if (atraso <= ATRASO_MAX_MS) return { texto: "Enviando", ok: true, aguardando: false };
  return { texto: `Sem leitura há ${duracao(atraso)}`, ok: false, aguardando: false };
}

function duracao(ms) {
  const minutos = Math.round(ms / 60000);
  if (minutos < 60) return `${minutos} min`;
  const horas = Math.round(minutos / 60);
  if (horas < 48) return `${horas} h`;
  return `${Math.round(horas / 24)} dias`;
}

// Estado de operação SunSpec (St do modelo 101 a 103, DCSt do 160).
const ESTADOS = {
  1: "Desligado",
  2: "Dormindo (sem sol)",
  3: "Iniciando",
  4: "Gerando",
  5: "Limitado",
  6: "Desligando",
  7: "Falha",
  8: "Em espera",
  9: "Em teste"
};

export function textoEstado(estado) {
  return estado == null ? "—" : (ESTADOS[estado] ?? `Estado ${estado}`);
}

// Porta do microinversor (modelo 160) ou o microinversor inteiro ('ac', sem o 160).
export function rotuloCanal(canal) {
  const porta = canal.porta === "ac" ? "microinversor inteiro" : canal.idStr || `porta ${canal.porta}`;
  return `SN ${canal.sn} · ${porta}`;
}

// Ordem estável: por equipamento e pela porta em número (2 antes de 10); o 'ac' depois das portas.
export function ordenarCanais(canais) {
  const chave = (canal) => (canal.porta === "ac" ? Infinity : Number(canal.porta));
  return [...canais].sort((a, b) => a.sn.localeCompare(b.sn) || chave(a) - chave(b));
}

// O trecho do gateway.toml que o dono cola no Raspberry Pi; o token aparece só aqui, uma vez.
export function configGateway({ nome, url, apikey, token }) {
  return [
    "[gateway]",
    `id = "${nome}"`,
    "intervalo_s = 300",
    'fila = "fila"',
    "",
    "[solarvision]",
    `url = "${url}"`,
    `apikey = "${apikey}"`,
    `token = "${token}"`
  ].join("\n");
}
