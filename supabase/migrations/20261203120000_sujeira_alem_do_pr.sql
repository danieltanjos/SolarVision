-- Sujeira contada uma vez só, e só a sujeira no "perdido com sujeira".
-- 1. O PR 0,82 de potencia_estimada é o padrão do PVWatts (NREL), cujas perdas de sistema já incluem 2 % de
--    sujeira. A sujeira simulada (0,2 %/dia até 20 %) era aplicada por cima: uma placa recém-lavada contava 2 % de
--    sujeira dentro do estimado e uma placa no limite perdia 20 % além disso. Agora perda_sujeira_em devolve a perda
--    em relação ao estimado: a sujeira acumulada menos os 2 % que o PR já desconta (0 nos primeiros 10 dias depois de
--    lavar, 18 % no limite). O estimado, a validação e os modelos de ML não mudam: todos partem do mesmo PR 0,82.
-- 2. Com leituras (CSV ou gateway), o "perdido com sujeira" era estimado − medido, que soma à sujeira toda a diferença
--    entre o modelo e a placa de verdade (PR real, sombra, defeito; negativo se a placa rende mais que o modelo).
--    Agora, nas horas medidas, a sujeira é a do modelo (estimado × perda); nas simuladas continua estimado − real,
--    que é a mesma conta. dashboard_financeiro devolve também o estimadaWh das horas com real, para a tela separar
--    real + sujeira + outras diferenças sem supor que estimado = real + sujeira.

-- 1. Mesma regra de antes (limpeza, chuva que lava ou instalação; sem nenhum, no limite), menos os 2 % do PR.
create or replace function public.perda_sujeira_em(p_placa_id bigint, instante timestamptz)
returns double precision
language sql
stable
security definer
set search_path = ''
as $$
    select greatest(0, least(0.20, coalesce(0.002 * extract(epoch from instante - greatest(
        (select max(l.data_limpeza)
           from public.limpezas l
          where l.placa_id = p.id and l.data_limpeza <= instante),
        (select (max(c.dia) + 1)::timestamp at time zone 'America/Sao_Paulo' -- fim do dia da chuva
           from public.chuvas_que_lavam c
          where c.placa_id = p.id and c.dia < (instante at time zone 'America/Sao_Paulo')::date),
        case when p.instalada_em::timestamp at time zone 'America/Sao_Paulo' <= instante
             then p.instalada_em::timestamp at time zone 'America/Sao_Paulo'
        end
    )) / 86400, 0.20)) - 0.02)::float8
      from public.placas p
      join public.grupos_solares g on g.id = p.grupo_id
     where p.id = p_placa_id
       and ((select auth.uid()) is null or g.dono_id = (select auth.uid()) or (select public.e_admin()));
$$;

-- 2a. Valores do período: chaves de antes + estimadaWh (estimado das horas que já têm real).
create or replace function public.dashboard_financeiro(
    data_inicio timestamptz,
    data_fim timestamptz,
    grupo bigint default null,
    placa bigint default null
)
returns json
language sql
stable
set search_path = ''
as $$
    -- materialized: o real (com a sujeira) é calculado uma vez por hora, não uma vez por soma.
    -- sujeira: nas horas simuladas, estimado − real (= estimado × perda); nas medidas, estimado × perda do modelo.
    with horas as materialized (
        select g.estimada_wh,
               g.real_wh,
               case when g.real_medido then g.estimada_wh * public.perda_sujeira_em(g.placa_id, g.data_hora)
                    else g.estimada_wh - g.real_wh
               end as sujeira_wh,
               gs.tarifa_kwh
          from public.geracao_horaria g
          join public.grupos_solares gs on gs.id = g.grupo_id
         where g.data_hora between data_inicio and data_fim
           and (grupo is null or g.grupo_id = grupo)
           and (placa is null or g.placa_id = placa)
    )
    select json_build_object(
        'realWh', round(coalesce(sum(h.real_wh), 0)::numeric, 2),
        'estimadaWh', round(coalesce(sum(h.estimada_wh) filter (where h.real_wh is not null), 0)::numeric, 2),
        -- R$ só dos grupos com tarifa (sum ignora as horas sem tarifa)
        'economia', round(coalesce(sum(h.real_wh * h.tarifa_kwh / 1000), 0)::numeric, 2),
        'perdaSujeiraWh', round(coalesce(sum(h.sujeira_wh), 0)::numeric, 2),
        'perdaSujeira', round(coalesce(sum(h.sujeira_wh * h.tarifa_kwh / 1000), 0)::numeric, 2),
        'co2EvitadoKg', round((coalesce(sum(h.real_wh), 0) / 1000 * 0.0385)::numeric, 2),
        'placasSemTarifa', (
            select count(*)
              from public.placas p
              join public.grupos_solares gs on gs.id = p.grupo_id
             where gs.tarifa_kwh is null
               and (grupo is null or p.grupo_id = grupo)
               and (placa is null or p.id = placa)
        )
    )
      from horas h;
