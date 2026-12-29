"""Embed Settings rules, declared once (bot-owned seam, round G3a, 2026-12-23).

Owner ruling 2026-12-23: the web dashboard gets all of the admin panel's Embed Settings.
Both surfaces, the embed builder and the dashboard's "what can I use" page read the rules
here, so the tiers, the builder parts an admin can limit, the limits and the refusals are
written once:

- ``TIERS`` / ``EMBED_FEATURES``: the keys, in order, as the settings layout declares them
  (``storage/settings/layout.py``, Role Tier Mapping's and Feature Access's entries), so a
  key and its label live in one place. ``RETIRED_EMBED_FEATURES`` are flags that were never
  implemented: stored configs may still carry them, every reader ignores them.
- The numbers the panel enforces: a description limit is a whole number from 1 to 4000
  (``validate_char_limit``, the panel's form validator), 500 when never set, a tier holds
  at most 25 roles (the panel's role picker), a feature takes at most every tier.
- The panel's words that the dashboard repeats: the message when the first tier save
  switches Embed creation on (``AUTO_ENABLED_MESSAGE``), the "Tier Not Configured" refusal
  of a tier with no role for a limit, a feature or a color set (``tier_not_configured``,
  owner ruling 2026-12-23, confirmed 2026-12-24: such a save is refused, not warned about;
  ``tier_gate_notice`` is its form on pick) and the "Tier Still In Use" refusal of a save
  that takes a used tier's last role (``tier_still_in_use``); ``plain`` strips their
  Discord marks for the web page.
- Embed Channels (owner ruling 2026-12-29): where members may use and post embeds,
  ``embed.channels = {"mode": "only" | "except", "ids": [channel ids as text]}``.
  ``read_embed_channels`` reads it, failing closed on a shape nobody writes; no id listed
  is every channel.
- Who may ping whom in a Components message (owner rulings 2026-12-29), three settings:
  ``embed.ping_rules`` (a list of ``{"id", "from": {"roles", "members"}, "to": {"roles",
  "members"}}``), ``embed.never_ping`` (``{"roles", "members"}``) and ``embed.ping_channels``
  (the shape of Embed Channels). Every id is text and means exactly who it names. Read them
  only through ``read_ping_rules``, ``read_never_ping``, ``read_ping_channels`` and
  ``may_ping``: a damaged rule grants nothing, damaged Ping Channels are closed to members,
  and damaged Never Ping is None, which the bot hands on as "nobody".
- ``resolve_embed``: the ``embed`` section as the bot reads it (``GuildConfig.from_dict``),
  and ``plan_dashboard_save``: what a dashboard save of the section writes, leaf by leaf,
  refusing in the panel's words what the panel refuses.

No discord and no database here, so the dashboard process imports it.
"""

from __future__ import annotations

import copy
import hashlib
import re
import secrets
from dataclasses import dataclass, field
from typing import Any, Iterable, Optional

from storage.settings.layout import (
    LAYOUT, PING_RULE_FROM, PING_RULE_TO, embed_feature_label, tier_label,
)

#: The embed tiers, in order (Role Tier Mapping's entries in the layout).
TIERS: tuple[str, ...] = tuple(
    item.key for item in LAYOUT.find("embed_settings/role_tiers").children)

#: The builder parts an admin can limit to tiers, in the panel's order (Feature Access's
#: entries in the layout). Exactly the flags the builder honours: anything else is inert.
EMBED_FEATURES: tuple[str, ...] = tuple(
    item.key for item in LAYOUT.find("embed_settings/feature_access").children)

#: Flags that used to exist and were never implemented. (The builder's author line is
#: ``author_line``, a different key on purpose: a leftover stored ``author_field`` must not
#: start deciding anything again.) Dropped wherever feature access is resolved, never offered.
RETIRED_EMBED_FEATURES: tuple[str, ...] = ("author_field",)

#: A description limit when none is set (the stored default).
DEFAULT_DESCRIPTION_LIMIT = 500
#: The range the panel's limit forms accept.
DESCRIPTION_LIMIT_MIN = 1
DESCRIPTION_LIMIT_MAX = 4000
#: The most roles one tier holds (the panel's tier picker, ``max_values``).
TIER_ROLE_MAX = 25

#: The feature's name, for refusals that name a setting.
_FEATURE_NAME = "Embed Settings"

#: Embed Channels' two modes, as the layout declares them.
CHANNEL_MODE_ONLY = "only"
CHANNEL_MODE_EXCEPT = "except"
CHANNEL_MODES: tuple[str, ...] = tuple(
    str(option.value)
    for option in LAYOUT.find("embed_settings/embed_channels/embed_channel_mode").options)
#: The most channels the list holds: what one Discord channel picker takes.
EMBED_CHANNELS_MAX = 25
#: The Discord channel types the list takes, by number: text, voice, announcement, stage,
#: forum and media (the ones with messages or posts; a thread follows its channel).
EMBED_CHANNEL_TYPES: tuple[int, ...] = (0, 2, 5, 13, 15, 16)
#: The refusals of a listed channel, on the panel and the dashboard alike.
EMBED_CHANNEL_NOT_HERE = "One of those channels is not in this server. Nothing was saved."
EMBED_CHANNEL_WRONG_TYPE = (
    "Embed Channels takes channels with messages or posts, not categories. Nothing was saved."
)
PING_CHANNEL_WRONG_TYPE = (
    "Ping Channels takes channels with messages or posts, not categories. Nothing was saved."
)

#: Ping Rules: the most rules a server holds, and the most roles and members together on
#: each side of one (Never Ping holds as many): what one Discord picker takes.
PING_RULES_MAX = 10
PING_PICKS_MAX = 25
#: The refusals, on the panel and the dashboard alike.
PING_RULE_NEEDS_BOTH = (
    "A ping rule needs at least one role or member on each side. Nothing was saved."
)
PING_RULE_EVERYONE = (
    "A rule cannot allow pinging @everyone. Only admins with Discord's Mention Everyone "
    "permission can do that. Nothing was saved."
)
PING_RULE_SIDE_FULL = (
    f"Each side of a ping rule holds at most {PING_PICKS_MAX} roles and members. "
    "Nothing was saved."
)
PING_RULES_FULL = (
    f"A server can have at most {PING_RULES_MAX} ping rules. Nothing was saved. "
    "Remove one first."
)
PING_RULES_CHANGED = (
    "Somebody else changed the ping rules in the meantime. Nothing was saved. Open them "
    "again, then repeat your change."
)
EMBED_CHANNELS_FULL = (
    f"This list holds at most {EMBED_CHANNELS_MAX} channels. Nothing was saved."
)
PING_SETTINGS_UNREAD = "These settings could not be read just now. Try again in a moment."
NEVER_PING_FULL = (
    f"Never Ping holds at most {PING_PICKS_MAX} roles and members. Nothing was saved."
)
#: What the screens say about a value they cannot read.
CHANNELS_DAMAGED = (
    "This list is damaged, so every channel is closed to members. Saving it again repairs it."
)
PING_RULE_DAMAGED = "This rule is damaged and allows nothing. Remove it."
NEVER_PING_DAMAGED = (
    "This list is damaged, so some pings are blocked for everyone. Saving it again repairs it."
)
#: Under a panel picker, which cannot show a role that was deleted or a member who left.
PING_GONE_NEVER = (
    "Some of these are no longer in this server. They stay listed until you press Clear or "
    "remove them on the dashboard."
)
PING_GONE_RULE = (
    "Some of these are no longer in this server. They stay in the rule until you remove the "
    "rule, or remove them on the dashboard."
)
PING_ROLE_NOT_HERE = "One of those roles is not in this server. Nothing was saved."
PING_MEMBER_NOT_HERE = "One of those members is not in this server. Nothing was saved."
PING_MEMBERS_UNCHECKED = (
    "Discord could not say whether those members are in this server. Nothing was saved. "
    "Try again in a moment."
)


