-- Tabelle provvisorie della prova #53, create a mano nell'SQL Editor di Supabase.
-- Lo schema "prova" non è esposto dalle API pubbliche. Per buttare tutto: drop schema prova cascade;

create schema prova;

create table prova.comunicati (
  dedup_key          text primary key,
  ticker             text not null,
  published_at       date not null,
  title              text not null,
  is_price_sensitive boolean not null,
  source             text not null,
  run_key            text not null, -- la prima run che l'ha visto
  created_at         timestamptz not null default now()
);

create table prova.prezzi (
  ticker  text not null,
  slot    timestamptz not null,
  prezzo  numeric(12, 4) not null,
  run_key text not null,
  primary key (ticker, slot)
);

alter table prova.comunicati enable row level security;
alter table prova.prezzi enable row level security;
