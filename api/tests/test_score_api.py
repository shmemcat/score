"""End-to-end tests for the Score backend, presets, smart scoring, and accounts boundary."""

import re
import pytest
from score_server.account_contracts import AccountIdentity, AccountSession, AccountsUnavailable
from score_server.application import create_app


class FakeAccounts:
    """Controllable in-memory Accounts adapter for HTTP tests."""

    remote = True

    def __init__(self):
        self.users_by_header: dict[str, AccountIdentity] = {}
        self.csrf_valid = True
        self.unavailable = False

    def register(self, token: str, identity: AccountIdentity):
        self.users_by_header[token] = identity

    def _current_token(self):
        from flask import request

        return request.headers.get("X-Test-Account", "")

    def cookie_user(self):
        if self.unavailable:
            raise AccountsUnavailable("outage")
        return self.users_by_header.get(self._current_token())

    def session(self):
        if self.unavailable:
            raise AccountsUnavailable("outage")
        if self._current_token() in self.users_by_header:
            return AccountSession("test-csrf")
        return None

    def valid_origin(self):
        return True

    def valid_csrf(self):
        return self.csrf_valid

    def public_profiles(self, user_ids):
        return {u.id: u for u in self.users_by_header.values() if u.id in set(user_ids)}

    def refresh(self):
        return None


@pytest.fixture()
def env(tmp_path):
    accounts = FakeAccounts()
    accounts.register("alice", AccountIdentity(1, "Alice", "cat", True))
    accounts.register("bob", AccountIdentity(2, "Bob", "dog", True))
    accounts.register("unverified", AccountIdentity(3, "Newbie", "user", False))

    app = create_app(
        {
            "SQLALCHEMY_DATABASE_URI": f"sqlite:///{(tmp_path / 'score.sqlite').as_posix()}",
            "TESTING": True,
            "ENABLE_COMPACTION": False,
            "GAME_ACCOUNT_TOKENS": {"score": "s" * 40},
        },
        accounts=accounts,
    )
    client = app.test_client()
    return app, client, accounts


def guest_headers(token: str):
    return {"X-Score-Guest-Token": token}


def account_headers(name: str):
    return {"X-Test-Account": name}


def test_presets_and_health(env):
    _app, client, _accounts = env
    assert client.get("/health").status_code == 200
    assert client.get("/ready").status_code == 200
    res = client.get("/api/score/presets")
    assert res.status_code == 200
    presets = {p["id"]: p for p in res.get_json()["presets"]}
    assert set(presets) == {"hearts", "hand_and_foot", "golf", "clear_the_deck", "bespoke"}
    assert presets["hearts"]["locked"] is True
    assert presets["hearts"]["targetScore"] == 100
    assert presets["golf"]["locked"] is True
    assert presets["golf"]["roundLimit"] == 9
    assert presets["hand_and_foot"]["locked"] is True
    assert presets["hand_and_foot"]["targetScore"] == 10000
    assert presets["clear_the_deck"]["winDirection"] == "lowest"


def test_golf_smart_went_out_penalty_and_live_recalculation(env):
    _app, client, _accounts = env
    create = client.post(
        "/api/score/lobbies",
        json={"preset": "golf", "displayName": "Mom", "players": ["Dad", "Sam"]},
        headers=guest_headers("guest_token_mom_123456"),
    )
    assert create.status_code == 201
    lobby = create.get_json()["lobby"]
    assert re.fullmatch(r"\d{4}", lobby["code"])
    assert lobby["settings"]["roundLimit"] == 9
    mom_id, dad_id, sam_id = [c["id"] for c in lobby["columns"]]

    # Mom goes out with 8; nobody else scored yet -> no penalty yet
    res = client.post(
        f"/api/score/lobbies/{lobby['code']}/scores",
        json={"round": 1, "columnId": mom_id, "rawScore": 8, "wentOut": True},
        headers=guest_headers("guest_token_mom_123456"),
    )
    assert res.status_code == 200
    r1 = res.get_json()["lobby"]["rounds"][0]["scores"]
    assert r1[mom_id]["golfSetPenalty"] == 0
    assert r1[mom_id]["value"] == 8

    # Dad scores 8 (ties Mom) -> Mom is SET (+10 automatically!)
    res = client.post(
        f"/api/score/lobbies/{lobby['code']}/scores",
        json={"round": 1, "columnId": dad_id, "rawScore": 8},
        headers=guest_headers("guest_token_mom_123456"),
    )
    lobby = res.get_json()["lobby"]
    r1 = lobby["rounds"][0]["scores"]
    assert r1[mom_id]["golfSetPenalty"] == 10
    assert r1[mom_id]["value"] == 18
    assert r1[dad_id]["value"] == 8

    # Fix Dad's typo from 8 to 12 -> Mom is no longer set, penalty disappears!
    res = client.post(
        f"/api/score/lobbies/{lobby['code']}/scores",
        json={"round": 1, "columnId": dad_id, "rawScore": 12},
        headers=guest_headers("guest_token_mom_123456"),
    )
    r1 = res.get_json()["lobby"]["rounds"][0]["scores"]
    assert r1[mom_id]["golfSetPenalty"] == 0
    assert r1[mom_id]["value"] == 8

    # Sam scores 5 (beats Mom's 8) -> Mom is set (+10) again!
    res = client.post(
        f"/api/score/lobbies/{lobby['code']}/scores",
        json={"round": 1, "columnId": sam_id, "rawScore": 5},
        headers=guest_headers("guest_token_mom_123456"),
    )
    r1 = res.get_json()["lobby"]["rounds"][0]["scores"]
    assert r1[mom_id]["golfSetPenalty"] == 10
    assert r1[mom_id]["value"] == 18

    # Cannot exceed 9 holes in Golf
    res = client.post(
        f"/api/score/lobbies/{lobby['code']}/scores",
        json={"round": 10, "columnId": mom_id, "rawScore": 4},
        headers=guest_headers("guest_token_mom_123456"),
    )
    assert res.status_code == 400


def test_hand_and_foot_base_card_went_out_teams_and_opening_meld(env):
    _app, client, _accounts = env
    create = client.post(
        "/api/score/lobbies",
        json={"preset": "hand_and_foot", "scoringMode": "teams", "teams": ["Us", "Them"]},
        headers=account_headers("alice"),
    )
    assert create.status_code == 201
    lobby = create.get_json()["lobby"]
    us_id, them_id = [c["id"] for c in lobby["columns"]]

    # Bob joins Us team
    join = client.post(
        f"/api/score/lobbies/{lobby['code']}/join",
        json={"teamId": us_id},
        headers=account_headers("bob"),
    )
    assert join.status_code == 200

    # Round 1: Us gets 3200 base + 450 cards + went out (+100) = 3750 -> opening meld becomes 90!
    res = client.post(
        f"/api/score/lobbies/{lobby['code']}/scores",
        json={"round": 1, "columnId": us_id, "baseScore": 3200, "cardScore": 450, "wentOut": True},
        headers=account_headers("alice"),
    )
    assert res.status_code == 200
    cols = {c["id"]: c for c in res.get_json()["lobby"]["columns"]}
    assert cols[us_id]["total"] == 3750
    assert cols[us_id]["openingMeld"] == 90

    # Round 2: Us adds 6500 base + 0 cards -> total 10,250 -> opening meld 120, Them gets 1000 -> catchUpDraw True!
    client.post(
        f"/api/score/lobbies/{lobby['code']}/scores",
        json={"round": 1, "columnId": them_id, "baseScore": 500, "cardScore": 200, "wentOut": False},
        headers=account_headers("alice"),
    )
    client.post(
        f"/api/score/lobbies/{lobby['code']}/scores",
        json={"round": 2, "columnId": us_id, "baseScore": 6500, "cardScore": 0, "wentOut": False},
        headers=account_headers("alice"),
    )
    res = client.post(
        f"/api/score/lobbies/{lobby['code']}/scores",
        json={"round": 2, "columnId": them_id, "baseScore": 300, "cardScore": 0, "wentOut": False},
        headers=account_headers("bob"),
    )
    lobby = res.get_json()["lobby"]
    cols = {c["id"]: c for c in lobby["columns"]}
    assert cols[us_id]["total"] == 10250
    assert cols[us_id]["openingMeld"] == 120
    assert cols[them_id]["catchUpDraw"] is True
    # Confirm-to-finish triggers without prematurely locking!
    assert lobby["status"] == "active"
    assert lobby["endCondition"]["met"] is True

    # Confirm finish -> both Alice and Bob on winning team receive a win stat!
    fin = client.post(
        f"/api/score/lobbies/{lobby['code']}/finish",
        json={},
        headers=account_headers("alice"),
    )
    assert fin.status_code == 200
    assert fin.get_json()["lobby"]["status"] == "finished"

    for acct in ("alice", "bob"):
        stats = client.get("/api/score/stats", headers=account_headers(acct)).get_json()
        assert stats["overall"] == {"gamesPlayed": 1, "wins": 1, "winRate": 100}
        hf = next(p for p in stats["byPreset"] if p["preset"] == "hand_and_foot")
        assert hf["gamesPlayed"] == 1
        assert hf["wins"] == 1
        assert hf["bestScore"] == 10250