def feature_label(key: str) -> str:
    """The label of a builder part in Feature Access ("Title Link")."""
    return embed_feature_label(key)


# -- The panel's validator and words -------------------------------------------------------


def validate_char_limit(raw: str):
    """The panel's description limit validator: ``(ok, value, error)`` for typed text, a
    whole number from 1 to 4000."""
    try:
        val = int(raw.strip())
    except ValueError:
        return False, None, "Please enter a valid number (1-4000)."
    if not (DESCRIPTION_LIMIT_MIN <= val <= DESCRIPTION_LIMIT_MAX):
        return False, None, "Limit must be between 1 and 4000."
    return True, val, ""


#: Sent when a tier save takes the server from no tier holding a role to at least one and
#: so switches Embed creation on (the panel's first tier save; the dashboard's too).
AUTO_ENABLED_MESSAGE = (
    "\u2705 **Embed creation is now enabled.** At least one tier has roles assigned, "
    "so members with those roles can use `/embed create`. "
    "Configure **Color Sets** and **Feature Access** to control what they can do."
)


# -- A save naming a tier with no role is refused, with the reason ---------------------------
#
# Owner ruling 2026-12-23, confirmed 2026-12-24: a save that is or would be a problem is
# REFUSED, on the dashboard and in the panel alike, and the refusal says why. A tier with
# no role grants nothing, so a description limit for it, a feature limited to it or a color
# set given to it would be dead configuration: one sentence says so for all three, on both
# surfaces (``plain`` for the dashboard).

#: The title of the refusal of a tier with no role.
TIER_NOT_CONFIGURED_TITLE = "Tier Not Configured"

#: What a save does with a tier, by subject: ``(what it cannot be, how to finish)``.
TIER_SUBJECT_LIMIT = "limit"
TIER_SUBJECT_FEATURE = "feature"
TIER_SUBJECT_COLOR_SET = "color_set"
_TIER_SUBJECTS: dict[str, tuple[str, str]] = {
    TIER_SUBJECT_LIMIT: ("be given a description limit", "set the limit again"),
    TIER_SUBJECT_FEATURE: ("be chosen for this feature", "choose {it} again"),
    TIER_SUBJECT_COLOR_SET: ("be chosen for this color set", "choose {it} again"),
}


def _tier_name(tier: str) -> str:
    return tier_label(tier) if tier in TIERS else str(tier).replace("_", " ").title()


def _joined(names: list[str]) -> str:
    """``A``, ``A and B``, ``A, B and C``."""
    if len(names) <= 1:
        return "".join(names)
    return f"{', '.join(names[:-1])} and {names[-1]}"


def tier_not_configured(tiers, subject: str, *, attempted: bool = True) -> tuple[str, str]:
    """The refusal of ``tiers`` (tier keys, at least one) for ``subject`` (a
    ``TIER_SUBJECT_*``) because they hold no role: ``(title, body)``. ``attempted``: a save
    was refused, so the body says nothing was saved; False for the tier limit's gate on
    pick, where nothing was tried yet."""
    names = [_tier_name(t) for t in dict.fromkeys(tiers)]
    if not names:
        raise ValueError("tier_not_configured needs at least one tier")
    cannot, finish = _TIER_SUBJECTS[subject]
    one = len(names) == 1
    body = (
        f"{_joined([f'**{n}**' for n in names])} {'has' if one else 'have'} no roles "
        f"assigned, so {'it' if one else 'they'} cannot {cannot}."
    )
    if attempted:
        body += " Nothing was saved."
    body += (
        f" Assign at least one role to {names[0] if one else 'each of ' + _joined(names)} in "
        f"**Role Tier Mapping**, then {finish.format(it='it' if one else 'them')}."
    )
    return TIER_NOT_CONFIGURED_TITLE, body


def added_tiers_without_roles(stored, wanted, held) -> list[str]:
    """The tiers a save ADDS (in ``wanted``, not in ``stored``) that hold no role (not in
    ``held``), in ``wanted``'s order. A tier already stored never blocks a save, and taking
    tiers away is never refused."""
    stored = set(stored or [])
    held = set(held or [])
    return [t for t in dict.fromkeys(wanted or []) if t not in stored and t not in held]


def feature_left_open(stored, wanted, held) -> bool:
    """True when a CHANGED Feature Access save would leave the feature limited to tiers
    none of which holds a role (``wanted`` not empty, differing from ``stored`` as a set,
    and no tier of it in ``held``). The bot reads such a feature as open to everyone who
    can use /embed, so a save that only takes tiers away can open it without adding
    anything (a tier stored before 2026-12-24 may hold no role). No tier at all (a Clear)
    is the deliberate way to open a feature and is never judged here."""
    wanted = list(dict.fromkeys(wanted or []))
    if not wanted or set(wanted) == set(stored or []):
        return False
    held = set(held or [])
    return not any(t in held for t in wanted)


def feature_open_refusal() -> tuple[str, str]:
    """The refusal of a Feature Access save that ``feature_left_open``: ``(title, body)``
    (owner ruling 2026-12-24, after the commit's security review)."""
    return (
        TIER_NOT_CONFIGURED_TITLE,
        "None of the tiers left on this feature has roles assigned, so it would be open to "
        "everyone who can use `/embed`. Nothing was saved. Keep a tier that has roles, or "
        "clear the feature to open it to everyone.",
    )


def feature_tiers_refusal(stored, wanted, held) -> tuple[str, str] | None:
    """The refusal of a Feature Access save of ``wanted`` over ``stored``, with ``held``
    the tiers holding a role after it, or None when it goes through: first a tier the save
    ADDS that holds no role (``tier_not_configured``), then a changed list left with no
    tier that holds one (``feature_open_refusal``). The panel's picker and the dashboard's
    save both ask this."""
    empty = added_tiers_without_roles(stored, wanted, held)
    if empty:
        return tier_not_configured(empty, TIER_SUBJECT_FEATURE)
    if feature_left_open(stored, wanted, held):
        return feature_open_refusal()
    return None


def tier_gate_notice(tier: str) -> tuple[str, str]:
    """The tier limit's gate on pick (a tier picked while it holds no role): the refusal's
    sentence without "Nothing was saved.", since nothing was tried yet."""
    return tier_not_configured([tier], TIER_SUBJECT_LIMIT, attempted=False)


def tier_limit_opens(tier_has_roles: bool, limit_stored: bool) -> bool:
    """Whether a tier's description limit may be opened (round H1, 2026-12-23, owner
    ruling): while the tier holds a role, or while a limit is stored for it, so a stored
    limit can always be cleared. A tier with neither is gated with ``tier_gate_notice``."""
    return bool(tier_has_roles or limit_stored)


def tier_limit_refusal(tier: str, *, tier_has_roles: bool, clearing: bool) -> tuple[str, str] | None:
    """The refusal of a save of ``tier``'s description limit, or None when it goes through
    (the panel's form submit and the dashboard's save both ask this). Clearing a limit
    always goes through; a value only while the tier holds a role (the "Tier Not
    Configured" refusal, ``(title, body)``)."""
    if clearing or tier_has_roles:
        return None
    return tier_not_configured([tier], TIER_SUBJECT_LIMIT)


#: The title of the refusal of a save that takes a used tier's last role (owner ruling
#: 2026-12-24, "last-role removal in").
TIER_STILL_IN_USE_TITLE = "Tier Still In Use"


