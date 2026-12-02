"""Um DTU simulado: microinversores de várias portas expostos em SunSpec Modbus (modelos 1, 101 e 160).

O mapa é codificado pelo próprio pysunspec2 (biblioteca da SunSpec Alliance) a partir das definições oficiais dos
modelos, então o layout, os tipos e o "não implementado" de cada ponto são os da especificação. Os pontos que um
microinversor não mede (fase B e C, VA, VAr, FP...) ficam sem valor e saem como "não implementado".

Como um DTU de verdade:
- os valores só mudam a cada `renovar_s` segundos (o DTU-Pro-C amostra a cada 5 min); ler mais rápido repete;
- os acumuladores (WH do 101, DCWH de cada porta do 160) crescem com a energia e dão a volta em 2^32;
- a geração segue uma curva de sol simples (6 h às 18 h, horário de Brasília), e cada porta tem um fator (sombra).

Modos de endereçamento:
- "unidades": cada microinversor numa unidade Modbus (1, 2, 3...), cada uma com o seu mapa;
- "cadeia": todos na unidade 1, um após o outro no mesmo mapa (cada modelo 1 abre um equipamento).
"""

from __future__ import annotations

import math
import struct
import threading
import time
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone

from sunspec2 import device

BASE = 40000
SUNS = (0x5375, 0x6E53)          # "SunS"
FIM = (0xFFFF, 0x0000)           # modelo de fim da cadeia
ACC32 = 2 ** 32
BRASILIA = timezone(timedelta(hours=-3))
TENSAO_MPPT = 34.0               # V por porta gerando (módulo de 60/66 células perto do ponto de máxima potência)


def irradiancia(t: float) -> float:
    """W/m² no plano: meia senoide das 6 h às 18 h no horário de Brasília (céu limpo, sem nuvem)."""
    agora = datetime.fromtimestamp(t, BRASILIA)
    hora = agora.hour + agora.minute / 60 + agora.second / 3600
    return 1000.0 * math.sin(math.pi * (hora - 6) / 12) if 6 < hora < 18 else 0.0


def _acc32(wh: float) -> int:
    """Valor bruto do acumulador: dá a volta em 2^32; o 0 é reservado para "não implementado"."""
    return int(wh) % ACC32 or 1


@dataclass
class Porta:
    wp: float = 500.0
    fator: float = 1.0           # 1 = sem perda; 0,7 = sombra ou sujeira de 30 %
    wh: float = 0.0              # energia DC acumulada

    def potencia(self, g: float) -> float:
        return min(self.wp, self.wp * g / 1000.0 * 0.92 * self.fator)


