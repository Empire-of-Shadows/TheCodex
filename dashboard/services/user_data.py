"""User-scoped data export/delete for the Privacy page, plus the opt-out preferences.

Codex user data lives in (all snowflake IDs stored as strings since the IS-4
normalization migrations):

Guild-scoped, keyed by ``user_id``:
  - Daily.WYR_Leaderboard        (user_id, guild_id)
  - Daily.WYR_Votes              (user_id, guild_id, question_id)
  - Daily.WYR_Submissions        (user_id, guild_id)
  - Daily.WYR_NotifyPrefs        (user_id, guild_id)
  - Suggestions.Suggestions      (user_id, guild_id)
  - ServerData.Boosts            (user_id, guild_id)
  - ServerData.Boost_Events      (user_id, guild_id)
  - ServerData.Whitelist         (user_id, guild_id) - EXPORT ONLY, see below
  - ServerData.DmRateLimits      (user_id, guild_id) - the new-account DM limit
  - Settings.EmbedEditRights     (user_id, guild_id) - the one-hour /embed edit right
  - Settings.EmbedDrafts         (user_id, guild_id, slot) - an unposted embed from
    the embed builder, kept 24 hours after the member's last change
    All three expire on their own (TTL), and all three are still exported and erased
    like the rest: a member asking for erasure does not wait for a timer.
  - ServerData.Events            (data.user_id, guild_id) - the member's join and leave
    records, kept 30 days (TTL). Role and channel records name no member.
  - Guide.Sessions               (owner_id, guild_id) - the member's open guide messages,
    each closed about 10 minutes after its last use. A guide whose session was erased
    turns into the "Guide closed" card on its next click.
  - ServerData.Gamertags         (user_id, guild_id) - the member's gamertags, each with the
    ids of the members it is shared with. Another member's record can name this one in those
    lists (``tags.<platform>.people``): the export says in how many lists per server and never
    whose, and an erasure takes the id out of them.

Inside a server's own settings document:
  - Settings.GuildConfig         (embed.ping_rules, embed.never_ping) - staff may name
    members in the server's ping settings. EXPORT ONLY, see below
  - Settings.GuildConfig         (new_members.greeting_publishing) - who drafted, published,
    recalled and restored the greeting last. EXPORT ONLY, see below

Inside a server's guide document:
  - Guide.Content                (guide_publishing, updated_by) - the same for the guide, and
    who did its last step. EXPORT ONLY, see below

Inside a server's info board document:
  - Board.Content                (board_publishing, updated_by) - the same for the board.
    EXPORT ONLY, see below

Server-level only, holding nothing about any member (so neither exported nor
erased here; the server wipe removes them): Daily.WYR_Schedule (the server's
settled WYR day) and Settings.PendingGuildWipes (a departed server's wipe date).

Guild-scoped but keyed by ``id`` rather than ``user_id``:
  - ServerData.Members           (id, guild_id) - the member snapshot rows

Guild-scoped but keyed by the ACTOR rather than the subject:
  - Settings.AuditLog            (actor_id, guild_id) - EXPORT ONLY, see below

Not guild-scoped at all (join through ``suggestion_id`` to scope them):
  - Suggestions.Votes            (user_id, suggestion_id) - plus guild_id once the
    suggestion was erased by its author, see ``_name_server_on_other_votes``
  - Suggestions.NotificationQueue(user_id, suggestion_id)

Account-wide, no guild dimension:
  - Suggestions.UserStats        (user_id) - full-scope delete/export only
  - Settings.UserPrivacy         (user_id) - EXPORT ONLY, see below

Shared content carrying the user only as attribution:
  - Daily.WYR                    (submitted_by) - the question bank. The question
    belongs to the server, so a delete only strips the attribution. A question moved
    to the shared bank loses it at that moment (since 2026-12-27; migration m26
    clears the ones moved before).

What is deliberately NOT deleted (owner rulings):
  - ServerData.Whitelist - a staff-authored moderation record. Exported so the
    member can see it, never removed by a member's own erasure request.
  - The member's id in a server's ping settings (Ping Rules, Never Ping, 2026-12-29) - the
    server's own settings, written by staff and treated as a whitelist entry is. The export
    says which settings name the member and never who else they name; staff take the id out,
    or it goes with the server's data.
  - The member's id on a guide, greeting or info board they handled as staff (2026-12-30) - the server's
    record of its own content, treated as the change history is. The export holds the member's
    own steps and never another admin's id; it goes with the server's data.
  - Settings.AuditLog - the admin audit trail. Exported where the member was the
    actor, never removed.
  - Settings.UserPrivacy - the opt-out preferences themselves must survive an
    erasure, or erasing your data would silently switch collection back on.
  - Anonymous suggestions - they store ``user_id: None`` and are unlinkable by
    design, so the ``user_id`` match below already skips them. Do not "improve"
    that by matching on anything else.
  - Daily.WYR ``approved_by`` / ``promoted_by`` - staff attribution, not the
    submitter's data.

Opting out is forward-only: flipping a toggle stops future collection and never
deletes anything already stored. A toggle is account-wide (``features``) or, when
set with ``/privacy`` in one server, for that server only (``guilds.<guild id>``);
the privacy page reads and saves both. Erasure is the separate delete_all path below.

Tag-tracker status is live Discord role membership, not user-owned data, so it
is neither exported nor deleted here.
"""

