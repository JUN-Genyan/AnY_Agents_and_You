-- Prepare on the invited device, then consume on the issuing host. The host
-- receives only a short-lived single-invite ticket, never the friend's bearer.
alter table any_cloud.directed_invites
  add column if not exists ticket_hash text,
  add column if not exists ticket_until timestamptz,
  add column if not exists ticket_recipient_session text,
  add column if not exists ticket_host uuid;

create or replace function public.any_cloud_invite_ticket(p_action text, p_token text, p_data jsonb)
returns jsonb language plpgsql security definer set search_path = '' as $$
declare
  dev any_cloud.devices%rowtype;
  inv any_cloud.directed_invites%rowtype;
  host_install uuid;
  relay_slug text;
  ticket text;
begin
  select * into dev from any_cloud.devices
    where token_hash = any_cloud.digest(p_token) and revoked_at is null and expires_at > now();
  if not found then return jsonb_build_object('error', 'signed_out'); end if;
  select * into inv from any_cloud.directed_invites
    where code_hash = any_cloud.digest(p_data->>'code') for update;
  if not found then return jsonb_build_object('error', 'invite_invalid'); end if;
  if p_action = 'directed_invite_prepare' then
    if inv.to_account <> dev.account then return jsonb_build_object('error', 'account_mismatch'); end if;
  elsif p_action = 'directed_invite_claim' then
    if inv.from_account <> dev.account or inv.host_id is distinct from p_data->>'host_id'
       or inv.id::text is distinct from p_data->>'invite_id' then
      return jsonb_build_object('error', 'account_mismatch');
    end if;
  else
    return jsonb_build_object('error', 'invalid_action');
  end if;
  if inv.revoked_at is not null then return jsonb_build_object('error', 'invite_revoked'); end if;
  if inv.redeemed_at is not null then return jsonb_build_object('error', 'invite_used'); end if;
  if inv.expires_at <= clock_timestamp() then return jsonb_build_object('error', 'invite_expired'); end if;
  if exists (select 1 from any_cloud.blocks where
      (blocker = inv.from_account and blocked = inv.to_account) or
      (blocker = inv.to_account and blocked = inv.from_account)) then
    return jsonb_build_object('error', 'blocked');
  end if;

  select h.installation, r.slug into host_install, relay_slug
    from any_cloud.workspace_hosts h join any_cloud.relay_hosts r
      on r.account = h.account and r.installation = h.installation
    where h.host_id = inv.host_id and h.account = inv.from_account
      and h.online_until > now() and r.online_until > now()
      and exists (select 1 from any_cloud.devices d where d.account = h.account
          and d.installation = h.installation and d.revoked_at is null and d.expires_at > now());
  if not found then return jsonb_build_object('error', 'host_offline'); end if;
  if p_action = 'directed_invite_prepare' then
    ticket := gen_random_uuid()::text || gen_random_uuid()::text;
    update any_cloud.directed_invites set ticket_hash = any_cloud.digest(ticket),
      ticket_until = clock_timestamp() + interval '60 seconds',
      ticket_recipient_session = dev.token_hash, ticket_host = host_install where id = inv.id;
    return jsonb_build_object('ok', true, 'ticket', ticket, 'slug', relay_slug, 'invite_id', inv.id);
  end if;

  if inv.ticket_hash is null or inv.ticket_hash is distinct from any_cloud.digest(p_data->>'ticket')
     or inv.ticket_until is null or inv.ticket_until <= clock_timestamp()
     or inv.ticket_host is distinct from dev.installation or host_install <> dev.installation
     or not exists (select 1 from any_cloud.devices d where d.account = inv.to_account
         and d.token_hash = inv.ticket_recipient_session and d.revoked_at is null and d.expires_at > now()) then
    return jsonb_build_object('error', 'ticket_invalid');
  end if;
  update any_cloud.directed_invites set redeemed_at = clock_timestamp(), ticket_hash = null,
    ticket_until = null, ticket_recipient_session = null, ticket_host = null where id = inv.id;
  return jsonb_build_object('ok', true, 'invite_id', inv.id, 'from_account', inv.from_account,
      'to_account', inv.to_account, 'host_id', inv.host_id, 'room_id', inv.room_id, 'scope', inv.scope,
      'handle', coalesce((select handle from any_cloud.user_profiles where account = inv.to_account), ''),
      'display_name', coalesce((select display_name from any_cloud.user_profiles where account = inv.to_account), ''));
end;
$$;
revoke all on function public.any_cloud_invite_ticket(text,text,jsonb) from public, anon, authenticated;
grant execute on function public.any_cloud_invite_ticket(text,text,jsonb) to service_role;