def test_hearts_helpers_and_hybrid_vs_locked_permissions(env):
    _app, client, _accounts = env
    create = client.post(
        "/api/score/lobbies",
        json={"preset": "hearts", "players": ["BobSeat", "Carol", "Dave"]},
        headers=account_headers("alice"),
    )
    lobby = create.get_json()["lobby"]
    code = lobby["code"]
    assert lobby["rounds"][0]["passDirection"] == "Left"

    # Bob claims the offline BobSeat
    bob_seat = next(s for s in lobby["claimableSeats"] if s["name"] == "BobSeat")
    join = client.post(
        f"/api/score/lobbies/{code}/join",
        json={"claimMemberId": bob_seat["memberId"]},
        headers=account_headers("bob"),
    )
    assert join.status_code == 200
    lobby = join.get_json()["lobby"]
    alice_col = lobby["columns"][0]["id"]
    bob_col = lobby["columns"][1]["id"]
    carol_col = lobby["columns"][2]["id"]
    dave_col = lobby["columns"][3]["id"]

    # Default hybrid trust: Bob can edit Alice's score
    res = client.post(
        f"/api/score/lobbies/{code}/scores",
        json={"round": 1, "columnId": alice_col, "value": 5},
        headers=account_headers("bob"),
    )
    assert res.status_code == 200

    # Host turns on selfOnlyLock -> Bob can no longer edit Alice, can still edit Bob
    client.post(
        f"/api/score/lobbies/{code}/settings",
        json={"selfOnlyLock": True},
        headers=account_headers("alice"),
    )
    blocked = client.post(
        f"/api/score/lobbies/{code}/scores",
        json={"round": 1, "columnId": alice_col, "value": 10},
        headers=account_headers("bob"),
    )
    assert blocked.status_code == 403
    allowed = client.post(
        f"/api/score/lobbies/{code}/scores",
        json={"round": 1, "columnId": bob_col, "value": 6},
        headers=account_headers("bob"),
    )
    assert allowed.status_code == 200

    # Non-blocking 26-pt warning if hand doesn't sum to 26
    client.post(f"/api/score/lobbies/{code}/scores", json={"round": 1, "columnId": carol_col, "value": 4}, headers=account_headers("alice"))
    res = client.post(f"/api/score/lobbies/{code}/scores", json={"round": 1, "columnId": dave_col, "value": 4}, headers=account_headers("alice"))
    assert "standard Hearts hand is 26" in res.get_json()["lobby"]["rounds"][0]["warning"]

    # Shot the Moon in Round 2 -> shooter gets 0, all others get 26, no warning
    res = client.post(
        f"/api/score/lobbies/{code}/shoot-moon",
        json={"round": 2, "columnId": alice_col},
        headers=account_headers("alice"),
    )
    assert res.status_code == 200
    r2 = res.get_json()["lobby"]["rounds"][1]
    assert r2["passDirection"] == "Right"
    assert r2["warning"] is None
    assert r2["scores"][alice_col]["value"] == 0
    assert r2["scores"][bob_col]["value"] == 26


def test_lobby_lifecycle_explicit_leave_and_open_lobbies(env):
    _app, client, _accounts = env
    create = client.post(
        "/api/score/lobbies",
        json={"preset": "clear_the_deck"},
        headers=account_headers("alice"),
    )
    code = create.get_json()["lobby"]["code"]
    client.post(f"/api/score/lobbies/{code}/join", json={}, headers=account_headers("bob"))

    # Both Alice and Bob see it in their open lobbies
    assert len(client.get("/api/score/lobbies/open", headers=account_headers("alice")).get_json()["lobbies"]) == 1
    assert len(client.get("/api/score/lobbies/open", headers=account_headers("bob")).get_json()["lobbies"]) == 1

    # Alice leaves -> host transfers to Bob, lobby stays active!
    leave_a = client.post(f"/api/score/lobbies/{code}/leave", json={}, headers=account_headers("alice"))
    assert leave_a.status_code == 200
    assert leave_a.get_json()["lobby"]["status"] == "active"
    assert len(client.get("/api/score/lobbies/open", headers=account_headers("alice")).get_json()["lobbies"]) == 0
    bob_view = client.get(f"/api/score/lobbies/{code}", headers=account_headers("bob")).get_json()["lobby"]
    assert bob_view["me"]["isHost"] is True

    # Bob leaves -> everyone left, lobby closes!
    leave_b = client.post(f"/api/score/lobbies/{code}/leave", json={}, headers=account_headers("bob"))
    assert leave_b.status_code == 200
    assert leave_b.get_json()["lobby"]["status"] == "closed"
    assert leave_b.get_json()["lobby"]["closedReason"] == "all_left"


def test_bespoke_adjust_score_and_guest_stats_401(env):
    _app, client, _accounts = env
    assert client.get("/api/score/stats", headers=guest_headers("guest_token_xyz_123456")).status_code == 401

    create = client.post(
        "/api/score/lobbies",
        json={
            "preset": "bespoke",
            "title": "Scrabble Night",
            "winDirection": "highest",
            "startingScore": 10,
            "displayName": "Emily",
        },
        headers=guest_headers("guest_token_xyz_123456"),
    )
    assert create.status_code == 201
    lobby = create.get_json()["lobby"]
    col_id = lobby["columns"][0]["id"]
    assert lobby["columns"][0]["total"] == 10

    adj = client.post(
        f"/api/score/lobbies/{lobby['code']}/scores/adjust",
        json={"columnId": col_id, "delta": 5},
        headers=guest_headers("guest_token_xyz_123456"),
    )
    assert adj.status_code == 200
    assert adj.get_json()["lobby"]["columns"][0]["total"] == 15


def test_accounts_unavailable_csrf_and_delete_user_callback(env):
    _app, client, accounts = env
    create = client.post(
        "/api/score/lobbies",
        json={"preset": "clear_the_deck"},
        headers=account_headers("alice"),
    )
    code = create.get_json()["lobby"]["code"]
    client.post(f"/api/score/lobbies/{code}/finish", json={}, headers=account_headers("alice"))

    # Accounts outage -> 503 fail closed
    accounts.unavailable = True
    assert client.get("/api/score/stats", headers=account_headers("alice")).status_code == 503
    accounts.unavailable = False

    # CSRF invalid -> 403
    accounts.csrf_valid = False
    assert (
        client.post(
            "/api/score/lobbies",
            json={"preset": "clear_the_deck"},
            headers=account_headers("alice"),
        ).status_code
        == 403
    )
    accounts.csrf_valid = True

    # Unauthorized delete callback -> 401
    assert (
        client.post(
            "/_internal/games/v1/score/delete-user",
            json={"user_id": 1, "request_id": "a" * 32},
        ).status_code
        == 401
    )

    # Authorized delete callback -> scrubs Alice's stats & is idempotent
    req_headers = {
        "Authorization": "Bearer " + ("s" * 40),
        "X-Cards-Service": "accounts",
    }
    res1 = client.post(
        "/_internal/games/v1/score/delete-user",
        json={"user_id": 1, "request_id": "a" * 32},
        headers=req_headers,
    )
    assert res1.status_code == 200
    assert res1.get_json()["deleted"] is True

    # Replay idempotently
    res2 = client.post(
        "/_internal/games/v1/score/delete-user",
        json={"user_id": 1, "request_id": "a" * 32},
        headers=req_headers,
    )
    assert res2.status_code == 200

    # Deleted user is fenced from API
    assert client.get("/api/score/stats", headers=account_headers("alice")).status_code == 403


def test_bespoke_countdown_target_and_equal_target_rejection(env):
    _app, client, _accounts = env
    headers = guest_headers("guest_countdown_123456")

    bad = client.post(
        "/api/score/lobbies",
        json={
            "preset": "bespoke",
            "title": "Bad Target",
            "startingScore": 0,
            "targetScore": 0,
            "displayName": "Alex",
        },
        headers=headers,
    )
    assert bad.status_code == 400

    create = client.post(
        "/api/score/lobbies",
        json={
            "preset": "bespoke",
            "title": "Darts 501",
            "winDirection": "lowest",
            "startingScore": 501,
            "targetScore": 0,
            "displayName": "Alex",
        },
        headers=headers,
    )
    assert create.status_code == 201
    lobby = create.get_json()["lobby"]
    col_id = lobby["columns"][0]["id"]

    # Round 1: -60 -> total 441 (not yet <= 0)
    r1 = client.post(
        f"/api/score/lobbies/{lobby['code']}/scores",
        json={"round": 1, "columnId": col_id, "value": -60},
        headers=headers,
    )
    assert r1.status_code == 200
    assert r1.get_json()["lobby"]["endCondition"]["met"] is False

    # Round 2: -441 -> total 0 (reached countdown target!)
    r2 = client.post(
        f"/api/score/lobbies/{lobby['code']}/scores",
        json={"round": 2, "columnId": col_id, "value": -441},
        headers=headers,
    )
    assert r2.status_code == 200
    assert r2.get_json()["lobby"]["endCondition"]["met"] is True