def tier_still_in_use(tier: str, *, limit: bool = False, features=(),
                      color_sets=()) -> tuple[str, str] | None:
    """The refusal of a save that leaves ``tier`` with no role while something still uses
    it after the same save: its description limit (``limit``), the Feature Access entries
    naming it (``features``, feature keys) and the color sets given to it (``color_sets``,
    their names); ``(title, body)``, or None when nothing uses it. The panel's Clear and the
    dashboard's save both ask this."""
    uses: list[str] = []
    if limit:
        uses.append("its description limit")
    uses += [f"{LAYOUT.label('embed_settings/feature_access')} > {feature_label(k)}"
             for k in dict.fromkeys(features)]
    uses += [f'the color set "{name}"' for name in color_sets]
    if not uses:
        return None
    name = _tier_name(tier)
    body = (
        f"**{name}** cannot lose its last role while it is still used by: {', '.join(uses)}. "
        f"Nothing was saved. Remove {'that' if len(uses) == 1 else 'those'} first, or leave "
        f"a role on {name}."
    )
    return TIER_STILL_IN_USE_TITLE, body


def tier_uses_in(tier: str, description_limits: Any, feature_access: Any) -> dict:
    """What in the ``embed`` section uses ``tier``: ``{"limit": bool, "features": [feature
    keys]}``, the keyword arguments of ``tier_still_in_use`` other than the color sets.
    ``description_limits`` / ``feature_access`` as ``resolve_embed`` gives them (anything
    that is not a map reads as using nothing). The panel's Clear and the dashboard's save
    read the uses through this, so they can never disagree on what counts."""
    limits = description_limits.get("tier_limits") if isinstance(description_limits, dict) else None
    limits = limits if isinstance(limits, dict) else {}
    access = feature_access if isinstance(feature_access, dict) else {}
    return {
        "limit": tier in limits,
        "features": [k for k in EMBED_FEATURES
                     if isinstance(access.get(k), list) and tier in access[k]],
    }


def tier_clear_refusal(tier: str, embed: Any, color_sets=()) -> tuple[str, str] | None:
    """The panel's Clear of ``tier``'s roles (owner ruling 2026-12-24): ``(title, body)``
    refusing it while the tier holds a role NOW and something still uses it (its
    description limit, a Feature Access entry, a color set given to it: ``color_sets``,
    the names), else None. ``embed``: the stored section, read fresh by the caller. A tier
    already holding no role is never judged (its Clear changes nothing)."""
    section = resolve_embed(embed)
    if tier not in tiers_with_roles(section["role_tier"]):
        return None
    return tier_still_in_use(
        tier, **tier_uses_in(tier, section["description_limits"], section["feature_access"]),
        color_sets=list(color_sets or []),
    )


def tier_uses_unchecked(tier: str) -> tuple[str, str]:
    """The panel's refusal of a Clear of ``tier``'s roles when what uses the tier could not
    be read (failing closed: a Clear let through blind could leave a feature limited to a
    tier nobody holds, which reads as open to everyone): ``(title, body)``."""
    name = _tier_name(tier)
    return (
        "Could Not Check",
        f"The bot could not check whether anything still uses **{name}**, so its roles "
        "were not cleared. Nothing was saved. Try again in a moment.",
    )


def tier_uses_unreadable(tier: str) -> str:
    """The dashboard's refusal, in plain words, of a save that leaves ``tier`` with no role
    when the color sets could not be read to check that none still uses it (failing
    closed)."""
    name = _tier_name(tier)
    return (
        f"{_name(LAYOUT.label('embed_settings/role_tiers'))}: {name} would be left with no "
        "roles, and the color sets could not be read to check that none of them still uses "
        "it. Nothing was saved. Try again in a moment."
    )


def plain(text: str) -> str:
    """A panel text without its Discord marks (bold, code, the leading emoji, an italic
    line), its lines joined, for the web page."""
    for mark in ("\u2705 ", "\u26a0\ufe0f "):
        text = text.replace(mark, "")
    text = text.replace("**", "").replace("`", "")
    lines = []
    for line in text.splitlines():
        line = line.strip()
        if len(line) > 1 and line.startswith("_") and line.endswith("_"):
            line = line[1:-1]
        if line:
            lines.append(line)
    return " ".join(lines)


# -- Embed Channels ------------------------------------------------------------------------


@dataclass(frozen=True)
class EmbedChannels:
    """Where members may use embeds. ``readable`` False: something is stored that nobody
    writes, so no channel is allowed until an admin saves the setting again."""

    mode: str = CHANNEL_MODE_ONLY
    ids: tuple[str, ...] = ()
    readable: bool = True

    @property
    def limited(self) -> bool:
        """Whether any channel is closed to members (nothing listed: none is)."""
        return bool(self.ids) or not self.readable

    def allows(self, channel_id: Any) -> bool:
        """Whether members may use embeds in this channel (a thread: ask with its
        parent's id). Judged by the ids as stored, never by which still exist, so "only
        these" with every one deleted stays closed."""
        if not self.readable:
            return False
        if not self.ids:
            return True
        return (str(channel_id) in self.ids) == (self.mode == CHANNEL_MODE_ONLY)


def default_embed_channels() -> dict:
    """The stored shape with nothing listed: every channel."""
    return {"mode": CHANNEL_MODE_ONLY, "ids": []}


def _is_id(value: Any) -> bool:
    """Whether a stored list entry is a channel id: digits, as text or as a number."""
    if isinstance(value, bool) or not isinstance(value, (int, str)):
        return False
    return str(value).isascii() and str(value).isdigit()


def read_embed_channels(embed: Any) -> EmbedChannels:
    """Embed Channels from the ``embed`` section. Never stored, or stored
    with no ids, is every channel; a shape,
    a mode or a list entry nobody writes reads as closed (``readable`` False), never as open."""
    return read_channel_list(embed, "channels")


def read_ping_channels(embed: Any) -> EmbedChannels:
    """Ping Channels from the ``embed`` section, by the same rules: where members' pings may
    notify others."""
    return read_channel_list(embed, "ping_channels")


def channel_list_view(stored: Any) -> dict:
    """A stored channel list as the dashboard shows it: how it works, the readable ids, and
    ``damaged`` while something in it cannot be read."""
    found = read_channel_list({"channels": stored}, "channels")
    if found.readable:
        return {"mode": found.mode, "ids": list(found.ids)}
    source = stored if isinstance(stored, dict) else {}
    mode = source.get("mode")
    return {"mode": mode if isinstance(mode, str) and mode in CHANNEL_MODES else CHANNEL_MODE_ONLY,
            "ids": _readable_ids(source.get("ids")), "damaged": True}


def read_channel_list(embed: Any, key: str) -> EmbedChannels:
    """The channel list stored at ``embed.<key>`` (``CHANNEL_LISTS``)."""
    section = embed if isinstance(embed, dict) else {}
    stored = section.get(key)
    if stored is None:
        return EmbedChannels()
    ids = stored.get("ids", []) if isinstance(stored, dict) else None
    mode = stored.get("mode", CHANNEL_MODE_ONLY) if isinstance(stored, dict) else None
    if (not isinstance(ids, (list, tuple)) or mode not in CHANNEL_MODES
            or not all(_is_id(i) for i in ids)):
        return EmbedChannels(readable=False)
    return EmbedChannels(mode=mode, ids=tuple(dict.fromkeys(str(i) for i in ids)))


# -- Pings ---------------------------------------------------------------------------------


