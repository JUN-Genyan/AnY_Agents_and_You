-- Security fixes for GitHub Code Scanning Alerts #1 (CWE-639) and #2 (CWE-863):
-- 1. public.any_cloud_workspace: reject cross-account host_id takeover even when rebind=true,
--    and always clear stale workspace_tickets on same-account installation changes.
-- 2. public.any_cloud_social: enforce atomic single-use directed invite redemption (FOR UPDATE +
--    redeemed_at IS NULL guard) so revoked/removed contacts or downgraded members cannot replay codes.

CREATE OR REPLACE FUNCTION public.any_cloud_workspace(p_action text, p_token text, p_data jsonb)
 RETURNS jsonb
 LANGUAGE plpgsql
 SECURITY DEFINER
 SET search_path TO ''
AS $function$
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
        -- CWE-639: never allow transferring another account's host_id via a caller-supplied rebind flag.
        insert into any_cloud.workspace_audit(account, actor_installation, target_host_id, action, outcome)
          values (actor.account, actor.installation, v_host_id, p_action, 'host_bound_other_account');
        return '{"error":"host_bound_other_account"}';
      else
        if host_row.installation <> actor.installation then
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
$function$;

CREATE OR REPLACE FUNCTION public.any_cloud_social(p_action text, p_token text, p_data jsonb DEFAULT '{}'::jsonb)
 RETURNS jsonb
 LANGUAGE plpgsql
 SECURITY DEFINER
 SET search_path TO 'any_cloud', 'public', 'extensions'
AS $function$
DECLARE
    v_dev record;
    v_acc uuid;
    v_target uuid;
    v_a uuid;
    v_b uuid;
    v_handle text;
    v_name text;
    v_req record;
    v_inv record;
    v_code_hash text;
    v_days integer;
