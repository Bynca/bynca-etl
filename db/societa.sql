-- Storico delle società per la prova #57: una riga per ogni cambiamento, mai sovrascritte.
-- Dopo db/prova.sql; idempotente: si può rieseguire.

create table if not exists prova.societa_storico (
  ticker     text not null,
  valido_dal timestamptz not null,
  capitale   numeric(14, 2) not null,
  run_key    text not null,
  primary key (ticker, valido_dal)
);
alter table prova.societa_storico enable row level security;

-- Il valore di adesso: l'ultimo cambiamento di ogni società.
create or replace view prova.societa_ora_italiana with (security_invoker = true) as
select distinct on (ticker)
  ticker, capitale, valido_dal at time zone 'Europe/Rome' as dal, run_key
from prova.societa_storico
order by ticker, valido_dal desc;
