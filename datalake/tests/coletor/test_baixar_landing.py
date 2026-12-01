from coletor import baixar_landing as bl


class DestinoFalso:
    def __init__(self):
        self.gravados = {}

    def gravar(self, chave, conteudo):
        self.gravados[chave] = conteudo


def test_copia_so_o_que_o_s3_local_ainda_nao_tem(monkeypatch):
    remotas = ["landing/event_name=a/1.jsonl", "landing/event_name=a/2.jsonl", "landing/event_name=b/3.jsonl"]
    baixados = []
    monkeypatch.setattr(bl, "listar", lambda cred, prefixo: remotas if prefixo == "landing" else [])
    monkeypatch.setattr(bl, "baixar", lambda cred, chave: baixados.append(chave) or f"conteudo de {chave}\n")
    destino = DestinoFalso()
    assert bl.sincronizar(("u", "k"), destino, {"landing/event_name=a/1.jsonl"}) == (3, 2)
    assert baixados == remotas[1:]
    assert destino.gravados["landing/event_name=b/3.jsonl"] == "conteudo de landing/event_name=b/3.jsonl\n"


def test_sem_credenciais_para_com_mensagem(monkeypatch, capsys):
    monkeypatch.delenv("SUPABASE_URL", raising=False)
    monkeypatch.delenv("SUPABASE_SERVICE_KEY", raising=False)
    assert bl.main([]) == 1
    assert "SUPABASE_SERVICE_KEY" in capsys.readouterr().err
