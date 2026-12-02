r"""Gateway SolarVision: lê os microinversores por SunSpec Modbus a cada ciclo e envia as amostras no contrato v1.

    python -m sv_gateway --config gateway.toml               # roda sem parar, um ciclo a cada intervalo_s
    python -m sv_gateway --config gateway.toml --uma-vez     # um ciclo só (teste, cron)
    python -m sv_gateway --config gateway.toml --uma-vez --imprimir    # mostra o lote na tela

Ciclo: lê cada unidade descoberta, monta as amostras, guarda o lote na fila e esvazia a fila no destino.
A descoberta roda na partida, a cada 24 h e quando nenhuma unidade responde.
"""

from __future__ import annotations

import argparse
import json
import logging
import time
from pathlib import Path

from sv_gateway.config import Config, carregar
from sv_gateway.contrato import agora_iso, montar_amostra, montar_lotes
from sv_gateway.envio import DestinoPasta, DestinoSupabase, Fila, esvaziar
from sv_gateway.sunspec import ERROS_DE_LEITURA, Unidade, descobrir, ler

REDESCOBRIR_S = 24 * 3600

log = logging.getLogger("sv_gateway")


def descobrir_todas(cfg: Config) -> list[Unidade]:
    unidades = [u for fonte in cfg.fontes for u in descobrir(fonte)]
    if not unidades:
        log.warning("nenhuma unidade SunSpec encontrada nas fontes configuradas")
    return unidades


def ler_amostras(unidades: list[Unidade]) -> tuple[list[dict], int]:
    """As amostras de todas as unidades; devolve também quantas unidades falharam."""
    amostras, falhas = [], 0
    for u in unidades:
        try:
            equipamentos = ler(u)
        except ERROS_DE_LEITURA as erro:
            falhas += 1
            log.warning("%s unidade %s: falha de leitura (%s)", u.fonte.endereco, u.unidade, erro)
            continue
        lido_em = agora_iso()
        for equipamento in equipamentos:
            amostra = montar_amostra(lido_em, u.fonte.endereco, u.unidade, u.base, equipamento)
            if amostra:
                amostras.append(amostra)
    return amostras, falhas


def ate_o_proximo(intervalo_s: int, agora: float | None = None) -> float:
    """Segundos até a próxima marca do relógio (:00, :05, :10... com 300 s)."""
    agora = time.time() if agora is None else agora
    return intervalo_s - agora % intervalo_s


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--config", type=Path, default=Path("gateway.toml"))
    ap.add_argument("--uma-vez", action="store_true", help="um ciclo só")
    ap.add_argument("--imprimir", action="store_true", help="mostra cada lote na saída padrão")
    args = ap.parse_args(argv)

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    cfg = carregar(args.config)
    fila = Fila(cfg.fila)
    destino = DestinoSupabase(**cfg.supabase) if cfg.supabase else DestinoPasta(cfg.saida)
    log.info("gateway %s: destino %s, ciclo de %s s", cfg.gateway_id, destino.descricao(), cfg.intervalo_s)

    unidades, descoberto_em = descobrir_todas(cfg), time.time()
    while True:
        if not unidades or time.time() - descoberto_em > REDESCOBRIR_S:
            unidades, descoberto_em = descobrir_todas(cfg), time.time()

        amostras, falhas = ler_amostras(unidades)
        if unidades and falhas == len(unidades):
            unidades = []                     # nenhuma respondeu: o mapa pode ter mudado, redescobre no próximo ciclo
        for lote in montar_lotes(cfg.gateway_id, amostras):
            fila.guardar(lote)
            if args.imprimir:
                print(json.dumps(lote, ensure_ascii=False, indent=2), flush=True)
        enviados, recusados = esvaziar(fila, destino)
        log.info("%s amostras lidas; %s lotes enviados, %s recusados, %s na fila",
                 len(amostras), enviados, recusados, len(fila.pendentes()))

        if args.uma_vez:
            return 0
        time.sleep(ate_o_proximo(cfg.intervalo_s))


if __name__ == "__main__":
    raise SystemExit(main())
