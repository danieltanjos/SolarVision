import { useEffect, useState } from "react";
import ConfirmarExclusao from "./ConfirmarExclusao";
import {
  SUPABASE_PUBLICO,
  criarGateway,
  excluirGateway,
  extractErrorMessage,
  listGateways,
  novoTokenGateway,
  vincularCanal
} from "../lib/api";
import { NOME_GATEWAY, configGateway, estadoGateway, nomeGateway, ordenarCanais, rotuloCanal, textoEstado } from "../lib/gateways";
import { TIME_ZONE } from "../lib/periodo";

const dataHoraSp = (iso) =>
  iso ? new Date(iso).toLocaleString("pt-BR", { timeZone: TIME_ZONE, dateStyle: "short", timeStyle: "short" }) : "—";

// Leitura automática: o gateway SolarVision (Raspberry Pi na rede do DTU/ECU) lê os microinversores por SunSpec Modbus
// e envia a cada 5 min. Aqui o dono cria o gateway (recebe o token uma vez só) e liga cada porta a uma placa.
// groups/panels vêm da página de cadastro, que já os carregou.
export default function Gateways({ groups, panels }) {
  const [gateways, setGateways] = useState(undefined); // undefined = carregando; null = banco sem as tabelas
  const [nome, setNome] = useState("");
  const [grupoId, setGrupoId] = useState("");
  const [token, setToken] = useState(null); // { nome, token } recém-criado ou trocado: aparece uma vez só
  const [copiado, setCopiado] = useState(false);
  const [excluir, setExcluir] = useState(null);
  const [ocupado, setOcupado] = useState(false);
  const [erro, setErro] = useState("");
  const [sucesso, setSucesso] = useState("");

  async function carregar() {
    try {
      setGateways(await listGateways());
    } catch (err) {
      setErro(extractErrorMessage(err));
      setGateways([]);
    }
  }

  useEffect(() => {
    carregar();
  }, []);

  // Enquanto algum gateway espera o primeiro envio, confere a cada 30 s (o gateway envia a cada 5 min).
  const aguardando = gateways?.some((gateway) => estadoGateway(gateway).aguardando);
  useEffect(() => {
    if (!aguardando) return undefined;
    const id = setInterval(carregar, 30000);
    return () => clearInterval(id);
  }, [aguardando]);

  async function executar(acao, mensagem) {
    setOcupado(true);
    setErro("");
    setSucesso("");
    try {
      await acao();
      await carregar();
      if (mensagem) setSucesso(mensagem);
    } catch (err) {
      setErro(extractErrorMessage(err));
    } finally {
      setOcupado(false);
    }
  }

  const grupoEscolhido = grupoId || (groups.length === 1 ? String(groups[0].id) : "");
  const nomeFinal = nomeGateway(nome);

  function criar(event) {
    event.preventDefault();
    executar(async () => {
      setToken({ nome: nomeFinal, token: await criarGateway(Number(grupoEscolhido), nomeFinal) });
      setCopiado(false);
      setNome("");
    });
  }

  function trocarToken(gateway) {
    executar(async () => {
      setToken({ nome: gateway.nome, token: await novoTokenGateway(gateway.id) });
      setCopiado(false);
    });
  }

  async function copiar(texto) {
    try {
      await navigator.clipboard.writeText(texto);
      setCopiado(true);
    } catch {
      setCopiado(false);
    }
  }

  if (gateways == null) return null; // carregando, ou a migration ainda não chegou neste banco

  const config = token ? configGateway({ nome: token.nome, ...SUPABASE_PUBLICO, token: token.token }) : "";
  const grupoNome = (id) => groups.find((group) => group.id === id)?.nome ?? "";

  return (
    <section className="card" id="gateways">
      <div className="sv-card-head">
        <h2><i className="bi bi-router me-2" />Leitura automática (gateway)</h2>
        <span className="sv-chip">{gateways.length}</span>
      </div>
      <p className="sv-muted small">
        O gateway SolarVision roda num Raspberry Pi na mesma rede do DTU (Hoymiles) ou da ECU (APsystems), lê os
        microinversores por SunSpec Modbus e envia a geração de cada módulo a cada 5 minutos. Cada porta do microinversor
        aparece aqui como um canal: ligue-o à placa correspondente e a geração medida entra no Monitoramento.
      </p>

      {erro ? <div className="alert alert-danger">{erro}</div> : null}
      {sucesso ? <div className="alert alert-success" role="status">{sucesso}</div> : null}

      {excluir ? (
        <ConfirmarExclusao
          texto={excluir.texto}
          onCancelar={() => setExcluir(null)}
          onConfirmar={() => {
            setExcluir(null);
            executar(excluir.acao, excluir.mensagem);
          }}
        />
      ) : null}

      {token ? (
        <div className="alert alert-warning" role="status">
          <p className="fw-semibold mb-1">Token do gateway "{token.nome}"</p>
          <p className="small mb-2">
            Copie agora: ele não aparece de novo. Cole no <code>gateway.toml</code> do Raspberry Pi (ou na variável
            SV_GATEWAY_TOKEN). Se perder, gere outro.
          </p>
          <pre className="small bg-body p-2 rounded border mb-2" style={{ whiteSpace: "pre-wrap", wordBreak: "break-all" }}>{config}</pre>
          <div className="d-flex gap-2">
            <button type="button" className="btn btn-sm btn-primary" onClick={() => copiar(config)}>
              <i className={`bi ${copiado ? "bi-check2" : "bi-clipboard"} me-1`} />
              {copiado ? "Copiado" : "Copiar configuração"}
            </button>
            <button type="button" className="btn btn-sm btn-outline-secondary" onClick={() => setToken(null)}>
              Já copiei
            </button>
          </div>
        </div>
      ) : null}

      <form onSubmit={criar} className="sv-form mb-3">
        <div className="sv-form-row">
          <div>
            <label className="form-label" htmlFor="gateway-grupo">Grupo</label>
            <select id="gateway-grupo" className="form-select" value={grupoEscolhido} onChange={(e) => setGrupoId(e.target.value)} required>
              <option value="">Escolha o grupo</option>
              {groups.map((group) => <option key={group.id} value={group.id}>{group.nome}</option>)}
            </select>
          </div>
          <div>
            <label className="form-label" htmlFor="gateway-nome">Nome do gateway</label>
            <input
              id="gateway-nome"
              className="form-control"
              placeholder="Ex.: telhado-norte"
              maxLength={60}
              value={nome}
              onChange={(e) => setNome(e.target.value)}
              required
            />
            <div className="form-text">
              {nome && nomeFinal !== nome ? `Fica "${nomeFinal}" (o mesmo id do gateway.toml).` : "Minúsculo, sem espaço: é o id do gateway.toml."}
            </div>
          </div>
        </div>
        <div>
          <button type="submit" className="btn btn-primary" disabled={ocupado || !grupoEscolhido || !NOME_GATEWAY.test(nomeFinal)}>
            Criar gateway
          </button>
        </div>
      </form>

      {gateways.length === 0 ? (
        <p className="sv-muted mb-0">Nenhum gateway. Sem ele, a geração medida entra pela importação de CSV no Monitoramento.</p>
      ) : (
        gateways.map((gateway) => {
          const estado = estadoGateway(gateway);
          const placasDoGrupo = panels.filter((panel) => panel.grupoId === gateway.grupoId);
          return (
            <div key={gateway.id} className="border rounded p-3 mb-3">
              <div className="d-flex flex-wrap align-items-center justify-content-between gap-2 mb-2">
                <div>
                  <span className="fw-semibold">{gateway.nome}</span>
                  <span className="sv-muted small ms-2">{grupoNome(gateway.grupoId)}</span>
                  <div className="small">
                    <span className={`sv-dot ${estado.ok ? "is-ok" : estado.aguardando ? "is-wait" : ""}`} />
                    <span className="sv-muted">
                      {estado.texto}
                      {gateway.ultimaAmostra ? ` · última leitura ${dataHoraSp(gateway.ultimaAmostra)}` : ""}
                      {gateway.software ? ` · ${gateway.software}` : ""}
                    </span>
                  </div>
                </div>
                <div className="text-nowrap">
                  <button type="button" className="btn btn-sm btn-outline-secondary me-1" disabled={ocupado}
                    title="Gerar outro token (o atual para de valer)" onClick={() => trocarToken(gateway)}>
                    <i className="bi bi-key me-1" />Novo token
                  </button>
                  <button type="button" className="btn btn-sm btn-outline-danger" title="Excluir" aria-label={`Excluir ${gateway.nome}`}
                    disabled={ocupado}
                    onClick={() =>
                      setExcluir({
                        texto: `Excluir o gateway "${gateway.nome}"? As leituras medidas por ele são apagadas e as horas voltam ao estimado.`,
                        acao: () => excluirGateway(gateway.id),
                        mensagem: `Gateway "${gateway.nome}" excluído.`
                      })
                    }>
                    <i className="bi bi-trash" />
                  </button>
                </div>
              </div>

              {gateway.canais.length === 0 ? (
                <p className="sv-muted small mb-0">
                  Os canais aparecem aqui depois do primeiro envio do gateway, um por porta de microinversor.
                </p>
              ) : (
                <div className="table-responsive">
                  <table className="table sv-table align-middle mb-0">
                    <thead>
                      <tr>
                        <th>Canal</th>
                        <th>Equipamento</th>
                        <th>Estado</th>
                        <th>Placa</th>
                      </tr>
                    </thead>
                    <tbody>
                      {ordenarCanais(gateway.canais).map((canal) => (
                        <tr key={canal.id}>
                          <td>{rotuloCanal(canal)}</td>
                          <td className="sv-muted small">{[canal.fabricante, canal.modelo].filter(Boolean).join(" ") || "—"}</td>
                          <td className="small">
                            {textoEstado(canal.ultimoEstado)}
                            <div className="sv-muted">{dataHoraSp(canal.ultimaLeitura)}</div>
                          </td>
                          <td>
                            <select
                              className={`form-select form-select-sm ${canal.placaId ? "" : "border-warning"}`}
                              aria-label={`Placa do canal ${rotuloCanal(canal)}`}
                              value={canal.placaId ?? ""}
                              disabled={ocupado}
                              onChange={(e) => {
                                const placaId = e.target.value ? Number(e.target.value) : null;
                                const placa = placasDoGrupo.find((panel) => panel.id === placaId);
                                executar(() => vincularCanal(canal.id, placaId),
                                  placa ? `${rotuloCanal(canal)} ligado a "${placa.modelo}".` : `${rotuloCanal(canal)} sem placa.`);
                              }}
                            >
                              <option value="">Sem placa (leituras guardadas)</option>
                              {placasDoGrupo.map((panel) => <option key={panel.id} value={panel.id}>{panel.modelo}</option>)}
                            </select>
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </div>
          );
        })
      )}
    </section>
  );
}
