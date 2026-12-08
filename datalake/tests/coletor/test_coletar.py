import json
from datetime import datetime, timezone

from coletor.coletar_supabase import ler_ultimo_id, main, montar_arquivos

AGORA = datetime(2026, 10, 20, 21, 0, tzinfo=timezone.utc)


def _linha(i, nome, recebido):
    return {"id": i, "recebido_em": recebido, "evento": {"event_id": f"e{i}", "event_name": nome, "params": {"x": "ã"}}}


def test_um_arquivo_por_evento_e_dia_de_chegada_no_layout_da_landing():
    arquivos = montar_arquivos([
        _linha(1, "page_view", "2026-10-19T23:59:00+00:00"),
        _linha(2, "page_view", "2026-10-20T00:01:00+00:00"),
        _linha(3, "create_panel", "2026-10-20T10:00:00+00:00"),
        _linha(4, "page_view", "2026-10-20T11:00:00+00:00"),
    ], AGORA)
    assert sorted(arquivos) == [
        "landing/event_name=create_panel/year=2026/month=10/day=20/app-20261020T210000.jsonl",
        "landing/event_name=page_view/year=2026/month=10/day=19/app-20261020T210000.jsonl",
        "landing/event_name=page_view/year=2026/month=10/day=20/app-20261020T210000.jsonl",
    ]
    linhas = arquivos["landing/event_name=page_view/year=2026/month=10/day=20/app-20261020T210000.jsonl"].splitlines()
    assert [json.loads(l)["event_id"] for l in linhas] == ["e2", "e4"]
    assert "ã" in linhas[0]                                       # sem escapar acento


def test_evento_sem_nome_vai_para_a_particao_padrao_do_spark():
    arquivos = montar_arquivos([{"id": 1, "recebido_em": "2026-10-20T10:00:00Z", "evento": {"event_id": "x"}}], AGORA)
    assert list(arquivos)[0].startswith("landing/event_name=__HIVE_DEFAULT_PARTITION__/")


def test_ultimo_id_comeca_do_zero_sem_estado():
    assert ler_ultimo_id(None) == 0
    assert ler_ultimo_id("lixo") == 0
    assert ler_ultimo_id("42\n") == 42


def test_eventos_do_teste_de_ponta_a_ponta_nao_vao_para_a_landing():
    arquivos = montar_arquivos([_linha(1, "e2e_teste", "2026-10-20T10:00:00Z"),
                                _linha(2, "page_view", "2026-10-20T10:00:00Z")], AGORA)
    assert list(arquivos) == ["landing/event_name=page_view/year=2026/month=10/day=20/app-20261020T210000.jsonl"]
    assert montar_arquivos([_linha(1, "e2e_teste", "2026-10-20T10:00:00Z")], AGORA) == {}


def test_sem_credenciais_para_com_mensagem(monkeypatch, capsys):
    monkeypatch.delenv("SUPABASE_URL", raising=False)
    monkeypatch.delenv("SUPABASE_SERVICE_KEY", raising=False)
    assert main([]) == 1
    assert "SUPABASE_SERVICE_KEY" in capsys.readouterr().err


def _supabase_falso(monkeypatch, linhas):
    import coletor.coletar_supabase as col

    chamadas = []
    monkeypatch.setenv("SUPABASE_URL", "https://x.supabase.co")
    monkeypatch.setenv("SUPABASE_SERVICE_KEY", "k")
    monkeypatch.setattr(col, "buscar", lambda url, chave, desde: chamadas.append(("buscar", desde)) or linhas)
    monkeypatch.setattr(col, "apagar_ate", lambda url, chave, ultimo: chamadas.append(("apagar", ultimo)))
    return col, chamadas


def test_apaga_do_supabase_so_depois_de_gravar_e_salvar_o_estado(monkeypatch, tmp_path):
    col, chamadas = _supabase_falso(monkeypatch, [_linha(7, "page_view", "2026-10-20T10:00:00Z")])
    assert main(["--saida-local", str(tmp_path / "saida")]) == 0
    assert chamadas == [("buscar", 0), ("apagar", 7)]
    assert (tmp_path / "saida" / col.ESTADO).read_text(encoding="utf-8") == "7"
    assert list((tmp_path / "saida").rglob("app-*.jsonl"))


def test_proxima_execucao_continua_do_estado_salvo(monkeypatch, tmp_path):
    col, chamadas = _supabase_falso(monkeypatch, [])
    (tmp_path / "estado").mkdir()
    (tmp_path / col.ESTADO).write_text("41", encoding="utf-8")
    assert main(["--saida-local", str(tmp_path)]) == 0
    assert chamadas == [("buscar", 41), ("apagar", 41)]          # o que sobrou de uma execução interrompida


def test_manter_nao_apaga_nada(monkeypatch, tmp_path):
    col, chamadas = _supabase_falso(monkeypatch, [_linha(7, "page_view", "2026-10-20T10:00:00Z")])
    assert main(["--saida-local", str(tmp_path), "--manter"]) == 0
    assert chamadas == [("buscar", 0)]


def test_sem_saida_local_grava_a_landing_e_o_estado_no_storage(monkeypatch):
    col, chamadas = _supabase_falso(monkeypatch, [_linha(7, "page_view", "2026-10-20T10:00:00Z"),
                                                  _linha(8, "e2e_teste", "2026-10-20T10:00:00Z")])
    gravados = {}
    monkeypatch.setattr(col, "baixar", lambda cred, chave: None)
    monkeypatch.setattr(col, "enviar", lambda cred, chave, conteudo: gravados.__setitem__(chave, conteudo))
    assert main([]) == 0
    assert gravados.pop(col.ESTADO) == "8"
    assert [c.split("/")[1] for c in gravados] == ["event_name=page_view"]
    assert chamadas == [("buscar", 0), ("apagar", 8)]           # o evento do e2e sai da tabela também
