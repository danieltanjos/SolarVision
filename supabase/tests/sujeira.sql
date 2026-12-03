-- Teste da sujeira (migration 20261203120000): a perda é a sujeira além dos 2 % que o PR 0,82 já desconta, e o
-- "perdido com sujeira" das horas medidas é a sujeira do modelo, não estimado − medido.
-- Uso: psql -v ON_ERROR_STOP=1 -f supabase/tests/sujeira.sql   (roda numa transação e desfaz tudo no fim)
\set ON_ERROR_STOP 1
\set QUIET 1
begin;

-- Hora h (em horas) a partir do meio-dia de São Paulo de 2 dias atrás.
create function pg_temp.t(horas integer) returns timestamptz language sql stable as $$
    select date_trunc('day', now()) - interval '2 days' + interval '15 hours' + make_interval(hours => horas);
$$;

create function pg_temp.como(usuario uuid) returns void language sql as $$
    select set_config('request.jwt.claims', jsonb_build_object('sub', usuario, 'role', 'authenticated')::text, true),
           set_config('request.jwt.claim.sub', usuario::text, true);
$$;

-- Um dono, um grupo com tarifa de R$ 1/kWh e quatro placas de 3000 Wp:
--   910001: instalada há 5 dias; 910002: instalada há 30 dias; 910003: sem instalação, limpeza nem chuva (limite);
--   910004: como a 910003, com leituras importadas (CSV) na hora T.
insert into auth.users (id, email, raw_user_meta_data) values
    ('00000000-0000-0000-0000-00000000501e', 'sujeira@teste.local', '{"nome": "Sujeira"}');
insert into public.grupos_solares (id, nome, dono_id, latitude, longitude, tarifa_kwh) values
    (910000, 'Telhado sujeira', '00000000-0000-0000-0000-00000000501e', -27.6, -48.5, 1.0);
insert into public.placas (id, grupo_id, modelo, potencia_wp, inclinacao, azimute, instalada_em, clima_historico_em, clima_atualizado_em)
values (910001, 910000, 'Nova', 3000, 20, 0, (now() at time zone 'America/Sao_Paulo')::date - 5, now(), now()),
       (910002, 910000, 'Um mês', 3000, 20, 0, (now() at time zone 'America/Sao_Paulo')::date - 30, now(), now()),
       (910003, 910000, 'Nunca lavada', 3000, 20, 0, null, now(), now()),
       (910004, 910000, 'Medida', 3000, 20, 0, null, now(), now());
insert into public.clima_horario (placa_id, data_hora, irradiancia, temperatura)
select p, pg_temp.t(h), (array[700, 800, 600])[h + 2], 25
  from generate_series(910001, 910004) p, generate_series(-1, 1) h;
insert into public.clima_horario (placa_id, data_hora, irradiancia, temperatura)
values (910003, date_trunc('hour', now()) + interval '2 hours', 800, 25); -- previsão: estimado sem real
-- 2 leituras de 1000 W espaçadas de 30 min na hora T = 1000 Wh medidos.
insert into public.leituras_energia (placa_id, data_hora, wats_gerados) values
    (910004, pg_temp.t(0), 1000),
    (910004, pg_temp.t(0) + interval '30 minutes', 1000);

-- Perda além dos 2 % do PR: 0 nos primeiros 10 dias depois de lavar, 0,2 %/dia depois, até 18 %.
do $$
declare
    agora timestamptz := now();
    instalada_ha_30 double precision := 0.002 * extract(epoch from agora - (((agora at time zone 'America/Sao_Paulo')::date - 30)::timestamp
                                                                            at time zone 'America/Sao_Paulo')) / 86400 - 0.02;
begin
    assert public.perda_sujeira_em(910001, agora) = 0, 'instalada há 5 dias: a sujeira ainda está dentro do PR';
    assert abs(public.perda_sujeira_em(910002, agora) - instalada_ha_30) < 1e-9, 'instalada há 30 dias: ~4 %';
    assert abs(public.perda_sujeira_em(910003, agora) - 0.18) < 1e-9, 'sem lavagem: no limite, 18 % além do PR';
    raise notice 'ok: perda além do PR';
end $$;

-- Hora simulada: real = estimado × (1 − perda), com a perda nova.
do $$
declare
    g record;
begin
    select * into g from public.geracao_horaria where placa_id = 910003 and data_hora = pg_temp.t(0);
    assert not g.real_medido and abs(g.real_wh - g.estimada_wh * 0.82) < 1e-6, 'placa no limite rende 82 % do estimado';
    select * into g from public.geracao_horaria where placa_id = 910001 and data_hora = pg_temp.t(0);
    assert abs(g.real_wh - g.estimada_wh) < 1e-6, 'placa recém-instalada rende o estimado';
    raise notice 'ok: real simulado';
end $$;

set local role authenticated;
select pg_temp.como('00000000-0000-0000-0000-00000000501e');

-- Hora medida: a sujeira é estimado × perda (o resto da diferença não é sujeira); o estimado vem junto.
do $$
declare
    est double precision := (select estimada_wh from public.geracao_horaria where placa_id = 910004 and data_hora = pg_temp.t(0));
    v json := public.dashboard_financeiro(pg_temp.t(0), pg_temp.t(0), null, 910004);
begin
    assert (v ->> 'realWh')::numeric = 1000, 'real = medido';
    assert abs((v ->> 'estimadaWh')::numeric - est::numeric) < 0.01, 'estimadaWh das horas com real';
    assert abs((v ->> 'perdaSujeiraWh')::numeric - (est * 0.18)::numeric) < 0.01,
        format('sujeira do modelo (%s), não estimado − medido (%s)', est * 0.18, est - 1000);
    assert abs((v ->> 'perdaSujeira')::numeric - (est * 0.18 / 1000)::numeric) < 0.01, 'em R$ pela tarifa';
    raise notice 'ok: sujeira da hora medida';
end $$;

-- O gráfico e os valores do período contam a mesma sujeira, com horas simuladas e medidas no mesmo balde.
do $$
declare
    v json := public.dashboard_financeiro(pg_temp.t(-1), pg_temp.t(1));
    balde numeric := (select sum(m.perda_sujeira_wh) from public.dashboard_metricas('hora', pg_temp.t(-1), pg_temp.t(1)) m);
    dia numeric := (select sum(m.perda_sujeira_wh) from public.dashboard_metricas('dia', pg_temp.t(-1), pg_temp.t(1)) m);
begin
    assert (v ->> 'perdaSujeiraWh')::numeric > 0, 'há sujeira no período';
    assert abs(balde - (v ->> 'perdaSujeiraWh')::numeric) < 0.05, format('por hora %s x valores %s', balde, v ->> 'perdaSujeiraWh');
    assert abs(dia - (v ->> 'perdaSujeiraWh')::numeric) < 0.05, format('por dia %s x valores %s', dia, v ->> 'perdaSujeiraWh');
    assert (select m.perda_sujeira_wh from public.dashboard_metricas('hora', date_trunc('hour', now()) + interval '2 hours',
                                                         date_trunc('hour', now()) + interval '2 hours') m) is null,
        'hora futura sem sujeira';
    raise notice 'ok: gráfico e valores com a mesma sujeira';
end $$;

reset role;
rollback;
\echo 'sujeira.sql: todos os testes passaram'
