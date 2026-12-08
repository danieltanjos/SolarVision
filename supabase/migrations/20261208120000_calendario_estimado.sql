-- Calendário de geração: a energia estimada por dia (só o clima de cada hora), direto do clima_horario.
-- O calendário pedia o ano inteiro ao dashboard_metricas, que passa pela geracao_horaria e calcula também o real
-- (leituras, gateway e a sujeira de cada hora). Com várias placas, um ano às vezes passava do statement_timeout e o
-- card mostrava "Sem estimativa". O estimado é o mesmo do dashboard: soma de potencia_estimada por dia em São Paulo.
-- security invoker (padrão): a RLS de clima_horario e placas continua valendo, cada um vê só as próprias placas.
create function public.calendario_estimado(
    data_inicio timestamptz,
    data_fim timestamptz,
    grupo bigint default null,
    placa bigint default null
)
returns table (x timestamptz, estimada_wh numeric)
language sql
stable
set search_path = ''
as $$
    select date_trunc('day', c.data_hora at time zone 'America/Sao_Paulo') at time zone 'America/Sao_Paulo',
           round(sum(public.potencia_estimada(p.potencia_wp, p.coef_temperatura, c.irradiancia, c.temperatura))::numeric, 2)
      from public.clima_horario c
      join public.placas p on p.id = c.placa_id
     where c.data_hora between calendario_estimado.data_inicio and calendario_estimado.data_fim
       and p.potencia_wp is not null
       and (calendario_estimado.grupo is null or p.grupo_id = calendario_estimado.grupo)
       and (calendario_estimado.placa is null or c.placa_id = calendario_estimado.placa)
     group by 1
     order by 1;
$$;

revoke execute on function public.calendario_estimado(timestamptz, timestamptz, bigint, bigint) from public, anon;
grant execute on function public.calendario_estimado(timestamptz, timestamptz, bigint, bigint) to authenticated;
