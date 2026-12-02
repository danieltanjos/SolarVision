-- Leituras em tempo real por SunSpec Modbus, parte 2: a ingestão (docs/INTEGRACAO-LEITURAS.md, seções 6.3 a 6.5).
-- O gateway SolarVision faz POST /rest/v1/rpc/ingerir_leituras com a publishable key (apikey), o token do gateway
-- (x-sv-token) e o corpo { "lote": <contrato v1> }. A função confere o token, guarda cada amostra bruta, cria os
-- canais novos e recalcula a energia medida dos equipamentos que receberam amostras.
-- ponytail: estado e eventos (St/DCSt, Evt1/DCEvt) ficam gravados em leituras_medidas e no canal, mas ainda não viram
--           alerta próprio; a falha e a queda de geração já aparecem pelo gerar_alertas_deficit (real medido).

-- Energia de um acumulador entre duas amostras: (a1 − a0) mod 2³² × 10^SF, em Wh. O mod resolve a virada do acc32.
-- Sem um dos valores, ou com o fator de escala mudado entre as amostras, o intervalo fica sem medição (null).
create function public.sunspec_delta_acc32(a0 numeric, a1 numeric, sf0 integer, sf1 integer)
returns double precision
language sql
immutable
set search_path = ''
as $$
    select case
        when a0 is null or a1 is null or sf0 is null or sf0 is distinct from sf1 then null
        else (mod(mod(a1 - a0, 4294967296) + 4294967296, 4294967296) * power(10::numeric, sf0))::float8
    end;
$$;

-- Valor real de um ponto inteiro: valor × 10^SF (null se um dos dois for null). Nos modelos float (111 a 113) sf = 0.
create function public.sunspec_valor(valor text, sf text)
returns double precision
language sql
immutable
set search_path = ''
as $$
    select valor::float8 * power(10::float8, sf::integer);
$$;

-- O que muda quando o gateway do fabricante renova os dados: acumulador e potência do microinversor e, por porta,
-- DCWH, Tms e DCW. Amostra com a mesma assinatura da anterior é repetida (seção 6.3, item 3).
create function public.sunspec_assinatura(modelos jsonb)
returns jsonb
language sql
immutable
set search_path = ''
as $$
    select jsonb_build_array(
        inv -> 'WH',
        inv -> 'W',
        (select jsonb_agg(jsonb_build_array(e.v -> 'DCWH', e.v -> 'Tms', e.v -> 'DCW') order by e.n)
           from jsonb_array_elements(
                    case when jsonb_typeof(modelos -> '160' -> 'module') = 'array' then modelos -> '160' -> 'module'
                         else '[]'::jsonb end
                ) with ordinality e(v, n))
    )
      from (select coalesce(modelos -> '101', modelos -> '102', modelos -> '103',
                            modelos -> '111', modelos -> '112', modelos -> '113') as inv) i;
$$;