def _ids(value: Any) -> Optional[tuple[str, ...]]:
    """A stored list of ids as text, each once; None when it is no list or holds anything
    that is not an id."""
    if not isinstance(value, (list, tuple)) or not all(_is_id(i) for i in value):
        return None
    return tuple(dict.fromkeys(str(i) for i in value))


def _readable_ids(value: Any) -> list[str]:
    """The ids in a damaged list, so an admin still sees them."""
    return list(dict.fromkeys(str(i) for i in value if _is_id(i))) if isinstance(
        value, (list, tuple)) else []


@dataclass(frozen=True)
class PingRule:
    """One stored rule. ``key`` names it on the screens: its id, or for a damaged one a
    fingerprint. ``readable`` False: it grants nothing and can only be removed."""

    key: str
    from_roles: tuple[str, ...] = ()
    from_members: tuple[str, ...] = ()
    to_roles: tuple[str, ...] = ()
    to_members: tuple[str, ...] = ()
    readable: bool = True


#: A rule's own id. A damaged rule's key starts with "?", which no id can hold.
_RULE_ID = re.compile(r"[A-Za-z0-9_-]{1,64}")
_DAMAGED = "?"


def _rule_list(stored: Any) -> list:
    """What is stored as a list of rules; a value that is no list is one damaged rule, so
    it is shown and removed like any other."""
    if stored is None:
        return []
    return list(stored) if isinstance(stored, (list, tuple)) else [stored]


def _damaged_rule(raw: Any, index: int) -> PingRule:
    mark = hashlib.sha256(repr(raw).encode("utf-8", "replace")).hexdigest()[:12]
    return PingRule(key=f"{_DAMAGED}{index}-{mark}", readable=False)


def _ping_rules_of(stored: Any) -> list[PingRule]:
    rules: list[PingRule] = []
    seen: set[str] = set()
    for index, raw in enumerate(_rule_list(stored)):
        rule = None
        rule_id = raw.get("id") if isinstance(raw, dict) else None
        if isinstance(rule_id, str) and _RULE_ID.fullmatch(rule_id) and rule_id not in seen:
            sides = [raw.get(side) for side in ("from", "to")]
            if all(isinstance(side, dict) for side in sides):
                lists = [_ids(side.get(kind, [])) for side in sides for kind in ("roles", "members")]
                if None not in lists and (lists[0] or lists[1]) and (lists[2] or lists[3]):
                    rule = PingRule(rule_id, *lists)
        if rule is not None:
            seen.add(rule_id)
        rules.append(rule or _damaged_rule(raw, index))
    return rules


def read_ping_rules(embed: Any) -> list[PingRule]:
    """Ping Rules from the ``embed`` section, the damaged ones included (``readable``)."""
    return _ping_rules_of(embed.get("ping_rules") if isinstance(embed, dict) else None)


@dataclass(frozen=True)
class NeverPing:
    """Never Ping as the bot applies it. None (not an empty list) for a kind that could not
    be read: then nobody of that kind may be pinged."""

    roles: Optional[tuple[str, ...]] = ()
    members: Optional[tuple[str, ...]] = ()

    @property
    def readable(self) -> bool:
        return self.roles is not None and self.members is not None


def _never_ping_of(stored: Any) -> NeverPing:
    if not isinstance(stored, dict):
        return NeverPing(None, None)
    return NeverPing(_ids(stored.get("roles", [])), _ids(stored.get("members", [])))


def read_never_ping(embed: Any) -> NeverPing:
    """Never Ping from the ``embed`` section. Never stored is nobody listed."""
    section = embed if isinstance(embed, dict) else {}
    return _never_ping_of(section["never_ping"]) if "never_ping" in section else NeverPing()


def default_never_ping() -> dict:
    return {"roles": [], "members": []}


def never_ping_view(stored: Any) -> dict:
    """Never Ping as the screens list it: the readable ids, and ``damaged`` while something
    in it cannot be read."""
    source = stored if isinstance(stored, dict) else {}
    view: dict = {kind: _readable_ids(source.get(kind, [])) for kind in ("roles", "members")}
    if not _never_ping_of(stored).readable:
        view["damaged"] = True
    return view


def ping_rules_view(stored: Any) -> list[dict]:
    """Ping Rules as the dashboard gets them and sends them back: every rule with its
    ``key`` as ``id``, a damaged one marked and empty."""
    return [
        {"id": rule.key,
         "from": {"roles": list(rule.from_roles), "members": list(rule.from_members)},
         "to": {"roles": list(rule.to_roles), "members": list(rule.to_members)},
         **({} if rule.readable else {"damaged": True})}
        for rule in _ping_rules_of(stored)
    ]


def may_ping(embed: Any, *, member_id: Any, role_ids: Iterable[Any], guild_id: Any,
             channel_id: Any) -> tuple[list[str], list[str]]:
    """``(role ids, member ids)`` the rules let this member ping in a channel (a thread: its
    parent's id). A rule covers them by name, through a role they hold, or through
    @everyone, whose role id is the server's. Nothing where Ping Channels are closed, or
    when it is not known which channel it is while they are limited."""
    channels = read_ping_channels(embed)
    if channels.limited and (channel_id is None or not channels.allows(channel_id)):
        return [], []
    held = {str(r) for r in role_ids} | {str(guild_id)}
    roles: list[str] = []
    members: list[str] = []
    for rule in read_ping_rules(embed):
        if rule.readable and (str(member_id) in rule.from_members or held & set(rule.from_roles)):
            roles += rule.to_roles
            members += rule.to_members
    return list(dict.fromkeys(roles)), list(dict.fromkeys(members))


def ping_settings_naming(embed: Any, member_id: Any) -> list[str]:
    """Which ping settings name this member, for their own export: never who else is in them.
    A damaged rule or list counts too, since the id is stored all the same."""
    section = embed if isinstance(embed, dict) else {}

    def _named(side: Any) -> bool:
        members = side.get("members") if isinstance(side, dict) else None
        return str(member_id) in _readable_ids(members)

    raw = [r for r in _rule_list(section.get("ping_rules")) if isinstance(r, dict)]
    name = LAYOUT.label("embed_settings/ping_rules")
    found = [f"{name}: {words}" for side, words in (("from", PING_RULE_FROM), ("to", PING_RULE_TO))
             if any(_named(rule.get(side)) for rule in raw)]
    if _named(section.get("never_ping")):
        found.append(LAYOUT.label("embed_settings/never_ping"))
    return found


def build_ping_rule(sender: dict, target: dict, *, guild_id: Any, key: Optional[str] = None,
                    had: Optional[PingRule] = None) -> dict:
    """The rule to store for these two sides (``{"roles": ids, "members": ids}``), or
    ``EmbedSaveRefused``. ``had``: the rule being changed, whose side may stay as long as it
    already was."""
    sides = {}
    for name, side, before in (
        ("from", sender, len(had.from_roles + had.from_members) if had else 0),
        ("to", target, len(had.to_roles + had.to_members) if had else 0),
    ):
        roles, members = _ids(side.get("roles", [])), _ids(side.get("members", []))
        if roles is None or members is None:
            raise EmbedSaveRefused(PING_RULE_SHAPE)
        if not roles and not members:
            raise EmbedSaveRefused(PING_RULE_NEEDS_BOTH)
        if len(roles) + len(members) > max(PING_PICKS_MAX, before):
            raise EmbedSaveRefused(PING_RULE_SIDE_FULL)
        sides[name] = {"roles": list(roles), "members": list(members)}
    if str(guild_id) in sides["to"]["roles"]:
        raise EmbedSaveRefused(PING_RULE_EVERYONE)
    return {"id": key or secrets.token_hex(6), **sides}


