"""Envio dos lotes, com fila em disco: sem internet, o lote espera e sai depois, na ordem.

    fila = Fila(Path("fila"))
    fila.guardar(lote)
    esvaziar(fila, DestinoSupabase(url, apikey, token))     # ou DestinoPasta(Path("saida")), sem Supabase

Todo lote passa pela fila antes de sair, então um lote só some do disco depois que o destino o aceitou. O SolarVision
aceita amostra atrasada e repetida (docs/INTEGRACAO-LEITURAS.md, seção 6.3), então reenviar é seguro.
"""

from __future__ import annotations

import itertools
import json
import logging
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

VALIDADE_S = 7 * 24 * 3600          # lote mais velho que isso é descartado (a ingestão recusa amostra muito antiga)

log = logging.getLogger(__name__)


class LoteRecusado(Exception):
    """O destino recusou o lote (JSON fora do contrato): reenviar não adianta."""


class SemAutorizacao(Exception):
    """Token inválido ou revogado: nenhum lote passa até trocar o token."""


class Fila:
    def __init__(self, pasta: Path):
        self.pasta = Path(pasta)
        self.recusados = self.pasta / "recusados"
        self.pasta.mkdir(parents=True, exist_ok=True)
        self._sequencia = itertools.count()

    def guardar(self, lote: dict) -> Path:
        # o contador desempata lotes do mesmo instante (o relógio do Windows tem resolução de ~15 ms) e mantém a ordem
        nome = f"{datetime.now(timezone.utc):%Y%m%dT%H%M%S%fZ}-{next(self._sequencia):06d}.json"
        caminho = self.pasta / nome
        temporario = caminho.with_suffix(".tmp")
        temporario.write_text(json.dumps(lote, ensure_ascii=False), encoding="utf-8")
        temporario.replace(caminho)          # o arquivo só aparece completo, mesmo se faltar energia no meio
        return caminho

    def pendentes(self) -> list[Path]:
        return sorted(self.pasta.glob("*.json"))

    def descartar_vencidos(self, agora: float | None = None) -> int:
        agora = time.time() if agora is None else agora
        vencidos = [p for p in self.pendentes() if agora - p.stat().st_mtime > VALIDADE_S]
        for p in vencidos:
            p.unlink()
        if vencidos:
            log.warning("%s lotes com mais de 7 dias descartados da fila", len(vencidos))
        return len(vencidos)

    def recusar(self, caminho: Path) -> None:
        self.recusados.mkdir(exist_ok=True)
        caminho.replace(self.recusados / caminho.name)


@dataclass
class DestinoSupabase:
    """A função ingerir_leituras do SolarVision (RPC do Supabase), autenticada pelo token do gateway."""
    url: str
    apikey: str
    token: str
    timeout_s: float = 30.0
    abrir = staticmethod(urllib.request.urlopen)          # trocado nos testes

    def enviar(self, lote: dict) -> None:
        corpo = json.dumps({"lote": lote}, ensure_ascii=False).encode("utf-8")
        pedido = urllib.request.Request(
            f"{self.url.rstrip('/')}/rest/v1/rpc/ingerir_leituras", data=corpo, method="POST",
            headers={"apikey": self.apikey, "x-sv-token": self.token, "Content-Type": "application/json"})
        try:
            with self.abrir(pedido, timeout=self.timeout_s) as resposta:
                resumo = resposta.read().decode("utf-8")
        except urllib.error.HTTPError as erro:
            if erro.code in (401, 403):
                raise SemAutorizacao(f"HTTP {erro.code}: confira o token do gateway") from erro
            if 400 <= erro.code < 500 and erro.code not in (408, 429):
                raise LoteRecusado(f"HTTP {erro.code}: {erro.read().decode('utf-8', 'replace')[:300]}") from erro
            raise                                             # 408, 429 e 5xx: tenta de novo no próximo ciclo
        log.info("lote aceito: %s", resumo[:300])

    def descricao(self) -> str:
        return self.url


@dataclass
class DestinoPasta:
    """Sem Supabase configurado: grava cada lote como arquivo, para conferir ou importar depois."""
    pasta: Path

    def enviar(self, lote: dict) -> None:
        self.pasta.mkdir(parents=True, exist_ok=True)
        primeiro = lote["amostras"][0]["lido_em"].replace(":", "")
        caminho = self.pasta / f"lote-{primeiro}-{lote['gateway']['id']}.json"
        caminho.write_text(json.dumps(lote, ensure_ascii=False, indent=2), encoding="utf-8")

    def descricao(self) -> str:
        return str(self.pasta)


def esvaziar(fila: Fila, destino) -> tuple[int, int]:
    """Envia os lotes pendentes, do mais velho ao mais novo. Para no primeiro erro de rede, para não embaralhar a
    ordem. Devolve (enviados, recusados)."""
    fila.descartar_vencidos()
    enviados = recusados = 0
    for caminho in fila.pendentes():
        lote = json.loads(caminho.read_text(encoding="utf-8"))
        try:
            destino.enviar(lote)
        except LoteRecusado as erro:
            log.error("lote %s recusado e separado em %s: %s", caminho.name, fila.recusados, erro)
            fila.recusar(caminho)
            recusados += 1
            continue
        except SemAutorizacao as erro:
            log.error("%s; %s lotes continuam na fila", erro, len(fila.pendentes()))
            break
        except (urllib.error.URLError, OSError) as erro:
            log.warning("sem conexão com %s (%s); %s lotes na fila", destino.descricao(), erro, len(fila.pendentes()))
            break
        caminho.unlink()
        enviados += 1
    return enviados, recusados
