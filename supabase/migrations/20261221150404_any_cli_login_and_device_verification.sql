-- A new login rotates token_hash even on the same installation. Never extend
-- this window on use, or share it with another device on the same account.
alter table any_cloud.devices add column verified_token_hash text,
  add column verified_until timestamptz;

create or replace function public.any_cloud_revoke_device(p_token text, p_id uuid, p_subject text)
returns jsonb language plpgsql security definer set search_path = '' as $$
declare
  actor any_cloud.devices;
  account_id uuid;
  subject_id text;
begin
  select account into account_id from any_cloud.devices where token_hash = any_cloud.digest(p_token);
  if not found then return '{"error":"signed_out"}'; end if;
  perform 1 from any_cloud.accounts where id = account_id for update;
  select * into actor from any_cloud.devices
    where account = account_id and token_hash = any_cloud.digest(p_token)
      and revoked_at is null and expires_at > now();
  if not found then return '{"error":"signed_out"}'; end if;
  if p_id = actor.installation or not exists (
    select from any_cloud.devices
      where account = account_id and installation = p_id and revoked_at is null and expires_at > now()
  ) then return '{"error":"device_unavailable"}'; end if;
  if p_subject is null then
    select subject into subject_id from any_cloud.identities
      where account = account_id and provider = 'supabase' order by subject limit 1;
    if not found then return '{"error":"reauth_unavailable"}'; end if;
    return jsonb_build_object('subject', subject_id, 'verified',
      coalesce(actor.verified_token_hash = actor.token_hash and actor.verified_until > now(), false));
  end if;
  if p_subject = '' then
    if actor.verified_token_hash is distinct from actor.token_hash
       or coalesce(actor.verified_until <= now(), true) then
      return '{"error":"reauth_required"}';
    end if;
  elsif not exists (
    select from any_cloud.identities where account = account_id and provider = 'supabase' and subject = p_subject
  ) then return '{"error":"invalid_code"}'; end if;
  if p_subject <> '' then
    update any_cloud.devices set verified_token_hash = actor.token_hash,
      verified_until = now() + interval '10 minutes'
      where account = account_id and installation = actor.installation;
  end if;
  return public.any_cloud_device('revoke', p_token, jsonb_build_object('id', p_id));
end
$$;

revoke all on function public.any_cloud_revoke_device(text,uuid,text) from public, anon, authenticated;
grant execute on function public.any_cloud_revoke_device(text,uuid,text) to service_role;

-- Browser knows only the user code. The polling key and PKCE verifier stay
-- with the initiating terminal. No cloud session token is stored here.
create table any_cloud.cli_logins (
  user_hash text primary key,
  poll_hash text unique not null,
  provider text not null,
  label text not null,
  challenge text not null,
  auth_code uuid,
  expires_at timestamptz not null default now() + interval '5 minutes'
);
alter table any_cloud.cli_logins enable row level security;
create index on any_cloud.cli_logins(expires_at);
revoke all on any_cloud.cli_logins from public, anon, authenticated;
grant usage on schema any_cloud to service_role;
grant select, insert, update, delete on any_cloud.cli_logins to service_role;

create function public.any_cloud_cli_login(p_action text, p_data jsonb)
returns jsonb language plpgsql security invoker set search_path = '' as $$
declare
  attempt any_cloud.cli_logins;
  user_hash_value text := any_cloud.digest(p_data->>'user_code');
  poll_hash_value text := any_cloud.digest(p_data->>'key');
begin
  if p_action = 'create' then
    delete from any_cloud.cli_logins where expires_at <= now();
    insert into any_cloud.cli_logins(user_hash, poll_hash, provider, label, challenge)
      values(user_hash_value, poll_hash_value, p_data->>'provider', p_data->>'name', p_data->>'challenge');
    return '{"ok":true}';
  elsif p_action in ('poll','cancel') then
    select * into attempt from any_cloud.cli_logins
      where poll_hash = poll_hash_value and expires_at > now() for update;
    if not found then return '{"error":"oauth_expired"}'; end if;
    if p_action = 'poll' and attempt.auth_code is null then return '{"status":"pending"}'; end if;
    delete from any_cloud.cli_logins where poll_hash = poll_hash_value;
    if p_action = 'cancel' then return '{"ok":true}'; end if;
    return jsonb_build_object('code', attempt.auth_code);
  elsif p_action in ('check','complete') then
    select * into attempt from any_cloud.cli_logins where user_hash = user_hash_value
      and expires_at > now() and auth_code is null for update;
    if not found then return '{"error":"oauth_expired"}'; end if;
    if p_action = 'check' then
      return jsonb_build_object('provider',attempt.provider,'name',attempt.label,'challenge',attempt.challenge);
    end if;
    update any_cloud.cli_logins set auth_code = (p_data->>'code')::uuid where user_hash = user_hash_value;
    return '{"ok":true}';
  end if;
  return '{"error":"invalid_request"}';
end
$$;
revoke all on function public.any_cloud_cli_login(text,jsonb) from public, anon, authenticated;
grant execute on function public.any_cloud_cli_login(text,jsonb) to service_role;