BEGIN
    SELECT d.account, d.installation, d.revoked_at, d.expires_at
      INTO v_dev
      FROM any_cloud.devices d
     WHERE d.token_hash = encode(digest(coalesce(p_token, ''), 'sha256'), 'hex')
     LIMIT 1;
    IF NOT FOUND OR v_dev.revoked_at IS NOT NULL OR v_dev.expires_at <= now() THEN
        RETURN jsonb_build_object('error', 'signed_out');
    END IF;
    v_acc := v_dev.account;

    IF p_action = 'profile_get' THEN
        INSERT INTO any_cloud.user_profiles (account, display_name)
        VALUES (v_acc, '')
        ON CONFLICT (account) DO NOTHING;
        RETURN (
            SELECT jsonb_build_object(
                'ok', true,
                'account_id', p.account::text,
                'handle', coalesce(p.handle, ''),
                'display_name', p.display_name,
                'allow_lookup', p.allow_lookup
            )
            FROM any_cloud.user_profiles p WHERE p.account = v_acc
        );
    END IF;

    IF p_action = 'profile_set' THEN
        v_handle := nullif(lower(trim(coalesce(p_data->>'handle', ''))), '');
        v_name := left(trim(coalesce(p_data->>'display_name', '')), 60);
        IF v_handle IS NOT NULL AND v_handle !~ '^[a-z0-9][a-z0-9._-]{2,31}$' THEN
            RETURN jsonb_build_object('error', 'invalid_handle', 'message', '用户名需为 3-32 位小写字母、数字或 ._-');
        END IF;
        BEGIN
            INSERT INTO any_cloud.user_profiles (account, handle, display_name, allow_lookup, updated_at)
            VALUES (v_acc, v_handle, v_name, coalesce((p_data->>'allow_lookup')::boolean, true), now())
            ON CONFLICT (account) DO UPDATE
               SET handle = coalesce(EXCLUDED.handle, any_cloud.user_profiles.handle),
                   display_name = CASE WHEN p_data ? 'display_name' THEN EXCLUDED.display_name ELSE any_cloud.user_profiles.display_name END,
                   allow_lookup = CASE WHEN p_data ? 'allow_lookup' THEN EXCLUDED.allow_lookup ELSE any_cloud.user_profiles.allow_lookup END,
                   updated_at = now();
        EXCEPTION WHEN unique_violation THEN
            RETURN jsonb_build_object('error', 'handle_taken', 'message', '该用户名已被占用');
        END;
        RETURN jsonb_build_object('ok', true, 'account_id', v_acc::text, 'handle', coalesce(v_handle, ''), 'display_name', v_name);
    END IF;

    IF p_action = 'user_lookup' THEN
        v_handle := lower(trim(coalesce(p_data->>'query', '')));
        IF v_handle = '' THEN
            RETURN jsonb_build_object('error', 'invalid_request');
        END IF;
        SELECT p.account, p.handle, p.display_name
          INTO v_req
          FROM any_cloud.user_profiles p
         WHERE p.allow_lookup = true
           AND (p.handle = v_handle OR p.account::text = v_handle)
         LIMIT 1;
        IF NOT FOUND THEN
            RETURN jsonb_build_object('ok', true, 'found', false);
        END IF;
        IF EXISTS (SELECT 1 FROM any_cloud.blocks WHERE blocker = v_req.account AND blocked = v_acc) THEN
            RETURN jsonb_build_object('ok', true, 'found', false);
        END IF;
        RETURN jsonb_build_object(
            'ok', true,
            'found', true,
            'user', jsonb_build_object(
                'account_id', v_req.account::text,
                'handle', coalesce(v_req.handle, ''),
                'display_name', coalesce(v_req.display_name, '')
            )
        );
    END IF;

    IF p_action = 'friend_request_send' THEN
        v_handle := lower(trim(coalesce(p_data->>'target', '')));
        SELECT p.account INTO v_target
          FROM any_cloud.user_profiles p
         WHERE p.account::text = v_handle OR p.handle = v_handle
         LIMIT 1;
        IF v_target IS NULL THEN
            BEGIN
                v_target := v_handle::uuid;
                IF NOT EXISTS (SELECT 1 FROM any_cloud.accounts WHERE id = v_target) THEN
                    v_target := NULL;
                END IF;
            EXCEPTION WHEN invalid_text_representation THEN
                v_target := NULL;
            END;
        END IF;
        IF v_target IS NULL THEN
            RETURN jsonb_build_object('error', 'user_not_found', 'message', '未找到目标账号');
        END IF;
        IF v_target = v_acc THEN
            RETURN jsonb_build_object('error', 'self_request', 'message', '不能添加自己为好友');
        END IF;
        IF EXISTS (SELECT 1 FROM any_cloud.blocks WHERE (blocker = v_target AND blocked = v_acc) OR (blocker = v_acc AND blocked = v_target)) THEN
            RETURN jsonb_build_object('error', 'blocked', 'message', '无法发送好友申请');
        END IF;
        v_a := LEAST(v_acc, v_target);
        v_b := GREATEST(v_acc, v_target);
        IF EXISTS (SELECT 1 FROM any_cloud.friendships WHERE account_a = v_a AND account_b = v_b) THEN
            RETURN jsonb_build_object('ok', true, 'already_friends', true);
        END IF;
        UPDATE any_cloud.friend_requests SET status = 'expired'
         WHERE status = 'pending' AND expires_at <= now();
        INSERT INTO any_cloud.friend_requests (from_account, to_account, message)
        VALUES (v_acc, v_target, left(trim(coalesce(p_data->>'message', '')), 160))
        ON CONFLICT (from_account, to_account) WHERE status = 'pending'
        DO UPDATE SET message = EXCLUDED.message, expires_at = now() + interval '14 days'
        RETURNING id INTO v_req;
        RETURN jsonb_build_object('ok', true, 'request_id', v_req.id::text, 'to_account', v_target::text);
    END IF;

    IF p_action IN ('friend_request_accept', 'friend_request_reject', 'friend_request_withdraw') THEN
        SELECT * INTO v_req FROM any_cloud.friend_requests WHERE id = (p_data->>'request_id')::uuid LIMIT 1;
        IF NOT FOUND OR v_req.status <> 'pending' THEN
            RETURN jsonb_build_object('error', 'request_not_found', 'message', '申请不存在或已处理');
        END IF;
        IF v_req.expires_at <= now() THEN
            UPDATE any_cloud.friend_requests SET status = 'expired' WHERE id = v_req.id;
            RETURN jsonb_build_object('error', 'request_expired', 'message', '好友申请已过期');
        END IF;
        IF p_action = 'friend_request_withdraw' THEN
            IF v_req.from_account <> v_acc THEN
                RETURN jsonb_build_object('error', 'forbidden');
            END IF;
            UPDATE any_cloud.friend_requests SET status = 'withdrawn', responded_at = now() WHERE id = v_req.id;
            RETURN jsonb_build_object('ok', true, 'status', 'withdrawn');
        END IF;
        IF v_req.to_account <> v_acc THEN
            RETURN jsonb_build_object('error', 'forbidden');
        END IF;
        IF p_action = 'friend_request_reject' THEN
            UPDATE any_cloud.friend_requests SET status = 'rejected', responded_at = now() WHERE id = v_req.id;
            RETURN jsonb_build_object('ok', true, 'status', 'rejected');
        END IF;
        v_a := LEAST(v_req.from_account, v_req.to_account);
        v_b := GREATEST(v_req.from_account, v_req.to_account);
        INSERT INTO any_cloud.friendships (account_a, account_b) VALUES (v_a, v_b) ON CONFLICT DO NOTHING;
        UPDATE any_cloud.friend_requests SET status = 'accepted', responded_at = now() WHERE id = v_req.id;
        RETURN jsonb_build_object('ok', true, 'status', 'accepted', 'friend_account', v_req.from_account::text);
    END IF;

    IF p_action = 'friend_remove' THEN
        v_target := (p_data->>'account_id')::uuid;
        DELETE FROM any_cloud.friendships WHERE account_a = LEAST(v_acc, v_target) AND account_b = GREATEST(v_acc, v_target);
        RETURN jsonb_build_object('ok', true);
    END IF;

    IF p_action = 'block_add' THEN
        v_target := (p_data->>'account_id')::uuid;
        IF v_target = v_acc THEN RETURN jsonb_build_object('error', 'invalid_request'); END IF;
        INSERT INTO any_cloud.blocks (blocker, blocked) VALUES (v_acc, v_target) ON CONFLICT DO NOTHING;
        DELETE FROM any_cloud.friendships WHERE account_a = LEAST(v_acc, v_target) AND account_b = GREATEST(v_acc, v_target);
        UPDATE any_cloud.friend_requests SET status = 'rejected', responded_at = now()
         WHERE status = 'pending' AND ((from_account = v_target AND to_account = v_acc) OR (from_account = v_acc AND to_account = v_target));
        RETURN jsonb_build_object('ok', true);
    END IF;

    IF p_action = 'block_remove' THEN
        v_target := (p_data->>'account_id')::uuid;
        DELETE FROM any_cloud.blocks WHERE blocker = v_acc AND blocked = v_target;
        RETURN jsonb_build_object('ok', true);
    END IF;

    IF p_action = 'friend_list' THEN
        UPDATE any_cloud.friend_requests SET status = 'expired' WHERE status = 'pending' AND expires_at <= now();
        RETURN jsonb_build_object(
            'ok', true,
            'account_id', v_acc::text,
            'friends', coalesce((
                SELECT jsonb_agg(jsonb_build_object(
                    'account_id', other_id::text,
                    'handle', coalesce(p.handle, ''),
                    'display_name', coalesce(p.display_name, ''),
                    'since', f.created_at
                ))
                FROM (
                    SELECT CASE WHEN account_a = v_acc THEN account_b ELSE account_a END AS other_id, created_at
                      FROM any_cloud.friendships
                     WHERE account_a = v_acc OR account_b = v_acc
                ) f
                LEFT JOIN any_cloud.user_profiles p ON p.account = f.other_id
            ), '[]'::jsonb),
            'incoming_requests', coalesce((
                SELECT jsonb_agg(jsonb_build_object(
                    'id', r.id::text, 'from_account', r.from_account::text,
                    'handle', coalesce(p.handle, ''), 'display_name', coalesce(p.display_name, ''),
                    'message', r.message, 'created_at', r.created_at, 'expires_at', r.expires_at
                ))
                FROM any_cloud.friend_requests r
                LEFT JOIN any_cloud.user_profiles p ON p.account = r.from_account
                WHERE r.to_account = v_acc AND r.status = 'pending'
            ), '[]'::jsonb),
            'outgoing_requests', coalesce((
                SELECT jsonb_agg(jsonb_build_object(
                    'id', r.id::text, 'to_account', r.to_account::text,
                    'handle', coalesce(p.handle, ''), 'display_name', coalesce(p.display_name, ''),
                    'message', r.message, 'created_at', r.created_at, 'expires_at', r.expires_at
                ))
                FROM any_cloud.friend_requests r
                LEFT JOIN any_cloud.user_profiles p ON p.account = r.to_account
                WHERE r.from_account = v_acc AND r.status = 'pending'
            ), '[]'::jsonb),
            'blocks', coalesce((
                SELECT jsonb_agg(b.blocked::text) FROM any_cloud.blocks b WHERE b.blocker = v_acc
            ), '[]'::jsonb)
        );
    END IF;

    IF p_action = 'directed_invite_create' THEN
        v_target := (p_data->>'to_account')::uuid;
        v_code_hash := encode(digest(coalesce(p_data->>'code', ''), 'sha256'), 'hex');
        IF v_target = v_acc OR coalesce(p_data->>'code', '') = '' OR coalesce(p_data->>'host_id', '') = '' OR coalesce(p_data->>'room_id', '') = '' THEN
            RETURN jsonb_build_object('error', 'invalid_request');
        END IF;
        IF EXISTS (SELECT 1 FROM any_cloud.blocks WHERE (blocker = v_target AND blocked = v_acc) OR (blocker = v_acc AND blocked = v_target)) THEN
            RETURN jsonb_build_object('error', 'blocked', 'message', '无法向该账号发送邀请');
        END IF;
        v_days := greatest(1, least(coalesce((p_data->>'expires_days')::integer, 7), 30));
        INSERT INTO any_cloud.directed_invites (code_hash, from_account, to_account, host_id, room_id, room_label, scope, expires_at)
        VALUES (
            v_code_hash, v_acc, v_target,
            left(p_data->>'host_id', 80), left(p_data->>'room_id', 80),
            left(coalesce(p_data->>'room_label', ''), 80),
            coalesce(p_data->'scope', '{"read": true, "post": true, "trigger": false}'::jsonb),
            now() + make_interval(days => v_days)
        )
        RETURNING id, expires_at INTO v_inv;
        RETURN jsonb_build_object('ok', true, 'invite_id', v_inv.id::text, 'expires_at', v_inv.expires_at);
    END IF;

    IF p_action = 'directed_invite_list' THEN
        RETURN jsonb_build_object(
            'ok', true,
            'sent', coalesce((
                SELECT jsonb_agg(jsonb_build_object(
                    'id', i.id::text, 'to_account', i.to_account::text,
                    'host_id', i.host_id, 'room_id', i.room_id, 'room_label', i.room_label,
                    'scope', i.scope, 'expires_at', i.expires_at,
                    'redeemed_at', i.redeemed_at, 'revoked_at', i.revoked_at
                ))
                FROM any_cloud.directed_invites i WHERE i.from_account = v_acc
            ), '[]'::jsonb),
            'received', coalesce((
                SELECT jsonb_agg(jsonb_build_object(
                    'id', i.id::text, 'from_account', i.from_account::text,
                    'host_id', i.host_id, 'room_id', i.room_id, 'room_label', i.room_label,
                    'scope', i.scope, 'expires_at', i.expires_at,
                    'redeemed_at', i.redeemed_at, 'revoked_at', i.revoked_at
                ))
                FROM any_cloud.directed_invites i WHERE i.to_account = v_acc AND i.revoked_at IS NULL AND i.expires_at > now()
            ), '[]'::jsonb)
        );
    END IF;

    IF p_action = 'directed_invite_revoke' THEN
        UPDATE any_cloud.directed_invites
           SET revoked_at = now()
         WHERE id = (p_data->>'invite_id')::uuid AND from_account = v_acc AND revoked_at IS NULL;
        RETURN jsonb_build_object('ok', true);
    END IF;

    IF p_action = 'directed_invite_redeem' THEN
        v_code_hash := encode(digest(coalesce(p_data->>'code', ''), 'sha256'), 'hex');
        SELECT * INTO v_inv FROM any_cloud.directed_invites WHERE code_hash = v_code_hash FOR UPDATE;
        IF NOT FOUND THEN
            RETURN jsonb_build_object('error', 'invite_invalid', 'error_code', 'INVITE_INVALID', 'message', '定向邀请无效');
        END IF;
        IF v_inv.revoked_at IS NOT NULL THEN
            RETURN jsonb_build_object('error', 'invite_revoked', 'error_code', 'ACCESS_REVOKED', 'message', '该定向邀请已被撤销');
        END IF;
        IF v_inv.expires_at <= now() THEN
            RETURN jsonb_build_object('error', 'invite_expired', 'error_code', 'INVITE_EXPIRED', 'message', '该定向邀请已过期');
        END IF;
        IF v_inv.to_account <> v_acc THEN
            RETURN jsonb_build_object('error', 'account_mismatch', 'error_code', 'ACCOUNT_MISMATCH', 'message', '此定向邀请仅限指定受邀账号使用');
        END IF;
        IF EXISTS (SELECT 1 FROM any_cloud.blocks WHERE (blocker = v_inv.from_account AND blocked = v_acc) OR (blocker = v_acc AND blocked = v_inv.from_account)) THEN
            RETURN jsonb_build_object('error', 'blocked', 'error_code', 'ACCESS_REVOKED', 'message', '邀请已被阻止');
        END IF;
        IF v_inv.redeemed_at IS NOT NULL THEN
            RETURN jsonb_build_object('error', 'invite_used', 'error_code', 'INVITE_USED', 'message', '该定向邀请已使用，如需再次加入或添加其他设备请让房主重新邀请');
        END IF;
        UPDATE any_cloud.directed_invites SET redeemed_at = now() WHERE id = v_inv.id AND redeemed_at IS NULL;
        IF NOT FOUND THEN
            RETURN jsonb_build_object('error', 'invite_used', 'error_code', 'INVITE_USED', 'message', '该定向邀请已使用，如需再次加入或添加其他设备请让房主重新邀请');
        END IF;
        SELECT p.handle, p.display_name INTO v_req FROM any_cloud.user_profiles p WHERE p.account = v_acc LIMIT 1;
        RETURN jsonb_build_object(
            'ok', true,
            'invite_id', v_inv.id::text,
            'from_account', v_inv.from_account::text,
            'to_account', v_inv.to_account::text,
            'handle', coalesce(v_req.handle, ''),
            'display_name', coalesce(v_req.display_name, ''),
            'host_id', v_inv.host_id,
            'room_id', v_inv.room_id,
            'scope', v_inv.scope
        );
    END IF;

    RETURN jsonb_build_object('error', 'invalid_action');
END;
$function$;

REVOKE ALL ON FUNCTION public.any_cloud_workspace(text, text, jsonb) FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.any_cloud_workspace(text, text, jsonb) TO service_role;

REVOKE ALL ON FUNCTION public.any_cloud_social(text, text, jsonb) FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.any_cloud_social(text, text, jsonb) TO service_role;