@dataclass
class Microinversor:
    sn: str
    portas: list[Porta] = field(default_factory=lambda: [Porta() for _ in range(4)])
    fabricante: str = "Hoymiles"
    modelo: str = "HMS-2000-4T"
    versao: str = "V01.00.12"
    eficiencia: float = 0.965
    wh_ac: float = 0.0

    def avancar(self, t0: float, t1: float) -> None:
        """Soma a energia de [t0, t1] pela irradiância do meio do intervalo."""
        horas = (t1 - t0) / 3600
        g = irradiancia((t0 + t1) / 2)
        dc = 0.0
        for p in self.portas:
            e = p.potencia(g) * horas
            p.wh += e
            dc += e
        self.wh_ac += dc * self.eficiencia

    def modelos(self, t: float, com_160: bool = True) -> list[bytes]:
        """Os modelos SunSpec do microinversor no instante t, já codificados (ID, L e pontos)."""
        g = irradiancia(t)
        dc = [p.potencia(g) for p in self.portas]
        w = sum(dc) * self.eficiencia
        estado = 4 if w > 0 else 2                       # MPPT ou SLEEPING
        temperatura = 25 + g / 1000 * 20

        comum = device.Model(model_id=1)
        for nome, valor in (("Mn", self.fabricante), ("Md", self.modelo), ("Vr", self.versao), ("SN", self.sn)):
            comum.points[nome].value = valor

        inversor = device.Model(model_id=101)
        corrente = round(w / 220.0 * 100)
        for nome, valor in (("A", corrente), ("AphA", corrente), ("A_SF", -2), ("PhVphA", 2200), ("V_SF", -1),
                            ("W", round(w)), ("W_SF", 0), ("Hz", 6000), ("Hz_SF", -2),
                            ("WH", _acc32(self.wh_ac)), ("WH_SF", 0), ("TmpCab", round(temperatura * 10)),
                            ("Tmp_SF", -1), ("St", estado), ("Evt1", 0), ("Evt2", 0)):
            inversor.points[nome].value = valor
        blocos = [comum.get_mb(), inversor.get_mb()]

        if com_160:
            mppt = device.Model(model_id=160, model_len=8 + 20 * len(self.portas))
            for nome, valor in (("DCA_SF", -2), ("DCV_SF", -1), ("DCW_SF", 0), ("DCWH_SF", 0), ("Evt", 0),
                                ("N", len(self.portas))):
                mppt.points[nome].value = valor
            for i, (porta, p_dc) in enumerate(zip(self.portas, dc)):
                v = TENSAO_MPPT if p_dc > 0 else 0.0
                for nome, valor in (("ID", i + 1), ("IDStr", f"PV{i + 1}"), ("DCA", round(p_dc / v * 100) if v else 0),
                                    ("DCV", round(v * 10)), ("DCW", round(p_dc)), ("DCWH", _acc32(porta.wh)),
                                    ("Tms", int(t) % ACC32), ("Tmp", round(temperatura)),
                                    ("DCSt", 4 if p_dc > 0 else 2), ("DCEvt", 0)):
                    mppt.groups["module"][i].points[nome].value = valor
            blocos.append(mppt.get_mb())
        return blocos


def _registradores(blocos: list[bytes], base: int = BASE) -> dict[int, int]:
    """O mapa: "SunS", os modelos em sequência e o modelo de fim."""
    palavras = list(SUNS)
    for bloco in blocos:
        palavras.extend(struct.unpack(f">{len(bloco) // 2}H", bloco))
    palavras.extend(FIM)
    return {base + i: p for i, p in enumerate(palavras)}


class Dtu:
    """Os microinversores atrás de um DTU, com relógio próprio (que pode andar mais rápido que o real)."""

    def __init__(self, micros: list[Microinversor], modo: str = "unidades", renovar_s: int = 300,
                 acelerar: float = 1.0, inicio: float | None = None, com_160: bool = True, relogio=time.time):
        if modo not in ("unidades", "cadeia"):
            raise ValueError("modo deve ser 'unidades' ou 'cadeia'")
        self.micros, self.modo, self.renovar_s, self.com_160 = micros, modo, renovar_s, com_160
        self._relogio, self._acelerar = relogio, acelerar
        self._real0 = relogio()
        self._sim0 = self._real0 if inicio is None else inicio
        self._ultimo = self._sim0 - self._sim0 % renovar_s     # última renovação, alinhada (:00, :05, :10...)
        self._trava = threading.Lock()
        self._mapas = self._montar()

    def agora(self) -> float:
        return self._sim0 + (self._relogio() - self._real0) * self._acelerar

    def _montar(self) -> dict[int, dict[int, int]]:
        blocos = [m.modelos(self._ultimo, self.com_160) for m in self.micros]
        if self.modo == "cadeia":
            return {1: _registradores([b for bs in blocos for b in bs])}
        return {i + 1: _registradores(bs) for i, bs in enumerate(blocos)}

    def _renovar(self) -> None:
        t = self.agora()
        mudou = False
        while self._ultimo + self.renovar_s <= t:
            proximo = self._ultimo + self.renovar_s
            for m in self.micros:
                m.avancar(self._ultimo, proximo)
            self._ultimo = proximo
            mudou = True
        if mudou:
            self._mapas = self._montar()

    def mapas(self, unidade: int) -> dict[int, int] | None:
        """O mapa de registradores da unidade (para o servidor Modbus), ou None se ela não existe."""
        with self._trava:
            self._renovar()
            return self._mapas.get(unidade)
