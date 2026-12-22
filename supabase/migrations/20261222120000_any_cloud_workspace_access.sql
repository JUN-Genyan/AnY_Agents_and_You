-- Same-account cross-device workspace host directory, device trust, and single-use access tickets.
-- Strictly additive migration: preserves all existing cloud tables, RPCs, and legacy client compatibility.
-- Never stores room titles, message bodies, filesystem paths, drafts, or model credentials in cloud.

create table if not exists any_cloud.workspace_hosts (
  host_id text primary key check (host_id ~ '^host_[0-9a-f]{24}$'),
  account uuid not null references any_cloud.accounts(id) on delete cascade,
  installation uuid not null,
  label text not null check (length(trim(label)) between 1 and 60),
  sharing_mode text not null default 'local_only' check (sharing_mode in ('local_only', 'view_only', 'view_post')),
  allow_ai boolean not null default false,
  allow_create boolean not null default false,
  policy_revision integer not null default 1 check (policy_revision >= 1),
  account_epoch integer not null default 1 check (account_epoch >= 1),
  app_version text not null default '',
  api_revision integer not null default 3,
  capabilities jsonb not null default '{}'::jsonb,
  route_url text not null default '',
  online_until timestamptz not null default to_timestamp(0),
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);

create index if not exists idx_workspace_hosts_account_online
  on any_cloud.workspace_hosts (account, online_until desc, updated_at desc);
create index if not exists idx_workspace_hosts_account_install
  on any_cloud.workspace_hosts (account, installation);

-- Dedicated self-access device trust, strictly separate from 10-minute device-revoke reauth.
create table if not exists any_cloud.workspace_trust (
  account uuid not null references any_cloud.accounts(id) on delete cascade,
  installation uuid not null,
  token_hash text not null,
  trusted_method text not null check (trusted_method in ('email_otp', 'trusted_device', 'recent_login')),
  trusted_at timestamptz not null default now(),
  expires_at timestamptz not null default now() + interval '30 days',
  revoked_at timestamptz,
  primary key (account, installation)
);

create index if not exists idx_workspace_trust_expires
  on any_cloud.workspace_trust (account, expires_at);

-- Single-use 60s workspace access tickets. Only SHA-256 digest is stored.
create table if not exists any_cloud.workspace_tickets (
  ticket_hash text primary key,
  account uuid not null references any_cloud.accounts(id) on delete cascade,
  source_installation uuid not null,
  source_token_hash text not null,
  source_label text not null check (length(trim(source_label)) between 1 and 60),
  target_host_id text not null references any_cloud.workspace_hosts(host_id) on delete cascade,
  purpose text not null default 'workspace_session' check (purpose in ('workspace_session', 'workspace_renew')),
  max_scope text not null check (max_scope in ('view_only', 'view_post')),
  allow_ai boolean not null default false,
  allow_create boolean not null default false,
  policy_revision integer not null,
  account_epoch integer not null,
  expires_at timestamptz not null default now() + interval '60 seconds',
  redeemed_at timestamptz,
  created_at timestamptz not null default now()
);

create index if not exists idx_workspace_tickets_expires
  on any_cloud.workspace_tickets (expires_at);
create index if not exists idx_workspace_tickets_rate
  on any_cloud.workspace_tickets (account, source_installation, created_at desc);

create table if not exists any_cloud.workspace_audit (
  id bigint generated always as identity primary key,
  account uuid not null references any_cloud.accounts(id) on delete cascade,
  actor_installation uuid not null,
  target_host_id text not null default '',
  action text not null,
  outcome text not null,
  created_at timestamptz not null default now()
);

create index if not exists idx_workspace_audit_account_created
  on any_cloud.workspace_audit (account, created_at desc);

alter table any_cloud.workspace_hosts enable row level security;
alter table any_cloud.workspace_trust enable row level security;
alter table any_cloud.workspace_tickets enable row level security;
alter table any_cloud.workspace_audit enable row level security;

