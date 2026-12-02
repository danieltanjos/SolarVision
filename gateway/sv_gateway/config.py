"""Configuração do gateway, num arquivo TOML local (gateway.toml, fora do git: tem o token).

O token também pode vir da variável de ambiente SV_GATEWAY_TOKEN, que tem prioridade sobre o arquivo.
Modelo comentado: gateway.example.toml.
"""

from __future__ import annotations

import os
import re
import tomllib
from dataclasses import dataclass
from pathlib import Path

from sv_gateway.sunspec import Fonte

ID_GATEWAY = re.compile(r"^[a-z0-9][a-z0-9-]{0,39}$")     # o mesmo padrão do contrato


@dataclass
class Config:
    gateway_id: str
    intervalo_s: int
    fila: Path
    fontes: list[Fonte]
    supabase: dict | None          # {"url", "apikey", "token"}; None = grava os lotes na pasta de saída
    saida: Path


def carregar(caminho: Path) -> Config:
    caminho = Path(caminho)
    dados = tomllib.loads(caminho.read_text(encoding="utf-8"))
    raiz = caminho.parent

    gateway = dados.get("gateway", {})
    gateway_id = gateway.get("id", "")
    if not ID_GATEWAY.match(gateway_id):
        raise ValueError("gateway.id: minúsculo, sem espaço nem acento, até 40 caracteres (ex.: casa-telhado-norte)")
    intervalo = int(gateway.get("intervalo_s", 300))
    if not 60 <= intervalo <= 3600:
        raise ValueError("gateway.intervalo_s: de 60 a 3600 segundos")

    fontes = [Fonte(**f) for f in dados.get("fonte", [])]
    if not fontes:
        raise ValueError("configure ao menos uma [[fonte]] (host ou serial do DTU/ECU)")

    supabase = dados.get("solarvision")
    if supabase is not None:
        token = os.environ.get("SV_GATEWAY_TOKEN") or supabase.get("token")
        faltam = [k for k, v in (("url", supabase.get("url")), ("apikey", supabase.get("apikey")), ("token", token))
                  if not v]
        if faltam:
            raise ValueError(f"[solarvision]: faltam {', '.join(faltam)}")
        supabase = {"url": supabase["url"], "apikey": supabase["apikey"], "token": token}

    return Config(gateway_id=gateway_id, intervalo_s=intervalo, fila=raiz / gateway.get("fila", "fila"),
                  fontes=fontes, supabase=supabase, saida=raiz / dados.get("saida", {}).get("pasta", "saida"))
