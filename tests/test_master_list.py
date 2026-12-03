"""The master list (flavrpromo/store.py): one row per streamer, followed per Discord server, and the
one-time change of an older database to it (with its safety copy)."""
import sqlite3
import time

from flavrpromo.store import SCHEMA, Store

HOME, OTHER = 111, 222


def test_new_person_is_followed_by_the_home_server():
    s = Store(":memory:", home_server=HOME)
    pid = s.add_person("Mochi", "friends")
    assert s.server == HOME
    assert s.followers(pid) == [{"server_id": HOME, "grp": "friends", "hidden": 0}]
    assert [p["grp"] for p in s.people()] == ["friends"]
    assert [x["home"] for x in s.servers()] == [True]


def test_two_servers_follow_one_streamer_once():
    s = Store(":memory:", home_server=HOME)
    s.server_add(OTHER, "VTC", owner_id="42")
    pid = s.add_person("Mochi", "flavr")
    s.add_account(pid, "twitch", "mochi")
    # the other server adds the same person by name: found, not added twice
    assert s.add_person("mochi", "vtc", server=OTHER) == pid
    assert len(s.accounts("twitch")) == 1                    # the watcher checks the channel once
    assert s.people()[0]["grp"] == "flavr"                   # home's own group for them
    assert s.people(server=OTHER)[0]["grp"] == "vtc"         # the other server's
    assert {f["server_id"] for f in s.followers(pid)} == {HOME, OTHER}
    assert [x["follows"] for x in s.servers()] == [1, 1]


def test_hidden_and_group_are_per_server():
    s = Store(":memory:", home_server=HOME)
    pid = s.add_person("Mochi", "flavr")
    s.follow(pid, "vtc", server=OTHER)
    s.set_hidden(pid, True, server=OTHER)
    s.set_group(pid, "friends")
    assert (s.people()[0]["grp"], s.people()[0]["hidden"]) == ("friends", 0)
    assert (s.people(server=OTHER)[0]["grp"], s.people(server=OTHER)[0]["hidden"]) == ("vtc", 1)
    assert s.people(group="friends", server=OTHER) == []


def test_a_server_only_sees_streams_of_people_it_follows():
    s = Store(":memory:", home_server=HOME)
    a, b = s.add_person("Mochi", "flavr"), s.add_person("Kuro", "vtc", server=OTHER)
    now = time.time()
    s.start_session(a, now)
    s.start_session(b, now)
    s.replace_scheduled(b, "twitch", [{"key": "x", "at": now + 3600}], now=now)
    assert [r["name"] for r in s.live_now()] == ["Mochi"]
    assert [r["name"] for r in s.live_now(server=OTHER)] == ["Kuro"]
    assert [r["name"] for r in s.sessions_between(now - 5, now + 5, server=OTHER)] == ["Kuro"]
    assert s.scheduled_between(now, now + 7200) == []
    assert [r["grp"] for r in s.scheduled_between(now, now + 7200, group="vtc", server=OTHER)] == ["vtc"]


def test_unfollow_keeps_the_streamer_while_another_server_follows():
    s = Store(":memory:", home_server=HOME)
    pid = s.add_person("Mochi", "flavr")
    s.follow(pid, "vtc", server=OTHER)
    assert s.remove_person("Mochi") is True                  # home lets go
    assert s.people() == [] and len(s.people(server=OTHER)) == 1
    assert s.unfollow(pid, server=OTHER) == "removed"        # the last follower: off the master list
    assert s.people(server=OTHER) == [] and s.accounts("twitch") == []
    assert s.remove_person("Mochi") is False


def test_move_group_only_moves_that_server():
    s = Store(":memory:", home_server=HOME)
    pid = s.add_person("Mochi", "club")
    s.follow(pid, "club", server=OTHER)
    assert s.move_group("club", "friends") == 1
    assert s.people()[0]["grp"] == "friends" and s.people(server=OTHER)[0]["grp"] == "club"


def old_database(path):
    """A database as the version before the master list left it: people with grp / hidden, no follows."""
    db = sqlite3.connect(str(path))
    db.executescript(SCHEMA)
    db.execute("ALTER TABLE people ADD COLUMN hidden INTEGER NOT NULL DEFAULT 0")
    db.execute("INSERT INTO people(name, grp, hidden, added_by, added_at) VALUES('Mochi', 'flavr', 0, 'sen', 5)")
    db.execute("INSERT INTO people(name, grp, hidden, added_by, added_at) VALUES('Kuro', 'friends', 1, 'sen', 6)")
    db.commit()
    db.close()


def test_old_database_moves_to_the_home_server_with_a_safety_copy(tmp_path):
    path = tmp_path / "flavr_promo.db"
    old_database(path)
    s = Store(path, home_server=HOME)
    assert s.safety_copy and s.safety_copy.parent == tmp_path / "backups"
    copy = sqlite3.connect(str(s.safety_copy))               # the copy is the database from BEFORE the change
    assert copy.execute("SELECT COUNT(*) FROM people").fetchone()[0] == 2
    assert copy.execute("SELECT COUNT(*) FROM sqlite_master WHERE name='follows'").fetchone()[0] == 0
    copy.close()
    assert {(p["name"], p["grp"], p["hidden"]) for p in s.people()} == {("Mochi", "flavr", 0), ("Kuro", "friends", 1)}
    s._db.close()
    again = Store(path, home_server=HOME)                    # a second start changes nothing, copies nothing
    assert again.safety_copy is None and len(again.people()) == 2
    assert len(list((tmp_path / "backups").iterdir())) == 1


def test_guild_id_set_later_takes_over_what_was_filed_under_zero(tmp_path):
    path = tmp_path / "flavr_promo.db"
    s = Store(path)                                          # GUILD_ID empty: home is server 0
    s.add_person("Mochi", "flavr")
    assert s.server == 0
    s._db.close()
    s = Store(path, home_server=HOME)                        # GUILD_ID filled in
    assert s.server == HOME and [p["name"] for p in s.people()] == ["Mochi"]
    assert [x["id"] for x in s.servers()] == [HOME]
    s._db.close()
    s = Store(path, home_server=OTHER)                       # GUILD_ID changed afterwards: the data stays put
    assert s.server == HOME and len(s.people()) == 1


def test_person_added_by_a_rolled_back_version_is_adopted(tmp_path):
    path = tmp_path / "flavr_promo.db"
    s = Store(path, home_server=HOME)
    s.add_person("Mochi", "flavr")
    # what the older version does: a people row, nothing in follows
    s._db.execute("INSERT INTO people(name, grp, added_at) VALUES('Kuro', 'friends', 1)")
    s._db.commit()
    s._db.close()
    s = Store(path, home_server=HOME)
    assert {(p["name"], p["grp"]) for p in s.people()} == {("Mochi", "flavr"), ("Kuro", "friends")}


def test_old_columns_stay_in_step_for_a_roll_back():
    s = Store(":memory:", home_server=HOME)
    pid = s.add_person("Mochi", "flavr")
    s.set_group(pid, "friends")
    s.set_hidden(pid, True)
    s.follow(pid, "vtc", server=OTHER)                       # another server's group must not leak into them
    row = s._db.execute("SELECT grp, hidden FROM people WHERE id=?", (pid,)).fetchone()
    assert (row["grp"], row["hidden"]) == ("friends", 1)