from __future__ import annotations

import time
from datetime import datetime, timezone

from dashboard import db
from storage.log import get_logger
from storage.publishing.model import STAMPS, item_from_doc
from storage.settings.embed_rules import ping_settings_naming
from storage.settings.gamertag_rules import lists_naming, named_in_lists, pull_from_lists
from storage.settings.publishing import BOARD, GREETING, GUIDE

logger = get_logger("dashboard.services.user_data")

#: The five opt-out toggles. ``all`` is the master switch; the rest are per feature.
PRIVACY_FEATURES: tuple[str, ...] = (
    "all",
    "wyr",
    "suggestions",
    "boosts",
    "member_snapshot",
)


def _strip(doc: dict) -> dict:
    return {k: v for k, v in doc.items() if k != "_id"}


def _default_features() -> dict[str, bool]:
    """Every toggle off - what a user with no stored document has."""
    return {name: False for name in PRIVACY_FEATURES}


def _normalize_features(stored: dict | None) -> dict[str, bool]:
    """Coerce a stored features map to exactly the five known booleans."""
    stored = stored or {}
    return {name: bool(stored.get(name, False)) for name in PRIVACY_FEATURES}


async def _release_vote_tallies(votes: list) -> None:
    """Decrement each erased vote's per-guild tally on its question, never below zero.

    ``votes`` are the votes as they were when deleted (see ``_erase_votes``). What
    the tally holds for one is its ``counted_option`` (the count notes in the
    bot's Features/daily/WYR.py; "" when nothing landed, missing on a vote from
    before the marker, which was counted under its option). A vote erased with a
    count move still in flight (``count_move``) is settled atomically on the
    question: writing the move's id as void succeeds only if the move has not
    landed, and then it never can, so the tally still holds the counted option;
    if the id is already there the move landed and the tally holds its target.
    Either way only this member's own count is taken back.
    """
    for vote in votes:
        question_id = vote.get("question_id")
        gid = vote.get("guild_id")
        if question_id is None or not gid:
            continue
        try:
            option = vote["counted_option"] if "counted_option" in vote else vote.get("option")
            move = vote.get("count_move")
            if move and move.get("id"):
                mark = f"vote_moves.{move['id']}"
                voided = await db.daily_wyr().update_one(
                    {"_id": question_id, mark: {"$exists": False}},
                    {"$set": {mark: {"void_at": datetime.now(timezone.utc)}}},
                )
                if not getattr(voided, "modified_count", 0):
                    option = move.get("to")
        except Exception:
            logger.warning("Could not settle a WYR vote's count move during erasure", exc_info=True)
            continue
        if not option:
            continue
        path = f"guilds.{gid}.vote_counts.{option}"
        try:
            await db.daily_wyr().update_one(
                {"_id": question_id, path: {"$gt": 0}}, {"$inc": {path: -1}}
            )
        except Exception:
            logger.warning("Could not reduce a WYR tally during erasure", exc_info=True)


async def _erase_votes(match: dict) -> list:
    """Delete every WYR vote matching ``match``, each captured as it is deleted.

    One find-and-delete per vote, so each copy is the vote's state at the moment
    it went: a click that changed or counted it a moment earlier is in that copy,
    and no click can change it after. Reading the votes first and deleting them
    afterwards left a gap where a click could move a count that the release
    then took back from the wrong option. Runs until nothing matches, so a vote
    cast during the erasure goes too.
    """
    removed: list = []
    while True:
        gone = await db.daily_wyr_votes().find_one_and_delete(match)
        if gone is None:
            return removed
        removed.append(gone)