def test_golf_negative_tie_seat_reclaim_and_action_idempotency(env):
    _app, client, _accounts = env
    create = client.post(
        "/api/score/lobbies",
        json={"preset": "golf", "players": ["BobSeat"]},
        headers=account_headers("alice"),
    )
    lobby = create.get_json()["lobby"]
    code = lobby["code"]
    bob_seat = lobby["claimableSeats"][0]["memberId"]
    client.post(f"/api/score/lobbies/{code}/join", json={"claimMemberId": bob_seat}, headers=account_headers("bob"))
    alice_col, bob_col = [c["id"] for c in lobby["columns"]]

    # Negative score tie (-4 vs -4) still applies +10 penalty -> 6
    client.post(
        f"/api/score/lobbies/{code}/scores",
        json={"round": 1, "columnId": alice_col, "rawScore": -4, "wentOut": True, "actionId": "act-neg-1"},
        headers=account_headers("alice"),
    )
    # Identical retry replays 200; conflicting payload with same actionId returns 409
    replay = client.post(
        f"/api/score/lobbies/{code}/scores",
        json={"round": 1, "columnId": alice_col, "rawScore": -4, "wentOut": True, "actionId": "act-neg-1"},
        headers=account_headers("alice"),
    )
    assert replay.status_code == 200
    conflict = client.post(
        f"/api/score/lobbies/{code}/scores",
        json={"round": 1, "columnId": alice_col, "rawScore": 2, "wentOut": True, "actionId": "act-neg-1"},
        headers=account_headers("alice"),
    )
    assert conflict.status_code == 409

    res = client.post(
        f"/api/score/lobbies/{code}/scores",
        json={"round": 1, "columnId": bob_col, "rawScore": -4},
        headers=account_headers("bob"),
    )
    r1 = res.get_json()["lobby"]["rounds"][0]["scores"]
    assert r1[alice_col]["golfSetPenalty"] == 10
    assert r1[alice_col]["value"] == 6

    # Bob leaves mid-game (with scores), then reclaims his seat
    client.post(f"/api/score/lobbies/{code}/leave", json={}, headers=account_headers("bob"))
    after_leave = client.get(f"/api/score/lobbies/{code}", headers=account_headers("bob")).get_json()["lobby"]
    assert after_leave["me"] is None
    assert len(after_leave["claimableSeats"]) == 1
    reclaim = client.post(
        f"/api/score/lobbies/{code}/join",
        json={"claimMemberId": after_leave["claimableSeats"][0]["memberId"]},
        headers=account_headers("bob"),
    )
    assert reclaim.status_code == 200
    assert reclaim.get_json()["lobby"]["me"] is not None


def test_dockerfile_threads_and_socketio_connection_cap(tmp_path):
    from pathlib import Path

    dockerfile = (Path(__file__).resolve().parent.parent / "Dockerfile").read_text(encoding="utf-8")
    assert '"--worker-class", "gthread"' in dockerfile
    assert '"--threads", "128"' in dockerfile

    accounts = FakeAccounts()
    accounts.register("alice", AccountIdentity(1, "Alice", "cat", True))
    accounts.register("unverified", AccountIdentity(3, "Newbie", "user", False))
    app = create_app(
        {
            "SQLALCHEMY_DATABASE_URI": f"sqlite:///{(tmp_path / 'cap.sqlite').as_posix()}",
            "TESTING": True,
            "ENABLE_COMPACTION": False,
            "MAX_SOCKET_CONNECTIONS": 2,
        },
        accounts=accounts,
    )
    socketio = app.extensions["socketio"]
    active_sids = app.extensions["active_sids"]

    c1 = socketio.test_client(app, namespace="/score")
    assert c1.is_connected("/score")
    assert len(active_sids) == 1

    # Failed connect (unverified user) must not leak an active slot
    failed = socketio.test_client(app, namespace="/score", headers=account_headers("unverified"))
    assert not failed.is_connected("/score")
    assert len(active_sids) == 1

    # Failed connect during accounts outage must not leak an active slot
    accounts.unavailable = True
    failed_outage = socketio.test_client(app, namespace="/score", headers=account_headers("alice"))
    assert not failed_outage.is_connected("/score")
    assert len(active_sids) == 1
    accounts.unavailable = False

    c2 = socketio.test_client(app, namespace="/score", headers=account_headers("alice"))
    assert c2.is_connected("/score")
    assert len(active_sids) == 2

    # Third connection exceeds MAX_SOCKET_CONNECTIONS and is refused cleanly
    c3 = socketio.test_client(app, namespace="/score")
    assert not c3.is_connected("/score")
    assert len(active_sids) == 2

    # Disconnecting frees a slot for a new client
    c1.disconnect(namespace="/score")
    assert len(active_sids) == 1
    c4 = socketio.test_client(app, namespace="/score")
    assert c4.is_connected("/score")
    assert len(active_sids) == 2
    c2.disconnect(namespace="/score")
    c4.disconnect(namespace="/score")
    assert len(active_sids) == 0


def test_delete_last_round_respects_self_only_lock(env):
    _app, client, _accounts = env
    create = client.post(
        "/api/score/lobbies",
        json={"preset": "clear_the_deck"},
        headers=account_headers("alice"),
    )
    lobby = create.get_json()["lobby"]
    code = lobby["code"]
    client.post(f"/api/score/lobbies/{code}/join", json={}, headers=account_headers("bob"))
    client.post(f"/api/score/lobbies/{code}/rounds", json={}, headers=account_headers("alice"))
    alice_col = lobby["columns"][0]["id"]
    client.post(
        f"/api/score/lobbies/{code}/scores",
        json={"round": 2, "columnId": alice_col, "value": 15},
        headers=account_headers("alice"),
    )

    # Enable selfOnlyLock
    client.post(
        f"/api/score/lobbies/{code}/settings",
        json={"selfOnlyLock": True},
        headers=account_headers("alice"),
    )

    # Non-host Bob cannot delete the last round while selfOnlyLock is enabled
    blocked = client.post(
        f"/api/score/lobbies/{code}/rounds/delete-last",
        json={},
        headers=account_headers("bob"),
    )
    assert blocked.status_code == 403
    assert blocked.get_json()["code"] == "FORBIDDEN"

    # Round 2 and Alice's score remain intact
    current = client.get(f"/api/score/lobbies/{code}", headers=account_headers("alice")).get_json()["lobby"]
    assert len(current["rounds"]) == 2
    assert current["rounds"][1]["scores"][alice_col]["value"] == 15

    # Host Alice can still remove the last round
    allowed = client.post(
        f"/api/score/lobbies/{code}/rounds/delete-last",
        json={},
        headers=account_headers("alice"),
    )
    assert allowed.status_code == 200
    assert len(allowed.get_json()["lobby"]["rounds"]) == 1


def test_delete_user_scrubs_pii_from_score_receipts(env):
    import json
    from score_server.models import ScoreReceipt

    app, client, _accounts = env
    # Lobby 1: Alice and Bob both mutate with actionIds
    create1 = client.post(
        "/api/score/lobbies",
        json={"preset": "clear_the_deck"},
        headers=account_headers("alice"),
    )
    lobby1 = create1.get_json()["lobby"]
    code1 = lobby1["code"]
    client.post(
        f"/api/score/lobbies/{code1}/join",
        json={"actionId": "bob-join-1"},
        headers=account_headers("bob"),
    )
    client.post(
        f"/api/score/lobbies/{code1}/rounds",
        json={"actionId": "alice-round-1"},
        headers=account_headers("alice"),
    )

    # Lobby 2: Unrelated Bob-only lobby must keep its receipt
    create2 = client.post(
        "/api/score/lobbies",
        json={"preset": "clear_the_deck"},
        headers=account_headers("bob"),
    )
    lobby2 = create2.get_json()["lobby"]
    client.post(
        f"/api/score/lobbies/{lobby2['code']}/rounds",
        json={"actionId": "bob-only-round"},
        headers=account_headers("bob"),
    )

    with app.app_context():
        before = ScoreReceipt.query.all()
        assert len(before) == 3
        assert any("Alice" in json.dumps(r.response) for r in before)

    req_headers = {
        "Authorization": "Bearer " + ("s" * 40),
        "X-Cards-Service": "accounts",
    }
    res = client.post(
        "/_internal/games/v1/score/delete-user",
        json={"user_id": 1, "request_id": "b" * 32},
        headers=req_headers,
    )
    assert res.status_code == 200

    with app.app_context():
        remaining = ScoreReceipt.query.all()
        assert len(remaining) == 1
        assert remaining[0].lobby_id == lobby2["id"]
        assert all(r.principal != "account:1" for r in remaining)
        assert all("Alice" not in json.dumps(r.response) for r in remaining)


