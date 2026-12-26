-- Public-beta hardening for AnY Cloud (applied to vyqpldzqagrcmcebrlye on 2026-12-26):
-- 1. Covering indexes for the 4 unindexed foreign keys flagged by Supabase advisors.
-- 2. Extend relay online lease window to 360s so clients can heartbeat every 180s (3x lower Edge Function quota usage).

create index if not exists idx_blocks_blocked
  on any_cloud.blocks (blocked);

create index if not exists idx_friend_requests_to_account
  on any_cloud.friend_requests (to_account);

create index if not exists idx_friendships_account_b
  on any_cloud.friendships (account_b);

create index if not exists idx_workspace_tickets_target_host
  on any_cloud.workspace_tickets (target_host_id);

create or replace function public.any_cloud_relay(p_action text, p_token text, p_data jsonb)
returns jsonb language plpgsql security definer set search_path = '' as $$
declare
  device any_cloud.devices;
  row_rec any_cloud.relay_hosts;
  base_domain text;
  region_text text;
  label_text text;
  candidate_slug text;
  computed_url text;
  attempt int;
begin
  select * into device from any_cloud.devices where token_hash = any_cloud.digest(p_token);
  if not found then return '{"error":"signed_out"}'; end if;
  if p_action in ('lease', 'heartbeat', 'offline') then
    perform 1 from any_cloud.accounts where id = device.account for update;
  end if;
  select * into device from any_cloud.devices
    where token_hash = any_cloud.digest(p_token) and revoked_at is null and expires_at > now();
  if not found then return '{"error":"signed_out"}'; end if;

  case p_action
  when 'lease' then
    base_domain := lower(trim(coalesce(p_data->>'base_domain', '')));
    region_text := lower(trim(coalesce(p_data->>'region', '')));
    if base_domain = '' or length(base_domain) > 180 or base_domain !~ '^[a-z0-9.-]+$'
       or region_text = '' or length(region_text) > 40 or region_text !~ '^[a-z0-9-]+$' then
      return '{"error":"invalid_request"}';
    end if;
    label_text := trim(coalesce(nullif(trim(coalesce(p_data->>'label', '')), ''), device.label));
    if length(label_text) = 0 then label_text := 'AnY Device'; end if;
    label_text := left(label_text, 60);

    select * into row_rec from any_cloud.relay_hosts
      where account = device.account and installation = device.installation;
    if found then
      computed_url := 'https://' || row_rec.slug || '.' || base_domain;
      update any_cloud.relay_hosts
        set region = region_text,
            public_url = computed_url,
            label = label_text,
            online_until = now() + interval '360 seconds',
            updated_at = now()
        where account = device.account and installation = device.installation
        returning * into row_rec;
    else
      for attempt in 1..8 loop
        candidate_slug := substr(any_cloud.digest(gen_random_uuid()::text || ':' || attempt::text || ':' || clock_timestamp()::text), 1, 12);
        computed_url := 'https://' || candidate_slug || '.' || base_domain;
        begin
          insert into any_cloud.relay_hosts(account, installation, slug, region, public_url, label, online_until, created_at, updated_at)
            values (device.account, device.installation, candidate_slug, region_text, computed_url, label_text, now() + interval '360 seconds', now(), now())
            returning * into row_rec;
          exit;
        exception when unique_violation then
          if attempt = 8 then
            return '{"error":"cloud_unavailable"}';
          end if;
        end;
      end loop;
    end if;

    return jsonb_build_object(
      'account', row_rec.account,
      'installation', row_rec.installation,
      'slug', row_rec.slug,
      'region', row_rec.region,
      'public_url', row_rec.public_url,
      'label', row_rec.label,
      'online_until', row_rec.online_until
    );

  when 'heartbeat' then
    label_text := nullif(left(trim(coalesce(p_data->>'label', '')), 60), '');
    update any_cloud.relay_hosts
      set online_until = now() + interval '360 seconds',
          label = coalesce(label_text, label),
          updated_at = now()
      where account = device.account and installation = device.installation
      returning * into row_rec;
    if not found then
      return '{"error":"not_found"}';
    end if;
    return jsonb_build_object('ok', true, 'online_until', row_rec.online_until);

  when 'offline' then
    update any_cloud.relay_hosts
      set online_until = to_timestamp(0),
          updated_at = now()
      where account = device.account and installation = device.installation;
    return '{"ok":true}';

  when 'list_hosts' then
    return jsonb_build_object(
      'hosts', coalesce((
        select jsonb_agg(jsonb_build_object(
          'id', rh.installation,
          'label', rh.label,
          'public_url', rh.public_url,
          'region', rh.region,
          'online', rh.online_until > now(),
          'last_seen', rh.updated_at
        ) order by (rh.online_until > now()) desc, rh.updated_at desc)
        from any_cloud.relay_hosts rh
        join any_cloud.devices d
          on d.account = rh.account and d.installation = rh.installation
        where rh.account = device.account
          and d.revoked_at is null
          and d.expires_at > now()
      ), '[]'::jsonb)
    );

  else
    return '{"error":"invalid_request"}';
  end case;
end
$$;

revoke all on function public.any_cloud_relay(text,text,jsonb) from public, anon, authenticated;
grant execute on function public.any_cloud_relay(text,text,jsonb) to service_role;