revoke all on any_cloud.workspace_hosts from public, anon, authenticated;
revoke all on any_cloud.workspace_trust from public, anon, authenticated;
revoke all on any_cloud.workspace_tickets from public, anon, authenticated;
revoke all on any_cloud.workspace_audit from public, anon, authenticated;

grant select, insert, update, delete on any_cloud.workspace_hosts to service_role;
grant select, insert, update, delete on any_cloud.workspace_trust to service_role;
grant select, insert, update, delete on any_cloud.workspace_tickets to service_role;
grant select, insert, update, delete on any_cloud.workspace_audit to service_role;
grant usage, select on sequence any_cloud.workspace_audit_id_seq to service_role;

create or replace function public.any_cloud_workspace(p_action text, p_token text, p_data jsonb)
returns jsonb language plpgsql security definer set search_path = '' as $$
declare
  actor any_cloud.devices;
  host_row any_cloud.workspace_hosts;
  trust_row any_cloud.workspace_trust;
  ticket_row any_cloud.workspace_tickets;
  source_dev any_cloud.devices;
  v_host_id text;
  v_label text;
  v_sharing text;
  v_allow_ai boolean;
  v_allow_create boolean;
  v_policy_rev integer;
  v_route_url text;
  v_app_version text;
  v_api_rev integer;
  v_caps jsonb;
  v_rebind boolean;
  v_trusted boolean;
  v_req_scope text;
  v_max_scope text;
  v_ticket_hash text;
  v_recent_count integer;
  v_subject text;
  v_target_install uuid;
  v_lease_seconds integer;