def test_idempotency_long_action_id_and_cross_principal_isolation(env):
    _app, client, _accounts = env
    create = client.post(
        "/api/score/lobbies",
        json={"preset": "clear_the_deck"},
        headers=account_headers("alice"),
    )
    code = create.get_json()["lobby"]["code"]
    client.post(f"/api/score/lobbies/{code}/join", json={}, headers=account_headers("bob"))

    # >64-char actionId replays cleanly without 500 IntegrityError
    long_id = "act-" + ("z" * 120)
    first = client.post(
        f"/api/score/lobbies/{code}/rounds",
        json={"actionId": long_id},
        headers=account_headers("alice"),
    )
    assert first.status_code == 200
    assert len(first.get_json()["lobby"]["rounds"]) == 2

    replay = client.post(
        f"/api/score/lobbies/{code}/rounds",
        json={"actionId": long_id},
        headers=account_headers("alice"),
    )
    assert replay.status_code == 200
    assert len(replay.get_json()["lobby"]["rounds"]) == 2

    conflict = client.post(
        f"/api/score/lobbies/{code}/settings",
        json={"selfOnlyLock": True, "actionId": long_id},
        headers=account_headers("alice"),
    )
    assert conflict.status_code == 409

    # Cross-principal same actionId must NOT leak Alice's lobby.me to Bob or skip Bob's action
    alice_res = client.post(
        f"/api/score/lobbies/{code}/rounds",
        json={"actionId": "shared-action-1"},
        headers=account_headers("alice"),
    )
    assert alice_res.status_code == 200
    assert len(alice_res.get_json()["lobby"]["rounds"]) == 3
    assert alice_res.get_json()["lobby"]["me"]["name"] == "Alice"
    assert alice_res.get_json()["lobby"]["me"]["isHost"] is True

    bob_res = client.post(
        f"/api/score/lobbies/{code}/rounds",
        json={"actionId": "shared-action-1"},
        headers=account_headers("bob"),
    )
    assert bob_res.status_code == 200
    assert len(bob_res.get_json()["lobby"]["rounds"]) == 4
    assert bob_res.get_json()["lobby"]["me"]["name"] == "Bob"
    assert bob_res.get_json()["lobby"]["me"]["isHost"] is False


def test_guest_token_length_fits_principal_column(env):
    from score_server.models import ScoreReceipt

    app, client, _accounts = env
    # 91-char guest token is rejected so f"guest:{token}" never exceeds VARCHAR(96)
    too_long = "g" * 91
    rejected = client.post(
        "/api/score/lobbies",
        json={"preset": "clear_the_deck", "displayName": "GuestLong"},
        headers=guest_headers(too_long),
    )
    assert rejected.status_code == 400
    assert rejected.get_json()["code"] == "GUEST_TOKEN_REQUIRED"

    # 90-char guest token is accepted and principal is exactly 96 chars
    max_ok = "g" * 90
    created = client.post(
        "/api/score/lobbies",
        json={"preset": "clear_the_deck", "displayName": "GuestMax"},
        headers=guest_headers(max_ok),
    )
    assert created.status_code == 201
    code = created.get_json()["lobby"]["code"]
    res = client.post(
        f"/api/score/lobbies/{code}/rounds",
        json={"actionId": "guest-max-act"},
        headers=guest_headers(max_ok),
    )
    assert res.status_code == 200
    with app.app_context():
        receipt = ScoreReceipt.query.first()
        assert receipt is not None
        assert len(receipt.principal) == 96


def test_socketio_subscribe_unsubscribe_handles_invalid_and_omitted_payloads(env):
    app, _client, _accounts = env
    socketio = app.extensions["socketio"]
    sio = socketio.test_client(app, namespace="/score")
    assert sio.is_connected("/score")

    # Non-dict and omitted payloads must not raise AttributeError or TypeError
    assert sio.emit("subscribe", "1234", namespace="/score", callback=True)["ok"] is False
    assert sio.emit("subscribe", ["1234"], namespace="/score", callback=True)["ok"] is False
    assert sio.emit("subscribe", namespace="/score", callback=True)["ok"] is False
    assert sio.emit("unsubscribe", "1234", namespace="/score", callback=True)["ok"] is False
    assert sio.emit("unsubscribe", namespace="/score", callback=True)["ok"] is False
    assert sio.emit("unsubscribe", {"lobbyId": "abc"}, namespace="/score", callback=True)["ok"] is True
    sio.disconnect(namespace="/score")


def test_remote_accounts_profiles_cookie_scope_and_g_cache(tmp_path):
    from flask import g, request
    from score_server.account_remote import RemoteAccounts, has_session_cookie

    app = create_app(
        {
            "SQLALCHEMY_DATABASE_URI": f"sqlite:///{(tmp_path / 'remote.sqlite').as_posix()}",
            "TESTING": True,
            "ENABLE_COMPACTION": False,
            "SCORE_PUBLIC_URL": "https://score.shmem.dev",
        }
    )
    # HTTPS mode must ignore stray insecure cards_session cookie
    with app.test_request_context("/", headers={"Cookie": "cards_session=stray"}):
        assert has_session_cookie() is False
    with app.test_request_context("/", headers={"Cookie": "__Secure-cards_session=real"}):
        assert has_session_cookie() is True
    with app.test_request_context("/", headers={"Cookie": "__Host-cards_session=real"}):
        assert has_session_cookie() is True

    # HTTP mode accepts cards_session
    app.config["CARDS_COOKIE_SECURE"] = False
    with app.test_request_context("/", headers={"Cookie": "cards_session=devtoken"}):
        assert has_session_cookie() is True

    remote = RemoteAccounts("http://127.0.0.1:5100", "score-game", "t" * 40)

    # _state() caches on flask.g and does not mutate request.environ
    with app.test_request_context("/"):
        assert remote.cookie_user() is None
        assert "cards.remote_accounts" not in request.environ
        assert hasattr(g, "cards_remote_accounts")
        remote.refresh()
        assert not hasattr(g, "cards_remote_accounts")

    # Private v1 profiles list response
    remote._call = lambda path, data, browser=False: {
        "version": 1,
        "profiles": [
            {"id": 1, "username": "Alice", "profile_icon": "cat", "email_verified": True},
            {"id": 2, "username": "Bob", "profile_icon": "dog", "email_verified": True},
        ],
    }
    profiles = remote.public_profiles([1, 2])
    assert set(profiles) == {1, 2}
    assert profiles[1].username == "Alice"
    assert profiles[2].username == "Bob"

    # Legacy dict response still tolerated
    remote._call = lambda path, data, browser=False: {
        "version": 1,
        "profiles": {
            "1": {"id": 1, "username": "Alice", "profile_icon": "cat", "email_verified": True},
        },
    }
    dict_profiles = remote.public_profiles([1])
    assert dict_profiles[1].username == "Alice"

    # Malformed / duplicate profile raises AccountsUnavailable
    remote._call = lambda path, data, browser=False: {
        "version": 1,
        "profiles": [
            {"id": 1, "username": "Alice", "profile_icon": "cat", "email_verified": True},
            {"id": 1, "username": "Alice", "profile_icon": "cat", "email_verified": True},
        ],
    }
    with pytest.raises(AccountsUnavailable):
        remote.public_profiles([1, 2])


