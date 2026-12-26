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