-- Recalcula a energia medida de um equipamento (gateway + SN) entre duas amostras novas `de` e `ate` (null = sem limite).
-- Para cada par de amostras novas seguidas (seção 6.3):
--   porta do 160: ΔDCWH × eficiência do intervalo (ΔWH ÷ ΣΔDCWH das portas, se entre 0,5 e 1; senão 0,96);
--   sem o 160 ('ac'): ΔWH do microinversor (acc32 nos modelos 101 a 103, diferença simples nos 111 a 113);
--   sem acumulador: potência média das duas amostras × Δt (metodo POTENCIA);
--   energia acima de 1,3 × Wp × Δt da placa ligada = reinício ou troca de equipamento: o intervalo fica sem medição.
-- O intervalo é dividido nas horas que toca: até 1 h, pelo tempo; mais que 1 h (gateway que ficou sem enviar), pelo
-- estimado físico de cada hora da placa (potencia_estimada com o clima da hora), ou pelo tempo se não houver.
create function public.recalcular_leituras(p_gateway bigint, p_sn text, de timestamptz, ate timestamptz)
returns void
language plpgsql
security definer
set search_path = ''
as $$
begin
    delete from public.leituras_medidas lm
     using public.canais k
     where lm.canal_id = k.id
       and k.gateway_id = p_gateway and k.sn = p_sn
       and (de is null or lm.inicio >= de)
       and (ate is null or lm.inicio < ate);

    insert into public.leituras_medidas (canal_id, inicio, fim, energia_wh, metodo, estado, eventos)
    with amostras as (
        select a.lido_em as t, a.modelos as m,
               coalesce(a.modelos -> '101', a.modelos -> '102', a.modelos -> '103') as inv,
               coalesce(a.modelos -> '111', a.modelos -> '112', a.modelos -> '113') as inv_f,
               case when jsonb_typeof(a.modelos -> '160' -> 'module') = 'array'
                    then a.modelos -> '160' -> 'module' else '[]'::jsonb end as portas
          from public.amostras_sunspec a
         where a.gateway_id = p_gateway and a.sn = p_sn and not a.repetida
           and (de is null or a.lido_em >= de)
           and (ate is null or a.lido_em <= ate)
    ), pares as (
        select lag(t) over w as t0, t as t1, lag(m) over w as m0, m as m1,
               lag(inv) over w as i0, inv as i1, lag(inv_f) over w as f0, inv_f as f1,
               lag(portas) over w as p0, portas as p1
          from amostras
        window w as (order by t)
    ), ac as (
        select p.*,
               extract(epoch from p.t1 - p.t0) / 3600.0 as dt_h,
               case
                   when p.i0 is not null and p.i1 is not null
                   then public.sunspec_delta_acc32((p.i0 ->> 'WH')::numeric, (p.i1 ->> 'WH')::numeric,
                                                   (p.i0 ->> 'WH_SF')::integer, (p.i1 ->> 'WH_SF')::integer)
                   when (p.f1 ->> 'WH')::float8 >= (p.f0 ->> 'WH')::float8
                   then (p.f1 ->> 'WH')::float8 - (p.f0 ->> 'WH')::float8
               end as wh_ac,
               (coalesce(public.sunspec_valor(p.i0 ->> 'W', p.i0 ->> 'W_SF'), (p.f0 ->> 'W')::float8)
                + coalesce(public.sunspec_valor(p.i1 ->> 'W', p.i1 ->> 'W_SF'), (p.f1 ->> 'W')::float8)) / 2 as w_ac,
               coalesce(p.i1, p.f1) as inv1
          from pares p
         where p.t0 is not null
    ), portas as (
        select a.t0, a.t1, a.dt_h, a.wh_ac,
               x1.v ->> 'ID' as porta,
               public.sunspec_delta_acc32((x0.v ->> 'DCWH')::numeric, (x1.v ->> 'DCWH')::numeric,
                                          (a.m0 -> '160' ->> 'DCWH_SF')::integer,
                                          (a.m1 -> '160' ->> 'DCWH_SF')::integer) as wh_dc,
               (public.sunspec_valor(x0.v ->> 'DCW', a.m0 -> '160' ->> 'DCW_SF')
                + public.sunspec_valor(x1.v ->> 'DCW', a.m1 -> '160' ->> 'DCW_SF')) / 2 as w_dc,
               (x1.v ->> 'DCSt')::smallint as estado,
               (x1.v ->> 'DCEvt')::bigint as eventos
          from ac a
         cross join lateral jsonb_array_elements(a.p1) x1(v)
          join lateral jsonb_array_elements(a.p0) x0(v) on x0.v ->> 'ID' = x1.v ->> 'ID'
    ), eficiencia as (
        select pt.*,
               case when pt.wh_ac > 0
                         and pt.wh_ac / nullif(sum(pt.wh_dc) over (partition by pt.t1), 0) between 0.5 and 1
                    then pt.wh_ac / sum(pt.wh_dc) over (partition by pt.t1)
                    else 0.96
               end as ef
          from portas pt
    ), intervalos as (
        select k.id as canal_id, k.placa_id, e.t0, e.t1, e.dt_h,
               coalesce(e.wh_dc, e.w_dc * e.dt_h) * e.ef as energia,
               case when e.wh_dc is not null then 'ACUMULADOR' else 'POTENCIA' end as metodo,
               e.estado, e.eventos
          from eficiencia e
          join public.canais k on k.gateway_id = p_gateway and k.sn = p_sn and k.porta = e.porta
        union all
        select k.id, k.placa_id, a.t0, a.t1, a.dt_h,
               coalesce(a.wh_ac, a.w_ac * a.dt_h),
               case when a.wh_ac is not null then 'ACUMULADOR' else 'POTENCIA' end,
               (a.inv1 ->> 'St')::smallint,
               (a.inv1 ->> 'Evt1')::bigint
          from ac a
          join public.canais k on k.gateway_id = p_gateway and k.sn = p_sn and k.porta = 'ac'
         where jsonb_array_length(a.p1) = 0
    ), validos as (
        select i.*, pl.potencia_wp, pl.coef_temperatura
          from intervalos i
          left join public.placas pl on pl.id = i.placa_id
         where i.energia >= 0
           and (pl.potencia_wp is null or i.energia <= 1.3 * pl.potencia_wp * i.dt_h)
    ), pedacos as (
        select v.canal_id, v.t0, v.energia, v.metodo, v.estado, v.eventos,
               greatest(v.t0, h) as ini,
               least(v.t1, h + interval '1 hour') as fim,
               case when v.t1 - v.t0 > interval '1 hour' then (
                   select public.potencia_estimada(v.potencia_wp, v.coef_temperatura, c.irradiancia, c.temperatura)
                     from public.clima_horario c
                    where c.placa_id = v.placa_id and c.data_hora = h
               ) end as est_w
          from validos v
         cross join lateral generate_series(date_trunc('hour', v.t0), v.t1 - interval '1 microsecond', interval '1 hour') h
    ), pesos as (
        select p.*,
               extract(epoch from p.fim - p.ini) as seg,
               coalesce(p.est_w, 0) * extract(epoch from p.fim - p.ini) as est
          from pedacos p
    )
    select ps.canal_id, ps.ini, ps.fim,
           ps.energia * case when sum(ps.est) over iv > 0 then ps.est / sum(ps.est) over iv
                             else ps.seg / sum(ps.seg) over iv end,
           ps.metodo, ps.estado, ps.eventos
      from pesos ps
    window iv as (partition by ps.canal_id, ps.t0);