async def _guild_suggestion_ids(guild_id: int) -> list[str]:
    """Every suggestion id inside one guild.

    Suggestions.Votes and Suggestions.NotificationQueue carry no guild_id, so
    guild-scoping anything about them means joining through the suggestion. It is
    the whole guild's suggestions and not only the user's, because a member votes
    on other people's suggestions too. Restricting to ids the guild actually holds
    is what stops a scoped delete reaching into another server.

    A suggestion its author erased is gone, but the votes other members cast on it
    were given the server's id at that moment (``_name_server_on_other_votes``), so
    its id is still found through them.
    """
    gid = str(guild_id)
    ids = await db.suggestions_suggestions().distinct("suggestion_id", {"guild_id": gid})
    erased = await db.suggestions_votes().distinct("suggestion_id", {"guild_id": gid})
    return ids + [sid for sid in erased if sid not in ids]


async def _name_server_on_other_votes(sugg_match: dict) -> None:
    """Write the server's id on the votes on the suggestions about to be erased.

    Other members' votes on them stay (they are not this member's data), and without
    the suggestion nothing says which server they belong to: the server's wipe, and the
    voters' own per-server export and erasure, could no longer find them. Runs BEFORE
    the suggestions are deleted, and a failure stops the erasure there, so a second try
    finds the suggestions still on file. The bot's /privacy does the same
    (commands/privacy/privacy_actions.py).
    """
    by_guild: dict[str, list[str]] = {}
    async for doc in db.suggestions_suggestions().find(
        sugg_match, {"suggestion_id": 1, "guild_id": 1}
    ):
        if doc.get("suggestion_id") and doc.get("guild_id"):
            by_guild.setdefault(str(doc["guild_id"]), []).append(doc["suggestion_id"])
    for gid, ids in by_guild.items():
        await db.suggestions_votes().update_many(
            {"suggestion_id": {"$in": ids}}, {"$set": {"guild_id": gid}}
        )


def _wyr_question_match(user_id: int, guild_id: int | None) -> dict:
    """Match the bank questions this user submitted.

    A promoted question drops ``guild_id`` and keeps ``origin_guild_id``. Since
    2026-12-27 it drops ``submitted_by`` too, so a promoted question only still
    matches here until migration m26 has run; a guild-scoped view accepts either
    field so that those are not missed meanwhile.
    """
    match: dict = {"submitted_by": str(user_id)}
    if guild_id is not None:
        match["$or"] = [
            {"guild_id": str(guild_id)},
            {"origin_guild_id": str(guild_id)},
        ]
    return match


async def _ping_settings_entries(user_id: int, gid: str | None = None) -> list[dict]:
    """The servers whose ping settings name the member, and which settings those are."""
    uid = str(user_id)
    query: dict = {"$or": [{f"embed.{path}.members": uid}
                           for path in ("ping_rules.from", "ping_rules.to", "never_ping")]}
    if gid is not None:
        query["guild_id"] = gid
    fields = {"guild_id": 1, "embed.ping_rules": 1, "embed.never_ping": 1}
    return [
        {"guild_id": str(d["guild_id"]), "named_in": ping_settings_naming(d.get("embed"), uid)}
        async for d in db.guild_config().find(query, fields)
        if d.get("guild_id") is not None
    ]


async def _publishing_entries(user_id: int, gid: str | None = None) -> list[dict]:
    """The guides, greetings and info boards the member handled as staff: which steps the record names them
    for and when (Unix seconds, None when not stored). Nobody else's id, and no content."""
    uid = str(user_id)
    entries: list[dict] = []
    for content, collection, spec, editor in (
        ("guide", db.guide_content(), GUIDE, "updated_by"),
        ("greeting", db.guild_config(), GREETING, None),
        ("info_board", db.board_content(), BOARD, "updated_by"),
    ):
        named = [f"{spec.meta}.{step}_by" for step in STAMPS] + ([editor] if editor else [])
        query: dict = {"$or": [{path: uid} for path in named]}
        if gid is not None:
            query["guild_id"] = gid
        fields = {"guild_id": 1, spec.meta: 1, **({editor: 1} if editor else {})}
        async for d in collection.find(query, fields):
            if d.get("guild_id") is None:
                continue
            item = item_from_doc(d, spec)
            entry: dict = {
                "guild_id": str(d["guild_id"]),
                "content": content,
                "steps": {step: stamp.at for step in STAMPS
                          if (stamp := item.stamp(step)) is not None and stamp.by == uid},
            }
            if editor:
                entry["last_change_was_yours"] = d.get(editor) == uid
            entries.append(entry)
    return entries


async def _gamertag_list_counts(user_id: int, gid: str | None = None) -> list[dict]:
    """In how many of other members' gamertag share lists the member is, per server. Never
    whose: that would say who shared a gamertag with them."""
    counts: dict[str, int] = {}
    async for d in db.gamertags().find(named_in_lists(user_id, gid)):
        server = str(d.get("guild_id"))
        counts[server] = counts.get(server, 0) + len(lists_naming(d, user_id))
    return [{"guild_id": server, "lists": n} for server, n in sorted(counts.items())]


