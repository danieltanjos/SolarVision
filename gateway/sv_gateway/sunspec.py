"""Descoberta e leitura dos equipamentos SunSpec, pelo pysunspec2 (biblioteca de referência da SunSpec Alliance).

    unidades = descobrir(Fonte(host="192.168.0.50"))          # unit IDs com mapa SunSpec
    for u in unidades:
        for equipamento in ler(u):                            # [{1: {...}, 101: {...}, 160: {...}}, ...]
            ...

A descoberta segue a especificação: em cada unit ID, procura "SunS" em 40000, 0 e 50000 e percorre a cadeia de
modelos (ID, L) até o modelo de fim (0xFFFF). Cada modelo 1 (Common) abre um equipamento, então um mapa com vários
microinversores em cadeia vira vários equipamentos. Só leitura: nada aqui escreve registrador.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field

from sunspec2.modbus import client as sunspec_client
from sunspec2.modbus import modbus as modbus_client

MODELOS_USADOS = {1, 101, 102, 103, 111, 112, 113, 160}
UNIDADES_MODBUS = range(1, 248)          # endereços válidos de escravo Modbus
ERROS_DE_LEITURA = (sunspec_client.SunSpecModbusClientError, modbus_client.ModbusClientError, OSError)

log = logging.getLogger(__name__)


@dataclass
class Fonte:
    """Um gateway do fabricante (DTU, ECU): por TCP (host) ou por RS485 (serial)."""
    host: str | None = None
    porta: int = 502
    serial: str | None = None
    baud: int = 9600
    paridade: str = "N"
    unidades: list[int] | str = "descobrir"
    timeout_s: float = 1.0

    def __post_init__(self):
        if bool(self.host) == bool(self.serial):
            raise ValueError("a fonte precisa de host (Modbus TCP) ou serial (Modbus RTU), não dos dois")

    @property
    def endereco(self) -> str:
        return f"{self.host}:{self.porta}" if self.host else f"rtu:{self.serial}"

    def ids(self) -> list[int]:
        return list(UNIDADES_MODBUS) if self.unidades == "descobrir" else list(self.unidades)

    def cliente(self, unidade: int):
        if self.host:
            return sunspec_client.SunSpecModbusClientDeviceTCP(slave_id=unidade, ipaddr=self.host,
                                                               ipport=self.porta, timeout=self.timeout_s)
        return sunspec_client.SunSpecModbusClientDeviceRTU(slave_id=unidade, name=self.serial, baudrate=self.baud,
                                                           parity=self.paridade, timeout=self.timeout_s)


@dataclass
class Unidade:
    """Um unit ID com mapa SunSpec, já descoberto (o cliente guarda onde está cada modelo)."""
    fonte: Fonte
    unidade: int
    cliente: object = field(repr=False)

    @property
    def base(self) -> int:
        return self.cliente.base_addr


def descobrir(fonte: Fonte) -> list[Unidade]:
    """Os unit IDs da fonte que respondem com um mapa SunSpec começando pelo modelo 1."""
    achadas = []
    for unidade in fonte.ids():
        cliente = fonte.cliente(unidade)
        try:
            cliente.scan(full_model_read=False)
        except ERROS_DE_LEITURA:
            continue
        finally:
            cliente.disconnect()
        ids = [m.model_id for m in cliente.model_list]
        if not ids or ids[0] != 1:
            log.warning("%s unidade %s: mapa SunSpec sem o modelo 1 no início (%s); ignorada",
                        fonte.endereco, unidade, ids)
            continue
        log.info("%s unidade %s: base %s, modelos %s", fonte.endereco, unidade, cliente.base_addr, ids)
        achadas.append(Unidade(fonte, unidade, cliente))
    return achadas


def ler(unidade: Unidade) -> list[dict[int, dict]]:
    """Lê os modelos usados da unidade e devolve um dicionário por equipamento: {id do modelo: pontos brutos}.

    Cada modelo é lido inteiro de uma vez, para o valor e o seu fator de escala serem do mesmo instante. Os pontos
    vêm do pysunspec2 sem aplicar o fator de escala (valor bruto) e com o "não implementado" já como None.
    """
    cliente = unidade.cliente
    cliente.connect()
    try:
        for modelo in cliente.model_list:
            if modelo.model_id in MODELOS_USADOS:
                modelo.read()
    finally:
        cliente.disconnect()

    equipamentos: list[dict[int, dict]] = []
    for modelo in cliente.model_list:
        if modelo.model_id == 1:
            equipamentos.append({})
        if modelo.model_id not in MODELOS_USADOS or not equipamentos:
            continue
        atual = equipamentos[-1]
        if modelo.model_id in atual:
            log.warning("unidade %s: modelo %s repetido no mesmo equipamento; fica o primeiro",
                        unidade.unidade, modelo.model_id)
            continue
        atual[modelo.model_id] = modelo.get_dict(computed=False)
    return equipamentos
