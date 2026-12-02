r"""Sobe um DTU simulado em Modbus TCP.

    python -m simulador                                  # 2 microinversores de 4 portas na porta 5020
    python -m simulador --micros 3 --acelerar 60         # o relógio simulado anda 1 min por segundo
    python -m simulador --modo cadeia --sem-160          # todos na unidade 1, sem o dado por porta

A porta 4 do primeiro microinversor tem 30 % de sombra, para a diferença entre módulos aparecer.
"""

from __future__ import annotations

import argparse
import logging
import signal
import threading

from simulador.dtu import Dtu, Microinversor, Porta
from simulador.modbus_tcp import ServidorModbus


def criar_dtu(micros: int, modo: str, com_160: bool, acelerar: float, wh_inicial: float = 0.0) -> Dtu:
    lista = []
    for i in range(micros):
        portas = [Porta(wh=wh_inicial) for _ in range(4)]
        if i == 0:
            portas[3].fator = 0.7
        lista.append(Microinversor(sn=f"11618{i + 1:07d}", portas=portas, wh_ac=wh_inicial * 4 * 0.965))
    return Dtu(lista, modo=modo, com_160=com_160, acelerar=acelerar)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--porta", type=int, default=5020, help="porta TCP (a 502 real exige administrador)")
    ap.add_argument("--micros", type=int, default=2)
    ap.add_argument("--modo", choices=["unidades", "cadeia"], default="unidades")
    ap.add_argument("--sem-160", action="store_true", help="não expõe o modelo 160 (só o microinversor inteiro)")
    ap.add_argument("--acelerar", type=float, default=1.0, help="quantas vezes o relógio simulado anda mais rápido")
    ap.add_argument("--wh-inicial", type=float, default=0.0,
                    help="energia inicial dos acumuladores; perto de 4294967295 mostra a virada do acc32")
    args = ap.parse_args(argv)

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    dtu = criar_dtu(args.micros, args.modo, not args.sem_160, args.acelerar, args.wh_inicial)
    servidor = ServidorModbus((args.host, args.porta), dtu.mapas).iniciar()
    unidades = "1" if args.modo == "cadeia" else f"1 a {args.micros}"
    logging.info("DTU simulado em %s:%s (unidades %s, base 40000, modelo 160 %s)", args.host, servidor.porta,
                 unidades, "não" if args.sem_160 else "sim")

    parar = threading.Event()
    signal.signal(signal.SIGINT, lambda *_: parar.set())
    while not parar.wait(0.5):      # com timeout: no Windows o Ctrl+C não interrompe uma espera sem fim
        pass
    servidor.parar()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