def test_engineio_cap_default_namespace_rejection_and_eio_cleanup(tmp_path):
    import json

    accounts = FakeAccounts()
    accounts.register("alice", AccountIdentity(1, "Alice", "cat", True))
    accounts.register("unverified", AccountIdentity(3, "Newbie", "user", False))

    app = create_app(
        {
            "SQLALCHEMY_DATABASE_URI": f"sqlite:///{(tmp_path / 'eio.sqlite').as_posix()}",
            "TESTING": True,
            "ENABLE_COMPACTION": False,
            "MAX_SOCKET_CONNECTIONS": 2,
            "GAME_ACCOUNT_TOKENS": {"score": "s" * 40},
        },
        accounts=accounts,
    )
    client = app.test_client()
    socketio = app.extensions["socketio"]
    eio = socketio.server.eio
    active_sids = app.extensions["active_sids"]

    assert socketio.server.namespaces == ["/score"]

    def eio_handshake(headers=None):
        res = client.get("/score/socket.io/?EIO=4&transport=polling", headers=headers or {})
        if res.status_code != 200:
            return res, None
        body = res.get_data(as_text=True)
        assert body.startswith("0")
        return res, json.loads(body[1:])["sid"]

    # 1. Default `/` namespace is rejected via SocketIO test_client and raw Engine.IO,
    #    closing the underlying Engine.IO session and leaving eio.sockets empty.
    default_tc = socketio.test_client(app, namespace="/")
    assert not default_tc.is_connected("/")
    assert len(active_sids) == 0

    res, sid_default = eio_handshake()
    assert res.status_code == 200
    assert sid_default in eio.sockets
    post_default = client.post(
        f"/score/socket.io/?EIO=4&transport=polling&sid={sid_default}",
        data="40",
    )
    assert post_default.status_code == 200
    assert sid_default not in eio.sockets
    assert len(eio.sockets) == 0
    assert len(active_sids) == 0
    # Reusing the closed Engine.IO session is rejected immediately
    assert client.get(f"/score/socket.io/?EIO=4&transport=polling&sid={sid_default}").status_code == 400

    # 1b. Batched polling POST (`40\x1e40/score,`): Packet 1 rejects `/` and closes eio_sid;
    #     Packet 2 must be ignored cleanly without KeyError or leaking a zombie `/score` sid.
    res, sid_batched = eio_handshake(headers=account_headers("alice"))
    assert res.status_code == 200
    assert sid_batched in eio.sockets
    post_batched = client.post(
        f"/score/socket.io/?EIO=4&transport=polling&sid={sid_batched}",
        data="40\x1e40/score,",
        headers=account_headers("alice"),
    )
    assert post_batched.status_code == 200
    assert sid_batched not in eio.sockets
    assert sid_batched not in socketio.server.environ
    assert socketio.server.manager.sid_from_eio_sid(sid_batched, "/") is None
    assert socketio.server.manager.sid_from_eio_sid(sid_batched, "/score") is None
    assert len(eio.sockets) == 0
    assert len(active_sids) == 0

    # 2. Rejected `/score` connect (unverified user, accounts outage, and cap) closes eio.sockets.
    res, sid_unverified = eio_handshake(headers=account_headers("unverified"))
    assert res.status_code == 200
    assert sid_unverified in eio.sockets
    client.post(
        f"/score/socket.io/?EIO=4&transport=polling&sid={sid_unverified}",
        data="40/score,",
        headers=account_headers("unverified"),
    )
    assert sid_unverified not in eio.sockets
    assert len(eio.sockets) == 0
    assert len(active_sids) == 0

    accounts.unavailable = True
    res, sid_outage = eio_handshake(headers=account_headers("alice"))
    assert res.status_code == 200
    client.post(
        f"/score/socket.io/?EIO=4&transport=polling&sid={sid_outage}",
        data="40/score,",
        headers=account_headers("alice"),
    )
    accounts.unavailable = False
    assert sid_outage not in eio.sockets
    assert len(eio.sockets) == 0
    assert len(active_sids) == 0

    # Cap rejection inside `/score` connect also closes the underlying Engine.IO session
    app.config["MAX_SOCKET_CONNECTIONS"] = 1
    res, sid_cap_holder = eio_handshake()
    assert res.status_code == 200
    client.post(
        f"/score/socket.io/?EIO=4&transport=polling&sid={sid_cap_holder}",
        data="40/score,",
    )
    assert len(active_sids) == 1
    assert len(eio.sockets) == 1
    # Temporarily raise Engine.IO cap to 2, lower back to 1 after handshake, then try `/score`
    app.config["MAX_SOCKET_CONNECTIONS"] = 2
    res, sid_cap_rejected = eio_handshake()
    assert res.status_code == 200
    assert len(eio.sockets) == 2
    app.config["MAX_SOCKET_CONNECTIONS"] = 1
    client.post(
        f"/score/socket.io/?EIO=4&transport=polling&sid={sid_cap_rejected}",
        data="40/score,",
    )
    assert sid_cap_rejected not in eio.sockets
    assert len(eio.sockets) == 1
    assert len(active_sids) == 1

    # Close holder via Engine.IO CLOSE packet `1`
    client.post(
        f"/score/socket.io/?EIO=4&transport=polling&sid={sid_cap_holder}",
        data="1",
    )
    assert sid_cap_holder not in eio.sockets
    assert len(eio.sockets) == 0
    assert len(active_sids) == 0
    app.config["MAX_SOCKET_CONNECTIONS"] = 2

    # 3. Raw Engine.IO handshakes (polling and websocket) are capped at MAX_SOCKET_CONNECTIONS
    #    with HTTP 503 BEFORE allocating an Engine.IO session.
    res1, sid1 = eio_handshake(headers=account_headers("alice"))
    res2, sid2 = eio_handshake()
    assert res1.status_code == 200
    assert res2.status_code == 200
    assert len(eio.sockets) == 2

    res3, sid3 = eio_handshake()
    assert res3.status_code == 503
    assert sid3 is None
    assert res3.get_json()["code"] == "MAX_SOCKET_CONNECTIONS"
    assert len(eio.sockets) == 2

    ws_excess = client.get(
        "/score/socket.io/?EIO=4&transport=websocket",
        headers={"Upgrade": "websocket", "Connection": "Upgrade"},
    )
    assert ws_excess.status_code == 503
    assert ws_excess.get_json()["code"] == "MAX_SOCKET_CONNECTIONS"
    assert len(eio.sockets) == 2

    # Rejecting sid2 on `/` frees its Engine.IO slot immediately
    client.post(
        f"/score/socket.io/?EIO=4&transport=polling&sid={sid2}",
        data="40",
    )
    assert sid2 not in eio.sockets
    assert len(eio.sockets) == 1

    # 4. Connecting sid1 validly to `/score`, then sending rejected `40` on `/` on the SAME
    #    Engine.IO session keeps `/score` and sid1 open; then delete-user closes sid1 cleanly.
    client.post(
        f"/score/socket.io/?EIO=4&transport=polling&sid={sid1}",
        data="40/score,",
        headers=account_headers("alice"),
    )
    assert sid1 in eio.sockets
    assert len(active_sids) == 1

    client.post(
        f"/score/socket.io/?EIO=4&transport=polling&sid={sid1}",
        data="40",
        headers=account_headers("alice"),
    )
    assert sid1 in eio.sockets
    assert len(active_sids) == 1
    assert socketio.server.manager.sid_from_eio_sid(sid1, "/") is None
    assert socketio.server.manager.sid_from_eio_sid(sid1, "/score") is not None

    del_res = client.post(
        "/_internal/games/v1/score/delete-user",
        json={"user_id": 1, "request_id": "c" * 32},
        headers={
            "Authorization": "Bearer " + ("s" * 40),
            "X-Cards-Service": "accounts",
        },
    )
    assert del_res.status_code == 200
    assert sid1 not in eio.sockets
    assert len(eio.sockets) == 0
    assert len(active_sids) == 0
    assert sid1 not in socketio.server.environ


