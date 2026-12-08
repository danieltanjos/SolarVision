"""Fila em disco e envio: nada se perde sem o destino aceitar, e a ordem se mantém."""

import io
import json
import os
import time
import urllib.error

from sv_gateway.envio import VALIDADE_S, DestinoPasta, DestinoSupabase, Fila, esvaziar


def _lote(n):
    return {"versao": "1.0", "gateway": {"id": "g", "software": "sv-gateway-sunspec@0.1.0"},
            "amostras": [{"lido_em": f"2026-12-02T15:0{n}:00Z"}]}


class Resposta(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False


def _erro_http(codigo):
    return urllib.error.HTTPError("http://x", codigo, "erro", {}, io.BytesIO(b'{"message":"x"}'))


def _destino(respostas, pedidos):
    """DestinoSupabase com o urlopen trocado: cada chamada consome a próxima resposta (exceção ou corpo)."""
    destino = DestinoSupabase(url="https://exemplo.supabase.co/", apikey="sb_publishable_x", token="svg_teste")

    def abrir(pedido, timeout):
        pedidos.append(pedido)
        r = respostas.pop(0)
        if isinstance(r, Exception):
            raise r
        return Resposta(r)

    destino.abrir = abrir
    return destino


def test_envia_para_a_rpc_com_token_e_apaga_da_fila(tmp_path):
    fila, pedidos = Fila(tmp_path), []
    fila.guardar(_lote(0))
    assert esvaziar(fila, _destino([b'{"aceitas":1}'], pedidos)) == (1, 0)
    assert fila.pendentes() == []
    [pedido] = pedidos
    assert pedido.full_url == "https://exemplo.supabase.co/rest/v1/rpc/ingerir_leituras"
    assert pedido.get_header("X-sv-token") == "svg_teste" and pedido.get_header("Apikey") == "sb_publishable_x"
    assert json.loads(pedido.data)["lote"]["amostras"][0]["lido_em"] == "2026-12-02T15:00:00Z"


def test_sem_conexao_guarda_tudo_e_mantem_a_ordem(tmp_path):
    fila, pedidos = Fila(tmp_path), []
    for n in range(3):
        fila.guardar(_lote(n))                  # no mesmo instante: o contador do nome mantém a ordem
    assert esvaziar(fila, _destino([b"{}", urllib.error.URLError("sem rede")], pedidos)) == (1, 0)
    restantes = [json.loads(p.read_text(encoding="utf-8"))["amostras"][0]["lido_em"] for p in fila.pendentes()]
    assert restantes == ["2026-12-02T15:01:00Z", "2026-12-02T15:02:00Z"]


def test_lote_recusado_sai_da_fila_e_os_outros_seguem(tmp_path):
    fila, pedidos = Fila(tmp_path), []
    fila.guardar(_lote(0))
    fila.guardar(_lote(1))
    assert esvaziar(fila, _destino([_erro_http(400), b"{}"], pedidos)) == (1, 1)
    assert fila.pendentes() == [] and len(list(fila.recusados.glob("*.json"))) == 1


def test_token_invalido_para_e_nao_perde_nada(tmp_path):
    fila, pedidos = Fila(tmp_path), []
    fila.guardar(_lote(0))
    assert esvaziar(fila, _destino([_erro_http(401)], pedidos)) == (0, 0)
    assert len(fila.pendentes()) == 1


def test_erro_do_servidor_tenta_de_novo_depois(tmp_path):
    fila, pedidos = Fila(tmp_path), []
    fila.guardar(_lote(0))
    assert esvaziar(fila, _destino([_erro_http(503)], pedidos)) == (0, 0)
    assert len(fila.pendentes()) == 1


def test_lote_com_mais_de_7_dias_e_descartado(tmp_path):
    fila = Fila(tmp_path)
    velho = fila.guardar(_lote(0))
    antigo = time.time() - VALIDADE_S - 60
    os.utime(velho, (antigo, antigo))
    fila.guardar(_lote(1))
    assert fila.descartar_vencidos() == 1 and len(fila.pendentes()) == 1


def test_destino_pasta_grava_o_lote(tmp_path):
    fila = Fila(tmp_path / "fila")
    fila.guardar(_lote(0))
    assert esvaziar(fila, DestinoPasta(tmp_path / "saida")) == (1, 0)
    [arquivo] = (tmp_path / "saida").glob("*.json")
    assert json.loads(arquivo.read_text(encoding="utf-8"))["gateway"]["id"] == "g"
