-- Store verified Supabase display fields (email, display_name) for UI/CLI presentation only.
-- Never used for authorization, account ownership, or RLS predicates.
alter table any_cloud.accounts
  add column if not exists email text,
  add column if not exists display_name text;

create or replace function public.any_cloud_device(p_action text, p_token text, p_data jsonb)
returns jsonb language plpgsql security definer set search_path = '' as $$
declare
  device any_cloud.devices;
  target any_cloud.devices;
  account_row any_cloud.accounts;
  patch jsonb;
  label_text text;
  email_text text;
  name_text text;
  supabase_sub text;
begin
  select * into device from any_cloud.devices where token_hash = any_cloud.digest(p_token);
  if not found then return '{"error":"signed_out"}'; end if;
  -- The account lock serializes enrollment, revocation and preference writes.
  select * into account_row from any_cloud.accounts where id = device.account for update;
  select * into device from any_cloud.devices
    where token_hash = any_cloud.digest(p_token) and revoked_at is null and expires_at > now();
  if not found then return '{"error":"signed_out"}'; end if;

  case p_action
  when 'session' then
    if coalesce(account_row.email, '') = '' and coalesce(account_row.display_name, '') = '' then
      select subject into supabase_sub from any_cloud.identities
        where account = device.account and provider = 'supabase' limit 1;
    end if;
    return jsonb_build_object(
      'account', device.account,
      'topic', device.notification_topic,
      'phone_bound', exists(select from any_cloud.identities where account = device.account and provider = 'phone-test'),
      'email', account_row.email,
      'display_name', account_row.display_name,
      'supabase_subject', supabase_sub
    );
  when 'profile_update' then
    email_text := nullif(lower(trim(coalesce(p_data->>'email', ''))), '');
    name_text := nullif(trim(coalesce(p_data->>'display_name', '')), '');
    if email_text is not null and length(email_text) > 254 then
      email_text := null;
    end if;
    if name_text is not null and length(name_text) > 80 then
      name_text := left(name_text, 80);
    end if;
    if email_text is not null or name_text is not null then
      update any_cloud.accounts
        set email = coalesce(email_text, email),
            display_name = coalesce(name_text, display_name)
        where id = device.account;
    end if;
    return '{"ok":true}';
  when 'bind_phone' then
    if not exists(select from any_cloud.identities where account = device.account and provider = 'wechat-test')
      or coalesce(length(p_data->>'subject'),0) = 0 then return '{"error":"invalid_request"}'; end if;
    insert into any_cloud.identities(provider, subject, account) values ('phone-test', p_data->>'subject', device.account)
      on conflict do nothing;
    if not exists(select from any_cloud.identities where account = device.account and provider = 'phone-test'
      and subject = p_data->>'subject') then return '{"error":"phone_taken"}'; end if;
    return '{"ok":true}';
  when 'devices' then
    update any_cloud.devices set last_seen = now() where account = device.account and installation = device.installation;
    return jsonb_build_object('limit', account_row.device_limit, 'devices', coalesce(
      (select jsonb_agg(jsonb_build_object(
        'id', installation, 'name', label, 'current', installation = device.installation, 'last_seen', last_seen
      ) order by installation <> device.installation, last_seen desc)
      from any_cloud.devices where account = device.account and revoked_at is null and expires_at > now()), '[]'));
  when 'rename' then
    label_text := trim(p_data->>'name');
    if coalesce(length(label_text), 0) not between 1 and 60 then return '{"error":"invalid_request"}'; end if;
    update any_cloud.devices set label = label_text where account = device.account and installation = device.installation;
    return '{"ok":true}';
  when 'revoke', 'logout' then
    update any_cloud.devices set revoked_at = now()
      where account = device.account and revoked_at is null and installation =
        case when p_action = 'logout' then device.installation else (p_data->>'id')::uuid end
      returning * into target;
    return jsonb_build_object('ok', true, 'notify', target.notification_topic);
  when 'preferences' then
    return jsonb_build_object('version', account_row.revision, 'preferences', account_row.prefs);
  when 'sync' then
    patch := p_data->'preferences';
    if jsonb_typeof(patch) is distinct from 'object' or jsonb_typeof(p_data->'version') is distinct from 'number' then
      return '{"error":"invalid_request"}';
    end if;
    if patch - array['theme', 'language'] <> '{}'::jsonb
      or (patch ? 'theme' and patch->'theme' not in ('"system"', '"light"', '"dark"'))
      or (patch ? 'language' and patch->'language' not in ('"auto"', '"zh-CN"', '"en"'))
      or patch = '{}'::jsonb then return '{"error":"invalid_request"}'; end if;
    if account_row.prefs @> patch then
      return jsonb_build_object('version', account_row.revision, 'preferences', account_row.prefs);
    end if;
    if to_jsonb(account_row.revision) <> p_data->'version' then
      return jsonb_build_object('error', 'conflict', 'version', account_row.revision, 'preferences', account_row.prefs);
    end if;
    update any_cloud.accounts set revision = revision + 1, prefs = prefs || patch
      where id = device.account returning * into account_row;
    return jsonb_build_object('version', account_row.revision, 'preferences', account_row.prefs);
  else return '{"error":"invalid_request"}';
  end case;
exception when invalid_text_representation then return '{"error":"invalid_request"}';
end
$$;

revoke all on function public.any_cloud_device(text,text,jsonb) from public, anon, authenticated;
grant execute on function public.any_cloud_device(text,text,jsonb) to service_role;