$$;

-- 2b. Gráfico: colunas de antes + perda_sujeira_wh (a sujeira do balde, para o "perdido com sujeira por dia" do
-- Relatório). Mudar o tipo de retorno exige drop + create.
drop function public.dashboard_metricas(text, timestamptz, timestamptz, bigint, bigint);

create function public.dashboard_metricas(
    granularidade text default 'dia',
    data_inicio timestamptz default null,
    data_fim timestamptz default null,
    grupo bigint default null,
    placa bigint default null
)
returns table (x timestamptz, medida numeric, estimada numeric, medida_wh numeric, estimada_wh numeric,
               medida_sensor_wh numeric, perda_sujeira_wh numeric)
language plpgsql
stable
set search_path = ''
as $$
declare
    unidade text := case lower(coalesce(nullif(btrim(granularidade), ''), 'dia'))
        when 'hora' then 'hour'
        when 'dia' then 'day'
        when 'semana' then 'week'
        when 'mes' then 'month'
    end;
    inicio timestamptz := coalesce(data_inicio, now() - interval '7 days');
    fim timestamptz := coalesce(data_fim, now());
begin
    if unidade is null then
        raise exception 'Granularidade inválida. Use hora, dia, semana ou mes.' using errcode = '22023';
    end if;
    if inicio > fim then
        raise exception 'dataInicio deve ser anterior ou igual a dataFim.' using errcode = '22023';
    end if;

    -- Potência do conjunto no balde = soma da potência média de cada placa.
    -- No balde que ainda não terminou, o real conta só as horas completas (energia até agora).
    -- Agregados idênticos são calculados uma vez só: sum(real_wh) não reavalia a sujeira; no filter, o real_wh
    -- só é avaliado nas horas medidas (sem chamar perda_sujeira_em).
    -- Sujeira sem reavaliar o real: nas horas simuladas, estimado − real (= real_wh − sensor_wh); nas medidas,
    -- estimado × perda (perda_sujeira_em só nessas horas).
    return query
        with por_placa as (
            select date_trunc(unidade, g.data_hora at time zone 'America/Sao_Paulo') as b,
                   avg(g.estimada_wh) as est_w,
                   sum(g.estimada_wh) as est_wh,
                   sum(g.real_wh) / count(*) as real_w,
                   sum(g.real_wh) as real_wh,
                   sum(g.real_wh) filter (where g.real_medido) as sensor_wh,
                   sum(g.estimada_wh) filter (where g.data_hora < date_trunc('hour', now()) and not g.real_medido) as est_simulado_wh,
                   sum(g.estimada_wh * public.perda_sujeira_em(g.placa_id, g.data_hora)) filter (where g.real_medido) as sujeira_medida_wh
              from public.geracao_horaria g
             where g.data_hora between inicio and fim
               and (grupo is null or g.grupo_id = grupo)
               and (placa is null or g.placa_id = placa)
             group by 1, g.placa_id
        )
        select pp.b at time zone 'America/Sao_Paulo',
               round(sum(pp.real_w)::numeric, 2), round(sum(pp.est_w)::numeric, 2),
               round(sum(pp.real_wh)::numeric, 2), round(sum(pp.est_wh)::numeric, 2),
               round(sum(pp.sensor_wh)::numeric, 2),
               round(sum(coalesce(pp.est_simulado_wh - (pp.real_wh - coalesce(pp.sensor_wh, 0)), 0)
                         + coalesce(pp.sujeira_medida_wh, 0))
                     filter (where pp.real_wh is not null)::numeric, 2)
          from por_placa pp
         group by pp.b
         order by 1;
end;
$$;

revoke execute on function public.dashboard_metricas(text, timestamptz, timestamptz, bigint, bigint) from public, anon;
