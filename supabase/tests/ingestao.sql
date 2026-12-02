-- Teste da ingestão de leituras SunSpec (migrations 20261202120000 a 20261202120200) num Postgres do Supabase local.
-- Uso: psql -v ON_ERROR_STOP=1 -f supabase/tests/ingestao.sql   (roda numa transação e desfaz tudo no fim)
-- Cenário: um microinversor de 4 portas (SN 116180000001) lido a cada 5 min a partir de T (meio-dia de 2 dias atrás).
-- A cada 5 min as portas somam [40, 40, 40, 28] Wh (DC) e o microinversor 142 Wh (AC): eficiência 142 ÷ 148.
\set ON_ERROR_STOP 1
\set QUIET 1
begin;

create function pg_temp.t(minutos integer) returns timestamptz language sql stable as $$
    select date_trunc('day', now()) - interval '2 days' + interval '15 hours' + make_interval(mins => minutos);
$$;

-- Os valores do equipamento no passo i (5 min cada). A porta 2 reinicia no passo 4 (volta para 50).
create function pg_temp.amostra(passo integer, lido_em timestamptz default null) returns jsonb language sql stable as $$
    select jsonb_build_object(
        'lido_em', to_char(coalesce(lido_em, pg_temp.t(passo * 5)) at time zone 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS"Z"'),
        'fonte', jsonb_build_object('endereco', '127.0.0.1:5020', 'unidade', 1, 'base', 40000),
        'modelos', jsonb_build_object(
            '1', jsonb_build_object('Mn', 'Hoymiles', 'Md', 'HMS-2000-4T', 'Vr', 'V01', 'SN', '116180000001'),
            '101', jsonb_build_object('W', 1450, 'W_SF', 0, 'WH', 5000000 + passo * 142, 'WH_SF', 0, 'St', 4, 'Evt1', 0),
            '160', jsonb_build_object('DCA_SF', -2, 'DCV_SF', -1, 'DCW_SF', 0, 'DCWH_SF', 0, 'Evt', 0, 'N', 4, 'TmsPer', null,
                'module', jsonb_build_array(
                    jsonb_build_object('ID', 1, 'IDStr', 'PV1', 'DCWH', (4294967200 + passo * 40) % 4294967296, 'DCW', 480, 'Tms', passo, 'DCSt', 4, 'DCEvt', 0),
                    jsonb_build_object('ID', 2, 'IDStr', 'PV2', 'DCWH', case when passo < 4 then 1000000 + passo * 40 else 50 + (passo - 4) * 40 end,
                                       'DCW', 480, 'Tms', passo, 'DCSt', 4, 'DCEvt', 0),
                    jsonb_build_object('ID', 3, 'IDStr', 'PV3', 'DCWH', 2000000 + passo * 40, 'DCW', 480, 'Tms', passo, 'DCSt', 4, 'DCEvt', 0),
                    jsonb_build_object('ID', 4, 'IDStr', 'PV4', 'DCWH', 3000000 + passo * 28, 'DCW', 336, 'Tms', passo, 'DCSt', 4, 'DCEvt', 0)))));
$$;

create function pg_temp.lote(amostras jsonb, gateway text default 'telhado-teste') returns jsonb language sql as $$
    select jsonb_build_object('versao', '1.0',
                              'gateway', jsonb_build_object('id', gateway, 'software', 'sv-gateway-sunspec@0.1.0'),
                              'amostras', amostras);
$$;

-- O POST do gateway: o token vai no cabeçalho, como o PostgREST entrega a função.
create function pg_temp.enviar(lote jsonb, token text default current_setting('teste.token')) returns jsonb language plpgsql as $$
begin
    perform set_config('request.headers', jsonb_build_object('x-sv-token', token)::text, true);
    return public.ingerir_leituras(lote);
end;
$$;

-- O usuário logado, como o PostgREST passa o JWT (as duas formas que o auth.uid() já leu).
create function pg_temp.como(usuario uuid) returns void language sql as $$
    select set_config('request.jwt.claims', jsonb_build_object('sub', usuario, 'role', 'authenticated')::text, true),
           set_config('request.jwt.claim.sub', usuario::text, true);
$$;

-- Energia total medida das portas (Wh) e por porta.
create function pg_temp.energia(a_porta text default null) returns double precision language sql as $$
    select coalesce(sum(lm.energia_wh), 0) from public.leituras_medidas lm join public.canais k on k.id = lm.canal_id
     where k.sn = '116180000001' and (a_porta is null or k.porta = a_porta);
$$;

-- Dono, outro usuário, o grupo com 4 placas de 500 Wp (uma por porta) e o clima das horas de T-1h a T+3h.
insert into auth.users (id, email, raw_user_meta_data) values
    ('00000000-0000-0000-0000-00000000d0e0', 'dono@teste.local', '{"nome": "Dono"}'),
    ('00000000-0000-0000-0000-0000000a0e0b', 'outro@teste.local', '{"nome": "Outro"}');
insert into public.grupos_solares (id, nome, dono_id, latitude, longitude) values
    (900001, 'Telhado teste', '00000000-0000-0000-0000-00000000d0e0', -27.6, -48.5),
    (900002, 'Outro telhado do dono', '00000000-0000-0000-0000-00000000d0e0', -27.6, -48.5);
insert into public.placas (id, grupo_id, modelo, potencia_wp, inclinacao, azimute, clima_historico_em, clima_atualizado_em)
select 900000 + i, case when i = 5 then 900002 else 900001 end, 'Módulo ' || i, 500, 20, 0, now(), now()
  from generate_series(1, 5) i;
insert into public.clima_horario (placa_id, data_hora, irradiancia, temperatura)
select 900000 + i, pg_temp.t(h * 60), (array[700, 800, 600, 300, 100])[h + 2], 25
  from generate_series(1, 5) i, generate_series(-1, 3) h;

do $$
begin
    assert has_function_privilege('anon', 'public.ingerir_leituras(jsonb)', 'execute'), 'o gateway (anon) chama a ingestão';
    assert not has_function_privilege('anon', 'public.criar_gateway(bigint, text)', 'execute'), 'anon não cria gateway';
    assert not has_function_privilege('authenticated', 'public.recalcular_leituras(bigint, text, timestamptz, timestamptz)', 'execute'),
        'recalcular é interno';
    assert not has_table_privilege('anon', 'public.gateways', 'select'), 'anon não lê gateways';
    assert not has_column_privilege('authenticated', 'public.gateways', 'token_hash', 'select'), 'ninguém lê o hash do token';
    raise notice 'ok: permissões';
end $$;

-- O dono cria o gateway e recebe o token uma vez só.
select pg_temp.como('00000000-0000-0000-0000-00000000d0e0') \g /dev/null
select set_config('teste.token', public.criar_gateway(900001, ' Telhado-Teste '), true) \g /dev/null

do $$
begin
    assert current_setting('teste.token') ~ '^svg_[0-9a-f]{64}$', 'formato do token';
    assert (select nome from public.gateways where grupo_id = 900001) = 'telhado-teste', 'nome normalizado';
    perform pg_temp.como('00000000-0000-0000-0000-0000000a0e0b');
    begin
        perform public.criar_gateway(900001, 'intruso');
        raise exception 'outro usuário criou gateway no grupo alheio';
    exception when insufficient_privilege then null;
    end;
    perform pg_temp.como('00000000-0000-0000-0000-00000000d0e0');
    raise notice 'ok: criar_gateway';
end $$;

-- Erros do lote inteiro: nada é gravado.
do $$
begin
    begin
        perform pg_temp.enviar(pg_temp.lote(jsonb_build_array(pg_temp.amostra(0))), null);
        raise exception 'aceitou sem token';
    exception when insufficient_privilege then null;
    end;
    begin
        perform pg_temp.enviar(pg_temp.lote(jsonb_build_array(pg_temp.amostra(0))), 'svg_' || repeat('0', 64));
        raise exception 'aceitou token desconhecido';
    exception when insufficient_privilege then null;
    end;
    begin
        perform pg_temp.enviar(pg_temp.lote(jsonb_build_array(pg_temp.amostra(0))) || '{"versao": "2.0"}');
        raise exception 'aceitou a versão 2.0';
    exception when invalid_parameter_value then null;
    end;
    begin
        perform pg_temp.enviar(pg_temp.lote(jsonb_build_array(pg_temp.amostra(0)), 'outro-gateway'));
        raise exception 'aceitou gateway.id de outro gateway';
    exception when invalid_parameter_value then null;
    end;
    begin
        perform pg_temp.enviar(pg_temp.lote('[]'));
        raise exception 'aceitou lote vazio';
    exception when invalid_parameter_value then null;
    end;
    assert (select count(*) from public.amostras_sunspec) = 0, 'nada gravado';
    raise notice 'ok: erros do lote';
end $$;

-- Lote 1: passos 0, 1, 2 (repetido: o DTU não renovou, mesma assinatura do 1) e 3 (porta 1 vira o acc32),
-- misturados com 5 amostras recusadas.
do $$
declare
    r jsonb;
    ef double precision := 142.0 / 148;
begin
    r := pg_temp.enviar(pg_temp.lote(jsonb_build_array(
        pg_temp.amostra(0),
        pg_temp.amostra(0, now() + interval '1 hour'),                                -- 1 NO_FUTURO
        pg_temp.amostra(1),
        jsonb_set(pg_temp.amostra(1), '{lido_em}', to_jsonb(to_char(pg_temp.t(10) at time zone 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS"Z"'))),
        pg_temp.amostra(0, now() - interval '31 days'),                               -- 4 MUITO_ANTIGA
        pg_temp.amostra(3),
        jsonb_set(pg_temp.amostra(3), '{modelos,1,SN}', 'null'),                      -- 6 SEM_SN
        pg_temp.amostra(3) #- '{modelos,101}',                                        -- 7 SEM_INVERSOR
        jsonb_set(pg_temp.amostra(3), '{lido_em}', '"2026-12-01 10:00"')              -- 8 FORA_DO_CONTRATO (sem fuso)
    )));
    assert (r ->> 'aceitas')::int = 3 and (r ->> 'repetidas')::int = 1, 'aceitas/repetidas: ' || r::text;
    assert r -> 'rejeitadas' = '[{"indice": 1, "motivo": "NO_FUTURO"}, {"indice": 4, "motivo": "MUITO_ANTIGA"},
        {"indice": 6, "motivo": "SEM_SN"}, {"indice": 7, "motivo": "SEM_INVERSOR"},
        {"indice": 8, "motivo": "FORA_DO_CONTRATO"}]'::jsonb, 'rejeitadas: ' || r::text;
    assert r -> 'canais_sem_placa' = '["116180000001:1", "116180000001:2", "116180000001:3", "116180000001:4"]', 'canais: ' || r::text;
    -- Intervalos [0, 5] e [5, 15] min (o repetido não divide o intervalo); AC = DC × 142/148.
    assert (select count(*) from public.leituras_medidas lm join public.canais k on k.id = lm.canal_id where k.porta = '1') = 2,
        'dois intervalos por porta';
    assert abs(pg_temp.energia('1') - 120 * ef) < 1e-9, 'porta 1 com a virada do acc32: ' || pg_temp.energia('1');
    assert abs(pg_temp.energia() - 3 * 142) < 1e-9, 'soma das portas = ΔWH do microinversor: ' || pg_temp.energia();
    assert (select ultima_amostra from public.gateways where grupo_id = 900001) = pg_temp.t(15), 'ultima_amostra';
    raise notice 'ok: lote 1 (repetida, virada do acc32, eficiência, recusas)';
end $$;

-- Reenvio do mesmo lote (a fila do gateway reenvia se a resposta se perdeu): nada muda.
do $$
declare
    r jsonb;
begin
    r := pg_temp.enviar(pg_temp.lote(jsonb_build_array(pg_temp.amostra(0), pg_temp.amostra(1), pg_temp.amostra(3))));
    assert (r ->> 'aceitas')::int = 0 and (r ->> 'repetidas')::int = 3, 'reenvio: ' || r::text;
    assert abs(pg_temp.energia() - 3 * 142) < 1e-9, 'reenvio não duplica energia';
    raise notice 'ok: reenvio';
end $$;

-- O dono liga cada porta à sua placa (RLS: só update de placa_id); o outro usuário não vê nem liga.
set local role authenticated;
update public.canais set placa_id = 900000 + porta::int where sn = '116180000001';
select pg_temp.como('00000000-0000-0000-0000-0000000a0e0b') \g /dev/null
do $$
declare
    n integer;
begin
    assert (select count(*) from public.gateways) = 0 and (select count(*) from public.canais) = 0
       and (select count(*) from public.leituras_medidas) = 0, 'outro usuário não vê nada';
    update public.canais set placa_id = null;
    get diagnostics n = row_count;
    assert n = 0, 'outro usuário não desliga canais';
    raise notice 'ok: RLS';
end $$;
select pg_temp.como('00000000-0000-0000-0000-00000000d0e0') \g /dev/null
do $$
begin
    assert (select count(*) from public.canais where placa_id is not null) = 4, 'dono ligou as 4 portas';
    begin
        update public.canais set placa_id = 900005 where porta = '1';
        raise exception 'ligou a placa de outro grupo';
    exception when check_violation then null;
    end;
    begin
        perform token_hash from public.gateways;
        raise exception 'leu o hash do token';
    exception when insufficient_privilege then null;
    end;
    raise notice 'ok: vínculo de canais';
end $$;
reset role;

-- Lote 2: passo 4 (porta 2 reiniciou: 50 Wh) e 5. O intervalo da porta 2 que pega o reinício fica sem medição.
do $$
declare
    r jsonb;
begin
    r := pg_temp.enviar(pg_temp.lote(jsonb_build_array(pg_temp.amostra(4), pg_temp.amostra(5))));
    assert (r ->> 'aceitas')::int = 2 and r -> 'canais_sem_placa' = '[]', 'lote 2: ' || r::text;
    assert not exists (select 1 from public.leituras_medidas lm join public.canais k on k.id = lm.canal_id
                        where k.porta = '2' and lm.inicio = pg_temp.t(15)), 'reinício sem medição';
    assert abs(pg_temp.energia('2') - (120 * 142.0 / 148 + 40 * 142.0 / 148)) < 1e-9, 'porta 2 recomeça a contar: ' || pg_temp.energia('2');
    -- No intervalo do reinício o ΣΔDCWH é absurdo e a eficiência cai no padrão 0,96 para as outras portas.
    assert abs((select lm.energia_wh from public.leituras_medidas lm join public.canais k on k.id = lm.canal_id
                 where k.porta = '1' and lm.inicio = pg_temp.t(15)) - 40 * 0.96) < 1e-9, 'eficiência padrão';
    raise notice 'ok: reinício';
end $$;

-- Atraso: os passos 7 e 8 chegam antes do 6. Quando o 6 chega, o intervalo [25, 35] vira [25, 30] + [30, 35].
do $$
declare
    antes double precision;
begin
    perform pg_temp.enviar(pg_temp.lote(jsonb_build_array(pg_temp.amostra(7), pg_temp.amostra(8))));
    antes := pg_temp.energia();
    assert exists (select 1 from public.leituras_medidas lm join public.canais k on k.id = lm.canal_id
                    where k.porta = '3' and lm.inicio = pg_temp.t(25) and lm.fim = pg_temp.t(35)), 'buraco de 10 min';
    perform pg_temp.enviar(pg_temp.lote(jsonb_build_array(pg_temp.amostra(6))));
    assert (select array_agg(lm.inicio order by lm.inicio) from public.leituras_medidas lm join public.canais k on k.id = lm.canal_id
             where k.porta = '3' and lm.inicio >= pg_temp.t(25)) = array[pg_temp.t(25), pg_temp.t(30), pg_temp.t(35)], 'atraso encaixado';
    assert abs(pg_temp.energia() - antes) < 1e-9, 'a energia total não muda com a amostra atrasada';
    raise notice 'ok: amostra atrasada';
end $$;

-- Intervalo longo: o gateway ficou sem enviar do passo 8 (T+40) ao 44 (T+3h40). A energia vai para as horas na
-- proporção do estimado físico de cada hora (irradiância 800, 600, 300 e 100 W/m²), não do tempo.
do $$
declare
    pecas double precision[];
    pesos double precision[];
begin
    perform pg_temp.enviar(pg_temp.lote(jsonb_build_array(pg_temp.amostra(44))));
    select array_agg(lm.energia_wh order by lm.inicio) into pecas
      from public.leituras_medidas lm join public.canais k on k.id = lm.canal_id
     where k.porta = '1' and lm.inicio >= pg_temp.t(40);
    select array_agg(public.potencia_estimada(500, -0.40, c.irradiancia, c.temperatura) * s order by c.data_hora) into pesos
      from public.clima_horario c
      join (values (0, 1200.0), (60, 3600.0), (120, 3600.0), (180, 2400.0)) v(m, s) on c.data_hora = pg_temp.t(v.m)
     where c.placa_id = 900001;
    assert cardinality(pecas) = 4, 'quatro horas: ' || pecas::text;
    assert abs(pecas[2] / pecas[4] - pesos[2] / pesos[4]) < 1e-9, 'proporção do estimado';
    assert abs((select sum(x) from unnest(pecas) x) - 36 * 40 * 142.0 / 148) < 1e-6, 'energia do intervalo inteira';
    raise notice 'ok: intervalo longo pelo estimado';
end $$;

-- geracao_horaria: hora T medida (porta 1 coberta inteira; porta 2 com 5 min sem medição completados pelo simulado),
-- hora anterior sem leitura continua simulada.
do $$
declare
    g record;
    medido double precision;
begin
    select * into g from public.geracao_horaria where placa_id = 900001 and data_hora = pg_temp.t(0);
    select sum(lm.energia_wh) into medido from public.leituras_medidas lm join public.canais k on k.id = lm.canal_id
     where k.porta = '1' and lm.inicio >= pg_temp.t(0) and lm.inicio < pg_temp.t(60);
    assert g.real_medido and abs(g.real_wh - medido) < 1e-9, 'porta 1: real = medido';

    select * into g from public.geracao_horaria where placa_id = 900002 and data_hora = pg_temp.t(0);
    select sum(lm.energia_wh) into medido from public.leituras_medidas lm join public.canais k on k.id = lm.canal_id
     where k.porta = '2' and lm.inicio >= pg_temp.t(0) and lm.inicio < pg_temp.t(60);
    assert g.real_medido and abs(g.real_wh - (medido + 5.0 / 60 * g.estimada_wh * (1 - public.perda_sujeira_em(900002, pg_temp.t(0))))) < 1e-6,
        'porta 2: medido + 5 min simulados';

    select * into g from public.geracao_horaria where placa_id = 900001 and data_hora = pg_temp.t(-60);
    assert not g.real_medido and g.real_wh is not null, 'hora sem leitura: simulado';
    raise notice 'ok: geracao_horaria';
end $$;

-- Novo token: o antigo para de valer na hora; os dados ficam.
do $$
declare
    antigo text := current_setting('teste.token');
    novo text := public.novo_token_gateway((select id from public.gateways where grupo_id = 900001));
begin
    begin
        perform pg_temp.enviar(pg_temp.lote(jsonb_build_array(pg_temp.amostra(45))), antigo);
        raise exception 'token antigo ainda vale';
    exception when insufficient_privilege then null;
    end;
    assert (pg_temp.enviar(pg_temp.lote(jsonb_build_array(pg_temp.amostra(45))), novo) ->> 'aceitas')::int = 1, 'token novo';
    raise notice 'ok: novo token';
end $$;

-- Sem o modelo 160: um canal 'ac' com a energia do microinversor (WH).
do $$
declare
    r jsonb;
begin
    perform set_config('teste.token', public.criar_gateway(900002, 'garagem'), true);
    r := pg_temp.enviar(pg_temp.lote(jsonb_build_array(
        jsonb_set(pg_temp.amostra(0) #- '{modelos,160}', '{modelos,1,SN}', '"116180000009"'),
        jsonb_set(pg_temp.amostra(1) #- '{modelos,160}', '{modelos,1,SN}', '"116180000009"')), 'garagem'));
    assert r -> 'canais_sem_placa' = '["116180000009:ac"]', 'canal ac: ' || r::text;
    assert (select sum(lm.energia_wh) from public.leituras_medidas lm join public.canais k on k.id = lm.canal_id
             where k.sn = '116180000009') = 142, 'energia AC pelo WH';
    raise notice 'ok: canal ac';
end $$;

rollback;
\echo 'ingestao.sql: todos os testes passaram'
