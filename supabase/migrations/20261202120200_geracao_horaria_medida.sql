-- Leituras em tempo real por SunSpec Modbus, parte 3: a geracao_horaria passa a usar a energia medida pelo gateway.
-- Prioridade do real de cada hora encerrada:
--   1. leituras_medidas dos canais ligados à placa (gateway SunSpec). Hora coberta só em parte (gateway começou no
--      meio da hora, ou intervalo descartado por reinício) completa o resto com o simulado, na proporção do tempo;
--   2. leituras_energia (CSV importado), como antes;
--   3. o simulado (estimado × (1 − perda por sujeira)), como antes.
-- Mesmas colunas e mesma ordem: as funções do dashboard, do relatório e dos alertas passam a enxergar o medido sem mudar.
-- cobertura = segundos medidos ÷ (3600 × canais ligados à placa): uma placa com dois canais só está coberta com os dois.
create or replace view public.geracao_horaria with (security_invoker = true) as
select c.placa_id,
       p.grupo_id,
       c.data_hora,
       public.potencia_estimada(p.potencia_wp, p.coef_temperatura, c.irradiancia, c.temperatura) as estimada_wh,
       case when c.data_hora < date_trunc('hour', now())
            then case
                     when g.wh is null
                     then coalesce(m.wh::float8,
                                   public.potencia_estimada(p.potencia_wp, p.coef_temperatura, c.irradiancia, c.temperatura)
                                   * (1 - public.perda_sujeira_em(c.placa_id, c.data_hora)))
                     when g.cobertura >= 1 then g.wh
                     else g.wh + (1 - g.cobertura)
                                 * public.potencia_estimada(p.potencia_wp, p.coef_temperatura, c.irradiancia, c.temperatura)
                                 * (1 - public.perda_sujeira_em(c.placa_id, c.data_hora))
                 end
       end as real_wh,
       c.precipitacao,
       c.data_hora < date_trunc('hour', now()) and (g.wh is not null or m.wh is not null) as real_medido
  from public.clima_horario c
  join public.placas p on p.id = c.placa_id
  left join lateral (
        select sum(lm.energia_wh) as wh,
               least(1, sum(extract(epoch from lm.fim - lm.inicio))
                        / (3600.0 * (select count(*) from public.canais k2 where k2.placa_id = c.placa_id))) as cobertura
          from public.canais k
          join public.leituras_medidas lm on lm.canal_id = k.id
         where k.placa_id = c.placa_id
           and lm.hora = c.data_hora
       ) g on true
  left join lateral (
        select sum(l.wats_gerados)
               * least(60.0 / nullif(count(*), 0),
                       extract(epoch from max(l.data_hora) - min(l.data_hora)) / 60 / nullif(count(*) - 1, 0))
               / 60 as wh
          from public.leituras_energia l
         where l.placa_id = c.placa_id
           and l.data_hora >= c.data_hora
           and l.data_hora < c.data_hora + interval '1 hour'
       ) m on true
 where p.potencia_wp is not null;