def rules_with(stored: Any, rule: dict, *, was: Optional[PingRule] = None) -> list:
    """The stored list with ``rule`` added, or in the place of ``was`` as it was opened.
    Refused when that rule was changed or removed meanwhile, so it never comes back."""
    raw, read = _rule_list(stored), _ping_rules_of(stored)
    if was is None:
        if len(raw) >= PING_RULES_MAX:
            raise EmbedSaveRefused(PING_RULES_FULL)
        return [*raw, rule]
    if was not in read:
        raise EmbedSaveRefused(PING_RULES_CHANGED)
    raw[read.index(was)] = rule
    return raw


def rules_without(stored: Any, was: PingRule) -> list:
    """The stored list without ``was``; refused when that rule was changed or removed since
    it was opened."""
    raw, read = _rule_list(stored), _ping_rules_of(stored)
    if was not in read:
        raise EmbedSaveRefused(PING_RULES_CHANGED)
    del raw[read.index(was)]
    return raw


def changed_meanwhile(paths: Iterable[str]) -> str:
    """The refusal when one of these stored settings (``embed.<key>``) is no longer what the
    save was made from."""
    keys = [path.split(".")[-1] for path in paths]
    if keys == ["ping_rules"]:
        return PING_RULES_CHANGED
    entries = {"ping_rules": "embed_settings/ping_rules", "never_ping": "embed_settings/never_ping",
               **{key: entry for key, (entry, _mode) in CHANNEL_LISTS.items()}}
    names = " or ".join(LAYOUT.label(entries[key]) for key in keys if key in entries) or "these settings"
    return (f"Somebody else changed {names} in the meantime. Nothing was saved. Reload the page, "
            "then repeat your change.")


# -- The section as the bot reads it -------------------------------------------------------


def resolve_embed(stored: Any) -> dict:
    """The ``embed`` section as ``GuildConfig.from_dict`` gives it to the bot: the stored
    keys over the defaults, and ``enabled`` (when never stored) on exactly while a tier
    holds a role."""
    stored = stored if isinstance(stored, dict) else {}
    out = copy.deepcopy(stored)
    out.setdefault("default_color", None)
    out.setdefault("role_tier", {})
    out.setdefault("description_limits", {"default_limit": DEFAULT_DESCRIPTION_LIMIT})
    out.setdefault("feature_access", {})
    out.setdefault("free_color_access", False)
    out.setdefault("channels", default_embed_channels())
    out.setdefault("ping_rules", [])
    out.setdefault("never_ping", default_never_ping())
    out.setdefault("ping_channels", default_embed_channels())
    if "enabled" not in stored:
        out["enabled"] = bool(out["role_tier"])
    return out


def tiers_with_roles(role_tier: Any) -> set[str]:
    """The tiers at least one role maps to."""
    if not isinstance(role_tier, dict):
        return set()
    return {t for tiers in role_tier.values() if isinstance(tiers, list) for t in tiers}


# -- A dashboard save of the section -------------------------------------------------------


class EmbedSaveRefused(ValueError):
    """A dashboard save the panel would refuse; ``str()`` is the words shown."""


@dataclass
class EmbedSavePlan:
    """What one dashboard save of ``embed`` writes.

    ``sets`` / ``unsets``: dotted paths, one per stored leaf that changes (a role's tier
    list, a tier's limit, a feature's tiers), never a whole map over another admin's edit.
    ``audit``: one ``(key, old, new)`` per changed top-level key, as every other section's
    save records it. ``added_roles``: role ids this save adds to the mapping (each must be
    one of the server's); ``added_channels`` the channel ids it adds to Embed Channels
    (the same); ``added_ping_channels`` / ``_roles`` / ``_members`` what it adds to Ping
    Channels, and to Ping Rules and Never Ping (the same). ``expect``: ``{path: value}`` that
    must still be stored when it is written. ``auto_enabled``: the save switched Embed creation on, as the
    panel's first tier save does. ``notices``: ``(tone, text)`` lines for the page.
    """

    sets: dict[str, Any] = field(default_factory=dict)
    unsets: list[str] = field(default_factory=list)
    audit: list[tuple[str, Any, Any]] = field(default_factory=list)
    added_roles: list[str] = field(default_factory=list)
    added_channels: list[str] = field(default_factory=list)
    added_ping_channels: list[str] = field(default_factory=list)
    added_ping_roles: list[str] = field(default_factory=list)
    added_ping_members: list[str] = field(default_factory=list)
    expect: dict[str, Any] = field(default_factory=dict)
    auto_enabled: bool = False
    notices: list[tuple[str, str]] = field(default_factory=list)


def _name(*labels: str) -> str:
    return " > ".join((_FEATURE_NAME,) + labels)


def _unknown(path: str) -> EmbedSaveRefused:
    return EmbedSaveRefused(f"Unknown field '{path}'")


def _role_tier(sent: Any) -> dict[str, list[str]]:
    """A sent role-to-tier map, checked: role ids to lists of known tiers, empty lists
    left out (a role with no tier is not in the map)."""
    group = _name(LAYOUT.label("embed_settings/role_tiers"))
    shape = EmbedSaveRefused(f"{group} must map role ids to tiers.")
    if not isinstance(sent, dict):
        raise shape
    out: dict[str, list[str]] = {}
    for rid, tiers in sent.items():
        rid = str(rid)
        if not rid.isascii() or not rid.isdigit() or not isinstance(tiers, list):
            raise shape
        clean: list[str] = []
        for tier in tiers:
            if tier not in TIERS:
                raise EmbedSaveRefused(f"{group} has no tier {tier!r}.")
            if tier not in clean:
                clean.append(tier)
        if clean:
            out[rid] = clean
    return out


def _roles_of(role_tier: dict, tier: str) -> set[str]:
    return {rid for rid, tiers in role_tier.items() if isinstance(tiers, list) and tier in tiers}


def _limit(value: Any, name: str) -> int:
    """A sent limit, judged by the panel's validator (a whole number from 1 to 4000)."""
    if isinstance(value, bool) or not isinstance(value, (int, str)):
        ok, number, error = False, None, "Please enter a valid number (1-4000)."
    else:
        ok, number, error = validate_char_limit(str(value))
    if not ok:
        raise EmbedSaveRefused(f"{name}: {error}")
    return number


def _feature_tiers(value: Any, name: str) -> list[str]:
    labels = ", ".join(tier_label(t) for t in TIERS)
    if value is None:
        return []
    if not isinstance(value, list) or any(t not in TIERS for t in value) \
            or len(set(value)) != len(value):
        raise EmbedSaveRefused(f"{name} can only hold the tiers {labels}, each once.")
    return list(value)


#: The two channel lists, by their key in the section: ``(layout entry, its mode's entry)``.
CHANNEL_LISTS: dict[str, tuple[str, str]] = {
    "channels": ("embed_settings/embed_channels", "embed_settings/embed_channels/embed_channel_mode"),
    "ping_channels": ("embed_settings/ping_channels", "embed_settings/ping_channels/ping_channel_mode"),
}


