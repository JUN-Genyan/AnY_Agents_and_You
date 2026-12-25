-- Additive migration: metadata-only cross-account Agent share grants.
-- Strictly metadata-only: never stores room messages, code, files, patches, or secrets.

CREATE TABLE IF NOT EXISTS any_cloud.agent_shares (
    id text PRIMARY KEY,
    owner_account uuid NOT NULL REFERENCES any_cloud.accounts(id) ON DELETE CASCADE,
    grantee_account uuid NOT NULL REFERENCES any_cloud.accounts(id) ON DELETE CASCADE,
    owner_host_id text NOT NULL,
    owner_route_url text NOT NULL DEFAULT '',
    agent_id text NOT NULL,
    agent_label text NOT NULL DEFAULT '',
    preset text NOT NULL DEFAULT 'qa_and_approve' CHECK (preset IN ('qa_only', 'qa_and_approve')),
    caps jsonb NOT NULL DEFAULT '{}'::jsonb,
    daily_limit integer NOT NULL DEFAULT 20 CHECK (daily_limit >= 1 AND daily_limit <= 500),
    grant_rev integer NOT NULL DEFAULT 1,
    created_at timestamptz NOT NULL DEFAULT now(),
    expires_at timestamptz NOT NULL DEFAULT (now() + interval '7 days'),
    accepted_at timestamptz,
    revoked_at timestamptz,
    CHECK (owner_account <> grantee_account)
);

CREATE INDEX IF NOT EXISTS agent_shares_owner_idx ON any_cloud.agent_shares (owner_account, created_at DESC);
CREATE INDEX IF NOT EXISTS agent_shares_grantee_idx ON any_cloud.agent_shares (grantee_account, created_at DESC);

ALTER TABLE any_cloud.agent_shares ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON TABLE any_cloud.agent_shares FROM PUBLIC, anon, authenticated;
GRANT ALL ON TABLE any_cloud.agent_shares TO service_role;

CREATE OR REPLACE FUNCTION public.any_cloud_shares(p_action text, p_token text, p_data jsonb DEFAULT '{}'::jsonb)
RETURNS jsonb
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = any_cloud, public, extensions
AS $$
DECLARE
    v_dev record;
    v_acc uuid;
    v_grantee uuid;
    v_share record;
    v_days integer;
    v_limit integer;
    v_id text;
    v_preset text;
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

    IF p_action = 'share_create' THEN
        v_id := trim(coalesce(p_data->>'share_id', ''));
        IF v_id !~ '^ashare_[0-9a-f]{24}$' THEN
            RETURN jsonb_build_object('error', 'invalid_request');
        END IF;
        BEGIN
            v_grantee := (p_data->>'grantee_account')::uuid;
        EXCEPTION WHEN invalid_text_representation THEN
            RETURN jsonb_build_object('error', 'user_not_found');
        END;
        IF v_grantee = v_acc THEN
            RETURN jsonb_build_object('error', 'self_share');
        END IF;
        IF EXISTS (SELECT 1 FROM any_cloud.blocks WHERE (blocker = v_grantee AND blocked = v_acc) OR (blocker = v_acc AND blocked = v_grantee)) THEN
            RETURN jsonb_build_object('error', 'blocked');
        END IF;
        v_preset := coalesce(nullif(trim(coalesce(p_data->>'preset', '')), ''), 'qa_and_approve');
        IF v_preset NOT IN ('qa_only', 'qa_and_approve') THEN
            RETURN jsonb_build_object('error', 'invalid_request');
        END IF;
        v_days := greatest(1, least(coalesce((p_data->>'expires_days')::integer, 7), 30));
        v_limit := greatest(1, least(coalesce((p_data->>'daily_limit')::integer, 20), 500));
        INSERT INTO any_cloud.agent_shares (
            id, owner_account, grantee_account, owner_host_id, owner_route_url,
            agent_id, agent_label, preset, caps, daily_limit, expires_at
        ) VALUES (
            v_id, v_acc, v_grantee,
            left(coalesce(p_data->>'owner_host_id', ''), 80),
            left(coalesce(p_data->>'owner_route_url', ''), 300),
            left(coalesce(p_data->>'agent_id', ''), 64),
            left(coalesce(p_data->>'agent_label', ''), 60),
            v_preset,
            CASE WHEN jsonb_typeof(p_data->'caps') = 'object' THEN p_data->'caps' ELSE '{}'::jsonb END,
            v_limit,
            now() + make_interval(days => v_days)
        );
        RETURN jsonb_build_object('ok', true, 'share_id', v_id);
    END IF;

    IF p_action = 'share_list' THEN
        RETURN jsonb_build_object(
            'ok', true,
            'issued', coalesce((
                SELECT jsonb_agg(jsonb_build_object(
                    'id', s.id, 'grantee_account', s.grantee_account::text,
                    'agent_id', s.agent_id, 'agent_label', s.agent_label,
                    'preset', s.preset, 'caps', s.caps, 'daily_limit', s.daily_limit,
                    'grant_rev', s.grant_rev, 'expires_at', s.expires_at,
                    'accepted_at', s.accepted_at, 'revoked_at', s.revoked_at
                ) ORDER BY s.created_at DESC)
                FROM any_cloud.agent_shares s WHERE s.owner_account = v_acc
            ), '[]'::jsonb),
            'received', coalesce((
                SELECT jsonb_agg(jsonb_build_object(
                    'id', s.id, 'owner_account', s.owner_account::text,
                    'owner_host_id', s.owner_host_id, 'owner_route_url', s.owner_route_url,
                    'agent_id', s.agent_id, 'agent_label', s.agent_label,
                    'preset', s.preset, 'caps', s.caps, 'daily_limit', s.daily_limit,
                    'grant_rev', s.grant_rev, 'expires_at', s.expires_at,
                    'accepted_at', s.accepted_at, 'revoked_at', s.revoked_at
                ) ORDER BY s.created_at DESC)
                FROM any_cloud.agent_shares s WHERE s.grantee_account = v_acc AND s.revoked_at IS NULL AND s.expires_at > now()
            ), '[]'::jsonb)
        );
    END IF;

    IF p_action = 'share_accept' THEN
        v_id := trim(coalesce(p_data->>'share_id', ''));
        SELECT * INTO v_share FROM any_cloud.agent_shares WHERE id = v_id FOR UPDATE;
        IF NOT FOUND OR v_share.grantee_account <> v_acc THEN
            RETURN jsonb_build_object('error', 'forbidden');
        END IF;
        IF v_share.revoked_at IS NOT NULL OR v_share.expires_at <= now() THEN
            RETURN jsonb_build_object('error', 'share_revoked');
        END IF;
        UPDATE any_cloud.agent_shares SET accepted_at = coalesce(accepted_at, now()) WHERE id = v_id;
        RETURN jsonb_build_object('ok', true, 'share_id', v_id);
    END IF;

    IF p_action = 'share_revoke' THEN
        v_id := trim(coalesce(p_data->>'share_id', ''));
        UPDATE any_cloud.agent_shares
           SET revoked_at = now(), grant_rev = grant_rev + 1
         WHERE id = v_id AND (owner_account = v_acc OR grantee_account = v_acc) AND revoked_at IS NULL;
        RETURN jsonb_build_object('ok', true, 'share_id', v_id);
    END IF;

    RETURN jsonb_build_object('error', 'invalid_action');
END;
$$;

REVOKE ALL ON FUNCTION public.any_cloud_shares(text, text, jsonb) FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.any_cloud_shares(text, text, jsonb) TO service_role;
