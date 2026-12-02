import json
from datetime import datetime
from pathlib import Path

import pytest

from simulador.dtu import BRASILIA, Dtu, Microinversor, Porta
from simulador.modbus_tcp import ServidorModbus

RAIZ = Path(__file__).resolve().parents[2]
SCHEMA = RAIZ / "docs" / "contrato" / "leituras-v1.schema.json"
MEIO_DIA = datetime(2026, 12, 2, 12, 0, tzinfo=BRASILIA).timestamp()


class Relogio:
    """Relógio controlado pelo teste: o DTU simulado só anda quando o teste manda."""

    def __init__(self, t: float = MEIO_DIA):
        self.t = t

    def __call__(self) -> float:
        return self.t


def criar_micros(n: int = 2, wh_inicial: float = 0.0) -> list[Microinversor]:
    micros = []
    for i in range(n):
        portas = [Porta(wh=wh_inicial) for _ in range(4)]
        if i == 0:
            portas[3].fator = 0.7
        micros.append(Microinversor(sn=f"11618{i + 1:07d}", portas=portas, wh_ac=wh_inicial))
    return micros


@pytest.fixture
def relogio():
    return Relogio()


@pytest.fixture
def subir():
    """subir(dtu) -> servidor Modbus no 127.0.0.1 numa porta livre; todos são parados no fim do teste."""
    servidores = []

    def _subir(dtu: Dtu) -> ServidorModbus:
        servidor = ServidorModbus(("127.0.0.1", 0), dtu.mapas).iniciar()
        servidores.append(servidor)
        return servidor

    yield _subir
    for s in servidores:
        s.parar()


@pytest.fixture(scope="session")
def validar():
    """validar(lote) -> lista de erros contra o JSON Schema do contrato (vazia = válido)."""
    from jsonschema import Draft202012Validator

    validador = Draft202012Validator(json.loads(SCHEMA.read_text(encoding="utf-8")))
    return lambda lote: [e.message for e in validador.iter_errors(lote)]