async def distinct_guild_ids(user_id: int) -> set[str]:
    """Guild ids (as strings) where the user has any Codex data.

    This drives the privacy page's scope picker, so it has to cover every
    guild-scoped collection the export and delete reach. A guild missing here is a
    guild the member cannot scope an export or an erasure to, even though their
    data is sitting in it - so when a guild-scoped collection is added, add it here
    in the same pass.

    Suggestions.NotificationQueue is deliberately absent and that is NOT an
    oversight: it carries no guild_id (the guild lives only on the suggestion
    document), so it contributes no guild of its own. Suggestions.Votes carries one
    when the vote is new (since 2026-12-27) or its suggestion was erased by its
    author; an older vote adds no guild here either. The unscoped export and delete reach all of them in every case.
    """
    ids: set[str] = set()
    async for d in db.wyr_leaderboard().find({"user_id": str(user_id)}, {"guild_id": 1}):
        if d.get("guild_id") is not None:
            ids.add(str(d["guild_id"]))
    async for d in db.daily_wyr_votes().find({"user_id": str(user_id)}, {"guild_id": 1}):
        if d.get("guild_id") is not None:
            ids.add(str(d["guild_id"]))
    async for d in db.daily_wyr_submissions().find({"user_id": str(user_id)}, {"guild_id": 1}):
        if d.get("guild_id") is not None:
            ids.add(str(d["guild_id"]))
    async for d in db.daily_wyr_notify_prefs().find({"user_id": str(user_id)}, {"guild_id": 1}):
        if d.get("guild_id") is not None:
            ids.add(str(d["guild_id"]))
    async for d in db.suggestions_suggestions().find({"user_id": str(user_id)}, {"guild_id": 1}):
        if d.get("guild_id") is not None:
            ids.add(str(d["guild_id"]))
    async for d in db.serverdata_boosts().find({"user_id": str(user_id)}, {"guild_id": 1}):
        if d.get("guild_id") is not None:
            ids.add(str(d["guild_id"]))
    async for d in db.serverdata_boost_events().find({"user_id": str(user_id)}, {"guild_id": 1}):
        if d.get("guild_id") is not None:
            ids.add(str(d["guild_id"]))
    async for d in db.serverdata_whitelist().find({"user_id": str(user_id)}, {"guild_id": 1}):
        if d.get("guild_id") is not None:
            ids.add(str(d["guild_id"]))
    async for d in db.serverdata_dm_limits().find({"user_id": str(user_id)}, {"guild_id": 1}):
        if d.get("guild_id") is not None:
            ids.add(str(d["guild_id"]))
    async for d in db.embed_edit_rights().find({"user_id": str(user_id)}, {"guild_id": 1}):
        if d.get("guild_id") is not None:
            ids.add(str(d["guild_id"]))
    async for d in db.embed_drafts().find({"user_id": str(user_id)}, {"guild_id": 1}):
        if d.get("guild_id") is not None:
            ids.add(str(d["guild_id"]))
    async for d in db.gamertags().find({"user_id": str(user_id)}, {"guild_id": 1}):
        if d.get("guild_id") is not None:
            ids.add(str(d["guild_id"]))
    async for d in db.suggestions_votes().find({"user_id": str(user_id)}, {"guild_id": 1}):
        if d.get("guild_id") is not None:
            ids.add(str(d["guild_id"]))
    # The join / leave records name the member inside `data`, a guide session as its owner.
    async for d in db.serverdata_events().find({"data.user_id": str(user_id)}, {"guild_id": 1}):
        if d.get("guild_id") is not None:
            ids.add(str(d["guild_id"]))
    async for d in db.guide_sessions().find({"owner_id": str(user_id)}, {"guild_id": 1}):
        if d.get("guild_id") is not None:
            ids.add(str(d["guild_id"]))
    # ServerData.Members keys the member as `id`, not `user_id` - see the module
    # docstring. Querying user_id here would silently return nothing.
    async for d in db.serverdata_members().find({"id": str(user_id)}, {"guild_id": 1}):
        if d.get("guild_id") is not None:
            ids.add(str(d["guild_id"]))
    ids.update(entry["guild_id"] for entry in await _ping_settings_entries(user_id))
    ids.update(entry["guild_id"] for entry in await _publishing_entries(user_id))
    ids.update(entry["guild_id"] for entry in await _gamertag_list_counts(user_id))
    return ids


# ── Privacy preferences ──────────────────────────────────────────────────────


