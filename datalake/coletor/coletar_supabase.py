r"""Coletor dos eventos reais do app: tabela eventos_coletados -> landing no Storage do Supabase.

    .\segredo.ps1 run --rm app python coletor/coletar_supabase.py
    .\segredo.ps1 run --rm app python coletor/coletar_supabase.py --saida-local saida   # numa pasta

Precisa de SUPABASE_URL e da service key (veja pipeline/supabase_rest.py): a tabela só aceita
insert pela API, e só a service key lê. Grava em landing/ do bucket privado `datalake`, que é a cópia
permanente do dado bruto; coletor/baixar_landing.py a traz para o S3 local antes do pipeline. Guarda o
último id levado em estado/coletor_ultimo_id (no bucket, ou na pasta com --saida-local), para a próxima
execução trazer só os eventos novos. Depois de gravar, apaga da tabela o que já levou (o plano gratuito
tem 500 MB de banco); --manter deixa as linhas lá.

Os eventos do teste de ponta a ponta (event_name e2e_teste) não são uso do produto: são apagados da
tabela sem ir para a landing.

Dado real e dado do gerador não se misturam por acaso: os arquivos do coletor levam "app-" no nome e os
do gerador "coletor-s<seed>-". O gerador grava só no S3 local; a landing do Storage tem só o uso real.

Fica fora do pipeline (usa HTTP); grava com o layout do contrato (lotes.pasta: event_name=…/year=…/
month=…/day=…, o dia de coleta = o dia em que o evento chegou ao Supabase) e origem "app" no nome.
"""

from __future__ import annotations

import argparse
import json
import sys
import urllib.parse
import urllib.request
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from gerador.destinos import DestinoLocal
from gerador.lotes import pasta
from pipeline.supabase_rest import BUCKET_STORAGE, baixar, credenciais, enviar

PAGINA = 1000
ESTADO = "estado/coletor_ultimo_id"
EVENTOS_DE_TESTE = {"e2e_teste"}       # supabase/tests/e2e.mjs confere que o app consegue gravar


class DestinoStorage:
    """A landing no bucket do Storage do Supabase, com o estado do coletor ao lado."""

    def __init__(self, cred: tuple[str, str]):
        self.cred = cred

    def gravar(self, chave: str, conteudo: str) -> None:
        enviar(self.cred, chave, conteudo)

    def ler(self, chave: str) -> str | None:
        return baixar(self.cred, chave)

    def descricao(self) -> str:
        return f"o Storage do Supabase (bucket {BUCKET_STORAGE})"


class DestinoPasta(DestinoLocal):
    """Uma pasta local, para testar o coletor sem mexer no Storage."""

    def ler(self, chave: str) -> str | None:
        try:
            return (self.pasta / chave).read_text(encoding="utf-8")
        except OSError:
            return None


def buscar(url: str, chave: str, desde_id: int) -> list[dict]:
    """Todas as linhas com id > desde_id, em ordem, de PAGINA em PAGINA (REST do Supabase)."""
    linhas: list[dict] = []
    while True:
        consulta = urllib.parse.urlencode({
            "select": "id,evento,recebido_em", "id": f"gt.{desde_id}", "order": "id", "limit": PAGINA})
        pedido = urllib.request.Request(f"{url.rstrip('/')}/rest/v1/eventos_coletados?{consulta}",
                                        headers={"apikey": chave, "Authorization": f"Bearer {chave}"})
        with urllib.request.urlopen(pedido, timeout=60) as resposta:
            pagina = json.loads(resposta.read())
        linhas += pagina
        if len(pagina) < PAGINA:
            return linhas
        desde_id = pagina[-1]["id"]


def apagar_ate(url: str, chave: str, ultimo_id: int) -> None:
    """Apaga do Supabase as linhas com id <= ultimo_id, que já estão na landing."""
    pedido = urllib.request.Request(f"{url.rstrip('/')}/rest/v1/eventos_coletados?id=lte.{ultimo_id}", method="DELETE",
                                    headers={"apikey": chave, "Authorization": f"Bearer {chave}",
                                             "Prefer": "return=minimal"})
    with urllib.request.urlopen(pedido, timeout=60):
        pass


def montar_arquivos(linhas: list[dict], agora: datetime) -> dict[str, str]:
    """{chave na landing: JSONL}: um arquivo por event_name e dia de chegada, no layout do contrato.
    Os eventos do teste de ponta a ponta ficam de fora."""
    por_pasta: dict[str, list[str]] = defaultdict(list)
    for linha in linhas:
        evento = linha["evento"]
        if evento.get("event_name") in EVENTOS_DE_TESTE:
            continue
        dia = linha["recebido_em"][:10]
        por_pasta[pasta(evento.get("event_name"), dia)].append(
            json.dumps(evento, ensure_ascii=False, separators=(",", ":")))
    nome = f"app-{agora:%Y%m%dT%H%M%S}.jsonl"
    return {f"{p}/{nome}": "\n".join(eventos) + "\n" for p, eventos in sorted(por_pasta.items())}


def ler_ultimo_id(texto: str | None) -> int:
    """O id guardado pela execução anterior; 0 sem estado ou com estado ilegível."""
    try:
        return int((texto or "").strip())
    except ValueError:
        return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--saida-local", type=Path, help="grava nesta pasta em vez do Storage do Supabase")
    ap.add_argument("--desde-id", type=int, help="ignora o estado salvo e traz os eventos com id maior que este")
    ap.add_argument("--manter", action="store_true", help="não apaga do Supabase os eventos já levados")
    a = ap.parse_args(argv)

    cred = credenciais()
    if not cred:
        print("erro: defina SUPABASE_URL no datalake/.env e a service key (segredo.ps1 ou "
              "SUPABASE_SERVICE_KEY no .env)", file=sys.stderr)
        return 1
    url, chave = cred
    destino = DestinoPasta(a.saida_local) if a.saida_local else DestinoStorage(cred)
    desde = a.desde_id if a.desde_id is not None else ler_ultimo_id(destino.ler(ESTADO))
    linhas = buscar(url, chave, desde)
    if not linhas:
        if desde and not a.manter:
            apagar_ate(url, chave, desde)       # o que sobrou de uma execução que não chegou a apagar
        print(f"Nenhum evento novo depois do id {desde}.")
        return 0

    arquivos = montar_arquivos(linhas, datetime.now(timezone.utc))
    for chave_arquivo, conteudo in arquivos.items():
        destino.gravar(chave_arquivo, conteudo)
    destino.gravar(ESTADO, str(linhas[-1]["id"]))
    enviados = sum(c.count("\n") for c in arquivos.values())
    print(f"{enviados} eventos (ids {linhas[0]['id']} a {linhas[-1]['id']}) enviados para {destino.descricao()}")
    if len(linhas) > enviados:
        print(f"{len(linhas) - enviados} eventos do teste de ponta a ponta descartados")
    if not a.manter:
        apagar_ate(url, chave, linhas[-1]["id"])    # só depois de gravar e de guardar o estado
        print(f"apagados do Supabase os eventos com id <= {linhas[-1]['id']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
