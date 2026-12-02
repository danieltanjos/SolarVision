"""O DTU simulado tem de ser lido pelo pysunspec2 como um equipamento SunSpec de verdade."""

import struct

from sunspec2.modbus.client import SunSpecModbusClientDeviceTCP

from conftest import MEIO_DIA, criar_micros
from simulador.dtu import ACC32, BASE, Dtu
from simulador.modbus_tcp import ALVO_NAO_RESPONDE, ENDERECO_ILEGAL, FUNCAO_ILEGAL, VALOR_ILEGAL, responder


def _cliente(servidor, unidade=1):
    d = SunSpecModbusClientDeviceTCP(slave_id=unidade, ipaddr="127.0.0.1", ipport=servidor.porta, timeout=1)
    d.scan()
    return d


def test_mapa_tem_suns_modelos_e_fim(relogio):
    mapa = Dtu(criar_micros(1), relogio=relogio).mapas(1)
    assert (mapa[BASE], mapa[BASE + 1]) == (0x5375, 0x6E53)                      # "SunS"
    assert (mapa[BASE + 2], mapa[BASE + 3]) == (1, 66)                           # modelo 1, L = 66
    assert (mapa[BASE + 70], mapa[BASE + 71]) == (101, 50)                       # modelo 101, L = 50
    assert (mapa[BASE + 122], mapa[BASE + 123]) == (160, 8 + 20 * 4)            # modelo 160 com 4 portas
    fim = BASE + 122 + 2 + 88
    assert (mapa[fim], mapa[fim + 1]) == (0xFFFF, 0)


def test_pysunspec2_descobre_os_modelos(relogio, subir):
    d = _cliente(subir(Dtu(criar_micros(1), relogio=relogio)))
    assert d.base_addr == 40000
    assert [m.model_id for m in d.model_list] == [1, 101, 160]
    comum = d.model_list[0].get_dict()
    assert (comum["Mn"], comum["Md"], comum["SN"]) == ("Hoymiles", "HMS-2000-4T", "116180000001")


def test_nao_implementado_vira_none_e_fator_de_escala_se_aplica(relogio, subir):
    inversor = _cliente(subir(Dtu(criar_micros(1), relogio=relogio))).model_list[1]
    pontos = inversor.get_dict()
    assert pontos["VA"] is None and pontos["VA_SF"] is None and pontos["AphB"] is None and pontos["EvtVnd1"] is None
    assert inversor.points["PhVphA"].cvalue == 220.0
    assert inversor.points["Hz"].cvalue == 60.0
    assert pontos["W"] > 0 and pontos["St"] == 4                                 # meio-dia: gerando, em MPPT


def test_porta_sombreada_gera_menos(relogio, subir):
    portas = _cliente(subir(Dtu(criar_micros(1), relogio=relogio))).model_list[2].get_dict()["module"]
    assert [p["IDStr"] for p in portas] == ["PV1", "PV2", "PV3", "PV4"]
    assert portas[3]["DCW"] < portas[0]["DCW"] * 0.75


def test_valores_so_mudam_na_renovacao(relogio):
    dtu = Dtu(criar_micros(1), relogio=relogio, renovar_s=300)
    antes = dict(dtu.mapas(1))
    relogio.t += 120
    assert dtu.mapas(1) == antes                         # o DTU ainda não renovou: a leitura repete
    relogio.t += 300
    assert dtu.mapas(1) != antes


def _dcwh(mapa, porta):
    inicio = BASE + 122 + 2 + 8 + 20 * porta              # modelo 160 em BASE + 122; cabeçalho 2 + fixos 8
    alto, baixo = mapa[inicio + 12], mapa[inicio + 13]    # DCWH: 13ª e 14ª palavra da porta (ID, IDStr x8, DCA, DCV, DCW)
    return alto << 16 | baixo


def test_acumulador_cresce_com_a_energia(relogio):
    dtu = Dtu(criar_micros(1, wh_inicial=1000), relogio=relogio, renovar_s=300)
    antes = _dcwh(dtu.mapas(1), 0)
    relogio.t += 3600
    depois = _dcwh(dtu.mapas(1), 0)
    assert 300 < depois - antes < 500                    # ~0,92 x 500 Wp ao meio-dia, numa hora


def test_acumulador_da_volta_em_2_32(relogio):
    dtu = Dtu(criar_micros(1, wh_inicial=ACC32 - 10), relogio=relogio, renovar_s=300)
    assert _dcwh(dtu.mapas(1), 0) == ACC32 - 10
    relogio.t += 600
    assert _dcwh(dtu.mapas(1), 0) < 100                  # virou: o leitor resolve com (novo - velho) mod 2^32


def test_noite_sem_geracao(subir):
    from conftest import Relogio
    noite = Relogio(MEIO_DIA + 10 * 3600)                 # 22 h
    inversor = _cliente(subir(Dtu(criar_micros(1), relogio=noite))).model_list[1].get_dict()
    assert inversor["W"] == 0 and inversor["St"] == 2    # SLEEPING


def test_modo_cadeia_poe_todos_na_unidade_1(relogio, subir):
    servidor = subir(Dtu(criar_micros(3), modo="cadeia", relogio=relogio))
    assert [m.model_id for m in _cliente(servidor).model_list] == [1, 101, 160] * 3


def test_servidor_responde_excecoes_modbus():
    pedido = struct.pack(">BHH", 3, 40000, 2)
    assert responder(pedido, None) == bytes([0x83, ALVO_NAO_RESPONDE])
    assert responder(struct.pack(">BHH", 3, 30000, 2), {40000: 1}) == bytes([0x83, ENDERECO_ILEGAL])
    assert responder(struct.pack(">BHH", 3, 40000, 126), {40000: 1}) == bytes([0x83, VALOR_ILEGAL])
    assert responder(struct.pack(">BHH", 6, 40000, 1), {40000: 1}) == bytes([0x86, FUNCAO_ILEGAL])
    assert responder(pedido, {40000: 0x5375, 40001: 0x6E53}) == bytes([3, 4, 0x53, 0x75, 0x6E, 0x53])