async def get_privacy(user_id: int) -> dict[str, bool]:
    """The user's opt-out toggles. No stored document means every toggle is off."""
    doc = await db.user_privacy().find_one({"user_id": str(user_id)})
    if not doc:
        return _default_features()
    return _normalize_features(doc.get("features"))


def _server_features(doc: dict | None) -> dict[str, dict[str, bool]]:
    """The user's per-server toggles (``guilds.<guild id>``, set with ``/privacy``).

    A server is listed when its stored map holds at least one known toggle, on or
    off (``/privacy`` stores a switch turned back off as false). Each map is coerced
    like the account-wide one, so a toggle never saved for that server reads as off.
    """
    raw = (doc or {}).get("guilds")
    if not isinstance(raw, dict):
        return {}
    return {
        str(gid): _normalize_features(stored)
        for gid, stored in raw.items()
        if isinstance(stored, dict) and any(name in stored for name in PRIVACY_FEATURES)
    }


async def get_privacy_choices(user_id: int) -> dict:
    """Both kinds of toggle: ``{"features": {...}, "guilds": {guild id: {...}}}``."""
    doc = await db.user_privacy().find_one({"user_id": str(user_id)})
    return {
        "features": _normalize_features((doc or {}).get("features")),
        "guilds": _server_features(doc),
    }


def _changes_update(user_id: int, features: dict, guilds: dict, now: int) -> dict:
    """The update for a save: one dotted ``$set`` per toggle that changed, nothing else.

    A brand-new document still gets every toggle of each map it touches, the others
    off, exactly as ``/privacy`` in Discord inserts one.
    """
    targets = [("features", features)] if features else []
    targets += [(f"guilds.{gid}", changes) for gid, changes in guilds.items()]
    to_set: dict = {}
    on_insert: dict = {"user_id": str(user_id), "created_at": now}
    for field, changes in targets:
        for name in PRIVACY_FEATURES:
            if name in changes:
                to_set[f"{field}.{name}"] = changes[name]
            else:
                on_insert[f"{field}.{name}"] = False
    to_set["updated_at"] = now
    return {"$set": to_set, "$setOnInsert": on_insert}


def _pauses_votes(changes: dict[str, bool]) -> bool:
    return bool(changes.get("all") or changes.get("wyr"))


async def set_privacy(
    user_id: int,
    features: dict[str, bool],
    guilds: dict[str, dict[str, bool]] | None = None,
) -> dict:
    """Save only the toggles given and return both kinds as stored afterwards.

    ``features`` holds account-wide toggles, ``guilds`` per-server ones keyed by
    guild id. Each toggle is written as its own dotted key, so a ``/privacy`` change
    to any other toggle that landed after the page was loaded is kept. The router
    validates; a toggle outside ``PRIVACY_FEATURES`` or a value that is not a bool
    raises ``ValueError`` here as a last guard.

    ``created_at`` is stamped on insert only, ``updated_at`` on every write, both
    as integer Unix seconds. Forward-only: this never touches collected data, except that a
    vote still waiting to be reported to TheHost is dropped once votes are paused.
    """
    guilds = guilds or {}
    for changes in (features, *guilds.values()):
        for name, value in changes.items():
            if name not in PRIVACY_FEATURES or not isinstance(value, bool):
                raise ValueError(f"Unknown toggle or non-boolean value: {name!r}")
    if not features and not any(guilds.values()):
        raise ValueError("Nothing to save")
    now = int(time.time())
    await db.user_privacy().update_one(
        {"user_id": str(user_id)},
        _changes_update(user_id, features, guilds, now),
        upsert=True,
    )
    # A vote not yet reported to TheHost is not sent after the member paused it.
    paused = [None] if _pauses_votes(features) else [
        gid for gid, changes in guilds.items() if _pauses_votes(changes)
    ]
    for gid in paused:
        try:
            await db.ipc_outbox().delete_many(_house_report_match(str(user_id), gid))
        except Exception as e:
            logger.error(f"Queued reports of a member who opted out stay queued ({type(e).__name__})")
    return await get_privacy_choices(user_id)


# ── Export ───────────────────────────────────────────────────────────────────


def _house_report_match(uid: str, gid: str | None) -> dict:
    """The bot's ``Features/daily/house_vote.member_reports``; a test pins the two together."""
    match: dict = {"kind": "house_vote", "params.user_id": uid}
    if gid is not None:
        match["params.guild_id"] = gid
    return match