def _channels(sent: Any, before: Any, list_key: str) -> dict:
    """A sent channel list (Embed Channels or Ping Channels), checked: a known mode and a
    list of channel ids, each once. What is not sent stays as it was."""
    entry, mode_entry = CHANNEL_LISTS[list_key]
    name = LAYOUT.label(entry)
    if not isinstance(sent, dict):
        raise EmbedSaveRefused(f"{_name(name)} must hold how the list works and its channels.")
    for key in sent:
        if key not in ("mode", "ids"):
            raise _unknown(f"embed.{list_key}.{key}")
    before = before if isinstance(before, dict) else default_embed_channels()
    mode = sent.get("mode", before.get("mode", CHANNEL_MODE_ONLY))
    ids = sent.get("ids", before.get("ids", []))
    if not isinstance(mode, str) or mode not in CHANNEL_MODES:
        choices = " or ".join(
            f'"{label}"' for label in LAYOUT.option_labels(mode_entry).values())
        raise EmbedSaveRefused(f"{_name(name)} can only be set to {choices}.")
    shape = EmbedSaveRefused(f"{_name(name)} must hold a list of channel ids.")
    if not isinstance(ids, list):
        raise shape
    clean: list[str] = []
    for channel_id in ids:
        if not _is_id(channel_id):
            raise shape
        text = str(channel_id)
        if text not in clean:
            clean.append(text)
    if len(clean) > EMBED_CHANNELS_MAX:
        raise EmbedSaveRefused(
            f"{_name(name)} can hold at most {EMBED_CHANNELS_MAX} channels, the same as in the "
            f"Discord admin panel. Remove some, then save again.")
    return {"mode": mode, "ids": clean}


def _plan_leaves(plan: EmbedSavePlan, raw: dict, key: str, new: dict) -> None:
    """Write ``new`` at ``embed.<key>``: the leaves that differ, or whole over a stored value
    that is not an object."""
    if isinstance(raw.get(key, {}), dict):
        for leaf, value in new.items():
            if (raw.get(key) or {}).get(leaf) != value:
                plan.sets[f"embed.{key}.{leaf}"] = value
    else:
        plan.sets[f"embed.{key}"] = new


def _plan_channels(plan: EmbedSavePlan, sent: dict, raw: dict, old: dict,
                   key: str) -> tuple[dict, list[str]]:
    """Plan one channel list: ``(its value after the save, the channels added)``."""
    before = old[key]
    if key not in sent:
        return before, []
    view = channel_list_view(before)
    # A page opened before 2026-12-29 sends Embed Channels without what it was opened with.
    value = _opened_with(sent[key], view, key, required=key != "channels")
    if value in (before, view):
        return before, []
    new = _channels(value, view, key)
    if new == before:
        return before, []
    if view.get("damaged") and not new["ids"]:
        # No channel listed would open every channel.
        raise EmbedSaveRefused(
            f"{LAYOUT.label(CHANNEL_LISTS[key][0])} is damaged. List at least one channel, or "
            "press Clear on its list in /admin panel. Nothing was saved.")
    plan.expect[f"embed.{key}"] = raw.get(key)
    _plan_leaves(plan, raw, key, new)
    had = read_channel_list({key: before}, key).ids
    return new, [c for c in new["ids"] if c not in had]


def _opened_with(sent: Any, view: dict, key: str, *, required: bool = True) -> Any:
    """The value the page sent for a setting saved whole, without its ``was`` (the value the
    page was opened with). Refused when that is no longer what is stored, unless nothing is
    changed: a page left open must never undo another admin's save."""
    if not isinstance(sent, dict):
        return sent
    value = {k: v for k, v in sent.items() if k != "was"}
    if value != view and ("was" in sent or required) and sent.get("was") != view:
        raise EmbedSaveRefused(changed_meanwhile([f"embed.{key}"]))
    return value


#: A sent value of no shape the page makes.
PING_RULE_SHAPE = f"{_name(LAYOUT.label('embed_settings/ping_rules'))} must hold a list of rules."


def _ping_rules(plan: EmbedSavePlan, sent: Any, stored: Any, guild_id: Any) -> list:
    """The stored list after a dashboard save of Ping Rules. ``sent``: ``{"rules": [...],
    "was": [...]}``, both as ``ping_rules_view`` gives them; a rule with no ``id`` is new.
    ``was`` is the list the page was opened with: when that is no longer what is stored the
    save is refused, so a page left open never brings back a rule or drops a new one."""
    if (not isinstance(sent, dict) or set(sent) != {"rules", "was"}
            or not isinstance(sent["rules"], list)):
        raise EmbedSaveRefused(PING_RULE_SHAPE)
    view = ping_rules_view(stored)
    if sent["was"] != view:
        raise EmbedSaveRefused(PING_RULES_CHANGED)
    raw = {rule.key: entry for rule, entry in zip(_ping_rules_of(stored), _rule_list(stored))}
    read = {rule.key: rule for rule in _ping_rules_of(stored)}
    shown = {entry["id"]: entry for entry in view}
    out: list = []
    used: set[str] = set()
    for rule in sent["rules"]:
        if not isinstance(rule, dict) or not isinstance(rule.get("id"), str):
            raise EmbedSaveRefused(PING_RULE_SHAPE)
        key = rule["id"]
        if key:
            if key not in raw or key in used:
                raise EmbedSaveRefused(PING_RULES_CHANGED)
            used.add(key)
            if rule == shown[key]:
                out.append(raw[key])
                continue
        had = read.get(key)
        if (set(rule) != {"id", "from", "to"} or (had is not None and not had.readable)
                or not all(isinstance(rule[side], dict) and set(rule[side]) == {"roles", "members"}
                           for side in ("from", "to"))):
            raise EmbedSaveRefused(PING_RULE_SHAPE)
        new = build_ping_rule(rule["from"], rule["to"], guild_id=guild_id, key=key or None, had=had)
        for side, roles, members in (
            ("from", had.from_roles if had else (), had.from_members if had else ()),
            ("to", had.to_roles if had else (), had.to_members if had else ()),
        ):
            plan.added_ping_roles += [i for i in new[side]["roles"] if i not in roles]
            plan.added_ping_members += [i for i in new[side]["members"] if i not in members]
        out.append(new)
    if len(out) > max(PING_RULES_MAX, len(raw)):
        raise EmbedSaveRefused(PING_RULES_FULL)
    return out


def _never_ping(plan: EmbedSavePlan, sent: Any, stored: Any) -> dict:
    """Never Ping after a dashboard save that changes it."""
    shape = EmbedSaveRefused(
        f"{_name(LAYOUT.label('embed_settings/never_ping'))} must hold a list of roles and a "
        "list of members.")
    if not isinstance(sent, dict) or set(sent) != {"roles", "members"}:
        raise shape
    roles, members = _ids(sent["roles"]), _ids(sent["members"])
    if roles is None or members is None:
        raise shape
    had = never_ping_view(stored)
    if len(roles) + len(members) > max(PING_PICKS_MAX, len(had["roles"]) + len(had["members"])):
        raise EmbedSaveRefused(NEVER_PING_FULL)
    plan.added_ping_roles += [i for i in roles if i not in had["roles"]]
    plan.added_ping_members += [i for i in members if i not in had["members"]]
    return {"roles": list(roles), "members": list(members)}


def tiers_emptied_by(sent: Any, stored: Any) -> list[str]:
    """The tiers a dashboard save of ``embed`` takes from holding a role to holding none,
    in tier order (empty for a save that does not send a valid ``role_tier``; the planner
    refuses an invalid one itself). The settings route asks this before the planner, to
    read the color sets' tier assignments only when a tier loses its last role."""
    if not isinstance(sent, dict) or "role_tier" not in sent:
        return []
    old = resolve_embed(stored if isinstance(stored, dict) else {})
    old_map = old["role_tier"] if isinstance(old["role_tier"], dict) else {}
    try:
        new_map = _role_tier(sent["role_tier"])
    except EmbedSaveRefused:
        return []
    held_after = tiers_with_roles(new_map)
    return [t for t in TIERS if t in tiers_with_roles(old_map) and t not in held_after]


