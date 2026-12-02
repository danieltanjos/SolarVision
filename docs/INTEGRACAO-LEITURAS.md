# Leituras em tempo real: microinversores por SunSpec Modbus

Como a geração medida de cada módulo chega ao SolarVision sem CSV. O foco é o **microinversor**, que já mede módulo a módulo, lido pelo padrão aberto **SunSpec Modbus**. Hoje a geração medida entra só pela importação de CSV (item 5 de [FEATURES-INCOMPLETAS.md](FEATURES-INCOMPLETAS.md)).

> Schema do contrato: [contrato/leituras-v1.schema.json](contrato/leituras-v1.schema.json) · Gateway e simulador: [gateway/](../gateway/README.md) · Ingestão: [migrations `20261202120000` a `20261202120200`](../supabase/migrations/) e [teste](../supabase/tests/ingestao.sql) · Sensores de irradiância e estação: [PREDICAO-E-SENSORES.md](PREDICAO-E-SENSORES.md)

---

## 1. Decisões

| Pergunta | Decisão |
|---|---|
| De onde vem o dado? | Do **microinversor**, pelo gateway do fabricante (Hoymiles DTU, APsystems ECU), que expõe os microinversores em **SunSpec Modbus**. O módulo em si não mede nada (seção 2). |
| Por que SunSpec? | É o padrão aberto de mapa Modbus para inversores (SunSpec Alliance). Um leitor só atende qualquer equipamento que o siga, sem API de nuvem, sem NDA e sem limite de chamadas. |
| Quem lê? | O **gateway SolarVision**: um Raspberry Pi (ou PC) na mesma rede do DTU/ECU, que lê por Modbus TCP (porta 502) ou RTU (RS485) e envia ao SolarVision. **Só leitura**: o gateway nunca escreve registrador. |
| O que o gateway envia? | **Amostras do mapa SunSpec, sem interpretação:** os pontos dos modelos 1, 101 a 103 (ou 111 a 113) e 160, com os nomes e os valores brutos da especificação, e os fatores de escala junto. |
| Quem calcula a energia? | O **SolarVision**, pela diferença dos acumuladores (`DCWH` por módulo, `WH` do microinversor) entre amostras. Leitura perdida não perde energia: a próxima diferença a recupera. |
| Como um módulo vira placa? | Cada **porta** do microinversor (um grupo do modelo 160) é um canal `SN:ID` que aponta para uma placa do SolarVision. Sem o modelo 160, o canal é o microinversor inteiro (`SN:ac`). |
| Onde o contrato é recebido? | Na função `ingerir_leituras` do Supabase (RPC `security definer`), autenticada por **token do gateway**, sem o JWT do dono. |

---

## 2. Como os microinversores entregam o dado

### 2.1 O caminho

```mermaid
flowchart LR
    mod["Módulo"] --- micro["Microinversor<br/>(1 a 4 módulos)"]
    micro -->|"RF 2,4 GHz / Sub-1G (Hoymiles)<br/>Zigbee (APsystems)"| gw["Gateway do fabricante<br/>DTU-Pro / ECU-R / ECU-C"]
    gw -->|"a cada 5 ou 15 min"| nuvem["Nuvem do fabricante<br/>(S-Miles, EMA)"]
    gw -->|"SunSpec Modbus TCP :502<br/>ou RTU RS485 9600 8N1"| svgw["Gateway SolarVision<br/>(Raspberry Pi)"]
    svgw -->|"HTTPS, contrato v1"| sv["Supabase<br/>ingerir_leituras"]
```

- **O módulo é passivo:** quem mede é o microinversor, por porta, e cada porta é um módulo. Nenhum deles mede irradiância; para isso o SolarVision continua com o Open-Meteo ou uma estação ([PREDICAO-E-SENSORES.md](PREDICAO-E-SENSORES.md)).
- **O gateway do fabricante é a ponte:** o microinversor fala por rádio só com o DTU ou a ECU, e eles enviam para a nuvem do fabricante e, ao mesmo tempo, expõem os dados por Modbus na rede local.
- **O dado se renova a cada 5 ou 15 minutos:** o DTU-Pro-C da Hoymiles amostra a cada 5 min com até 60 módulos e a cada 15 min acima disso [^hoymiles-dtu]. Ler o Modbus mais rápido que isso só repete a mesma amostra (seção 6.3).