def test_malformed_websocket_upgrade_returns_400_and_never_leaks_eio_sessions(tmp_path):
    import http.client
    import threading
    import time

    import simple_websocket
    from werkzeug.serving import make_server

    app = create_app(
        {
            "SQLALCHEMY_DATABASE_URI": f"sqlite:///{(tmp_path / 'ws_malformed.sqlite').as_posix()}",
            "TESTING": True,
            "ENABLE_COMPACTION": False,
            "MAX_SOCKET_CONNECTIONS": 2,
        }
    )
    socketio = app.extensions["socketio"]
    sio = socketio.server
    eio = sio.eio
    active_sids = app.extensions["active_sids"]

    ws_path = "/score/socket.io/?EIO=4&transport=websocket"
    polling_path = "/score/socket.io/?EIO=4&transport=polling"

    def raw_get(port: int, path: str, headers: dict[str, str]):
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
        try:
            conn.request("GET", path, headers=headers)
            resp = conn.getresponse()
            body = resp.read()
            return resp.status, body
        finally:
            conn.close()

    def wait_for(predicate, timeout: float = 2.0) -> bool:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if predicate():
                return True
            time.sleep(0.02)
        return predicate()

    server = make_server("127.0.0.1", 0, app, threaded=True)
    port = server.server_port
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    ws_url = f"ws://127.0.0.1:{port}{ws_path}"

    try:
        # 1. WSGI test_client: missing or non-upgrade Connection header returns HTTP 400
        #    and leaves eio.sockets and socketio.server.environ empty.
        wsgi_client = app.test_client()
        for headers in (
            {"Upgrade": "websocket"},
            {"Upgrade": "websocket", "Connection": "keep-alive"},
        ):
            resp = wsgi_client.get(ws_path, headers=headers)
            assert resp.status_code == 400
            assert len(eio.sockets) == 0
            assert len(sio.environ) == 0
            assert len(active_sids) == 0

        # 2. Live make_server: repeated malformed upgrades missing Connection: Upgrade return 400
        #    and do not leak Engine.IO sessions against MAX_SOCKET_CONNECTIONS=2.
        for headers in (
            {"Upgrade": "websocket"},
            {"Upgrade": "websocket", "Connection": "keep-alive"},
            {"Upgrade": "websocket", "Connection": "close"},
        ):
            status, _body = raw_get(port, ws_path, headers)
            assert status == 400
            assert len(eio.sockets) == 0
            assert len(sio.environ) == 0
            assert len(active_sids) == 0

        # 3. Live make_server: Connection: Upgrade + Upgrade: websocket without valid
        #    Sec-WebSocket-Key / Sec-WebSocket-Version return 400 (not 500) and close any
        #    newly created Engine.IO session immediately.
        for headers in (
            {"Upgrade": "websocket", "Connection": "Upgrade"},
            {"Upgrade": "websocket", "Connection": "keep-alive, Upgrade", "Sec-WebSocket-Version": "13"},
            {"Upgrade": "websocket", "Connection": "Upgrade", "Sec-WebSocket-Key": "dGhlIHNhbXBsZSBub25jZQ=="},
            {
                "Upgrade": "websocket",
                "Connection": "Upgrade",
                "Sec-WebSocket-Version": "99",
                "Sec-WebSocket-Key": "dGhlIHNhbXBsZSBub25jZQ==",
            },
        ):
            status, _body = raw_get(port, ws_path, headers)
            assert status == 400
            assert len(eio.sockets) == 0
            assert len(sio.environ) == 0
            assert len(active_sids) == 0

        # 4. Subsequent legitimate polling and WebSocket connects both succeed under MAX_SOCKET_CONNECTIONS=2.
        poll_status, poll_body = raw_get(port, polling_path, {})
        assert poll_status == 200
        assert poll_body.startswith(b"0")
        assert len(eio.sockets) == 1

        ws_client = simple_websocket.Client.connect(ws_url)
        try:
            open_pkt = ws_client.receive(timeout=2)
            assert open_pkt.startswith("0")
            ws_client.send("40/score,")
            connect_pkt = ws_client.receive(timeout=2)
            assert connect_pkt.startswith("40/score,")
            assert len(eio.sockets) == 2
            assert len(active_sids) == 1
        finally:
            if ws_client.connected:
                ws_client.close()
        assert wait_for(lambda: len(eio.sockets) == 1 and len(active_sids) == 0)
    finally:
        for sock in list(eio.sockets.values()):
            try:
                sock.close(wait=False)
            except Exception:
                pass
        eio.sockets.clear()
        sio.environ.clear()
        eio.shutdown()
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def test_malformed_websocket_upgrade_on_existing_polling_sid_returns_400(tmp_path):
    import http.client
    import json
    import threading
    import time

    import simple_websocket
    from werkzeug.serving import make_server

    app = create_app(
        {
            "SQLALCHEMY_DATABASE_URI": f"sqlite:///{(tmp_path / 'ws_upgrade_malformed.sqlite').as_posix()}",
            "TESTING": True,
            "ENABLE_COMPACTION": False,
            "MAX_SOCKET_CONNECTIONS": 2,
        }
    )
    socketio = app.extensions["socketio"]
    sio = socketio.server
    eio = sio.eio
    active_sids = app.extensions["active_sids"]

    polling_path = "/score/socket.io/?EIO=4&transport=polling"

    def raw_request(port: int, method: str, path: str, headers: dict[str, str], body: bytes | None = None):
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
        try:
            conn.request(method, path, body=body, headers=headers)
            resp = conn.getresponse()
            resp_headers = {k.lower(): v for k, v in resp.getheaders()}
            data = resp.read()
            return resp.status, resp_headers, data
        finally:
            conn.close()

    def wait_for(predicate, timeout: float = 2.0) -> bool:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if predicate():
                return True
            time.sleep(0.02)
        return predicate()

    server = make_server("127.0.0.1", 0, app, threaded=True)
    port = server.server_port
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()

    try:
        # 1. Establish a legitimate Engine.IO polling session and connect /score.
        status, _hdrs, body = raw_request(port, "GET", polling_path, {})
        assert status == 200
        assert body.startswith(b"0")
        sid = json.loads(body[1:].decode("utf-8"))["sid"]
        assert sid in eio.sockets
        assert len(eio.sockets) == 1

        connect_status, _hdrs, _body = raw_request(
            port,
            "POST",
            f"{polling_path}&sid={sid}",
            {"Content-Type": "text/plain; charset=UTF-8"},
            body=b"40/score,",
        )
        assert connect_status == 200
        assert len(active_sids) == 1

        # 2. Malformed polling-to-WebSocket upgrades on the existing sid return HTTP 400 (not 500)
        #    and leave the existing polling session intact without leaking extra Engine.IO sessions.
        upgrade_path = f"/score/socket.io/?EIO=4&transport=websocket&sid={sid}"
        for path, headers in (
            (upgrade_path, {"Upgrade": "websocket", "Connection": "Upgrade"}),
            (upgrade_path, {"Upgrade": "websocket", "Connection": "keep-alive, Upgrade", "Sec-WebSocket-Version": "13"}),
            (upgrade_path, {"Upgrade": "websocket", "Connection": "Upgrade", "Sec-WebSocket-Key": "dGhlIHNhbXBsZSBub25jZQ=="}),
            (
                upgrade_path,
                {
                    "Upgrade": "websocket",
                    "Connection": "Upgrade",
                    "Sec-WebSocket-Version": "99",
                    "Sec-WebSocket-Key": "dGhlIHNhbXBsZSBub25jZQ==",
                },
            ),
            (upgrade_path, {"Upgrade": "websocket"}),
            (upgrade_path, {"Upgrade": "websocket", "Connection": "keep-alive"}),
            (f"{polling_path}&sid={sid}", {"Upgrade": "websocket", "Connection": "Upgrade"}),
        ):
            bad_status, bad_headers, _bad_body = raw_request(port, "GET", path, headers)
            assert bad_status == 400
            assert bad_headers.get("cache-control") == "no-store"
            assert bad_headers.get("x-content-type-options") == "nosniff"
            assert len(eio.sockets) == 1
            assert sid in eio.sockets
            assert not eio.sockets[sid].upgraded

        # 3. The existing polling session can still perform a valid WebSocket upgrade afterwards.
        ws_client = simple_websocket.Client.connect(f"ws://127.0.0.1:{port}{upgrade_path}")
        try:
            ws_client.send("2probe")
            assert ws_client.receive(timeout=2) == "3probe"
            ws_client.send("5")
            assert wait_for(lambda: sid in eio.sockets and eio.sockets[sid].upgraded)
            assert len(eio.sockets) == 1
            assert len(active_sids) == 1
        finally:
            if ws_client.connected:
                ws_client.close()
        assert wait_for(lambda: len(eio.sockets) == 0 and len(active_sids) == 0)
    finally:
        for sock in list(eio.sockets.values()):
            try:
                sock.close(wait=False)
            except Exception:
                pass
        eio.sockets.clear()
        sio.environ.clear()
        eio.shutdown()
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def test_self_only_lock_blocks_non_host_team_reassignment(env):
    _app, client, _accounts = env
    create = client.post(
        "/api/score/lobbies",
        json={
            "preset": "hand_and_foot",
            "scoringMode": "teams",
            "teams": ["Us", "Them"],
            "selfOnlyLock": True,
        },
        headers=account_headers("alice"),
    )
    assert create.status_code == 201
    lobby = create.get_json()["lobby"]
    code = lobby["code"]
    us_id, them_id = [c["id"] for c in lobby["columns"]]

    join = client.post(
        f"/api/score/lobbies/{code}/join",
        json={"teamId": them_id},
        headers=account_headers("bob"),
    )
    assert join.status_code == 200
    bob_id = join.get_json()["lobby"]["me"]["memberId"]

    # Non-host Bob cannot move himself onto Us while selfOnlyLock is enabled
    blocked = client.post(
        f"/api/score/lobbies/{code}/members/{bob_id}/team",
        json={"teamId": us_id},
        headers=account_headers("bob"),
    )
    assert blocked.status_code == 403
    assert blocked.get_json()["code"] == "FORBIDDEN"

    # Bob is still blocked from editing Us's scores
    score_blocked = client.post(
        f"/api/score/lobbies/{code}/scores",
        json={"round": 1, "columnId": us_id, "baseScore": 100, "cardScore": 50},
        headers=account_headers("bob"),
    )
    assert score_blocked.status_code == 403

    # Host Alice can still reassign Bob to Us
    host_move = client.post(
        f"/api/score/lobbies/{code}/members/{bob_id}/team",
        json={"teamId": us_id},
        headers=account_headers("alice"),
    )
    assert host_move.status_code == 200
    us_col = next(c for c in host_move.get_json()["lobby"]["columns"] if c["id"] == us_id)
    assert any(m["id"] == bob_id for m in us_col["members"])

    # Once selfOnlyLock is disabled, Bob can move himself back, but still cannot move Alice
    alice_id = lobby["me"]["memberId"]
    client.post(
        f"/api/score/lobbies/{code}/settings",
        json={"selfOnlyLock": False},
        headers=account_headers("alice"),
    )
    self_move = client.post(
        f"/api/score/lobbies/{code}/members/{bob_id}/team",
        json={"teamId": them_id},
        headers=account_headers("bob"),
    )
    assert self_move.status_code == 200
    move_host = client.post(
        f"/api/score/lobbies/{code}/members/{alice_id}/team",
        json={"teamId": them_id},
        headers=account_headers("bob"),
    )
    assert move_host.status_code == 403