end;
$$;

-- Depois de gravar amostras de um equipamento entre ini e fim: marca as repetidas (a primeira depois de fim também
-- pode mudar, porque a anterior dela mudou) e recalcula a energia entre a amostra nova anterior a ini e a próxima
-- depois de fim. Amostra atrasada que cai no meio de dados já processados entra no lugar certo.
create function public.processar_amostras(p_gateway bigint, p_sn text, ini timestamptz, fim timestamptz)
returns void
language plpgsql
security definer
set search_path = ''
as $$
declare
    antes timestamptz;
    depois timestamptz;
    de timestamptz;
    ate timestamptz;
begin
    select max(a.lido_em) into antes from public.amostras_sunspec a
     where a.gateway_id = p_gateway and a.sn = p_sn and a.lido_em < ini;
    select min(a.lido_em) into depois from public.amostras_sunspec a
     where a.gateway_id = p_gateway and a.sn = p_sn and a.lido_em > fim;

    update public.amostras_sunspec a
       set repetida = s.repetida
      from (
          select x.lido_em,
                 coalesce(public.sunspec_assinatura(x.modelos)
                          = lag(public.sunspec_assinatura(x.modelos)) over (order by x.lido_em), false) as repetida
            from public.amostras_sunspec x
           where x.gateway_id = p_gateway and x.sn = p_sn
             and x.lido_em >= coalesce(antes, ini)
             and x.lido_em <= coalesce(depois, fim)
      ) s
     where a.gateway_id = p_gateway and a.sn = p_sn and a.lido_em = s.lido_em
       and s.lido_em >= ini
       and a.repetida is distinct from s.repetida;

    select max(a.lido_em) into de from public.amostras_sunspec a
     where a.gateway_id = p_gateway and a.sn = p_sn and not a.repetida and a.lido_em < ini;
    select min(a.lido_em) into ate from public.amostras_sunspec a
     where a.gateway_id = p_gateway and a.sn = p_sn and not a.repetida and a.lido_em > fim;

    perform public.recalcular_leituras(p_gateway, p_sn, de, ate);
