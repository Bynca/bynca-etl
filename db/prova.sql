-- Tabelle provvisorie della prova #53, create a mano nell'SQL Editor di Supabase.
-- Idempotente: si può rieseguire. Lo schema "prova" non è esposto dalle API pubbliche. Per buttare tutto: drop schema prova cascade;

create schema if not exists prova;

create table if not exists prova.comunicati (
  dedup_key          text primary key,
  ticker             text not null,
  published_at       date not null,
  title              text not null,
  is_price_sensitive boolean not null,
  source             text not null,
  run_key            text not null, -- la prima run che l'ha visto
  created_at         timestamptz not null default now()
);

create table if not exists prova.prezzi (
  ticker  text not null,
  slot    timestamptz not null,
  prezzo  numeric(12, 4) not null,
  run_key text not null,
  primary key (ticker, slot)
);

alter table prova.comunicati enable row level security;
alter table prova.prezzi enable row level security;

-- Le stesse tabelle con l'ora italiana: sono queste da guardare. Gli orari salvati restano in UTC.
create or replace view prova.prezzi_ora_italiana with (security_invoker = true) as
select slot at time zone 'Europe/Rome' as ora_italiana, ticker, prezzo, run_key
from prova.prezzi
order by slot desc, ticker;

create or replace view prova.comunicati_ora_italiana with (security_invoker = true) as
select created_at at time zone 'Europe/Rome' as visto_alle, ticker, published_at, title, run_key
from prova.comunicati
order by created_at desc, ticker;
