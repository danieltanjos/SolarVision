"""Servidor Modbus TCP mínimo: só a função 3 (Read Holding Registers), que é tudo o que um leitor SunSpec usa.

    servidor = ServidorModbus(("127.0.0.1", 5020), mapas)   # mapas(unidade) -> {endereço: registrador} ou None
    servidor.iniciar()                                       # numa thread; servidor.parar() encerra

Quadro Modbus TCP: cabeçalho MBAP (transação 2 bytes, protocolo 2 bytes = 0, tamanho 2 bytes, unidade 1 byte)
seguido do PDU (função 1 byte, endereço 2 bytes, quantidade 2 bytes). Tudo big-endian.
"""

from __future__ import annotations

import socketserver
import struct
import threading
from typing import Callable

LER_REGISTRADORES = 0x03
MAX_REGISTRADORES = 125            # limite da função 3 na especificação Modbus

FUNCAO_ILEGAL = 0x01
ENDERECO_ILEGAL = 0x02
VALOR_ILEGAL = 0x03
ALVO_NAO_RESPONDE = 0x0B           # "gateway target device failed to respond": unidade inexistente atrás do gateway

Mapas = Callable[[int], "dict[int, int] | None"]


def _excecao(funcao: int, codigo: int) -> bytes:
    return struct.pack(">BB", funcao | 0x80, codigo)


def responder(pdu: bytes, registradores: dict[int, int] | None) -> bytes:
    """O PDU de resposta para um PDU de pedido, dado o mapa da unidade (None = unidade inexistente)."""
    funcao = pdu[0]
    if registradores is None:
        return _excecao(funcao, ALVO_NAO_RESPONDE)
    if funcao != LER_REGISTRADORES or len(pdu) != 5:
        return _excecao(funcao, FUNCAO_ILEGAL)
    inicio, quantidade = struct.unpack(">HH", pdu[1:5])
    if not 1 <= quantidade <= MAX_REGISTRADORES:
        return _excecao(funcao, VALOR_ILEGAL)
    enderecos = range(inicio, inicio + quantidade)
    if any(e not in registradores for e in enderecos):
        return _excecao(funcao, ENDERECO_ILEGAL)
    dados = b"".join(struct.pack(">H", registradores[e]) for e in enderecos)
    return struct.pack(">BB", funcao, len(dados)) + dados


def _ler_exato(sock, n: int) -> bytes | None:
    partes = b""
    while len(partes) < n:
        bloco = sock.recv(n - len(partes))
        if not bloco:
            return None
        partes += bloco
    return partes


class _Conexao(socketserver.BaseRequestHandler):
    def handle(self):
        while True:
            mbap = _ler_exato(self.request, 7)
            if mbap is None:
                return
            transacao, protocolo, tamanho, unidade = struct.unpack(">HHHB", mbap)
            pdu = _ler_exato(self.request, tamanho - 1)
            if pdu is None or protocolo != 0:
                return
            resposta = responder(pdu, self.server.mapas(unidade))
            self.request.sendall(struct.pack(">HHHB", transacao, 0, len(resposta) + 1, unidade) + resposta)


class ServidorModbus(socketserver.ThreadingTCPServer):
    allow_reuse_address = True
    daemon_threads = True

    def __init__(self, endereco: tuple[str, int], mapas: Mapas):
        super().__init__(endereco, _Conexao)
        self.mapas = mapas
        self._thread: threading.Thread | None = None

    @property
    def porta(self) -> int:
        return self.server_address[1]

    def iniciar(self) -> "ServidorModbus":
        self._thread = threading.Thread(target=self.serve_forever, daemon=True)
        self._thread.start()
        return self

    def parar(self) -> None:
        self.shutdown()
        self.server_close()