end;
$$;

-- Ligar (ou trocar) a placa de um canal recalcula o equipamento inteiro: o limite de reinício (Wp) e a curva do
-- estimado dependem da placa.
create function public.recalcular_canal()
returns trigger
language plpgsql
security definer
set search_path = ''
as $$
begin
    perform public.recalcular_leituras(new.gateway_id, new.sn, null, null);
    return null;
end;
$$;

create trigger recalcular_ao_vincular
    after update of placa_id on public.canais
    for each row
    when (old.placa_id is distinct from new.placa_id)
    execute function public.recalcular_canal();

-- A ingestão. Erro no lote inteiro (token, versão, gateway.id, tamanho) volta como HTTP 401 ou 400 sem gravar nada;
-- amostra com problema é recusada sozinha (motivo na resposta) e as outras seguem.
create function public.ingerir_leituras(lote jsonb)
returns jsonb
language plpgsql
security definer
set search_path = ''
as $$
declare
    token text := nullif(current_setting('request.headers', true), '')::jsonb ->> 'x-sv-token';
    gw public.gateways;
    amostra jsonb;
    indice integer;
    pontos jsonb;
    modulos jsonb;
    lido timestamptz;
    serie text;
    motivo text;
    sns text[] := '{}';
    lidos timestamptz[] := '{}';
    rejeitadas jsonb := '[]';
    duplicadas integer := 0;
    repetidas integer;
    eq record;
