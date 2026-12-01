-- Bucket privado do Storage para o dado bruto do datalake de uso.
-- O datalake/coletor/coletar_supabase.py leva os eventos de eventos_coletados para landing/ neste bucket,
-- no layout do contrato (event_name=.../year=.../month=.../day=...), e só então os apaga da tabela.
-- O workflow do GitHub Actions (.github/workflows/datalake-uso.yml) baixa a landing para um S3 local,
-- refaz Bronze, Silver e Gold a cada execução e publica o BI em bi_exportacoes.
-- Sem políticas em storage.objects: anon e authenticated não leem nem gravam; só a service key, que passa
-- por cima da RLS.

insert into storage.buckets (id, name, public)
values ('datalake', 'datalake', false)
on conflict (id) do nothing;
