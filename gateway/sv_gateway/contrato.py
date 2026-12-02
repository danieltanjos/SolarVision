"""Montagem do lote no contrato v1 (docs/INTEGRACAO-LEITURAS.md, seção 6; docs/contrato/leituras-v1.schema.json).

    amostra = montar_amostra(lido_em, unidade.fonte.endereco, unidade.unidade, unidade.base, equipamento)
    lotes = montar_lotes("casa-telhado-norte", amostras)

Os pontos vão com o nome exato da especificação SunSpec e o valor bruto (sem aplicar o fator de escala); o
"não implementado" vai como null. O ID e o L de cada modelo e o Pad não vão: a chave do modelo já é o ID, e o L é
do mapa, não do dado.
"""

from __future__ import annotations

import logging
from datetime import datetime, timezone

from sv_gateway import SOFTWARE

VERSAO_CONTRATO = "1.0"
INVERSORES = {101, 102, 103, 111, 112, 113}
MAX_AMOSTRAS = 500
FORA_DO_CONTRATO = {"ID", "L", "Pad", "mid", "error", "model_id"}   # cabeçalho, alinhamento e campos do pysunspec2

log = logging.getLogger(__name__)


def agora_iso() -> str:
    """Instante atual em UTC, ISO 8601 com o Z (o contrato exige fuso)."""
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def pontos(modelo: dict) -> dict:
    """Os pontos de um modelo como o contrato pede: sem o cabeçalho; os grupos repetidos (module do 160) ficam
    como lista, e o ID de cada porta fica, porque é dado (Input ID), não cabeçalho."""
    saida = {}
    for nome, valor in modelo.items():
        if nome in FORA_DO_CONTRATO:
            continue
        if isinstance(valor, list):
            valor = [{k: v for k, v in grupo.items() if k != "Pad"} for grupo in valor]
        saida[nome] = valor
    return saida


def montar_amostra(lido_em: str, endereco: str, unidade: int, base: int, equipamento: dict[int, dict]) -> dict | None:
    """Uma amostra do contrato, ou None se o equipamento não tem o que o contrato exige (modelo 1 com SN e um
    modelo de inversor)."""
    sn = (equipamento.get(1) or {}).get("SN")
    if not sn:
        log.warning("%s unidade %s: equipamento sem número de série (modelo 1); amostra descartada", endereco, unidade)
        return None
    if not INVERSORES & equipamento.keys():
        log.warning("%s unidade %s (SN %s): sem modelo de inversor (101 a 103, 111 a 113); amostra descartada",
                    endereco, unidade, sn)
        return None
    return {
        "lido_em": lido_em,
        "fonte": {"endereco": endereco, "unidade": unidade, "base": base},
        "modelos": {str(mid): pontos(dados) for mid, dados in sorted(equipamento.items())},
    }


def montar_lotes(gateway_id: str, amostras: list[dict]) -> list[dict]:
    """As amostras em lotes de até MAX_AMOSTRAS."""
    return [
        {"versao": VERSAO_CONTRATO, "gateway": {"id": gateway_id, "software": SOFTWARE},
         "amostras": amostras[i:i + MAX_AMOSTRAS]}
        for i in range(0, len(amostras), MAX_AMOSTRAS)
    ]