def plan_dashboard_save(sent: dict, stored: Any, *, tier_color_sets: Any = None,
                        guild_id: Any = None) -> EmbedSavePlan:
    """What a dashboard save of the ``embed`` section writes (``sent``: the keys the page
    sends, ``enabled`` / ``role_tier`` / ``description_limits`` / ``feature_access`` /
    ``channels`` / ``ping_rules`` / ``never_ping`` / ``ping_channels``; ``guild_id``: the
    server's, needed for ``ping_rules``, since @everyone's role id is the server's;
    ``stored``: the section as stored, ``{}`` when the document has none; a stored value
    that is not an object is replaced whole). Raises ``EmbedSaveRefused`` in the panel's
    words for what the panel refuses.

    ``tier_color_sets``: for a save that takes a tier's last role (``tiers_emptied_by``),
    the names of the color sets given to each tier (``{tier: [names]}``), read by the route
    for that save only; None means they could not be read, and such a save is refused
    (failing closed). A save that empties no tier never reads it.

    The rules the panel applies: a limit is a whole number from 1 to 4000 and the default
    always holds one; a tier limit can be set only while that tier holds a role (the
    "Tier Not Configured" refusal; clearing one always works); a tier holds at most 25
    roles (a list already longer may stay or shrink); a feature takes tiers only, and a
    tier it ADDS must hold a role after the save ("Tier Not Configured", owner ruling
    2026-12-23); a tier that loses its last role in the save must not still be used after
    it by its limit, a feature or a color set ("Tier Still In Use", owner ruling
    2026-12-24); and the save that takes the server from no tier holding a role to at
    least one switches Embed creation on, unless the same save sets the switch itself."""
    raw = stored if isinstance(stored, dict) else {}
    old = resolve_embed(raw)
    plan = EmbedSavePlan()

    # -- Role Tier Mapping -----------------------------------------------------------------
    old_map = old["role_tier"] if isinstance(old["role_tier"], dict) else {}
    new_map = old_map
    if "role_tier" in sent:
        new_map = _role_tier(sent["role_tier"])
        for tier in TIERS:
            wanted, had = _roles_of(new_map, tier), _roles_of(old_map, tier)
            if len(wanted) > TIER_ROLE_MAX and len(wanted) > len(had):
                raise EmbedSaveRefused(
                    f"{_name(tier_label(tier))} can hold at most {TIER_ROLE_MAX} roles, the "
                    f"same as in the Discord admin panel. Remove some, then save again.")
        if new_map != old_map:
            if not isinstance(raw.get("role_tier", {}), dict):
                plan.sets["embed.role_tier"] = new_map
            else:
                for rid in dict.fromkeys([*old_map, *new_map]):
                    if rid not in new_map:
                        plan.unsets.append(f"embed.role_tier.{rid}")
                    elif old_map.get(rid) != new_map[rid]:
                        plan.sets[f"embed.role_tier.{rid}"] = new_map[rid]
            plan.added_roles = [rid for rid in new_map if rid not in old_map]
            plan.audit.append(("embed.role_tier", old_map, new_map))
    held_after = tiers_with_roles(new_map)
    new_limits = old["description_limits"]
    new_access = old["feature_access"]

    # -- Description Limits ----------------------------------------------------------------
    if "description_limits" in sent:
        limits = sent["description_limits"]
        group = LAYOUT.label("embed_settings/description_limits")
        if not isinstance(limits, dict):
            raise EmbedSaveRefused(f"{_name(group)} must hold the limits.")
        old_limits = old["description_limits"] if isinstance(old["description_limits"], dict) else {}
        raw_limits = raw.get("description_limits")
        for key, value in limits.items():
            if key not in ("default_limit", "tier_limits") and value != old_limits.get(key):
                raise _unknown(f"embed.description_limits.{key}")
        new_limits = copy.deepcopy(old_limits)
        writes: dict[str, Any] = {}
        clears: list[str] = []
        if "default_limit" in limits:
            before = old_limits.get("default_limit", DEFAULT_DESCRIPTION_LIMIT)
            if limits["default_limit"] != before:
                number = _limit(limits["default_limit"], _name(
                    LAYOUT.label("embed_settings/description_limits/default_limit")))
                if number != before:
                    new_limits["default_limit"] = number
                    writes["default_limit"] = number
        if "tier_limits" in limits:
            sent_tiers = limits["tier_limits"]
            if sent_tiers is None:
                sent_tiers = {}
            if not isinstance(sent_tiers, dict):
                raise EmbedSaveRefused(f"{_name(group)} must hold the limits.")
            old_tiers = old_limits.get("tier_limits") or {}
            old_tiers = old_tiers if isinstance(old_tiers, dict) else {}
            for key, value in sent_tiers.items():
                if key not in TIERS and value != old_tiers.get(key):
                    raise _unknown(f"embed.description_limits.tier_limits.{key}")
            new_tiers = dict(old_tiers)
            for tier in TIERS:
                value = sent_tiers.get(tier)
                had = old_tiers.get(tier)
                if value is None or value == "":
                    if tier in old_tiers:
                        # A clear is never refused (tier_limit_refusal with clearing=True).
                        new_tiers.pop(tier)
                        clears.append(f"tier_limits.{tier}")
                    continue
                if value == had:
                    continue
                number = _limit(value, _name(
                    LAYOUT.label(f"embed_settings/description_limits/{tier}")))
                if number == had:
                    continue
                refusal = tier_limit_refusal(tier, tier_has_roles=tier in held_after, clearing=False)
                if refusal is not None:
                    title, body = refusal
                    raise EmbedSaveRefused(f"{title}: {plain(body)}")
                new_tiers[tier] = number
                writes[f"tier_limits.{tier}"] = number
            new_limits["tier_limits"] = new_tiers
            if not new_tiers and "tier_limits" not in old_limits:
                new_limits.pop("tier_limits")
        if writes or clears:
            broken = ("description_limits" in raw and not isinstance(raw_limits, dict)) or (
                isinstance(raw_limits, dict) and "tier_limits" in raw_limits
                and not isinstance(raw_limits["tier_limits"], dict))
            if broken:
                plan.sets["embed.description_limits"] = new_limits
            else:
                for leaf, value in writes.items():
                    plan.sets[f"embed.description_limits.{leaf}"] = value
                plan.unsets += [f"embed.description_limits.{leaf}" for leaf in clears]
            plan.audit.append(("embed.description_limits", old_limits, new_limits))

    # -- Feature Access --------------------------------------------------------------------
    if "feature_access" in sent:
        access = sent["feature_access"]
        group = LAYOUT.label("embed_settings/feature_access")
        if not isinstance(access, dict):
            raise EmbedSaveRefused(f"{_name(group)} must map features to tiers.")
        old_access = old["feature_access"] if isinstance(old["feature_access"], dict) else {}
        for key, value in access.items():
            if key not in EMBED_FEATURES and value != old_access.get(key):
                raise _unknown(f"embed.feature_access.{key}")
        new_access = dict(old_access)
        for key in EMBED_FEATURES:
            tiers = _feature_tiers(access.get(key), _name(group, feature_label(key)))
            had = old_access.get(key)
            if not tiers:
                if key in old_access:
                    new_access.pop(key)
                    plan.unsets.append(f"embed.feature_access.{key}")
                continue
            if tiers == had:
                continue
            # A tier this save adds that holds no role (judged against the roles AFTER
            # the save, so a tier and its first role can go in one save) is refused, as
            # the panel refuses it (owner ruling 2026-12-23). So is a changed list left
            # with no tier that holds a role, which would read as open to everyone
            # (owner ruling 2026-12-24).
            had_tiers = had if isinstance(had, list) else []
            refusal = feature_tiers_refusal(had_tiers, tiers, held_after)
            if refusal is not None:
                title, body = refusal
                raise EmbedSaveRefused(
                    f"{_name(group, feature_label(key))}: {title}: {plain(body)}")
            new_access[key] = tiers
            if isinstance(raw.get("feature_access", {}), dict):
                plan.sets[f"embed.feature_access.{key}"] = tiers
        if new_access != old_access:
            if not isinstance(raw.get("feature_access", {}), dict):
                plan.unsets = [u for u in plan.unsets if not u.startswith("embed.feature_access.")]
                plan.sets["embed.feature_access"] = new_access
            plan.audit.append(("embed.feature_access", old_access, new_access))

    # -- Embed Channels (owner ruling 2026-12-29) --------------------------------------------
    new_channels, plan.added_channels = _plan_channels(plan, sent, raw, old, "channels")
    if new_channels != old["channels"]:
        plan.audit.append(("embed.channels", old["channels"], new_channels))

    # -- Who may ping whom (owner rulings 2026-12-29) ----------------------------------------
    # The history holds ids only, never a member's name.
    new_rules = old["ping_rules"]
    if "ping_rules" in sent and guild_id is None:
        raise ValueError("a save of ping_rules needs the server's id")
    if "ping_rules" in sent and sent["ping_rules"] != ping_rules_view(old["ping_rules"]):
        new_rules = _ping_rules(plan, sent["ping_rules"], old["ping_rules"], guild_id)
        if new_rules != old["ping_rules"]:
            plan.sets["embed.ping_rules"] = new_rules
            plan.expect["embed.ping_rules"] = raw.get("ping_rules")
            plan.audit.append(("embed.ping_rules", old["ping_rules"], new_rules))
    new_never = old["never_ping"]
    never_view = never_ping_view(old["never_ping"])
    never_sent = _opened_with(sent.get("never_ping"), never_view, "never_ping")
    if "never_ping" in sent and never_sent != never_view:
        new_never = _never_ping(plan, never_sent, old["never_ping"])
        if new_never != old["never_ping"]:
            plan.expect["embed.never_ping"] = raw.get("never_ping")
            _plan_leaves(plan, raw, "never_ping", new_never)
            plan.audit.append(("embed.never_ping", old["never_ping"], new_never))
    new_ping_channels, plan.added_ping_channels = _plan_channels(
        plan, sent, raw, old, "ping_channels")
    if new_ping_channels != old["ping_channels"]:
        plan.audit.append(("embed.ping_channels", old["ping_channels"], new_ping_channels))

    # -- A tier's last role (owner ruling 2026-12-24) ----------------------------------------
    # A save that takes a tier from holding roles to holding none is refused while
    # something still uses the tier AFTER this same save (so one save may remove the uses
    # and the last role together). A tier that was already empty is never judged.
    emptied = [t for t in TIERS if t in tiers_with_roles(old_map) and t not in held_after]
    if emptied:
        for tier in emptied:
            if tier_color_sets is None:
                raise EmbedSaveRefused(tier_uses_unreadable(tier))
            refusal = tier_still_in_use(
                tier, **tier_uses_in(tier, new_limits, new_access),
                color_sets=list(tier_color_sets.get(tier) or []),
            )
            if refusal is not None:
                title, body = refusal
                raise EmbedSaveRefused(f"{title}: {plain(body)}")

    # -- The switch ------------------------------------------------------------------------
    was_on = bool(old["enabled"])
    on = was_on
    if "enabled" in sent:
        on = sent["enabled"]
    sets_switch = "enabled" in sent and sent["enabled"] != was_on
    if not sets_switch and not old_map and new_map and not on:
        # The panel's first tier save (no tier held a role, now one does) switches Embed
        # creation on, unless the admin set the switch in this same save.
        on = True
        plan.auto_enabled = True
        plan.notices.insert(0, ("success", plain(AUTO_ENABLED_MESSAGE)))
    if on != was_on:
        plan.sets["embed.enabled"] = on
        plan.audit.insert(0, ("embed.enabled", was_on, on))

    # A stored section that is not an object holds nothing to keep: it is written whole.
    if not isinstance(stored, dict) and (plan.sets or plan.unsets):
        whole = dict(old)
        whole.update(enabled=on, role_tier=new_map, description_limits=new_limits,
                     feature_access=new_access, channels=new_channels, ping_rules=new_rules,
                     never_ping=new_never, ping_channels=new_ping_channels)
        plan.sets = {"embed": whole}
        plan.unsets = []
        plan.expect = {"embed": stored} if plan.expect else {}
    return plan