async def export_all(user_id: int, guild_id: int | None = None) -> dict:
    """Full dump of the user's Codex data, optionally scoped to one guild.

    Covers every collection that stores this user: the WYR leaderboard row, their
    individual WYR votes, their question submissions and notification preferences,
    the bank questions they wrote, their suggestions plus the votes and queued
    notifications attached to them, their account-wide suggestion stats, their
    boost record and boost event history, their member snapshot rows, their
    whitelist entries, the admin audit entries where they were the actor, their
    new-account DM limit records, their open ``/embed edit`` rights, their
    unposted embed builder drafts, their join and leave records, their open guide
    sessions, their gamertags and how many share lists name them per server, which servers'
    ping settings name them, the guides and greetings they handled
    as staff, and their own privacy preferences.

    Four of those are read-only inclusions that delete_all deliberately leaves
    alone - the whitelist (a staff moderation record), the ping settings and the guide and
    greeting records (the server's own) and the audit log (the admin trail). The privacy preferences are included too and also survive a delete.

    Account-wide collections (Suggestions.UserStats) are only included in a full,
    unscoped export; the account-wide privacy preferences are always included,
    because they describe the request itself rather than any guild's data, and the
    per-server ones travel for every guild on a full export and for the requested
    guild on a scoped one.

    The bank questions are projected without the ``guilds`` map: that map is every
    server's aggregate vote counts for the question, which is other people's data
    and not the submitter's.
    """
    uid = str(user_id)
    gid = str(guild_id) if guild_id is not None else None

    wyr_match: dict = {"user_id": uid}
    sugg_match: dict = {"user_id": uid}
    boost_match: dict = {"user_id": uid}
    votes_match: dict = {"user_id": uid}
    submissions_match: dict = {"user_id": uid}
    notify_match: dict = {"user_id": uid}
    boost_events_match: dict = {"user_id": uid}
    whitelist_match: dict = {"user_id": uid}
    # ServerData.Members keys the member by `id`, not `user_id`.
    members_match: dict = {"id": uid}
    # Settings.AuditLog keys the admin who acted, not the subject of the action.
    audit_match: dict = {"actor_id": uid}
    dm_limits_match: dict = {"user_id": uid}
    edit_rights_match: dict = {"user_id": uid}
    drafts_match: dict = {"user_id": uid}
    # ServerData.Events names the member inside `data`; Guide.Sessions as the owner.
    events_match: dict = {"data.user_id": uid}
    sessions_match: dict = {"owner_id": uid}
    if gid is not None:
        for match in (
            wyr_match, sugg_match, boost_match, votes_match, submissions_match,
            notify_match, boost_events_match, whitelist_match, members_match,
            audit_match, dm_limits_match, edit_rights_match, drafts_match,
            events_match, sessions_match,
        ):
            match["guild_id"] = gid

    wyr = [_strip(d) async for d in db.wyr_leaderboard().find(wyr_match)]
    wyr_votes = [_strip(d) async for d in db.daily_wyr_votes().find(votes_match)]
    house_reports = [
        d.get("params") async for d in db.ipc_outbox().find(_house_report_match(uid, gid))
    ]
    wyr_submissions = [
        _strip(d) async for d in db.daily_wyr_submissions().find(submissions_match)
    ]
    wyr_notify_prefs = [
        _strip(d) async for d in db.daily_wyr_notify_prefs().find(notify_match)
    ]
    wyr_questions = [
        _strip(d)
        async for d in db.daily_wyr().find(
            # Tallies and their move ids are the server's bookkeeping, not yours.
            _wyr_question_match(user_id, guild_id), {"guilds": 0, "vote_moves": 0}
        )
    ]
    suggestions = [_strip(d) async for d in db.suggestions_suggestions().find(sugg_match)]
    boosts = [_strip(d) async for d in db.serverdata_boosts().find(boost_match)]
    boost_events = [
        _strip(d) async for d in db.serverdata_boost_events().find(boost_events_match)
    ]
    member_snapshots = [_strip(d) async for d in db.serverdata_members().find(members_match)]
    whitelist_entries = [
        _strip(d) async for d in db.serverdata_whitelist().find(whitelist_match)
    ]
    ping_settings_entries = await _ping_settings_entries(user_id, gid)
    publishing_entries = await _publishing_entries(user_id, gid)
    gamertags = [
        _strip(d) async for d in db.gamertags().find(
            {"user_id": uid, **({"guild_id": gid} if gid is not None else {})})
    ]
    gamertag_lists = await _gamertag_list_counts(user_id, gid)
    audit_entries = [_strip(d) async for d in db.audit_log().find(audit_match)]
    dm_limit_records = [
        _strip(d) async for d in db.serverdata_dm_limits().find(dm_limits_match)
    ]
    embed_edit_rights = [
        _strip(d) async for d in db.embed_edit_rights().find(edit_rights_match)
    ]
    # The whole draft: it is text the member wrote.
    embed_drafts = [_strip(d) async for d in db.embed_drafts().find(drafts_match)]
    member_events = [_strip(d) async for d in db.serverdata_events().find(events_match)]
    guide_sessions = [_strip(d) async for d in db.guide_sessions().find(sessions_match)]

    # Suggestions.Votes / NotificationQueue are scoped by joining through the ids of
    # the requested guild's suggestions.
    sugg_vote_match: dict = {"user_id": uid}
    sugg_notif_match: dict = {"user_id": uid}
    if guild_id is not None:
        scoped_ids = await _guild_suggestion_ids(guild_id)
        sugg_vote_match["suggestion_id"] = {"$in": scoped_ids}
        sugg_notif_match["suggestion_id"] = {"$in": scoped_ids}
    suggestion_votes = [_strip(d) async for d in db.suggestions_votes().find(sugg_vote_match)]
    suggestion_notifications = [
        _strip(d) async for d in db.suggestions_notification_queue().find(sugg_notif_match)
    ]

    # UserStats is account-wide (not guild-scoped); only include for full export.
    suggestion_stats = None
    if guild_id is None:
        doc = await db.suggestions_userstats().find_one({"user_id": uid})
        suggestion_stats = _strip(doc) if doc else None

    # Privacy preferences are account-wide but always included: they describe what
    # the user has asked Codex to stop collecting, in any scope.
    privacy_doc = await db.user_privacy().find_one({"user_id": uid})
    # Per-server toggles set with /privacy: every server's on a full export, only the
    # requested guild's on a scoped one (another guild's choice is that guild's).
    server_features = _server_features(privacy_doc)
    if gid is not None:
        server_features = {k: v for k, v in server_features.items() if k == gid}
    privacy_preferences = {
        "features": _normalize_features((privacy_doc or {}).get("features")),
        "guilds": server_features,
        "created_at": (privacy_doc or {}).get("created_at"),
        "updated_at": (privacy_doc or {}).get("updated_at"),
        "stored": privacy_doc is not None,
    }

    return {
        "user_id": uid,
        "guild_id": gid,
        "wyr_leaderboard": wyr,
        "wyr_votes": wyr_votes,
        "queued_house_reports": house_reports,
        "wyr_submissions": wyr_submissions,
        "wyr_notify_prefs": wyr_notify_prefs,
        "wyr_questions_submitted": wyr_questions,
        "suggestions": suggestions,
        "suggestion_votes": suggestion_votes,
        "suggestion_notifications": suggestion_notifications,
        "suggestion_stats": suggestion_stats,
        "boosts": boosts,
        "boost_events": boost_events,
        "member_snapshots": member_snapshots,
        "whitelist_entries": whitelist_entries,
        "ping_settings_entries": ping_settings_entries,
        "guide_greeting_and_board_entries": publishing_entries,
        "audit_log_entries": audit_entries,
        "dm_limit_records": dm_limit_records,
        "embed_edit_rights": embed_edit_rights,
        "embed_drafts": embed_drafts,
        "member_events": member_events,
        "guide_sessions": guide_sessions,
        "gamertags": gamertags,
        "gamertag_share_lists_naming_you": gamertag_lists,
        "privacy_preferences": privacy_preferences,
    }


