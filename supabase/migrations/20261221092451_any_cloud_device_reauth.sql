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
    return jsonb_build_object('subject', subject_id);
  end if;
  if not exists (
    select from any_cloud.identities where account = account_id and provider = 'supabase' and subject = p_subject
  ) then return '{"error":"invalid_code"}'; end if;
  return public.any_cloud_device('revoke', p_token, jsonb_build_object('id', p_id));
end
$$;

revoke all on function public.any_cloud_revoke_device(text,uuid,text) from public, anon, authenticated;
grant execute on function public.any_cloud_revoke_device(text,uuid,text) to service_role;
