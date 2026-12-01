r"""Traz a landing do Storage do Supabase para o S3 do datalake (floci), antes do pipeline de uso.

    .\segredo.ps1 run --rm app python coletor/baixar_landing.py
    .\segredo.ps1 run --rm app python pipeline/rodar_tudo.py

O Storage (bucket privado `datalake`, gravado pelo coletor/coletar_supabase.py) guarda o dado bruto de
forma permanente; o S3 local é só onde o Spark trabalha. Copia os arquivos de landing/ que ainda não estão
no S3 e imprime quantos arquivos a landing tem ("landing do Storage: <n> arquivos; ..."), que o workflow
do GitHub Actions lê para pular o medalhão enquanto não houver uso real.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from gerador.destinos import BUCKET, DestinoS3
from pipeline.supabase_rest import baixar, credenciais, listar

PREFIXO = "landing"


def chaves_no_s3(destino: DestinoS3, prefixo: str) -> set[str]:
    chaves: set[str] = set()
    for pagina in destino.s3.get_paginator("list_objects_v2").paginate(Bucket=BUCKET, Prefix=f"{prefixo}/"):
        chaves.update(o["Key"] for o in pagina.get("Contents", []))
    return chaves


def sincronizar(cred: tuple[str, str], destino, ja_tem: set[str]) -> tuple[int, int]:
    """Copia do Storage para o destino as chaves da landing que ele ainda não tem. (total, copiados)"""
    remotas = listar(cred, PREFIXO)
    faltam = [c for c in remotas if c not in ja_tem]
    for chave in faltam:
        conteudo = baixar(cred, chave)
        if conteudo is not None:
            destino.gravar(chave, conteudo)
    return len(remotas), len(faltam)


def main(argv: list[str] | None = None) -> int:
    argparse.ArgumentParser(description=__doc__.splitlines()[0]).parse_args(argv)

    cred = credenciais()
    if not cred:
        print("erro: defina SUPABASE_URL no datalake/.env e a service key (segredo.ps1 ou "
              "SUPABASE_SERVICE_KEY no .env)", file=sys.stderr)
        return 1
    destino = DestinoS3()
    total, copiados = sincronizar(cred, destino, chaves_no_s3(destino, PREFIXO))
    print(f"landing do Storage: {total} arquivos; {copiados} copiados para {destino.descricao()}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