__all__ = [
    "AUTO_ENABLED_MESSAGE",
    "CHANNELS_DAMAGED",
    "CHANNEL_LISTS",
    "CHANNEL_MODES",
    "CHANNEL_MODE_EXCEPT",
    "CHANNEL_MODE_ONLY",
    "DEFAULT_DESCRIPTION_LIMIT",
    "DESCRIPTION_LIMIT_MAX",
    "DESCRIPTION_LIMIT_MIN",
    "EMBED_CHANNELS_FULL",
    "EMBED_CHANNELS_MAX",
    "EMBED_CHANNEL_NOT_HERE",
    "EMBED_CHANNEL_TYPES",
    "EMBED_CHANNEL_WRONG_TYPE",
    "EMBED_FEATURES",
    "EmbedChannels",
    "EmbedSavePlan",
    "EmbedSaveRefused",
    "NEVER_PING_DAMAGED",
    "NEVER_PING_FULL",
    "NeverPing",
    "PING_CHANNEL_WRONG_TYPE",
    "PING_GONE_NEVER",
    "PING_GONE_RULE",
    "PING_MEMBERS_UNCHECKED",
    "PING_MEMBER_NOT_HERE",
    "PING_PICKS_MAX",
    "PING_SETTINGS_UNREAD",
    "PING_ROLE_NOT_HERE",
    "PING_RULES_CHANGED",
    "PING_RULES_FULL",
    "PING_RULES_MAX",
    "PING_RULE_DAMAGED",
    "PING_RULE_EVERYONE",
    "PING_RULE_NEEDS_BOTH",
    "PING_RULE_SIDE_FULL",
    "PingRule",
    "RETIRED_EMBED_FEATURES",
    "TIERS",
    "TIER_NOT_CONFIGURED_TITLE",
    "TIER_ROLE_MAX",
    "TIER_STILL_IN_USE_TITLE",
    "TIER_SUBJECT_COLOR_SET",
    "TIER_SUBJECT_FEATURE",
    "TIER_SUBJECT_LIMIT",
    "added_tiers_without_roles",
    "build_ping_rule",
    "changed_meanwhile",
    "channel_list_view",
    "default_embed_channels",
    "default_never_ping",
    "feature_left_open",
    "feature_open_refusal",
    "feature_tiers_refusal",
    "feature_label",
    "may_ping",
    "never_ping_view",
    "ping_rules_view",
    "ping_settings_naming",
    "plain",
    "plan_dashboard_save",
    "read_channel_list",
    "read_embed_channels",
    "read_never_ping",
    "read_ping_channels",
    "read_ping_rules",
    "resolve_embed",
    "rules_with",
    "rules_without",
    "tier_gate_notice",
    "tier_label",
    "tier_limit_opens",
    "tier_limit_refusal",
    "tier_not_configured",
    "tier_clear_refusal",
    "tier_still_in_use",
    "tier_uses_in",
    "tier_uses_unchecked",
    "tier_uses_unreadable",
    "tiers_emptied_by",
    "tiers_with_roles",
    "validate_char_limit",
]
