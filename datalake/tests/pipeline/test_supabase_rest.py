import io
import json

import pytest

import supabase_rest as sr


class Resposta(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


@pytest.fixture
def pedidos(monkeypatch):
    feitos = []

    def abrir(pedido, timeout):
        feitos.append(pedido)
        return Resposta(b"")

    monkeypatch.setattr(sr, "abrir", abrir)
    return feitos


@pytest.fixture(autouse=True)
def sem_segredo(monkeypatch, tmp_path):
    monkeypatch.setattr(sr, "SEGREDO", tmp_path / "supabase_service_key")
    return sr.SEGREDO


def test_credenciais_preferem_o_secret_do_compose(monkeypatch, sem_segredo):
    monkeypatch.setenv("SUPABASE_URL", "https://x.supabase.co")
    monkeypatch.setenv("SUPABASE_SERVICE_KEY", "do-env")
    sem_segredo.write_text("do-secret\n", encoding="utf-8")
    assert sr.credenciais() == ("https://x.supabase.co", "do-secret")


def test_secret_vazio_cai_no_env(monkeypatch, sem_segredo):
    monkeypatch.setenv("SUPABASE_URL", "https://x.supabase.co")
    monkeypatch.setenv("SUPABASE_SERVICE_KEY", "do-env")
    sem_segredo.write_text("", encoding="utf-8")
    assert sr.credenciais() == ("https://x.supabase.co", "do-env")


def test_credenciais_vem_do_env_e_faltando_uma_e_none(monkeypatch):
    monkeypatch.setenv("SUPABASE_URL", "https://x.supabase.co/")
    monkeypatch.setenv("SUPABASE_SERVICE_KEY", "chave")
    assert sr.credenciais() == ("https://x.supabase.co", "chave")
    monkeypatch.delenv("SUPABASE_SERVICE_KEY")
    assert sr.credenciais() is None


def test_upsert_manda_em_lotes_com_merge_pela_chave(pedidos, monkeypatch):
    monkeypatch.setattr(sr, "LOTE", 2)
    assert sr.upsert(("https://x.supabase.co", "k"), "previsoes_ml", [{"a": i} for i in range(5)], "placa_id,dia") == 5
    assert len(pedidos) == 3
    primeiro = pedidos[0]
    assert primeiro.full_url == "https://x.supabase.co/rest/v1/previsoes_ml?on_conflict=placa_id%2Cdia"
    assert primeiro.get_method() == "POST"
    assert primeiro.get_header("Prefer") == "resolution=merge-duplicates,return=minimal"
    assert primeiro.get_header("Apikey") == "k" and primeiro.get_header("Authorization") == "Bearer k"
    assert json.loads(primeiro.data) == [{"a": 0}, {"a": 1}]


def test_publicar_bi_grava_uma_linha_por_nome(pedidos):
    sr.publicar_bi(("https://x.supabase.co", "k"), "mapa_calor", {"cliques": []}, "2026-11-24T10:00:00Z")
    [pedido] = pedidos
    assert "bi_exportacoes?on_conflict=nome" in pedido.full_url
    assert json.loads(pedido.data) == [{"nome": "mapa_calor", "dados": {"cliques": []}, "gerado_em": "2026-11-24T10:00:00Z"}]


CRED = ("https://x.supabase.co", "k")


def test_enviar_grava_no_bucket_datalake_substituindo(pedidos):
    sr.enviar(CRED, "landing/event_name=page_view/year=2026/month=12/day=01/app-1.jsonl", '{"a":"ã"}\n')
    pedido = pedidos[0]
    assert pedido.get_method() == "POST"
    assert pedido.full_url == ("https://x.supabase.co/storage/v1/object/datalake/"
                               "landing/event_name=page_view/year=2026/month=12/day=01/app-1.jsonl")
    assert pedido.get_header("X-upsert") == "true"
    assert pedido.get_header("Authorization") == "Bearer k"
    assert pedido.data == '{"a":"ã"}\n'.encode("utf-8")


def test_baixar_devolve_none_quando_o_objeto_nao_existe(monkeypatch):
    import urllib.error

    def abrir(pedido, timeout):
        raise urllib.error.HTTPError(pedido.full_url, 400, "not_found", {}, None)

    monkeypatch.setattr(sr, "abrir", abrir)
    assert sr.baixar(CRED, "estado/coletor_ultimo_id") is None


def test_baixar_nao_engole_outros_erros(monkeypatch):
    import urllib.error

    def abrir(pedido, timeout):
        raise urllib.error.HTTPError(pedido.full_url, 403, "forbidden", {}, None)

    monkeypatch.setattr(sr, "abrir", abrir)
    with pytest.raises(urllib.error.HTTPError):
        sr.baixar(CRED, "landing/x.jsonl")


def test_listar_desce_pelas_pastas_e_pagina(monkeypatch):
    monkeypatch.setattr(sr, "POR_PAGINA", 2)
    arvore = {
        "landing": [{"name": "event_name=a", "id": None}, {"name": "event_name=b", "id": None}],
        "landing/event_name=a": [{"name": "1.jsonl", "id": "i1"}, {"name": "2.jsonl", "id": "i2"},
                                 {"name": "3.jsonl", "id": "i3"}],
        "landing/event_name=b": [{"name": "4.jsonl", "id": "i4"}],
    }
    pedidos = []

    def abrir(pedido, timeout):
        corpo = json.loads(pedido.data)
        pedidos.append((corpo["prefix"], corpo["offset"]))
        itens = arvore[corpo["prefix"]][corpo["offset"]:corpo["offset"] + corpo["limit"]]
        return Resposta(json.dumps(itens).encode("utf-8"))

    monkeypatch.setattr(sr, "abrir", abrir)
    assert sr.listar(CRED, "landing/") == [
        "landing/event_name=a/1.jsonl", "landing/event_name=a/2.jsonl", "landing/event_name=a/3.jsonl",
        "landing/event_name=b/4.jsonl"]
    assert ("landing/event_name=a", 2) in pedidos               # a segunda página da pasta com 3 arquivos
