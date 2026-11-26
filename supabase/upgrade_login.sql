-- Run once in Supabase > SQL Editor (adds "log in with Telegram" for the web app)
create table if not exists link_tokens (
  token text primary key,
  telegram_id bigint,
  name text,
  created_at timestamptz not null default now()
);
alter table link_tokens enable row level security;
grant all on link_tokens to service_role;
