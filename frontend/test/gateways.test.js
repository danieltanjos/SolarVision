import { test } from 'node:test';
import assert from 'node:assert/strict';
import { NOME_GATEWAY, configGateway, estadoGateway, nomeGateway, ordenarCanais, rotuloCanal, textoEstado } from '../src/lib/gateways.js';

test('FE-GW: nome do gateway no padrão do contrato', () => {
  assert.equal(nomeGateway('  Telhado Norte '), 'telhado-norte');
  assert.equal(nomeGateway('Garagem (fundos) nº 2'), 'garagem-fundos-n-2');
  assert.equal(nomeGateway('Ação & Construção'), 'acao-construcao');
  assert.equal(nomeGateway('---'), '');
  assert.ok(NOME_GATEWAY.test(nomeGateway('x'.repeat(39) + ' y')));
  assert.ok(!NOME_GATEWAY.test('-comeca-com-hifen'));
});

test('FE-GW: estado pelo horário da última amostra', () => {
  const agora = Date.parse('2026-12-02T15:00:00Z');
  assert.deepEqual(estadoGateway({ ultimaAmostra: null }, agora), { texto: 'Aguardando o primeiro envio', ok: false, aguardando: true });
  assert.equal(estadoGateway({ ultimaAmostra: '2026-12-02T14:45:00Z' }, agora).ok, true);
  assert.equal(estadoGateway({ ultimaAmostra: '2026-12-02T14:35:00Z' }, agora).texto, 'Sem leitura há 25 min');
  assert.equal(estadoGateway({ ultimaAmostra: '2026-12-02T09:00:00Z' }, agora).texto, 'Sem leitura há 6 h');
  assert.equal(estadoGateway({ ultimaAmostra: '2026-11-28T15:00:00Z' }, agora).texto, 'Sem leitura há 4 dias');
});

test('FE-GW: estado SunSpec e rótulo do canal', () => {
  assert.equal(textoEstado(4), 'Gerando');
  assert.equal(textoEstado(7), 'Falha');
  assert.equal(textoEstado(null), '—');
  assert.equal(textoEstado(42), 'Estado 42');
  assert.equal(rotuloCanal({ sn: '116180000001', porta: '3', idStr: 'PV3' }), 'SN 116180000001 · PV3');
  assert.equal(rotuloCanal({ sn: '116180000001', porta: '3', idStr: null }), 'SN 116180000001 · porta 3');
  assert.equal(rotuloCanal({ sn: '116180000009', porta: 'ac' }), 'SN 116180000009 · microinversor inteiro');
});

test('FE-GW: canais por equipamento e porta numérica', () => {
  const canais = [
    { sn: 'B', porta: '1' }, { sn: 'A', porta: '10' }, { sn: 'A', porta: 'ac' }, { sn: 'A', porta: '2' }
  ];
  assert.deepEqual(ordenarCanais(canais).map((c) => `${c.sn}:${c.porta}`), ['A:2', 'A:10', 'A:ac', 'B:1']);
});

test('FE-GW: trecho do gateway.toml com o token', () => {
  const toml = configGateway({ nome: 'telhado-norte', url: 'https://x.supabase.co', apikey: 'sb_publishable_x', token: 'svg_abc' });
  assert.match(toml, /^\[gateway\]\nid = "telhado-norte"\n/);
  assert.match(toml, /\[solarvision\]\nurl = "https:\/\/x\.supabase\.co"\napikey = "sb_publishable_x"\ntoken = "svg_abc"$/);
});