def test_self_only_lock_blocks_non_host_overriding_went_out_in_hf_and_golf(env):
    _app, client, _accounts = env

    # 1. Hand & Foot
    hf_create = client.post(
        "/api/score/lobbies",
        json={"preset": "hand_and_foot", "scoringMode": "individual", "selfOnlyLock": True},
        headers=account_headers("alice"),
    )
    hf_lobby = hf_create.get_json()["lobby"]
    hf_code = hf_lobby["code"]
    hf_join = client.post(f"/api/score/lobbies/{hf_code}/join", json={}, headers=account_headers("bob"))
    alice_hf, bob_hf = [c["id"] for c in hf_join.get_json()["lobby"]["columns"]]

    # Alice goes out in Round 1 (500 + 200 + 100 = 800)
    r1_alice = client.post(
        f"/api/score/lobbies/{hf_code}/scores",
        json={"round": 1, "columnId": alice_hf, "baseScore": 500, "cardScore": 200, "wentOut": True},
        headers=account_headers("alice"),
    )
    assert r1_alice.status_code == 200
    assert r1_alice.get_json()["lobby"]["rounds"][0]["scores"][alice_hf]["value"] == 800

    # Non-host Bob cannot steal wentOut in Round 1 while selfOnlyLock is active
    r1_bob_steal = client.post(
        f"/api/score/lobbies/{hf_code}/scores",
        json={"round": 1, "columnId": bob_hf, "baseScore": 0, "cardScore": 100, "wentOut": True},
        headers=account_headers("bob"),
    )
    assert r1_bob_steal.status_code == 403
    assert r1_bob_steal.get_json()["code"] == "FORBIDDEN"

    # Alice's wentOut and total (800) remain intact
    hf_state = client.get(f"/api/score/lobbies/{hf_code}", headers=account_headers("alice")).get_json()["lobby"]
    assert hf_state["rounds"][0]["scores"][alice_hf]["wentOut"] is True
    assert hf_state["rounds"][0]["scores"][alice_hf]["value"] == 800

    # Bob can still score Round 1 with wentOut=False
    r1_bob_ok = client.post(
        f"/api/score/lobbies/{hf_code}/scores",
        json={"round": 1, "columnId": bob_hf, "baseScore": 0, "cardScore": 100, "wentOut": False},
        headers=account_headers("bob"),
    )
    assert r1_bob_ok.status_code == 200

    # On Round 2 (nobody went out yet), Bob can mark himself wentOut and update his own entry
    r2_bob = client.post(
        f"/api/score/lobbies/{hf_code}/scores",
        json={"round": 2, "columnId": bob_hf, "baseScore": 300, "cardScore": 100, "wentOut": True},
        headers=account_headers("bob"),
    )
    assert r2_bob.status_code == 200
    r2_bob_edit = client.post(
        f"/api/score/lobbies/{hf_code}/scores",
        json={"round": 2, "columnId": bob_hf, "baseScore": 300, "cardScore": 150, "wentOut": True},
        headers=account_headers("bob"),
    )
    assert r2_bob_edit.status_code == 200

    # Host Alice can still override wentOut on Round 2
    r2_host = client.post(
        f"/api/score/lobbies/{hf_code}/scores",
        json={"round": 2, "columnId": alice_hf, "baseScore": 500, "cardScore": 50, "wentOut": True},
        headers=account_headers("alice"),
    )
    assert r2_host.status_code == 200
    r2_scores = r2_host.get_json()["lobby"]["rounds"][1]["scores"]
    assert r2_scores[alice_hf]["wentOut"] is True
    assert r2_scores[bob_hf]["wentOut"] is False

    # 2. Golf
    g_create = client.post(
        "/api/score/lobbies",
        json={"preset": "golf", "players": ["Carol"], "selfOnlyLock": True},
        headers=account_headers("alice"),
    )
    g_code = g_create.get_json()["lobby"]["code"]
    g_join = client.post(f"/api/score/lobbies/{g_code}/join", json={}, headers=account_headers("bob"))
    alice_g, carol_g, bob_g = [c["id"] for c in g_join.get_json()["lobby"]["columns"]]

    client.post(
        f"/api/score/lobbies/{g_code}/scores",
        json={"round": 1, "columnId": alice_g, "rawScore": 8, "wentOut": True},
        headers=account_headers("alice"),
    )
    client.post(
        f"/api/score/lobbies/{g_code}/scores",
        json={"round": 1, "columnId": carol_g, "rawScore": 5, "wentOut": False},
        headers=account_headers("alice"),
    )

    # Non-host Bob cannot steal wentOut to strip Alice's +10 Golf set penalty
    g_steal = client.post(
        f"/api/score/lobbies/{g_code}/scores",
        json={"round": 1, "columnId": bob_g, "rawScore": 9, "wentOut": True},
        headers=account_headers("bob"),
    )
    assert g_steal.status_code == 403
    assert g_steal.get_json()["code"] == "FORBIDDEN"

    g_state = client.get(f"/api/score/lobbies/{g_code}", headers=account_headers("alice")).get_json()["lobby"]
    assert g_state["rounds"][0]["scores"][alice_g]["wentOut"] is True
    assert g_state["rounds"][0]["scores"][alice_g]["golfSetPenalty"] == 10
    assert g_state["rounds"][0]["scores"][alice_g]["value"] == 18


def test_self_only_lock_blocks_non_host_finish_game(env):
    _app, client, _accounts = env
    create = client.post(
        "/api/score/lobbies",
        json={"preset": "clear_the_deck", "selfOnlyLock": True},
        headers=account_headers("alice"),
    )
    code = create.get_json()["lobby"]["code"]
    join = client.post(f"/api/score/lobbies/{code}/join", json={}, headers=account_headers("bob"))
    bob_col = join.get_json()["lobby"]["columns"][1]["id"]
    client.post(
        f"/api/score/lobbies/{code}/scores",
        json={"round": 1, "columnId": bob_col, "value": 0},
        headers=account_headers("bob"),
    )

    # Non-host Bob cannot finish/lock the game while selfOnlyLock is enabled
    blocked = client.post(
        f"/api/score/lobbies/{code}/finish",
        json={},
        headers=account_headers("bob"),
    )
    assert blocked.status_code == 403
    assert blocked.get_json()["code"] == "FORBIDDEN"

    state = client.get(f"/api/score/lobbies/{code}", headers=account_headers("alice")).get_json()["lobby"]
    assert state["status"] == "active"
    bob_stats = client.get("/api/score/stats", headers=account_headers("bob")).get_json()
    assert bob_stats["overall"]["gamesPlayed"] == 0

    # Host Alice can finish the game
    finished = client.post(
        f"/api/score/lobbies/{code}/finish",
        json={},
        headers=account_headers("alice"),
    )
    assert finished.status_code == 200
    assert finished.get_json()["lobby"]["status"] == "finished"


