"""Descoberta e leitura contra o DTU simulado, pelo cliente do pysunspec2."""

import pytest

from conftest import criar_micros
from simulador.dtu import Dtu
from sv_gateway.sunspec import ERROS_DE_LEITURA, Fonte, descobrir, ler


def _fonte(servidor, unidades):
    return Fonte(host="127.0.0.1", porta=servidor.porta, unidades=unidades, timeout_s=0.5)


def test_descobre_so_as_unidades_com_sunspec(relogio, subir):
    servidor = subir(Dtu(criar_micros(2), relogio=relogio))
    achadas = descobrir(_fonte(servidor, [1, 2, 3, 7]))
    assert [u.unidade for u in achadas] == [1, 2]
    assert all(u.base == 40000 for u in achadas)


def test_descobrir_varre_1_a_247(relogio, subir):
    servidor = subir(Dtu(criar_micros(3), relogio=relogio))
    assert [u.unidade for u in descobrir(_fonte(servidor, "descobrir"))] == [1, 2, 3]


def test_le_um_equipamento_por_unidade(relogio, subir):
    servidor = subir(Dtu(criar_micros(2), relogio=relogio))
    unidade = descobrir(_fonte(servidor, [2]))[0]
    [equipamento] = ler(unidade)
    assert set(equipamento) == {1, 101, 160}
    assert equipamento[1]["SN"] == "116180000002"
    assert equipamento[101]["W_SF"] == 0 and equipamento[101]["VA"] is None       # bruto, com "não implementado"
    assert len(equipamento[160]["module"]) == 4


def test_cadeia_vira_um_equipamento_por_modelo_1(relogio, subir):
    servidor = subir(Dtu(criar_micros(3), modo="cadeia", relogio=relogio))
    equipamentos = ler(descobrir(_fonte(servidor, [1]))[0])
    assert [e[1]["SN"] for e in equipamentos] == ["116180000001", "116180000002", "116180000003"]


def test_sem_160_le_so_o_microinversor_inteiro(relogio, subir):
    servidor = subir(Dtu(criar_micros(1), com_160=False, relogio=relogio))
    [equipamento] = ler(descobrir(_fonte(servidor, [1]))[0])
    assert set(equipamento) == {1, 101}


def test_leitura_com_equipamento_fora_do_ar_levanta_erro(relogio, subir):
    servidor = subir(Dtu(criar_micros(1), relogio=relogio))
    unidade = descobrir(_fonte(servidor, [1]))[0]
    servidor.parar()
    with pytest.raises(ERROS_DE_LEITURA):
        ler(unidade)


def test_fonte_exige_host_ou_serial():
    with pytest.raises(ValueError):
        Fonte()
    with pytest.raises(ValueError):
        Fonte(host="10.0.0.2", serial="/dev/ttyUSB0")
    assert Fonte(host="10.0.0.2").endereco == "10.0.0.2:502"
    assert Fonte(serial="/dev/ttyUSB0").endereco == "rtu:/dev/ttyUSB0"