# ── Delete ───────────────────────────────────────────────────────────────────


async def delete_all(user_id: int, guild_id: int | None = None) -> dict[str, int]:
    """Delete the user's Codex data. Optionally scoped to one guild.

    Removes the WYR leaderboard row, individual WYR votes, question submissions
    and notification preferences, suggestions (named ones only) with their votes
    and queued notifications, the boost record and boost event history, the
    member snapshot rows, the new-account DM limit records, the ``/embed edit``
    rights, the unposted embed builder drafts, the join and leave records and the
    open guide sessions (all five would expire on their own; an erasure does not
    wait for that), the gamertags, and the member's id in other members' gamertag share lists.
    On the bank questions the user submitted, only the
    ``submitted_by`` attribution is unset - the question itself is the server's
    content and stays, as do the staff ``approved_by`` / ``promoted_by`` fields.

    Account-wide Suggestions.UserStats is only removed on a full (unscoped) delete.

    Deliberately untouched, per owner ruling: ServerData.Whitelist (staff-authored
    moderation record), the member's id in a server's ping settings and on a guide, greeting
    or info board they handled as staff (the server's own), Settings.AuditLog (admin trail), Settings.UserPrivacy (the
    opt-out must survive an erasure), and anonymous suggestions, which store
    ``user_id: None`` and are therefore already outside every match below.

    Returns a per-collection count. ``wyr_questions_unattributed`` is a modified
    count (documents kept, attribution stripped), not a deleted count.
    """
    uid = str(user_id)
    gid = str(guild_id) if guild_id is not None else None

    wyr_match: dict = {"user_id": uid}
    sugg_match: dict = {"user_id": uid}
    boost_match: dict = {"user_id": uid}
    votes_match: dict = {"user_id": uid}
    submissions_match: dict = {"user_id": uid}
    notify_match: dict = {"user_id": uid}
    boost_events_match: dict = {"user_id": uid}
    members_match: dict = {"id": uid}
    dm_limits_match: dict = {"user_id": uid}
    edit_rights_match: dict = {"user_id": uid}
    drafts_match: dict = {"user_id": uid}
    events_match: dict = {"data.user_id": uid}
    sessions_match: dict = {"owner_id": uid}
    if gid is not None:
        for match in (
            wyr_match, sugg_match, boost_match, votes_match, submissions_match,
            notify_match, boost_events_match, members_match,
            dm_limits_match, edit_rights_match, drafts_match,
            events_match, sessions_match,
        ):
            match["guild_id"] = gid

    # Suggestion votes / notifications before the suggestions themselves: once the
    # suggestion documents are gone there is no guild left to join through.
    sugg_vote_match: dict = {"user_id": uid}
    sugg_notif_match: dict = {"user_id": uid}
    if guild_id is not None:
        scoped_ids = await _guild_suggestion_ids(guild_id)
        sugg_vote_match["suggestion_id"] = {"$in": scoped_ids}
        sugg_notif_match["suggestion_id"] = {"$in": scoped_ids}

    deleted: dict[str, int] = {}
    deleted["wyr_leaderboard"] = (
        await db.wyr_leaderboard().delete_many(wyr_match)
    ).deleted_count
    # The per-question tallies are a separate counter from the vote rows. Each
    # vote is captured as it is deleted so its tally can be given back; otherwise
    # the erased votes stay in every result and a later re-vote counts twice.
    erased_votes = await _erase_votes(votes_match)
    deleted["wyr_votes"] = len(erased_votes)
    await _release_vote_tallies(erased_votes)
    deleted["queued_house_reports"] = (
        await db.ipc_outbox().delete_many(_house_report_match(uid, gid))
    ).deleted_count
    deleted["wyr_submissions"] = (
        await db.daily_wyr_submissions().delete_many(submissions_match)
    ).deleted_count
    deleted["wyr_notify_prefs"] = (
        await db.daily_wyr_notify_prefs().delete_many(notify_match)
    ).deleted_count
    deleted["wyr_questions_unattributed"] = (
        await db.daily_wyr().update_many(
            _wyr_question_match(user_id, guild_id), {"$unset": {"submitted_by": ""}}
        )
    ).modified_count
    deleted["suggestion_votes"] = (
        await db.suggestions_votes().delete_many(sugg_vote_match)
    ).deleted_count
    deleted["suggestion_notifications"] = (
        await db.suggestions_notification_queue().delete_many(sugg_notif_match)
    ).deleted_count
    await _name_server_on_other_votes(sugg_match)
    deleted["suggestions"] = (
        await db.suggestions_suggestions().delete_many(sugg_match)
    ).deleted_count
    deleted["boosts"] = (
        await db.serverdata_boosts().delete_many(boost_match)
    ).deleted_count
    deleted["boost_events"] = (
        await db.serverdata_boost_events().delete_many(boost_events_match)
    ).deleted_count
    deleted["member_snapshots"] = (
        await db.serverdata_members().delete_many(members_match)
    ).deleted_count
    deleted["dm_limit_records"] = (
        await db.serverdata_dm_limits().delete_many(dm_limits_match)
    ).deleted_count
    deleted["embed_edit_rights"] = (
        await db.embed_edit_rights().delete_many(edit_rights_match)
    ).deleted_count
    deleted["embed_drafts"] = (
        await db.embed_drafts().delete_many(drafts_match)
    ).deleted_count
    deleted["member_events"] = (
        await db.serverdata_events().delete_many(events_match)
    ).deleted_count
    deleted["guide_sessions"] = (
        await db.guide_sessions().delete_many(sessions_match)
    ).deleted_count
    deleted["gamertags"] = (
        await db.gamertags().delete_many(
            {"user_id": uid, **({"guild_id": gid} if gid is not None else {})})
    ).deleted_count
    deleted["gamertag_share_lists"] = (
        await db.gamertags().update_many(named_in_lists(uid, gid), pull_from_lists(uid))
    ).modified_count
    if guild_id is None:
        deleted["suggestion_stats"] = (
            await db.suggestions_userstats().delete_many({"user_id": uid})
        ).deleted_count
    return deleted