begin
    if token is null or token !~ '^svg_[0-9a-f]{64}$' then
        raise exception 'Token do gateway ausente ou inválido.' using errcode = '42501';
    end if;
    select * into gw from public.gateways g where g.token_hash = public.hash_token_gateway(token);
    if not found then
        raise exception 'Token do gateway ausente ou inválido.' using errcode = '42501';
    end if;
    if jsonb_typeof(lote) is distinct from 'object' or coalesce(lote ->> 'versao', '') !~ '^1\.[0-9]+$' then
        raise exception 'Versão do contrato não suportada: este servidor aceita a 1.x.' using errcode = '22023';
    end if;
    if lote -> 'gateway' ->> 'id' is distinct from gw.nome then
        raise exception 'gateway.id "%" não é o gateway deste token ("%").', lote -> 'gateway' ->> 'id', gw.nome
            using errcode = '22023';
    end if;
    if jsonb_typeof(lote -> 'amostras') is distinct from 'array'
       or jsonb_array_length(lote -> 'amostras') not between 1 and 500 then
        raise exception 'O lote precisa ter de 1 a 500 amostras.' using errcode = '22023';
    end if;

    -- Um lote por gateway de cada vez: dois reenvios simultâneos não embaralham as amostras repetidas.
    perform pg_advisory_xact_lock(hashtext('ingerir_leituras'), gw.id::integer);

    for amostra, indice in
        select e.v, e.n - 1 from jsonb_array_elements(lote -> 'amostras') with ordinality e(v, n)
    loop
        pontos := amostra -> 'modelos';
        modulos := case when jsonb_typeof(pontos -> '160' -> 'module') = 'array' then pontos -> '160' -> 'module'
                       else '[]'::jsonb end;
        serie := left(nullif(btrim(pontos -> '1' ->> 'SN'), ''), 32);
        lido := null;
        if amostra ->> 'lido_em' ~ '^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}(:\d{2}(\.\d+)?)?(Z|[+-]\d{2}:\d{2})$' then
            begin
                lido := (amostra ->> 'lido_em')::timestamptz;
            exception when others then
                lido := null;
            end;
        end if;

        motivo := case
            when lido is null or jsonb_typeof(pontos) is distinct from 'object' then 'FORA_DO_CONTRATO'
            when lido > now() + interval '10 minutes' then 'NO_FUTURO'
            when lido < now() - interval '30 days' then 'MUITO_ANTIGA'
            when serie is null then 'SEM_SN'
            when not (pontos ?| array['101', '102', '103', '111', '112', '113']) then 'SEM_INVERSOR'
        end;

        if motivo is null then
            begin
                insert into public.amostras_sunspec (gateway_id, sn, lido_em, unidade, modelos)
                values (gw.id, serie, lido, (amostra -> 'fonte' ->> 'unidade')::smallint, pontos)
                on conflict do nothing;

                if found then
                    -- Com o 160, um canal por porta; sem ele, o microinversor inteiro.
                    insert into public.canais as k (gateway_id, sn, porta, id_str, fabricante, modelo, ultima_leitura, ultimo_estado)
                    select gw.id, serie, x.v ->> 'ID', left(x.v ->> 'IDStr', 16),
                           left(pontos -> '1' ->> 'Mn', 32), left(pontos -> '1' ->> 'Md', 32),
                           lido, (x.v ->> 'DCSt')::smallint
                      from jsonb_array_elements(modulos) x(v)
                    union all
                    select gw.id, serie, 'ac', null,
                           left(pontos -> '1' ->> 'Mn', 32), left(pontos -> '1' ->> 'Md', 32),
                           lido, (coalesce(pontos -> '101', pontos -> '102', pontos -> '103',
                                           pontos -> '111', pontos -> '112', pontos -> '113') ->> 'St')::smallint
                     where jsonb_array_length(modulos) = 0
                    on conflict (gateway_id, sn, porta) do update
                       set id_str = excluded.id_str,
                           fabricante = excluded.fabricante,
                           modelo = excluded.modelo,
                           ultima_leitura = excluded.ultima_leitura,
                           ultimo_estado = excluded.ultimo_estado
                     where k.ultima_leitura is null or excluded.ultima_leitura >= k.ultima_leitura;

                    sns := sns || serie;
                    lidos := lidos || lido;
                else
                    duplicadas := duplicadas + 1; -- a mesma amostra já tinha chegado (reenvio)
                end if;
            exception when others then
                motivo := 'FORA_DO_CONTRATO'; -- tipo errado num campo usado (porta sem ID, unidade não numérica...)
            end;
        end if;

        if motivo is not null then
            rejeitadas := rejeitadas || jsonb_build_object('indice', indice, 'motivo', motivo);
        end if;
    end loop;

    for eq in
        select s.serie, min(s.l) as ini, max(s.l) as fim from unnest(sns, lidos) s(serie, l) group by s.serie
    loop
        perform public.processar_amostras(gw.id, eq.serie, eq.ini, eq.fim);
    end loop;

    select count(*) into repetidas
      from public.amostras_sunspec a
      join unnest(sns, lidos) s(serie, l) on a.sn = s.serie and a.lido_em = s.l
     where a.gateway_id = gw.id and a.repetida;

    update public.gateways g
       set software = left(lote -> 'gateway' ->> 'software', 80),
           ultimo_envio = now(),
           ultima_amostra = greatest(g.ultima_amostra, (select max(l) from unnest(lidos) l))
     where g.id = gw.id;

    return jsonb_build_object(
        'aceitas', cardinality(sns) - repetidas,
        'repetidas', repetidas + duplicadas,
        'rejeitadas', rejeitadas,
        'canais_sem_placa', coalesce((
            select jsonb_agg(k.sn || ':' || k.porta order by k.sn, k.porta)
              from public.canais k
             where k.gateway_id = gw.id and k.placa_id is null and k.sn = any(sns)
        ), '[]'::jsonb)
    );
end;
$$;

revoke execute on function public.sunspec_delta_acc32(numeric, numeric, integer, integer) from public, anon, authenticated;
revoke execute on function public.sunspec_valor(text, text) from public, anon, authenticated;
revoke execute on function public.sunspec_assinatura(jsonb) from public, anon, authenticated;
revoke execute on function public.recalcular_leituras(bigint, text, timestamptz, timestamptz) from public, anon, authenticated;
revoke execute on function public.processar_amostras(bigint, text, timestamptz, timestamptz) from public, anon, authenticated;
revoke execute on function public.recalcular_canal() from public, anon, authenticated;
-- O gateway chama só com a publishable key (papel anon); quem autoriza é o token.
revoke execute on function public.ingerir_leituras(jsonb) from public;
grant execute on function public.ingerir_leituras(jsonb) to anon, authenticated;
