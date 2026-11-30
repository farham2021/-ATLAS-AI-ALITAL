-- Market research data is public. Delivery claims are private to the analysis worker.
create table public.atlas_liquidity_signals (
  id bigint generated always as identity primary key,
  model_version text not null,
  venue text not null,
  symbol text not null,
  timeframe text not null check (timeframe in ('1h','4h')),
  candle_close timestamptz not null,
  status text not null check (status in ('early_warning','watch','unavailable','invalidated')),
  direction text check (direction in ('LONG','SHORT')),
  quant_score numeric check (quant_score between 0 and 100),
  alert boolean not null,
  details jsonb not null check (jsonb_typeof(details) = 'object'),
  constraint atlas_liquidity_signal_bar unique (venue,symbol,timeframe,candle_close,model_version),
  check ((status = 'early_warning') = alert),
  check (not alert or (quant_score is not null and direction is not null))
);
create index atlas_liquidity_recent on public.atlas_liquidity_signals (timeframe,candle_close desc);
create index atlas_liquidity_warnings on public.atlas_liquidity_signals (candle_close desc) where alert;
alter table public.atlas_liquidity_signals enable row level security;
revoke all on public.atlas_liquidity_signals from public, anon, authenticated;
grant select on public.atlas_liquidity_signals to anon, authenticated;
grant select,insert,update on public.atlas_liquidity_signals to service_role;
grant usage on sequence public.atlas_liquidity_signals_id_seq to service_role;
create policy market_research_read on public.atlas_liquidity_signals for select to anon, authenticated using (true);

create table public.atlas_liquidity_deliveries (
  signal_id bigint not null references public.atlas_liquidity_signals(id),
  destination_hash text not null check (destination_hash ~ '^[0-9a-f]{64}$'),
  claim_token uuid not null,
  state text not null check (state in ('sending','sent','retry','unknown','rejected')),
  updated_at timestamptz not null default now(),
  retry_at timestamptz,
  message_id bigint,
  primary key (signal_id,destination_hash),
  check (state <> 'sent' or (message_id is not null and message_id > 0))
);
create index atlas_liquidity_claim_token on public.atlas_liquidity_deliveries (claim_token);
alter table public.atlas_liquidity_deliveries enable row level security;
revoke all on public.atlas_liquidity_deliveries from public, anon, authenticated;
grant select,insert,update on public.atlas_liquidity_deliveries to service_role;

create function public.atlas_save_liquidity(p_rows jsonb)
returns bigint language sql set search_path = '' as $$
  with saved as (
    insert into public.atlas_liquidity_signals as s
      (model_version,venue,symbol,timeframe,candle_close,status,direction,quant_score,alert,details)
    select r.* from jsonb_to_recordset(p_rows) as r(model_version text,venue text,symbol text,timeframe text,
      candle_close timestamptz,status text,direction text,quant_score numeric,alert boolean,details jsonb)
    where candle_close <= statement_timestamp()
    on conflict on constraint atlas_liquidity_signal_bar do update set
      status=excluded.status, direction=excluded.direction, quant_score=excluded.quant_score,
      alert=excluded.alert, details=excluded.details
    where s.status='unavailable' and excluded.quant_score is not null
    returning id
  ) select count(*) from saved
$$;

create function public.atlas_liquidity_latest(p_timeframe text default '1h')
returns setof public.atlas_liquidity_signals language sql stable set search_path = '' as $$
  select latest.* from (
    select distinct on (s.venue,s.symbol) s.* from public.atlas_liquidity_signals s
    where s.timeframe=p_timeframe and s.model_version='liquidity-quant-v1'
      and s.candle_close between now()-interval '48 hours' and now()
    order by s.venue,s.symbol,s.candle_close desc
  ) latest order by latest.candle_close desc, latest.alert desc, latest.symbol
$$;

-- Claim before calling Telegram. A lost HTTP response must never cause an automatic duplicate.
create function public.atlas_claim_liquidity(p_destination text, p_token uuid, p_limit integer default 7)
returns setof public.atlas_liquidity_signals language sql set search_path = '' as $$
  with candidates as (
    select s.id from public.atlas_liquidity_signals s
    left join public.atlas_liquidity_deliveries d on d.signal_id=s.id and d.destination_hash=p_destination
    where s.alert and s.model_version='liquidity-quant-v1'
      and s.candle_close between now()-interval '55 minutes' and now()
      and (d.signal_id is null or (d.state='retry' and d.retry_at<=now()))
    order by s.candle_close desc, abs(s.quant_score-50) desc,s.id
    limit greatest(0,least(p_limit,7))
  ), claimed as (
    insert into public.atlas_liquidity_deliveries as d(signal_id,destination_hash,claim_token,state)
    select id,p_destination,p_token,'sending' from candidates
    on conflict (signal_id,destination_hash) do update set
      claim_token=excluded.claim_token,state='sending',updated_at=now(),retry_at=null
    where d.state='retry' and d.retry_at<=now()
    returning signal_id
  )
  select s.* from public.atlas_liquidity_signals s join claimed c on c.signal_id=s.id
  order by abs(s.quant_score-50) desc,s.id
$$;
revoke all on function public.atlas_save_liquidity(jsonb), public.atlas_claim_liquidity(text,uuid,integer),
  public.atlas_liquidity_latest(text) from public, anon, authenticated;
grant execute on function public.atlas_save_liquidity(jsonb), public.atlas_claim_liquidity(text,uuid,integer)
  to service_role;
grant execute on function public.atlas_liquidity_latest(text) to anon, authenticated, service_role;
