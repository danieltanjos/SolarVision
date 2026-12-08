"""Os lotes montados a partir do que o pysunspec2 lê têm de passar no JSON Schema do contrato v1."""

import re

from conftest import criar_micros
from simulador.dtu import Dtu
from sv_gateway.contrato import MAX_AMOSTRAS, agora_iso, montar_amostra, montar_lotes, pontos
from sv_gateway.sunspec import Fonte, descobrir, ler


def _amostras(servidor, unidades=(1, 2)):
    fonte = Fonte(host="127.0.0.1", porta=servidor.porta, unidades=list(unidades), timeout_s=0.5)
    return [montar_amostra("2026-12-02T15:00:00Z", fonte.endereco, u.unidade, u.base, eq)
            for u in descobrir(fonte) for eq in ler(u)]


def test_lote_do_simulador_passa_no_schema(relogio, subir, validar):
    amostras = _amostras(subir(Dtu(criar_micros(2), relogio=relogio)))
    [lote] = montar_lotes("casa-telhado-norte", amostras)
    assert validar(lote) == []
    assert lote["versao"] == "1.0" and lote["gateway"]["software"].startswith("sv-gateway-sunspec@")


def test_lote_sem_160_e_em_cadeia_passa_no_schema(relogio, subir, validar):
    amostras = _amostras(subir(Dtu(criar_micros(3), modo="cadeia", com_160=False, relogio=relogio)), unidades=[1])
    assert len(amostras) == 3
    assert validar(montar_lotes("galpao", amostras)[0]) == []


def test_amostra_leva_valor_bruto_sem_cabecalho(relogio, subir):
    [amostra, _] = _amostras(subir(Dtu(criar_micros(2), relogio=relogio)))
    modelos = amostra["modelos"]
    assert list(modelos) == ["1", "101", "160"]
    for m in modelos.values():
        assert not {"ID", "L", "Pad", "mid", "error", "model_id"} & m.keys()
    assert modelos["101"]["PhVphA"] == 2200 and modelos["101"]["V_SF"] == -1        # 220,0 V sem escala aplicada
    assert modelos["101"]["VA"] is None
    assert [p["ID"] for p in modelos["160"]["module"]] == [1, 2, 3, 4]            # o ID da porta é dado: fica
    assert amostra["fonte"] == {"endereco": f"127.0.0.1:{amostra['fonte']['endereco'].split(':')[1]}",
                                "unidade": 1, "base": 40000}


def test_amostra_descartada_sem_sn_ou_sem_inversor():
    assert montar_amostra("2026-12-02T15:00:00Z", "x:502", 1, 40000, {1: {"SN": None}, 101: {}}) is None
    assert montar_amostra("2026-12-02T15:00:00Z", "x:502", 1, 40000, {1: {"SN": "123"}, 160: {}}) is None


def test_pontos_tira_o_pad_dos_grupos():
    assert pontos({"ID": 160, "L": 28, "N": 1, "module": [{"ID": 1, "DCW": 3, "Pad": 0}]}) == \
        {"N": 1, "module": [{"ID": 1, "DCW": 3}]}


def test_lotes_de_ate_500_amostras():
    amostra = {"lido_em": "2026-12-02T15:00:00Z"}
    lotes = montar_lotes("g", [amostra] * (MAX_AMOSTRAS + 1))
    assert [len(l["amostras"]) for l in lotes] == [MAX_AMOSTRAS, 1]


def test_agora_em_utc_com_z():
    assert re.fullmatch(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z", agora_iso())
