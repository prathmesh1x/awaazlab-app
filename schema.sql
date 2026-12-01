-- Safe migration for existing AwaazLab Supabase database
alter table if exists public.user_usage
  add column if not exists is_blocked boolean not null default false,
  add column if not exists demo_used boolean not null default false,
  add column if not exists referral_code text,
  add column if not exists referred_by text,
  add column if not exists bonus_chars integer not null default 0,
  add column if not exists device_hash text;

create table if not exists public.generations (
  id uuid primary key default gen_random_uuid(),
  user_id uuid references auth.users(id) on delete cascade,
  voice text not null,
  lang text not null,
  chars integer not null,
  preview text not null default '',
  created_at timestamptz not null default now()
);

create table if not exists public.referrals (
  id uuid primary key default gen_random_uuid(),
  referrer_id uuid,
  referrer_email text not null default '',
  referred_id uuid,
  referred_email text not null default '',
  mode text not null default 'user',
  reward_chars integer not null default 0,
  commission_inr integer not null default 0,
  status text not null default 'credited',
  device_hash text not null default '',
  ip_addr text not null default '',
  created_at timestamptz not null default now()
);

create table if not exists public.creator_profiles (
  user_id uuid primary key,
  email text not null default '',
  bank_holder text not null default '',
  bank_account text not null default '',
  bank_ifsc text not null default '',
  upi_id text not null default '',
  payout_method text not null default 'upi',
  last_method_edit_at timestamptz,
  created_at timestamptz not null default now()
);

create table if not exists public.payout_requests (
  id uuid primary key default gen_random_uuid(),
  user_id uuid,
  email text not null default '',
  amount_inr integer not null,
  method text not null default 'upi',
  details jsonb not null default '{}'::jsonb,
  status text not null default 'pending',
  admin_note text not null default '',
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);

create table if not exists public.puranverse_orders (
  id uuid primary key default gen_random_uuid(),
  user_id uuid,
  email text not null default '',
  item_type text not null,
  amount_inr integer not null,
  payload_json jsonb not null default '{}'::jsonb,
  payment_id text not null default '',
  email_sent boolean not null default false,
  created_at timestamptz not null default now()
);

alter table if exists public.user_usage drop constraint if exists user_usage_plan_check;
alter table if exists public.subscriptions drop constraint if exists subscriptions_plan_check;
