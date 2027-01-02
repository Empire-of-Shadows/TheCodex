"""Gamertags: the platforms, what a typed tag must look like, and who may see a saved one.

Owner-approved 2027-01-01. Plain rules with no discord import, read by the bot
(``Features/Gamertags``), the privacy panel's erase and the dashboard's export and erase, so
none of them can disagree about a key or about who a tag is shared with.

One document per member and server (``ServerData.Gamertags``)::

    {guild_id, user_id, tags: {<key>: {value, share, people, updated_at}},
     created_at, updated_at, left_at}

Ids are strings, times whole Unix seconds. ``share`` is one of ``SHARES`` and anything else
reads as "Only me" (``tag_share``): a damaged value must never show a tag. ``left_at`` is there
only while the member is not in the server (``Features/Gamertags/departed.py``).
"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from typing import Any, Mapping, Optional


@dataclass(frozen=True)
class Entry:
    """One place a member can have a gamertag. ``needs`` is set for the three whose name has
    a fixed form: what an unfinished one says, with an example."""

    key: str
    label: str
    console: bool
    max_length: int
    needs: str = ""
    example: str = ""


#: Every platform, in the order every screen lists them. The keys are stored: never rename one.
ENTRIES: tuple[Entry, ...] = (
    Entry("steam", "Steam", False, 32),
    Entry("epic", "Epic Games", False, 32),
    Entry("battlenet", "Battle.net", False, 24,
          needs="needs your full BattleTag, like ShadowFox#1234", example="ShadowFox#1234"),
    Entry("riot", "Riot Games", False, 24,
          needs="needs your full Riot ID, like ShadowFox#EUW", example="ShadowFox#EUW"),
    Entry("ea", "EA app", False, 32),
    Entry("ubisoft", "Ubisoft Connect", False, 32),
    Entry("gog", "GOG", False, 32),
    Entry("rockstar", "Rockstar", False, 32),
    Entry("xbox", "Xbox", True, 24),
    Entry("playstation", "PlayStation", True, 24),
    Entry("switch", "Nintendo Switch", True, 24,
          needs="needs your friend code, like SW-1234-5678-9012", example="SW-1234-5678-9012"),
)
BY_KEY: dict[str, Entry] = {entry.key: entry for entry in ENTRIES}

#: The settings that name a platform role, and the console each ticks in the form. ``None`` is
#: the PC role: it says which launchers nobody can know, so it ticks none.
ROLE_SETTINGS: dict[str, Optional[str]] = {
    "pc_role_id": None,
    "xbox_role_id": "xbox",
    "playstation_role_id": "playstation",
    "switch_role_id": "switch",
}

#: What the panel and the dashboard answer when a platform role is set to @everyone.
EVERYONE_ROLE_REFUSED = (
    "Everyone holds the @everyone role, so it does not say what somebody plays on. Pick a "
    "role members choose or are given for that platform."
)

SHARE_NONE, SHARE_PEOPLE, SHARE_EVERYONE = "none", "people", "everyone"
SHARES: tuple[str, ...] = (SHARE_NONE, SHARE_PEOPLE, SHARE_EVERYONE)
#: The most people one tag is shared with: what one Discord user select holds.
SHARE_PEOPLE_MAX = 25

#: How long a tag outlives its owner's departure (owner ruling 2027-01-01).
DEPARTED_TAGS_KEPT_DAYS = 30

#: The most the input box takes. Longer than every limit above, so a tag that is too long is
#: refused with its reason and is still there to shorten.
INPUT_MAX = 100

NOT_VISIBLE = "It has characters nobody can see, like a line break. Type it again without them."
NO_LINKS = "Links cannot be used here."
NO_MENTIONS = "Mentions cannot be used here."

#: Letters and symbols that draw nothing, outside the categories below.
_BLANKS = frozenset("\u034f\u115f\u1160\u17b4\u17b5\u2800\u3164\uffa0")
_UNSEEN_CATEGORIES = frozenset({"Cc", "Cf", "Cs", "Co", "Cn", "Zl", "Zp"})
_LINK = re.compile(r"://|\bwww\.|\bdiscord\.gg\b|\w\.[a-z]{2,}/", re.IGNORECASE)
_MENTION = re.compile(r"@(?:everyone|here)\b|<(?:[@#/:]|a:|t:|id:)", re.IGNORECASE)
_BATTLETAG = re.compile(r"[^\W_]{2,12}#[0-9]{4,8}")
_RIOT_ID = re.compile(r"[^#]{3,16}#[^\W_]{3,5}")
_FRIEND_CODE = re.compile(r"(?:SW)?[- ]*([0-9]{4})[- ]*([0-9]{4})[- ]*([0-9]{4})", re.IGNORECASE)


def _unseen(char: str) -> bool:
    return (char in _BLANKS or unicodedata.category(char) in _UNSEEN_CATEGORIES
            or "\ufe00" <= char <= "\ufe0f" or "\U000e0100" <= char <= "\U000e01ef")


def check_value(key: str, typed: Any) -> tuple[str, str]:
    """``(value, "")`` for a tag that can be saved, else ``("", what is wrong)``.

    Checked before the trim, except at the ends: a line break somebody pasted after the name
    is their paste, not part of the name.
    """
    entry = BY_KEY[key]
    text = str(typed or "").strip()
    if not text:
        return "", entry.needs or "is empty"
    if any(_unseen(char) for char in text):
        return "", NOT_VISIBLE
    text = " ".join(unicodedata.normalize("NFC", text).split())
    if _LINK.search(text):
        return "", NO_LINKS
    if _MENTION.search(text):
        return "", NO_MENTIONS
    if key == "switch":
        code = _FRIEND_CODE.fullmatch(text)
        return ("SW-" + "-".join(code.groups()), "") if code else ("", entry.needs)
    if key in ("battlenet", "riot"):
        text = re.sub(r"\s*#\s*", "#", text)
        pattern = _BATTLETAG if key == "battlenet" else _RIOT_ID
        return (text, "") if pattern.fullmatch(text) else ("", entry.needs)
    if len(text) > entry.max_length:
        return "", (f"A name here can be at most {entry.max_length} characters long, and this "
                    f"one has {len(text)}.")
    return text, ""


# -- Reading what is stored -------------------------------------------------------------------


def saved_tags(doc: Any) -> dict[str, dict]:
    """The document's tags by key, in the order of ``ENTRIES``; only ones with a value."""
    tags = doc.get("tags") if isinstance(doc, Mapping) else None
    if not isinstance(tags, Mapping):
        return {}
    return {e.key: dict(tags[e.key]) for e in ENTRIES
            if isinstance(tags.get(e.key), Mapping)
            and isinstance(tags[e.key].get("value"), str) and tags[e.key]["value"]}