begin
  select * into actor from any_cloud.devices where token_hash = any_cloud.digest(p_token);
  if not found then return '{"error":"signed_out"}'; end if;
  if p_action in ('register', 'heartbeat', 'offline', 'policy', 'trust_grant', 'access_issue', 'access_redeem', 'device_revoked') then
    perform 1 from any_cloud.accounts where id = actor.account for update;
  end if;
  select * into actor from any_cloud.devices
    where token_hash = any_cloud.digest(p_token) and revoked_at is null and expires_at > now();
  if not found then return '{"error":"signed_out"}'; end if;

  case p_action
  when 'register', 'heartbeat', 'policy' then
    v_host_id := trim(coalesce(p_data->>'host_id', ''));
    if v_host_id !~ '^host_[0-9a-f]{24}$' then
      return '{"error":"invalid_request"}';
    end if;
    v_label := left(trim(coalesce(nullif(trim(coalesce(p_data->>'label', '')), ''), actor.label, 'AnY 主机')), 60);
    if length(v_label) = 0 then v_label := 'AnY 主机'; end if;
    v_sharing := coalesce(nullif(trim(coalesce(p_data->>'sharing_mode', '')), ''), 'local_only');
    if v_sharing not in ('local_only', 'view_only', 'view_post') then
      return '{"error":"invalid_request"}';
    end if;
    v_allow_ai := coalesce((p_data->>'allow_ai')::boolean, false) and (v_sharing = 'view_post');
    v_allow_create := coalesce((p_data->>'allow_create')::boolean, false) and (v_sharing = 'view_post');
    v_policy_rev := greatest(1, coalesce((p_data->>'policy_revision')::integer, 1));
    v_route_url := left(trim(coalesce(p_data->>'route_url', '')), 300);
    if v_route_url <> '' and v_route_url !~ '^https?://[a-zA-Z0-9._:-]+$' then
      return '{"error":"invalid_request"}';
    end if;
    v_app_version := left(trim(coalesce(p_data->>'app_version', '')), 32);
    v_api_rev := greatest(1, coalesce((p_data->>'api_revision')::integer, 3));
    v_caps := case when jsonb_typeof(p_data->'capabilities') = 'object' then p_data->'capabilities' else '{}'::jsonb end;
    v_rebind := coalesce((p_data->>'rebind')::boolean, false);
    v_lease_seconds := least(300, greatest(30, coalesce((p_data->>'lease_seconds')::integer, 150)));

    select * into host_row from any_cloud.workspace_hosts where host_id = v_host_id for update;
    if found then
      if host_row.account <> actor.account then
        if not v_rebind then
          return '{"error":"host_bound_other_account"}';
        end if;
        delete from any_cloud.workspace_tickets where target_host_id = v_host_id;
        update any_cloud.workspace_hosts
          set account = actor.account,
              installation = actor.installation,
              label = v_label,
              sharing_mode = v_sharing,
              allow_ai = v_allow_ai,
              allow_create = v_allow_create,
              policy_revision = greatest(host_row.policy_revision + 1, v_policy_rev),
              account_epoch = host_row.account_epoch + 1,
              app_version = case when v_app_version <> '' then v_app_version else host_row.app_version end,
              api_revision = v_api_rev,
              capabilities = v_caps,
              route_url = case when p_data ? 'route_url' then v_route_url else host_row.route_url end,
              online_until = now() + make_interval(secs => v_lease_seconds),
              updated_at = now()
          where host_id = v_host_id
          returning * into host_row;
      else
        if host_row.installation <> actor.installation and not v_rebind then
          -- Same account, new installation on same workspace directory: bump epoch for clean re-association.
          delete from any_cloud.workspace_tickets where target_host_id = v_host_id;
        end if;
        update any_cloud.workspace_hosts
          set installation = actor.installation,
              label = v_label,
              sharing_mode = v_sharing,
              allow_ai = v_allow_ai,
              allow_create = v_allow_create,
              policy_revision = greatest(host_row.policy_revision, v_policy_rev),
              account_epoch = case when host_row.installation <> actor.installation then host_row.account_epoch + 1 else host_row.account_epoch end,
              app_version = case when v_app_version <> '' then v_app_version else host_row.app_version end,
              api_revision = v_api_rev,
              capabilities = v_caps,
              route_url = case when p_data ? 'route_url' then v_route_url else host_row.route_url end,
              online_until = now() + make_interval(secs => v_lease_seconds),
              updated_at = now()
          where host_id = v_host_id
          returning * into host_row;
      end if;
    else
      insert into any_cloud.workspace_hosts(
        host_id, account, installation, label, sharing_mode, allow_ai, allow_create,
        policy_revision, account_epoch, app_version, api_revision, capabilities, route_url,
        online_until, created_at, updated_at
      ) values (
        v_host_id, actor.account, actor.installation, v_label, v_sharing, v_allow_ai, v_allow_create,
        v_policy_rev, 1, v_app_version, v_api_rev, v_caps, v_route_url,
        now() + make_interval(secs => v_lease_seconds), now(), now()
      ) returning * into host_row;
    end if;

    insert into any_cloud.workspace_audit(account, actor_installation, target_host_id, action, outcome)
      values (actor.account, actor.installation, v_host_id, p_action, host_row.sharing_mode);

    return jsonb_build_object(
      'ok', true,
      'host_id', host_row.host_id,
      'account', host_row.account,
      'policy_revision', host_row.policy_revision,
      'account_epoch', host_row.account_epoch,
      'sharing_mode', host_row.sharing_mode,
      'allow_ai', host_row.allow_ai,
      'allow_create', host_row.allow_create,
      'online_until', host_row.online_until
    );

  when 'offline' then
    v_host_id := trim(coalesce(p_data->>'host_id', ''));
    update any_cloud.workspace_hosts
      set online_until = to_timestamp(0),
          updated_at = now()
      where account = actor.account
        and installation = actor.installation
        and (v_host_id = '' or host_id = v_host_id);
    return '{"ok":true}';

  when 'device_revoked' then
    v_target_install := coalesce(nullif(trim(coalesce(p_data->>'installation', '')), '')::uuid, actor.installation);
    update any_cloud.workspace_hosts
      set online_until = to_timestamp(0),
          account_epoch = account_epoch + 1,
          updated_at = now()
      where account = actor.account and installation = v_target_install;
    update any_cloud.workspace_trust
      set revoked_at = now()
      where account = actor.account and installation = v_target_install and revoked_at is null;
    delete from any_cloud.workspace_tickets
      where account = actor.account and source_installation = v_target_install;
    return '{"ok":true}';

  when 'list_hosts' then
    select * into trust_row from any_cloud.workspace_trust
      where account = actor.account
        and installation = actor.installation
        and token_hash = actor.token_hash
        and revoked_at is null
        and expires_at > now();
    v_trusted := found;

    return jsonb_build_object(
      'account', actor.account,
      'trusted', v_trusted,
      'current_installation', actor.installation,
      'hosts', coalesce((
        select jsonb_agg(item order by item->>'current' desc, (item->>'online')::boolean desc, item->>'last_seen' desc)
        from (
          select jsonb_build_object(
            'host_id', wh.host_id,
            'installation', wh.installation,
            'label', wh.label,
            'current', wh.installation = actor.installation,
            'sharing_mode', wh.sharing_mode,
            'allow_ai', wh.allow_ai,
            'allow_create', wh.allow_create,
            'policy_revision', wh.policy_revision,
            'account_epoch', wh.account_epoch,
            'app_version', wh.app_version,
            'api_revision', wh.api_revision,
            'capabilities', wh.capabilities,
            'route_url', coalesce(nullif(wh.route_url, ''), rh.public_url, ''),
            'online', (wh.online_until > now()) or coalesce(rh.online_until > now(), false),
            'last_seen', greatest(wh.updated_at, coalesce(rh.updated_at, wh.updated_at)),
            'status', case
              when wh.installation = actor.installation then 'LOCAL'
              when wh.sharing_mode = 'local_only' then 'SHARING_DISABLED'
              when not ((wh.online_until > now()) or coalesce(rh.online_until > now(), false)) then 'HOST_OFFLINE'
              when coalesce(nullif(wh.route_url, ''), rh.public_url, '') = '' then 'RELAY_UNREACHABLE'
              when not v_trusted then 'TRUST_REQUIRED'
              else 'AUTHORIZED'
            end
          ) as item
          from any_cloud.workspace_hosts wh
          join any_cloud.devices d
            on d.account = wh.account and d.installation = wh.installation
          left join any_cloud.relay_hosts rh
            on rh.account = wh.account and rh.installation = wh.installation
          where wh.account = actor.account
            and d.revoked_at is null
            and d.expires_at > now()

          union all

          -- Legacy hosts that have relay_hosts but have not upgraded to workspace_hosts yet.
          select jsonb_build_object(
            'host_id', 'legacy_' || replace(rh.installation::text, '-', ''),
            'installation', rh.installation,
            'label', rh.label,
            'current', rh.installation = actor.installation,
            'sharing_mode', 'legacy',
            'allow_ai', false,
            'allow_create', false,
            'policy_revision', 0,
            'account_epoch', 0,
            'app_version', '',
            'api_revision', 3,
            'capabilities', '{}'::jsonb,
            'route_url', rh.public_url,
            'online', rh.online_until > now(),
            'last_seen', rh.updated_at,
            'status', case
              when rh.installation = actor.installation then 'LOCAL'
              when rh.online_until > now() then 'CLIENT_TOO_OLD'
              else 'HOST_OFFLINE'
            end
          ) as item
          from any_cloud.relay_hosts rh
          join any_cloud.devices d
            on d.account = rh.account and d.installation = rh.installation
          where rh.account = actor.account
            and d.revoked_at is null
            and d.expires_at > now()
            and not exists (
              select 1 from any_cloud.workspace_hosts wh2
              where wh2.account = rh.account and wh2.installation = rh.installation
            )
        ) combined
      ), '[]'::jsonb)
    );

  when 'access_prepare' then
    select * into trust_row from any_cloud.workspace_trust
      where account = actor.account
        and installation = actor.installation
        and token_hash = actor.token_hash
        and revoked_at is null
        and expires_at > now();
    v_trusted := found;
    select subject into v_subject from any_cloud.identities
      where account = actor.account and provider = 'supabase' order by subject limit 1;
    return jsonb_build_object(
      'ok', true,
      'trusted', v_trusted,
      'installation', actor.installation,
      'subject', coalesce(v_subject, ''),
      'has_trusted_peer', exists(
        select 1 from any_cloud.workspace_trust wt
        join any_cloud.devices d2 on d2.account = wt.account and d2.installation = wt.installation
        where wt.account = actor.account
          and wt.installation <> actor.installation
          and wt.token_hash = d2.token_hash
          and wt.revoked_at is null and wt.expires_at > now()
          and d2.revoked_at is null and d2.expires_at > now()
      )
    );

  when 'trust_grant' then
    v_req_scope := trim(coalesce(p_data->>'method', ''));
    if v_req_scope not in ('email_otp', 'trusted_device', 'recent_login') then
      return '{"error":"invalid_request"}';
    end if;
    if v_req_scope = 'trusted_device' then
      -- Caller must already be a trusted device approving another installation on the same account.
      select * into trust_row from any_cloud.workspace_trust
        where account = actor.account and installation = actor.installation
          and token_hash = actor.token_hash and revoked_at is null and expires_at > now();
      if not found then
        return '{"error":"TRUST_REQUIRED"}';
      end if;
      v_target_install := nullif(trim(coalesce(p_data->>'target_installation', '')), '')::uuid;
      if v_target_install is null then return '{"error":"invalid_request"}'; end if;
      select * into source_dev from any_cloud.devices
        where account = actor.account and installation = v_target_install
          and revoked_at is null and expires_at > now();
      if not found then return '{"error":"device_unavailable"}'; end if;
      insert into any_cloud.workspace_trust(account, installation, token_hash, trusted_method, trusted_at, expires_at, revoked_at)
        values (actor.account, source_dev.installation, source_dev.token_hash, 'trusted_device', now(), now() + interval '30 days', null)
        on conflict (account, installation) do update
        set token_hash = excluded.token_hash, trusted_method = excluded.trusted_method,
            trusted_at = now(), expires_at = excluded.expires_at, revoked_at = null;
      insert into any_cloud.workspace_audit(account, actor_installation, action, outcome)
        values (actor.account, actor.installation, 'trust_grant_peer', 'ok');
      return '{"ok":true,"trusted":true}';
    end if;

    insert into any_cloud.workspace_trust(account, installation, token_hash, trusted_method, trusted_at, expires_at, revoked_at)
      values (actor.account, actor.installation, actor.token_hash, v_req_scope, now(), now() + interval '30 days', null)
      on conflict (account, installation) do update
      set token_hash = excluded.token_hash, trusted_method = excluded.trusted_method,
          trusted_at = now(), expires_at = excluded.expires_at, revoked_at = null;
    insert into any_cloud.workspace_audit(account, actor_installation, action, outcome)
      values (actor.account, actor.installation, 'trust_grant_' || v_req_scope, 'ok');
    return '{"ok":true,"trusted":true}';

  when 'access_issue' then
    v_host_id := trim(coalesce(p_data->>'host_id', ''));
    v_ticket_hash := trim(coalesce(p_data->>'ticket_hash', ''));
    if v_host_id !~ '^host_[0-9a-f]{24}$' or length(v_ticket_hash) <> 64 then
      return '{"error":"invalid_request"}';
    end if;
    select * into trust_row from any_cloud.workspace_trust
      where account = actor.account and installation = actor.installation
        and token_hash = actor.token_hash and revoked_at is null and expires_at > now();
    if not found then
      return '{"error":"TRUST_REQUIRED"}';
    end if;

    select * into host_row from any_cloud.workspace_hosts where host_id = v_host_id;
    if not found or host_row.account <> actor.account then
      return '{"error":"ACCESS_REVOKED"}';
    end if;
    if not exists (
      select 1 from any_cloud.devices d
      where d.account = host_row.account and d.installation = host_row.installation
        and d.revoked_at is null and d.expires_at > now()
    ) then
      return '{"error":"HOST_OFFLINE"}';
    end if;
    if host_row.sharing_mode = 'local_only' then
      return '{"error":"SHARING_DISABLED"}';
    end if;
    if host_row.online_until <= now() then
      return '{"error":"HOST_OFFLINE"}';
    end if;

    delete from any_cloud.workspace_tickets where expires_at <= now() - interval '5 minutes';
    select count(*) into v_recent_count from any_cloud.workspace_tickets
      where account = actor.account and source_installation = actor.installation
        and created_at > now() - interval '60 seconds';
    if v_recent_count >= 30 then
      return '{"error":"rate_limited"}';
    end if;

    v_req_scope := coalesce(nullif(trim(coalesce(p_data->>'scope', '')), ''), host_row.sharing_mode);
    v_max_scope := case
      when host_row.sharing_mode = 'view_only' or v_req_scope = 'view_only' then 'view_only'
      else 'view_post'
    end;
    v_allow_ai := host_row.allow_ai and v_max_scope = 'view_post' and coalesce((p_data->>'allow_ai')::boolean, false);
    v_allow_create := host_row.allow_create and v_max_scope = 'view_post';

    insert into any_cloud.workspace_tickets(
      ticket_hash, account, source_installation, source_token_hash, source_label,
      target_host_id, purpose, max_scope, allow_ai, allow_create,
      policy_revision, account_epoch, expires_at
    ) values (
      v_ticket_hash, actor.account, actor.installation, actor.token_hash, actor.label,
      host_row.host_id,
      case when p_data->>'purpose' = 'workspace_renew' then 'workspace_renew' else 'workspace_session' end,
      v_max_scope, v_allow_ai, v_allow_create,
      host_row.policy_revision, host_row.account_epoch, now() + interval '60 seconds'
    );

    insert into any_cloud.workspace_audit(account, actor_installation, target_host_id, action, outcome)
      values (actor.account, actor.installation, host_row.host_id, 'access_issue', v_max_scope);

    return jsonb_build_object(
      'ok', true,
      'host_id', host_row.host_id,
      'route_url', host_row.route_url,
      'max_scope', v_max_scope,
      'allow_ai', v_allow_ai,
      'allow_create', v_allow_create,
      'policy_revision', host_row.policy_revision,
      'account_epoch', host_row.account_epoch,
      'expires_in', 60
    );

  when 'access_redeem' then
    v_host_id := trim(coalesce(p_data->>'host_id', ''));
    v_ticket_hash := trim(coalesce(p_data->>'ticket_hash', ''));
    if v_host_id !~ '^host_[0-9a-f]{24}$' or length(v_ticket_hash) <> 64 then
      return '{"error":"invalid_request"}';
    end if;
    select * into host_row from any_cloud.workspace_hosts where host_id = v_host_id;
    if not found or host_row.account <> actor.account or host_row.installation <> actor.installation then
      return '{"error":"ACCESS_REVOKED"}';
    end if;
    if host_row.sharing_mode = 'local_only' then
      return '{"error":"SHARING_DISABLED"}';
    end if;

    select * into ticket_row from any_cloud.workspace_tickets where ticket_hash = v_ticket_hash for update;
    if not found then
      return '{"error":"ACCESS_REVOKED"}';
    end if;
    if ticket_row.redeemed_at is not null or ticket_row.expires_at <= now() then
      return '{"error":"ACCESS_REVOKED"}';
    end if;
    if ticket_row.account <> host_row.account or ticket_row.target_host_id <> host_row.host_id then
      return '{"error":"ACCESS_REVOKED"}';
    end if;
    if ticket_row.account_epoch <> host_row.account_epoch or ticket_row.policy_revision <> host_row.policy_revision then
      return '{"error":"ACCESS_REVOKED"}';
    end if;

    select * into source_dev from any_cloud.devices
      where account = ticket_row.account
        and installation = ticket_row.source_installation
        and token_hash = ticket_row.source_token_hash
        and revoked_at is null
        and expires_at > now();
    if not found then
      return '{"error":"ACCOUNT_SIGNED_OUT"}';
    end if;
    if not exists (
      select 1 from any_cloud.workspace_trust wt
      where wt.account = ticket_row.account
        and wt.installation = ticket_row.source_installation
        and wt.token_hash = ticket_row.source_token_hash
        and wt.revoked_at is null and wt.expires_at > now()
    ) then
      return '{"error":"TRUST_REQUIRED"}';
    end if;

    update any_cloud.workspace_tickets set redeemed_at = now() where ticket_hash = v_ticket_hash;

    insert into any_cloud.workspace_audit(account, actor_installation, target_host_id, action, outcome)
      values (actor.account, actor.installation, host_row.host_id, 'access_redeem', ticket_row.max_scope);

    return jsonb_build_object(
      'ok', true,
      'account', ticket_row.account,
      'source_installation', ticket_row.source_installation,
      'source_label', source_dev.label,
      'max_scope', case when host_row.sharing_mode = 'view_only' then 'view_only' else ticket_row.max_scope end,
      'allow_ai', host_row.allow_ai and ticket_row.allow_ai,
      'allow_create', host_row.allow_create and ticket_row.allow_create,
      'policy_revision', host_row.policy_revision,
      'account_epoch', host_row.account_epoch
    );

  when 'session_check' then
    v_host_id := trim(coalesce(p_data->>'host_id', ''));
    v_target_install := nullif(trim(coalesce(p_data->>'source_installation', '')), '')::uuid;
    if v_host_id !~ '^host_[0-9a-f]{24}$' or v_target_install is null then
      return '{"error":"invalid_request"}';
    end if;
    select * into host_row from any_cloud.workspace_hosts where host_id = v_host_id;
    if not found or host_row.account <> actor.account or host_row.installation <> actor.installation then
      return '{"error":"ACCESS_REVOKED"}';
    end if;
    if host_row.sharing_mode = 'local_only' then
      return '{"error":"SHARING_DISABLED"}';
    end if;
    if coalesce((p_data->>'account_epoch')::integer, -1) <> host_row.account_epoch
       or coalesce((p_data->>'policy_revision')::integer, -1) <> host_row.policy_revision then
      return '{"error":"ACCESS_REVOKED"}';
    end if;
    select * into source_dev from any_cloud.devices
      where account = host_row.account and installation = v_target_install
        and revoked_at is null and expires_at > now();
    if not found then
      return '{"error":"ACCOUNT_SIGNED_OUT"}';
    end if;
    if not exists (
      select 1 from any_cloud.workspace_trust wt
      where wt.account = host_row.account and wt.installation = v_target_install
        and wt.token_hash = source_dev.token_hash
        and wt.revoked_at is null and wt.expires_at > now()
    ) then
      return '{"error":"TRUST_REQUIRED"}';
    end if;
    return jsonb_build_object(
      'ok', true,
      'account', host_row.account,
      'source_label', source_dev.label,
      'sharing_mode', host_row.sharing_mode,
      'allow_ai', host_row.allow_ai,
      'allow_create', host_row.allow_create,
      'policy_revision', host_row.policy_revision,
      'account_epoch', host_row.account_epoch
    );

  else
    return '{"error":"invalid_request"}';
  end case;
exception when invalid_text_representation then
  return '{"error":"invalid_request"}';
end
$$;

revoke all on function public.any_cloud_workspace(text,text,jsonb) from public, anon, authenticated;
grant execute on function public.any_cloud_workspace(text,text,jsonb) to service_role;