### 2.2 Gateways com SunSpec Modbus

| Fabricante | Gateway | Microinversores | Modbus | Como ligar | Fontes |
|---|---|---|---|---|---|
| **Hoymiles** | DTU-Pro, DTU-Pro-S, DTU-Pro-C | HM, HMS, HMT, MI | TCP (porta 502, ligado de fábrica) e RTU (RS485, 9600 bps) | Configuração local pelo app S-Miles Installer / Toolkit | [^hoymiles-dtu] [^eniris-hoymiles] [^warp] |
| **APsystems** | ECU-R (fw > 1.3.7 ou > 2.0.2, conforme o lote), ECU-B, ECU-C (fw > C1.1.3) | DS3, QT2 | TCP (porta 502) e RTU (RS485, 9600 8N1) | App EMAmanager: ECU APP > Workspace > Modbus Configuration > On; no RTU, informar os endereços dos microinversores | [^teleport-aps] [^warp] |

**O que ainda não está documentado publicamente** e tem de ser confirmado no equipamento: o **unit ID** de cada microinversor e se o gateway expõe o **modelo 160** (dado por porta) ou só o modelo 101 a 103 (dado do microinversor inteiro). Integradores relatam que, por SunSpec, só a **geração** está disponível nos dois [^warp]. Por isso o gateway SolarVision **descobre** o mapa (seção 4) em vez de supor endereços, e o contrato funciona com ou sem o modelo 160.

---

## 3. O que a especificação SunSpec define