def test_expected_revision_protects_structural_mutations_while_scores_stay_concurrent(env):
    _app, client, _accounts = env
    create = client.post(
        "/api/score/lobbies",
        json={"preset": "clear_the_deck"},
        headers=account_headers("alice"),
    )
    code = create.get_json()["lobby"]["code"]
    join = client.post(f"/api/score/lobbies/{code}/join", json={}, headers=account_headers("bob"))
    alice_col, bob_col = [c["id"] for c in join.get_json()["lobby"]["columns"]]

    # Score Round 1 & Round 2, then add empty Round 3
    client.post(f"/api/score/lobbies/{code}/scores", json={"round": 1, "columnId": alice_col, "value": 10}, headers=account_headers("alice"))
    client.post(f"/api/score/lobbies/{code}/scores", json={"round": 2, "columnId": alice_col, "value": 25}, headers=account_headers("alice"))
    r3 = client.post(f"/api/score/lobbies/{code}/rounds", json={}, headers=account_headers("alice")).get_json()["lobby"]
    stale_rev = r3["revision"]
    assert len(r3["rounds"]) == 3

    # Bob removes empty Round 3 with matching expectedRevision -> 200
    del1 = client.post(
        f"/api/score/lobbies/{code}/rounds/delete-last",
        json={"expectedRevision": stale_rev},
        headers=account_headers("bob"),
    )
    assert del1.status_code == 200
    assert len(del1.get_json()["lobby"]["rounds"]) == 2

    # Alice's concurrent deleteLastRound with stale expectedRevision -> 409 STALE_REVISION (Round 2 preserved!)
    del2 = client.post(
        f"/api/score/lobbies/{code}/rounds/delete-last",
        json={"expectedRevision": stale_rev},
        headers=account_headers("alice"),
    )
    assert del2.status_code == 409
    assert del2.get_json()["code"] == "STALE_REVISION"
    assert len(del2.get_json()["lobby"]["rounds"]) == 2
    assert del2.get_json()["lobby"]["rounds"][1]["scores"][alice_col]["value"] == 25

    # Stale finishLobby also returns 409
    stale_finish = client.post(
        f"/api/score/lobbies/{code}/finish",
        json={"expectedRevision": stale_rev},
        headers=account_headers("alice"),
    )
    assert stale_finish.status_code == 409
    assert stale_finish.get_json()["code"] == "STALE_REVISION"

    # Concurrent score entry without expectedRevision still succeeds
    bob_score = client.post(
        f"/api/score/lobbies/{code}/scores",
        json={"round": 2, "columnId": bob_col, "value": 12},
        headers=account_headers("bob"),
    )
    assert bob_score.status_code == 200


def test_explicit_json_null_display_name_and_bespoke_title_rejected(env):
    _app, client, _accounts = env
    g_headers = guest_headers("guest_null_check_123456")

    # Both null
    res_both = client.post(
        "/api/score/lobbies",
        json={"preset": "bespoke", "title": None, "displayName": None},
        headers=g_headers,
    )
    assert res_both.status_code == 400

    # Title null with valid displayName
    res_title = client.post(
        "/api/score/lobbies",
        json={"preset": "bespoke", "title": None, "displayName": "Alice"},
        headers=g_headers,
    )
    assert res_title.status_code == 400

    # displayName null with valid title
    res_name = client.post(
        "/api/score/lobbies",
        json={"preset": "bespoke", "title": "Custom Night", "displayName": None},
        headers=g_headers,
    )
    assert res_name.status_code == 400

    # Valid lobby creation, then guest join with explicit displayName: null -> 400
    created = client.post(
        "/api/score/lobbies",
        json={"preset": "bespoke", "title": "Custom Night", "displayName": "HostGuest"},
        headers=g_headers,
    )
    assert created.status_code == 201
    code = created.get_json()["lobby"]["code"]

    join_null = client.post(
        f"/api/score/lobbies/{code}/join",
        json={"displayName": None},
        headers=guest_headers("guest_join_null_1234567"),
    )
    assert join_null.status_code == 400

    # Null columnId on score mutation -> 400
    score_null_col = client.post(
        f"/api/score/lobbies/{code}/scores",
        json={"round": 1, "columnId": None, "value": 5},
        headers=g_headers,
    )
    assert score_null_col.status_code == 400


def test_signed_in_64_char_username_can_create_and_join_lobbies(env):
    _app, client, accounts = env
    username_64 = "a" * 64
    username_33 = "b" * 33
    accounts.register("long64", AccountIdentity(10, username_64, "cat", True))
    accounts.register("long33", AccountIdentity(11, username_33, "dog", True))

    created = client.post(
        "/api/score/lobbies",
        json={"preset": "hearts"},
        headers=account_headers("long64"),
    )
    assert created.status_code == 201
    lobby = created.get_json()["lobby"]
    assert lobby["me"]["name"] == username_64
    assert lobby["columns"][0]["name"] == username_64

    joined = client.post(
        f"/api/score/lobbies/{lobby['code']}/join",
        json={},
        headers=account_headers("long33"),
    )
    assert joined.status_code == 200
    joined_lobby = joined.get_json()["lobby"]
    assert joined_lobby["me"]["name"] == username_33
    assert joined_lobby["columns"][1]["name"] == username_33

    # Names over 64 characters are still rejected
    too_long = client.post(
        "/api/score/lobbies",
        json={"preset": "hearts", "displayName": "c" * 65},
        headers=guest_headers("guest_too_long_name_12345"),
    )
    assert too_long.status_code == 400
    assert "64 characters or fewer" in too_long.get_json()["error"]


def test_production_cors_origins_do_not_inherit_localhost_defaults(tmp_path, monkeypatch):
    from score_server.application import _allowed_origins_set

    monkeypatch.delenv("CORS_ORIGINS", raising=False)
    prod_app = create_app(
        {
            "SQLALCHEMY_DATABASE_URI": f"sqlite:///{(tmp_path / 'prod_cors.sqlite').as_posix()}",
            "TESTING": True,
            "ENABLE_COMPACTION": False,
            "SCORE_PUBLIC_URL": "https://score.shmem.dev",
            "CARDS_PUBLIC_URL": "https://cards.shmem.dev",
        }
    )
    allowed = _allowed_origins_set(prod_app)
    assert allowed == {"https://score.shmem.dev", "https://cards.shmem.dev"}
    assert "http://localhost:3000" not in allowed
    assert "http://localhost:3006" not in allowed

    eio_origins = prod_app.extensions["socketio"].server.eio.cors_allowed_origins
    assert "http://localhost:3000" not in eio_origins
    assert "http://localhost:3006" not in eio_origins

    prod_client = prod_app.test_client()
    for bad_origin in ("http://localhost:3000", "http://localhost:3006"):
        blocked = prod_client.post(
            "/api/score/lobbies",
            json={"preset": "hearts", "displayName": "Guest"},
            headers={**guest_headers("guest_prod_origin_123456"), "Origin": bad_origin},
        )
        assert blocked.status_code == 403
        assert blocked.get_json()["code"] == "ORIGIN_INVALID"

    allowed_res = prod_client.post(
        "/api/score/lobbies",
        json={"preset": "hearts", "displayName": "Guest"},
        headers={**guest_headers("guest_prod_origin_123456"), "Origin": "https://score.shmem.dev"},
    )
    assert allowed_res.status_code == 201

    # Local dev defaults still permit localhost origins
    local_app = create_app(
        {
            "SQLALCHEMY_DATABASE_URI": f"sqlite:///{(tmp_path / 'local_cors.sqlite').as_posix()}",
            "TESTING": True,
            "ENABLE_COMPACTION": False,
        }
    )
    local_allowed = _allowed_origins_set(local_app)
    assert "http://localhost:3000" in local_allowed
    assert "http://localhost:3006" in local_allowed


def test_join_lobby_rejects_new_team_name_from_non_hosts(env):
    _app, client, _accounts = env
    for self_only_lock in (True, False):
        created = client.post(
            "/api/score/lobbies",
            json={
                "preset": "hand_and_foot",
                "scoringMode": "teams",
                "teams": ["Us", "Them"],
                "selfOnlyLock": self_only_lock,
            },
            headers=account_headers("alice"),
        )
        assert created.status_code == 201
        lobby = created.get_json()["lobby"]
        code = lobby["code"]
        them_id = lobby["columns"][1]["id"]

        # Non-host guest cannot create a new team during join
        guest_blocked = client.post(
            f"/api/score/lobbies/{code}/join",
            json={"displayName": "RogueGuest", "newTeamName": "Rogue Team"},
            headers=guest_headers(f"guest_rogue_team_{int(self_only_lock)}_123456"),
        )
        assert guest_blocked.status_code == 403
        assert guest_blocked.get_json()["code"] == "FORBIDDEN"

        # Non-host signed-in user cannot create a new team during join
        bob_blocked = client.post(
            f"/api/score/lobbies/{code}/join",
            json={"newTeamName": "Bob Rogue Team"},
            headers=account_headers("bob"),
        )
        assert bob_blocked.status_code == 403
        assert bob_blocked.get_json()["code"] == "FORBIDDEN"

        # Lobby columns remain unchanged
        state = client.get(f"/api/score/lobbies/{code}", headers=account_headers("alice")).get_json()["lobby"]
        assert [c["name"] for c in state["columns"]] == ["Us", "Them"]

        # Normal join onto an existing team still succeeds
        bob_join = client.post(
            f"/api/score/lobbies/{code}/join",
            json={"teamId": them_id},
            headers=account_headers("bob"),
        )
        assert bob_join.status_code == 200
        assert [c["name"] for c in bob_join.get_json()["lobby"]["columns"]] == ["Us", "Them"]

        # Host can still create teams via add_team
        host_add = client.post(
            f"/api/score/lobbies/{code}/teams",
            json={"name": "Third Team"},
            headers=account_headers("alice"),
        )
        assert host_add.status_code == 200
        assert [c["name"] for c in host_add.get_json()["lobby"]["columns"]] == ["Us", "Them", "Third Team"]