def tag_share(tag: Mapping) -> str:
    share = tag.get("share")
    return share if share in SHARES else SHARE_NONE


def tag_people(tag: Mapping) -> list[str]:
    """Who a "People I choose" tag is shared with; empty for every other choice."""
    people = tag.get("people")
    if tag_share(tag) != SHARE_PEOPLE or not isinstance(people, list):
        return []
    return [str(person) for person in people]


def visible_to(tag: Mapping, user_id: Any) -> bool:
    """Whether somebody other than its owner may see the tag."""
    return tag_share(tag) == SHARE_EVERYONE or str(user_id) in tag_people(tag)


# -- A member's id in other members' share lists ------------------------------------------------


def _people_path(key: str) -> str:
    return f"tags.{key}.people"


def named_in_lists(user_id: Any, guild_id: Any = None) -> dict:
    """The filter for documents whose share lists name the member, in one server or in all."""
    uid = str(user_id)
    query: dict = {"$or": [{_people_path(e.key): uid} for e in ENTRIES]}
    if guild_id is not None:
        query["guild_id"] = str(guild_id)
    return query


def lists_naming(doc: Any, user_id: Any) -> list[str]:
    """The keys of the document's tags whose stored share list names the member."""
    uid = str(user_id)
    tags = doc.get("tags") if isinstance(doc, Mapping) else None
    return [e.key for e in ENTRIES
            if isinstance(tags, Mapping) and isinstance(tags.get(e.key), Mapping)
            and isinstance(tags[e.key].get("people"), list) and uid in tags[e.key]["people"]]


def pull_from_lists(user_id: Any) -> dict:
    """The update taking the member out of every share list of the documents it runs on
    (``named_in_lists``). A platform without a tag is left alone, and every tag keeps its
    "People I choose" even when nobody is left in it: fewer people, never more."""
    uid = str(user_id)
    return {"$pull": {_people_path(e.key): uid for e in ENTRIES}}