Tudo nesta seção segue a especificação e as definições oficiais dos modelos ([sunspec/models](https://github.com/sunspec/models)) e a biblioteca de referência da SunSpec Alliance ([pysunspec2](https://github.com/sunspec/pysunspec2)) [^sunspec-models] [^pysunspec2].

### 3.1 O mapa

- **Registradores holding** (função Modbus 3), 16 bits, **big-endian**; valores de 32 bits ocupam dois registradores com a palavra alta primeiro.
- **Endereço base:** o mapa começa em **40000**, **50000** ou **0** [^pysunspec2] [^solarnetwork]. No base estão os dois registradores `0x5375 0x6E53` (ASCII `"SunS"`).
- **Cadeia de modelos:** logo após o `"SunS"` vem o primeiro modelo, sempre o **1 (Common)**. Cada modelo começa com `ID` e `L` (tamanho do resto do bloco); o próximo começa em `endereço + 2 + L`. A cadeia termina no modelo de `ID` **0xFFFF** (65535) com `L` = 0 [^solarnetwork] [^pysunspec2].
- **Fator de escala:** pontos inteiros com unidade têm um ponto `_SF` (tipo `sunssf`) no mesmo modelo; o valor real é **valor × 10^SF** [^pysunspec2].

### 3.2 Valor "não implementado"

Cada tipo tem um valor reservado que significa "o equipamento não implementa este ponto". **Não é zero de verdade** e não pode entrar em conta [^pysunspec2-mb]:

| Tipo | Não implementado |
|---|---|
| `int16` | -32768 (0x8000) |
| `uint16`, `enum16`, `bitfield16`, `count` | 65535 (0xFFFF) |
| `acc16`, `acc32`, `acc64` | 0 |
| `int32` | -2147483648 (0x80000000) |
| `uint32`, `enum32`, `bitfield32` | 4294967295 (0xFFFFFFFF) |
| `sunssf` | -32768 (0x8000) |
| `float32` | NaN (0x7FC00000) |
| `string` | primeiro caractere nulo |

### 3.3 Os modelos usados

| Modelo | Nome | Para quê | Pontos usados |
|---|---|---|---|
| **1** | Common | Identificar o equipamento | `Mn` (fabricante), `Md` (modelo), `Opt`, `Vr` (versão), `SN` (número de série), `DA` |
| **101 / 102 / 103** | Inverter (monofásico / bifásico / trifásico), inteiros com fator de escala | Geração do microinversor (lado AC) | `W`, `WH` (acumulador de energia, Wh), `Hz`, `PhVphA`, `A`, `TmpCab`, `St`, `Evt1`, `Evt2` e os `_SF` |
| **111 / 112 / 113** | Os mesmos três em `float32` | Idem, para quem expõe em ponto flutuante | Os mesmos pontos, sem `_SF` |
| **160** | Multiple MPPT Inverter Extension | Geração **por porta** (por módulo, no microinversor) | Fixos: `DCA_SF`, `DCV_SF`, `DCW_SF`, `DCWH_SF`, `Evt`, `N`, `TmsPer`. Por porta (grupo `module`): `ID`, `IDStr`, `DCA`, `DCV`, `DCW`, `DCWH` (acumulador, Wh), `Tms`, `Tmp`, `DCSt`, `DCEvt` |

Tipos do modelo 160 por porta: `ID` uint16, `IDStr` string (8 registradores), `DCA`, `DCV`, `DCW` uint16, `DCWH` acc32, `Tms` uint32 (segundos), `Tmp` int16 (°C), `DCSt` enum16, `DCEvt` bitfield32 [^sunspec-160].

**Estado de operação** (`St` do 101 a 103, `DCSt` do 160): 1 OFF, 2 SLEEPING, 3 STARTING, 4 MPPT, 5 THROTTLED, 6 SHUTTING_DOWN, 7 FAULT, 8 STANDBY; o 160 acrescenta 9 TEST [^sunspec-101] [^sunspec-160].

**Eventos** (`Evt1` do 101 a 103, bit a bit): 0 GROUND_FAULT, 1 DC_OVER_VOLT, 2 AC_DISCONNECT, 3 DC_DISCONNECT, 4 GRID_DISCONNECT, 5 CABINET_OPEN, 6 MANUAL_SHUTDOWN, 7 OVER_TEMP, 8 OVER_FREQUENCY, 9 UNDER_FREQUENCY, 10 AC_OVER_VOLT, 11 AC_UNDER_VOLT, 12 BLOWN_STRING_FUSE, 13 UNDER_TEMP, 14 MEMORY_LOSS, 15 HW_TEST_FAILURE [^sunspec-101]. No 160 (`Evt`, `DCEvt`): 0 GROUND_FAULT, 1 INPUT_OVER_VOLTAGE, 3 DC_DISCONNECT, 5 CABINET_OPEN, 6 MANUAL_SHUTDOWN, 7 OVER_TEMP, 12 BLOWN_FUSE, 13 UNDER_TEMP, 14 MEMORY_LOSS, 15 ARC_DETECTION, 20 TEST_FAILED, 21 INPUT_UNDER_VOLTAGE, 22 INPUT_OVER_CURRENT [^sunspec-160].

---

## 4. O gateway SolarVision

Um programa em Python no Raspberry Pi, sobre o **pysunspec2** (a biblioteca da SunSpec Alliance, que já faz a descoberta, os tipos, o "não implementado" e os fatores de escala) [^pysunspec2].

**Configuração** (arquivo local, não vai para o repositório):

```toml
[solarvision]
url = "https://skfguameoeklepcjnqth.supabase.co"
apikey = "sb_publishable_..." # a publishable key (pública)
token = "svg_..."            # token do gateway, criado no app (seção 6.5)

[[fonte]]
host = "192.168.0.50"         # DTU ou ECU
porta = 502
unidades = "descobrir"        # ou uma lista: [1, 2, 3]
```

**Ciclo:**

1. **Descoberta** (na partida e a cada 24 h): para cada unit ID (a lista, ou 1 a 247 com timeout curto), procura `"SunS"` em 40000, 50000 e 0, percorre a cadeia até o 0xFFFF e guarda onde está cada modelo. Unidade sem `"SunS"` é ignorada. Cada **modelo 1** inicia um dispositivo lógico: é assim que um mapa só pode trazer vários equipamentos.
2. **Leitura** (a cada 5 min, alinhada ao relógio: :00, :05, :10...): lê cada modelo **inteiro** de uma vez (em blocos de até 125 registradores, o limite da função 3), para que o valor e o seu `_SF` sejam do mesmo instante. Só os modelos 1, 101 a 103, 111 a 113 e 160; os demais são ignorados.
3. **Montagem:** converte cada ponto pelo tipo, troca o "não implementado" por `null` e **não aplica** o fator de escala (envia o valor bruto e o `_SF`, como estão no mapa).
4. **Envio:** um lote com as amostras do ciclo. Sem internet, guarda em disco (até 7 dias) e reenvia na ordem; o SolarVision aceita amostras atrasadas e repetidas.
5. **Relógio:** sincronizado por NTP. `lido_em` é a hora do gateway em UTC.

**Só leitura:** o gateway não implementa escrita (função 6 ou 16). Controle de potência (modelo 123 ou 704) fica fora do escopo de propósito, porque o Modbus não tem autenticação e um comando errado desliga a usina.

---

## 5. Do módulo à placa do SolarVision

| O gateway do fabricante expõe | Canal | Placa no SolarVision |
|---|---|---|
| Modelo **160** com N portas | `SN:ID` (ex.: `116180123456:3`), um por porta | Uma placa por porta = **um módulo**, com o Wp do módulo |
| Só modelo **101 a 103** | `SN:ac` | Uma placa por microinversor, com Wp = soma dos módulos dele (2 ou 4) |

- **Um canal aponta para uma placa só**, e uma placa pode receber vários canais (a energia da hora é a soma).
- **Canal sem vínculo** é aceito e guardado: as leituras não se perdem enquanto o dono cadastra as placas. O app lista os canais novos (`Mn`, `Md`, `SN`, `IDStr`) para ele vincular.
- **O `SN` é a identidade:** trocar o DTU ou mudar o unit ID não muda o canal. Trocar o microinversor gera canais novos, e o dono religa à mesma placa.

---

## 6. O contrato v1

Um **lote** com as **amostras** de um ciclo do gateway, em JSON. O schema validável é [contrato/leituras-v1.schema.json](contrato/leituras-v1.schema.json) (JSON Schema 2020-12): ele aceita **só** os nomes de ponto da especificação, com os tipos e as faixas de cada um.

### 6.1 Exemplo

Um microinversor Hoymiles de 4 portas lido pelo DTU, com uma porta sem sol (sombra) e o 160 presente:

```json
{
  "versao": "1.0",
  "gateway": { "id": "casa-telhado-norte", "software": "sv-gateway-sunspec@0.1.0" },
  "amostras": [
    {
      "lido_em": "2026-12-02T13:05:00Z",
      "fonte": { "endereco": "192.168.0.50:502", "unidade": 3, "base": 40000 },
      "modelos": {
        "1": { "Mn": "Hoymiles", "Md": "HMS-2000-4T", "Vr": "V01.00.12", "SN": "116180123456" },
        "101": {
          "A": 683, "AphA": 683, "A_SF": -2, "PhVphA": 2201, "V_SF": -1,
          "W": 1502, "W_SF": 0, "Hz": 6001, "Hz_SF": -2,
          "WH": 3812044, "WH_SF": 0, "TmpCab": 412, "Tmp_SF": -1,
          "St": 4, "Evt1": 0, "Evt2": 0
        },
        "160": {
          "DCA_SF": -2, "DCV_SF": -1, "DCW_SF": 0, "DCWH_SF": 0, "Evt": 0, "N": 4, "TmsPer": null,
          "module": [
            { "ID": 1, "IDStr": "PV1", "DCA": 1182, "DCV": 351, "DCW": 415, "DCWH": 1003511, "Tms": 849532800, "Tmp": 41, "DCSt": 4, "DCEvt": 0 },
            { "ID": 2, "IDStr": "PV2", "DCA": 1175, "DCV": 349, "DCW": 410, "DCWH": 998702, "Tms": 849532800, "Tmp": 41, "DCSt": 4, "DCEvt": 0 },
            { "ID": 3, "IDStr": "PV3", "DCA": 1190, "DCV": 352, "DCW": 419, "DCWH": 1012930, "Tms": 849532800, "Tmp": 42, "DCSt": 4, "DCEvt": 0 },
            { "ID": 4, "IDStr": "PV4", "DCA": 902, "DCV": 341, "DCW": 307, "DCWH": 796901, "Tms": 849532800, "Tmp": 40, "DCSt": 4, "DCEvt": 0 }
          ]
        }
      }
    }
  ]
}
```

Leitura do exemplo: `W` = 1502 × 10⁰ = **1.502 W**; `PhVphA` = 2201 × 10⁻¹ = **220,1 V**; `Hz` = 6001 × 10⁻² = **60,01 Hz**; porta 1: `DCW` = **415 W**, `DCV` = 35,1 V, `DCWH` = **1.003.511 Wh** desde a fabricação.

### 6.2 Campos

**Lote**

| Campo | Regra |
|---|---|
| `versao` | `"1.0"`. Mudança que quebra o contrato sobe a versão maior. |
| `gateway.id` | Nome do gateway, escolhido pelo dono (minúsculo, sem espaço). |
| `gateway.software` | Nome e versão do programa (`nome@x.y.z`), para rastrear erro de leitura. |
| `amostras` | De 1 a 500 amostras. |

**Amostra** (um dispositivo lógico num instante)

| Campo | Regra |
|---|---|
| `lido_em` | Instante da leitura, ISO 8601 **com fuso** (o gateway envia em UTC, `Z`). |
| `fonte.endereco` | `host:porta` do Modbus TCP, ou `rtu:<porta serial>` no RS485. Diagnóstico apenas. |
| `fonte.unidade` | Unit ID Modbus (1 a 247). |
| `fonte.base` | Onde estava o `"SunS"`: 0, 40000 ou 50000. |
| `modelos` | Os modelos lidos, pela chave do `ID` SunSpec (`"1"`, `"101"`, `"160"`...). Obrigatórios: o **1**, com `SN` não nulo, e **um** dentre 101, 102, 103, 111, 112 e 113. O **160** é opcional. |
| `modelos.<id>.<Ponto>` | O **valor bruto** do ponto, com o nome exato da especificação: inteiro nos modelos 1, 101 a 103 e 160; número nos 111 a 113; texto nas strings. **"Não implementado" vira `null`**. Pontos fora da especificação são rejeitados pelo schema. |
| `modelos.160.module` | Lista das portas (grupo repetido `module` do 160), na ordem do mapa. |

Os registradores `ID`, `L` e `Pad` de cada modelo não vão no JSON: a chave do modelo já é o `ID`, e o `L` é do mapa, não do dado.

### 6.3 Como o SolarVision transforma amostras em energia

1. **Valor real:** `valor × 10^SF`, com o `_SF` **da mesma amostra**. Ponto `null`, ou com `_SF` `null`, não entra em conta.
2. **Canal:** `SN:ID` para cada porta do 160; `SN:ac` para o modelo 101 a 103.
3. **Amostra nova ou repetida:** a amostra só conta se o acumulador (`DCWH` ou `WH`) ou o `Tms` mudou desde a anterior do mesmo canal. Amostra repetida (o DTU ainda não renovou) é guardada, mas não gera energia, para a energia não ficar toda no último minuto.
4. **Energia do intervalo:** entre duas amostras novas do mesmo canal, `ΔE = (acumulador₁ − acumulador₀) mod 2³²`, em valor bruto, × 10^SF.
   - **Virada do acumulador** (o `acc32` passou de 4.294.967.295 e voltou para 1): o `mod 2³²` já resolve.
   - **Reinício ou troca de equipamento:** se `ΔE` passa de 1,3 × Wp × Δt da placa, não é energia real; o intervalo fica sem medição (cai no estimado, como hoje) e a contagem recomeça.
   - **Fator de escala mudou** entre as duas amostras: o intervalo fica sem medição.
5. **Distribuição nas horas:** com Δt de até 1 h, a energia é dividida proporcionalmente ao tempo em cada hora. Com Δt maior (gateway sem internet que reenviou atrasado só a última amostra), é dividida **na proporção do estimado físico** de cada hora (`geracao_horaria.estimada_wh`), que é a melhor curva que o SolarVision tem.
6. **DC para AC:** o `DCWH` do 160 é energia **antes** do microinversor, e o estimado do SolarVision é energia entregue (o PR já inclui a perda do inversor). Quando o mesmo microinversor tem `WH` (AC) e `DCWH` (DC), a energia de cada porta é convertida pela eficiência medida no intervalo: `E_porta × ΔWH ÷ ΣΔDCWH`. Sem o `WH`, usa 0,96.
7. **Sem acumulador** (`DCWH` e `WH` nulos): energia = potência média de duas amostras novas × Δt, marcada como **estimada pela potência**, menos precisa.
8. **Estado:** `St`/`DCSt` e `Evt1`/`DCEvt` ficam gravados em cada intervalo e no canal (a tela mostra o estado de cada porta pelos nomes da seção 3.3). Por enquanto não viram alerta próprio: a falha e a queda de geração já aparecem pelo alerta de déficit, que passa a usar o medido. Próximo passo: 7 (FAULT) com sol, ou um bit de `Evt1`/`DCEvt` ligado, vira alerta de falha, e 5 (THROTTLED) marca limitação de potência (a perda não é da placa).

### 6.4 Resposta

O lote é processado amostra por amostra: uma amostra rejeitada não derruba as outras.

```json
{
  "aceitas": 12,
  "repetidas": 3,
  "rejeitadas": [{ "indice": 7, "motivo": "NO_FUTURO" }],
  "canais_sem_placa": ["116180123456:4"]
}
```

| Motivo | Quando |
|---|---|
| `NO_FUTURO` | `lido_em` mais de 10 min à frente do relógio do servidor (relógio do gateway errado) |
| `MUITO_ANTIGA` | `lido_em` mais de 30 dias atrás (mais que o buffer do gateway) |
| `SEM_SN` | modelo 1 sem `SN` |
| `SEM_INVERSOR` | nenhum dos modelos 101, 102, 103, 111, 112 ou 113 |
| `FORA_DO_CONTRATO` | `lido_em` sem fuso ou inválido, ou um campo usado com tipo errado (porta sem `ID`, `unidade` não numérica) |

- `aceitas`: amostras novas gravadas; `repetidas`: as que o DTU ainda não tinha renovado (item 3 da seção 6.3) mais as que já tinham chegado (reenvio da fila, que não duplica nada).
- Erro no lote inteiro volta como erro HTTP, sem gravar nada: token ausente, errado ou trocado (**401**); versão diferente de 1.x, `gateway.id` diferente do nome do gateway do token, ou lote sem 1 a 500 amostras (**400**).
- O servidor confere o que usa (acima); a validação completa contra o JSON Schema fica nos testes do gateway, que é quem monta o lote.

### 6.5 Autenticação

- **Token por gateway:** criado no app e mostrado uma vez só, no formato `svg_` + 32 bytes aleatórios. O banco guarda só o **hash** (SHA-256). Revogar é apagar o hash.
- **Envio:** `POST {SUPABASE_URL}/rest/v1/rpc/ingerir_leituras`, com os cabeçalhos `apikey` (a publishable key, pública), `x-sv-token` (o token) e `Content-Type: application/json`, e o corpo `{ "lote": { ...contrato... } }`.
- **Escopo:** o token só grava amostras do **grupo** do gateway. Não lê nada, não serve para login e não passa pela RLS do dono: a função `security definer` confere o token e grava.

---

## 7. Banco

Migrations [`20261202120000_gateways_e_canais`](../supabase/migrations/20261202120000_gateways_e_canais.sql), [`20261202120100_ingerir_leituras`](../supabase/migrations/20261202120100_ingerir_leituras.sql) e [`20261202120200_geracao_horaria_medida`](../supabase/migrations/20261202120200_geracao_horaria_medida.sql).

```mermaid
erDiagram
    grupos_solares ||--o{ gateways : ""
    gateways ||--o{ amostras_sunspec : ""
    gateways ||--o{ canais : ""
    placas ||--o{ canais : "vínculo"
    canais ||--o{ leituras_medidas : ""

    gateways {
        bigint id PK
        bigint grupo_id FK
        varchar nome "gateway.id"
        text token_hash "sha256 do svg_..."
        varchar software
        timestamptz ultima_amostra
        timestamptz ultimo_envio
    }
    amostras_sunspec {
        bigint gateway_id PK
        varchar sn PK "modelo 1"
        timestamptz lido_em PK
        smallint unidade
        jsonb modelos "o JSON da amostra, bruto"
        boolean repetida
    }
    canais {
        bigint id PK
        bigint gateway_id FK
        varchar sn
        varchar porta "ID do 160 ou 'ac'"
        varchar id_str "IDStr do 160"
        varchar fabricante "Mn"
        varchar modelo "Md"
        bigint placa_id FK "null = sem vínculo"
        timestamptz ultima_leitura
        smallint ultimo_estado "St/DCSt"
    }
    leituras_medidas {
        bigint canal_id PK
        timestamptz inicio PK
        timestamptz fim
        timestamptz hora "gerada: a hora do pedaço"
        float energia_wh "AC, já convertida"
        varchar metodo "ACUMULADOR | POTENCIA"
        smallint estado "St/DCSt"
        bigint eventos "Evt1/DCEvt"
    }
```

| Função | Quem chama | O que faz |
|---|---|---|
| `criar_gateway(grupo, nome)` | o dono, pela tela Cadastro > Leitura automática | Cria o gateway e devolve o token `svg_...` **uma vez só**; o banco guarda o SHA-256 |
| `novo_token_gateway(gateway)` | o dono | Troca o token: o antigo para de valer na hora; canais e leituras ficam |
| `ingerir_leituras(lote)` | o gateway (papel `anon` + `x-sv-token`) | Seção 6.4: confere o token, grava as amostras brutas, cria os canais novos e recalcula a energia dos equipamentos que receberam amostras |
| `processar_amostras` e `recalcular_leituras` | só a ingestão e o vínculo de canal | Marcam as repetidas e transformam cada par de amostras novas em energia (seção 6.3) |

- **`amostras_sunspec` guarda o bruto** como chegou. Se uma regra da seção 6.3 mudar, a energia é recalculada a partir dele, como a Bronze do datalake.
- **`leituras_medidas` é o resultado:** cada intervalo entre duas amostras novas vira um pedaço por hora tocada (nunca atravessa a virada da hora). Amostra atrasada recalcula só o trecho entre as amostras vizinhas; ligar um canal a uma placa recalcula o equipamento inteiro (o limite de reinício usa o Wp da placa, e o intervalo longo usa o estimado dela).
- **`geracao_horaria`:** nas horas encerradas, o real passa a ser, nesta ordem, a soma das `leituras_medidas` dos canais da placa, o CSV (`leituras_energia`) e o simulado. Hora coberta só em parte (o gateway começou no meio dela, ou um intervalo foi descartado por reinício) completa o resto com o simulado, na proporção do tempo. Como o `real_medido` fica verdadeiro, o Monitoramento, o relatório, o ranking e o alerta de déficit passam a usar o medido sem mudança.
- **RLS:** tudo herda o acesso pelo grupo, como `clima_horario`. O dono lê (o `token_hash` não, por grant de coluna), exclui o gateway e liga cada canal a uma placa do **mesmo grupo** (trigger); amostras e leituras só a ingestão grava.
- **Desempenho:** a `geracao_horaria` junta `leituras_medidas` por `hora` (igualdade, coluna gerada e indexada). Com a RLS, só comparações *leakproof* entram no índice, e `inicio < hora + 1 h` faria cada hora varrer o resto da tabela. Num ano de leituras a cada 5 min em 4 canais, a consulta de um ano do grupo leva ~0,4 s.
- **Volume:** uma amostra por microinversor a cada 5 min dá ~105 mil por ano. Para muitas usinas, guardar o bruto por 90 dias e só o resultado depois.

---

## 8. Fases

| Fase | Entrega | Prova |
|---|---|---|
| **1. Simulador SunSpec** (feito) | [gateway/simulador/](../gateway/simulador/): servidor Modbus TCP que imita um DTU com microinversores de 4 portas (modelos 1, 101 e 160, codificados pelo pysunspec2), com curva de sol, acumuladores, virada do `acc32` e uma porta sombreada | O `pysunspec2` descobre e lê o simulador como leria um equipamento real ([testes](../gateway/tests/test_simulador.py)) |
| **2. Gateway** (feito) | [gateway/sv_gateway/](../gateway/sv_gateway/): o programa da seção 4: descoberta, leitura, montagem do contrato e fila offline. Uso em [gateway/README.md](../gateway/README.md) | Testes contra o simulador; os lotes gerados passam no schema, com e sem o modelo 160 e em cadeia |
| **3. Ingestão** (feito) | A seção 7: `ingerir_leituras` com a seção 6.3, `geracao_horaria` lendo `leituras_medidas` e a tela de gateway e vínculo de canais (Cadastro > Leitura automática) | [supabase/tests/ingestao.sql](../supabase/tests/ingestao.sql) (acumulador virando, amostra repetida, reenvio, reinício, atraso, intervalo longo, RLS e token), no job `banco` do CI; o e2e envia um lote ao Supabase real |
| **4. Equipamento real** | Um DTU Hoymiles ou uma ECU APsystems na bancada ou numa instalação | Energia do dia batendo com o app do fabricante |

---

## 9. Limites e riscos

- **Unit ID e modelo 160 não estão documentados publicamente** pela Hoymiles nem pela APsystems. A descoberta resolve o endereço, mas, se o gateway expuser só o 101 a 103, o dado é por microinversor (2 a 4 módulos), não por módulo.
- **Rede local:** o gateway SolarVision precisa estar na mesma rede do DTU/ECU. Em instalação sem rede cabeada, o RS485 (RTU) exige um conversor USB-RS485 no Raspberry Pi.
- **Leitura local e nuvem juntas:** a integração do ioBroker relata que uma conexão TCP local no protocolo **próprio** do DTU pode bloquear o envio para a nuvem da Hoymiles [^iobroker-hoymiles]. O Modbus é outra interface, mas isso tem de ser testado no equipamento antes de ir para o cliente.
- **Relógio:** `lido_em` vem do gateway. Sem NTP, a energia cai na hora errada; o teste de defasagem com o clima (seção 7 de [PREDICAO-E-SENSORES.md](PREDICAO-E-SENSORES.md)) também vale aqui.
- **Inversor string fica para depois:** o mesmo contrato serve para qualquer inversor SunSpec (Fronius, SolarEdge, SMA, Huawei expõem SunSpec), com o 160 trazendo cada MPPT. As APIs de nuvem (Huawei, Solis, Growatt, Deye) seriam outro conector, que monta amostras no mesmo formato quando a API dá energia acumulada.

---

## 10. As marcas no Brasil (contexto)

Não há ranking oficial de vendas por marca. Na lembrança entre integradores (Greener, abril de 2026): 1º Solis, 2º Deye, 3º Huawei, 4º Growatt, 5º Solplanet, 6º Sungrow, 7º SAJ, 8º GoodWe, 9º Auxsol, 10º Sofar e 11º Hoymiles; APsystems vem em 18º [^greener-sed]. Hoymiles, APsystems e NEP são citadas como fortes em microinversores. Os inversores string das primeiras posições têm API de nuvem própria; entre os microinversores, **Hoymiles e APsystems** são os que expõem SunSpec no gateway, e por isso são os primeiros alvos.

---

## Fontes

[^hoymiles-dtu]: Hoymiles, "DTU-Pro-C Datasheet" (V202507). https://www.hoymiles.com/uploadfile/1/202507/b74232ac22.pdf
[^eniris-hoymiles]: Eniris, "Hoymiles" (integração por Modbus TCP, porta 502). https://docs.eniris.com/en/Controller/Devices/PV-hybrid-and-battery-inverters/hoymiles
[^warp]: WARP Charger, "Compatible devices" (Hoymiles DTU-Pro-S e APsystems ECU-R/ECU-C por SunSpec). https://docs.warp-charger.com/en/docs/compatible_devices/devices
[^teleport-aps]: withthegrid, "AP Systems" (ECU-R/ECU-B/ECU-C, SunSpec Modbus, porta 502, RS485 9600 8N1). https://teleport.withthegrid.com/installation-guide/asset-library/solar/ap-systems/
[^sunspec-models]: SunSpec Alliance, definições oficiais dos modelos em JSON. https://github.com/sunspec/models
[^sunspec-101]: SunSpec Alliance, modelo 101. https://raw.githubusercontent.com/sunspec/models/master/json/model_101.json ; modelo 103: https://raw.githubusercontent.com/sunspec/models/master/json/model_103.json ; modelo 1: https://raw.githubusercontent.com/sunspec/models/master/json/model_1.json
[^sunspec-160]: SunSpec Alliance, modelo 160. https://raw.githubusercontent.com/sunspec/models/master/json/model_160.json
[^pysunspec2]: SunSpec Alliance, "pysunspec2" (README: descoberta em 0, 40000 e 50000, `value` e `cvalue`). https://github.com/sunspec/pysunspec2
[^pysunspec2-mb]: SunSpec Alliance, pysunspec2, `sunspec2/mb.py` (valores "não implementado" por tipo). https://github.com/sunspec/pysunspec2/blob/master/sunspec2/mb.py
[^solarnetwork]: SolarNetwork, "SunSpec model discovery". https://github.com/SolarNetwork/solarnetwork/wiki/SunSpec-model-discovery
[^iobroker-hoymiles]: ioBroker.hoymiles, README. https://cdn.jsdelivr.net/npm/iobroker.hoymiles/README.md
[^greener-sed]: pv magazine Brasil, "Solis, Deye e Huawei lideram ranking de inversores mais lembrados por integradores, aponta Greener" (08/04/2026). https://www.pv-magazine-brasil.com/2026/04/08/solis-deye-e-huawei-lideram-ranking-de-inversores-mais-lembrados-por-integradores-aponta-greener/
