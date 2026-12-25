-- Additive migration for Batch 3: user lookup profiles, friends, blocks, and directed room invites.
-- Strictly metadata-only: never stores room messages, workdir paths, drafts, or model credentials.

CREATE TABLE IF NOT EXISTS any_cloud.user_profiles (
    account uuid PRIMARY KEY REFERENCES any_cloud.accounts(id) ON DELETE CASCADE,
    handle text UNIQUE CHECK (handle IS NULL OR handle ~ '^[a-z0-9][a-z0-9._-]{2,31}$'),
    display_name text NOT NULL DEFAULT '',
    allow_lookup boolean NOT NULL DEFAULT true,
    updated_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS any_cloud.friend_requests (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    from_account uuid NOT NULL REFERENCES any_cloud.accounts(id) ON DELETE CASCADE,
    to_account uuid NOT NULL REFERENCES any_cloud.accounts(id) ON DELETE CASCADE,
    message text NOT NULL DEFAULT '',
    status text NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'accepted', 'rejected', 'withdrawn', 'expired')),
    created_at timestamptz NOT NULL DEFAULT now(),
    expires_at timestamptz NOT NULL DEFAULT (now() + interval '14 days'),
    responded_at timestamptz,
    CHECK (from_account <> to_account)
);

CREATE UNIQUE INDEX IF NOT EXISTS friend_requests_pending_pair_idx
    ON any_cloud.friend_requests (from_account, to_account)
    WHERE status = 'pending';

CREATE TABLE IF NOT EXISTS any_cloud.friendships (
    account_a uuid NOT NULL REFERENCES any_cloud.accounts(id) ON DELETE CASCADE,
    account_b uuid NOT NULL REFERENCES any_cloud.accounts(id) ON DELETE CASCADE,
    created_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (account_a, account_b),
    CHECK (account_a < account_b)
);

CREATE TABLE IF NOT EXISTS any_cloud.blocks (
    blocker uuid NOT NULL REFERENCES any_cloud.accounts(id) ON DELETE CASCADE,
    blocked uuid NOT NULL REFERENCES any_cloud.accounts(id) ON DELETE CASCADE,
    created_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (blocker, blocked),
    CHECK (blocker <> blocked)
);

CREATE TABLE IF NOT EXISTS any_cloud.directed_invites (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    code_hash text NOT NULL UNIQUE,
    from_account uuid NOT NULL REFERENCES any_cloud.accounts(id) ON DELETE CASCADE,
    to_account uuid NOT NULL REFERENCES any_cloud.accounts(id) ON DELETE CASCADE,
    host_id text NOT NULL,
    room_id text NOT NULL,
    room_label text NOT NULL DEFAULT '',
    scope jsonb NOT NULL DEFAULT '{"read": true, "post": true, "trigger": false}'::jsonb,
    created_at timestamptz NOT NULL DEFAULT now(),
    expires_at timestamptz NOT NULL DEFAULT (now() + interval '7 days'),
    redeemed_at timestamptz,
    revoked_at timestamptz,
    CHECK (from_account <> to_account)
);

CREATE INDEX IF NOT EXISTS directed_invites_to_idx ON any_cloud.directed_invites (to_account, created_at DESC);
CREATE INDEX IF NOT EXISTS directed_invites_from_idx ON any_cloud.directed_invites (from_account, created_at DESC);

ALTER TABLE any_cloud.user_profiles ENABLE ROW LEVEL SECURITY;
ALTER TABLE any_cloud.friend_requests ENABLE ROW LEVEL SECURITY;
ALTER TABLE any_cloud.friendships ENABLE ROW LEVEL SECURITY;
ALTER TABLE any_cloud.blocks ENABLE ROW LEVEL SECURITY;
ALTER TABLE any_cloud.directed_invites ENABLE ROW LEVEL SECURITY;

REVOKE ALL ON TABLE any_cloud.user_profiles, any_cloud.friend_requests, any_cloud.friendships,
    any_cloud.blocks, any_cloud.directed_invites FROM PUBLIC, anon, authenticated;
GRANT ALL ON TABLE any_cloud.user_profiles, any_cloud.friend_requests, any_cloud.friendships,
    any_cloud.blocks, any_cloud.directed_invites TO service_role;

CREATE OR REPLACE FUNCTION public.any_cloud_social(p_action text, p_token text, p_data jsonb DEFAULT '{}'::jsonb)
RETURNS jsonb
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = any_cloud, public, extensions
AS $$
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
        IF v_inv.redeemed_at IS NOT NULL THEN
            RETURN jsonb_build_object('error', 'invite_used', 'error_code', 'INVITE_USED', 'message', '该定向邀请已使用，请让房主重新发起邀请');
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
        UPDATE any_cloud.directed_invites SET redeemed_at = now() WHERE id = v_inv.id AND redeemed_at IS NULL;
        IF NOT FOUND THEN
            RETURN jsonb_build_object('error', 'invite_used', 'error_code', 'INVITE_USED', 'message', '该定向邀请已使用，请让房主重新发起邀请');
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
$$;

REVOKE ALL ON FUNCTION public.any_cloud_social(text, text, jsonb) FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.any_cloud_social(text, text, jsonb) TO service_role;
