"""Configuração e o ciclo completo: simulador -> gateway -> lote válido na pasta de saída."""

import json
from pathlib import Path

import pytest

from conftest import criar_micros
from simulador.dtu import Dtu
from sv_gateway.__main__ import ate_o_proximo, main
from sv_gateway.config import carregar

EXEMPLO = Path(__file__).resolve().parents[1] / "gateway.example.toml"


def _config(tmp_path, porta, extra=""):
    caminho = tmp_path / "gateway.toml"
    caminho.write_text(f"""
[gateway]
id = "teste-ciclo"
intervalo_s = 300

[[fonte]]
host = "127.0.0.1"
porta = {porta}
unidades = [1, 2, 3]
timeout_s = 0.5
{extra}""", encoding="utf-8")
    return caminho


def test_exemplo_carrega_sem_supabase():
    cfg = carregar(EXEMPLO)
    assert cfg.gateway_id == "casa-telhado-norte" and cfg.supabase is None
    assert cfg.fontes[0].unidades == "descobrir"


def test_token_da_variavel_de_ambiente(tmp_path, monkeypatch):
    monkeypatch.setenv("SV_GATEWAY_TOKEN", "svg_do_ambiente")
    caminho = _config(tmp_path, 502, '[solarvision]\nurl = "https://x.supabase.co"\napikey = "sb_publishable_x"\n')
    assert carregar(caminho).supabase["token"] == "svg_do_ambiente"


@pytest.mark.parametrize("trecho, mensagem", [
    ('id = "teste-ciclo"', 'id = "Com Espaço"'),
    ("intervalo_s = 300", "intervalo_s = 10"),
])
def test_config_invalida(tmp_path, trecho, mensagem):
    caminho = _config(tmp_path, 502)
    caminho.write_text(caminho.read_text(encoding="utf-8").replace(trecho, mensagem), encoding="utf-8")
    with pytest.raises(ValueError):
        carregar(caminho)


def test_ciclo_completo_grava_lote_valido(tmp_path, relogio, subir, validar):
    servidor = subir(Dtu(criar_micros(2), relogio=relogio))
    assert main(["--config", str(_config(tmp_path, servidor.porta)), "--uma-vez"]) == 0
    [arquivo] = (tmp_path / "saida").glob("lote-*.json")
    lote = json.loads(arquivo.read_text(encoding="utf-8"))
    assert validar(lote) == []
    assert [a["modelos"]["1"]["SN"] for a in lote["amostras"]] == ["116180000001", "116180000002"]
    assert list((tmp_path / "fila").glob("*.json")) == []                 # enviado: saiu da fila


def test_proximo_ciclo_alinhado_ao_relogio():
    marca = 900_000_000                                                    # múltiplo de 300
    assert ate_o_proximo(300, agora=marca + 200) == 100
    assert ate_o_proximo(300, agora=marca + 200.5) == pytest.approx(99.5)
    assert ate_o_proximo(300, agora=marca) == 300                          # em cima da marca: o próximo ciclo
