# Gateway SolarVision (SunSpec Modbus)

Lê os microinversores pelo gateway do fabricante (Hoymiles DTU, APsystems ECU) em **SunSpec Modbus** e envia as amostras ao SolarVision no **contrato v1**. Roda num Raspberry Pi (ou qualquer PC) na mesma rede do DTU/ECU. **Só lê**: nunca escreve registrador.

- Desenho, especificação SunSpec usada e o contrato: [docs/INTEGRACAO-LEITURAS.md](../docs/INTEGRACAO-LEITURAS.md)
- Schema do lote: [docs/contrato/leituras-v1.schema.json](../docs/contrato/leituras-v1.schema.json)

## Estrutura

| Caminho | O que faz |
|---|---|
| `sv_gateway/sunspec.py` | Descoberta (unit IDs, "SunS" em 40000, 0 e 50000, cadeia de modelos) e leitura dos modelos 1, 101 a 103, 111 a 113 e 160, pelo [pysunspec2](https://github.com/sunspec/pysunspec2), a biblioteca da SunSpec Alliance |
| `sv_gateway/contrato.py` | Monta as amostras e os lotes: nomes de ponto da especificação, valor bruto, "não implementado" como `null` |
| `sv_gateway/envio.py` | Fila em disco (sem internet, o lote espera até 7 dias) e envio à função `ingerir_leituras` do Supabase, ou para uma pasta |
| `sv_gateway/config.py` | Lê o `gateway.toml` (modelo: `gateway.example.toml`) |
| `sv_gateway/__main__.py` | O ciclo: a cada `intervalo_s` (5 min), alinhado ao relógio |
| `simulador/` | Um DTU simulado em Modbus TCP: microinversores de 4 portas nos modelos 1, 101 e 160, codificados pelo pysunspec2, com curva de sol, acumuladores que dão a volta em 2³² e uma porta sombreada |
| `tests/` | O simulador lido pelo pysunspec2, a descoberta, os lotes validados contra o schema, a fila e o ciclo completo |

## Rodar com o simulador

Python 3.11 ou mais novo.

```powershell
cd gateway
python -m venv .venv
.venv\Scripts\python -m pip install -r requirements-dev.txt     # no Linux: .venv/bin/python

# terminal 1: o DTU simulado (2 microinversores, relógio 60x mais rápido)
.venv\Scripts\python -m simulador --porta 5020 --acelerar 60

# terminal 2: o gateway
copy gateway.example.toml gateway.toml
.venv\Scripts\python -m sv_gateway --config gateway.toml --uma-vez --imprimir
```

Sem a seção `[solarvision]` no `gateway.toml`, cada lote vai para `saida/` em vez do Supabase. Rodando o segundo comando de novo alguns segundos depois, o `DCWH` de cada porta cresce: com `--acelerar 60`, 5 s reais são 5 min simulados.

Opções do simulador: `--micros N`, `--modo cadeia` (todos na unidade 1, como um agregador), `--sem-160` (só o microinversor inteiro, sem dado por porta), `--wh-inicial 4294967000` (mostra a virada do acumulador).

## Testes

```powershell
.venv\Scripts\python -m pytest -q
```

Também rodam no GitHub Actions (job `gateway` do workflow Qualidade).

## No equipamento real

1. **Hoymiles:** DTU-Pro, DTU-Pro-S ou DTU-Pro-C ligado por cabo na rede; o Modbus TCP fica na porta 502. **APsystems:** ECU-R/ECU-B/ECU-C com o Modbus ligado no app EMAmanager (ECU APP > Workspace > Modbus Configuration).
2. No `gateway.toml`: `host` = IP do DTU/ECU, `porta = 502`, `unidades = "descobrir"` na primeira vez (o log mostra quais unidades responderam; depois, troque pela lista).
3. No app, em **Cadastro > Leitura automática**, crie o gateway no grupo da instalação: o app mostra uma vez só o trecho `[solarvision]` (URL, publishable key e token) para colar no `gateway.toml` (ou o token na variável `SV_GATEWAY_TOKEN`). Depois do primeiro envio, cada porta aparece como um canal: ligue cada uma à sua placa.
4. Para rodar sempre no Raspberry Pi, um serviço do systemd:

```ini
# /etc/systemd/system/sv-gateway.service
[Unit]
Description=Gateway SolarVision (SunSpec Modbus)
After=network-online.target
Wants=network-online.target

[Service]
WorkingDirectory=/opt/sv-gateway
ExecStart=/opt/sv-gateway/.venv/bin/python -m sv_gateway --config gateway.toml
Restart=always
RestartSec=30

[Install]
WantedBy=multi-user.target
```

O relógio do Raspberry Pi tem de estar no NTP (padrão do Raspberry Pi OS): a hora de cada amostra vem dele.

## O que ainda não foi testado em equipamento

O unit ID de cada microinversor e se o DTU/ECU expõe o modelo 160 não estão documentados publicamente. A descoberta resolve o endereço; sem o 160, o dado é por microinversor, não por módulo. Ver a seção 9 de [INTEGRACAO-LEITURAS.md](../docs/INTEGRACAO-LEITURAS.md#9-limites-e-riscos).
