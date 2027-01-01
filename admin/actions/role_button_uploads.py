"""The panel's half of the role button check (2026-12-26): the check before the guide
(2026-12-30) or the info board (2026-12-31) goes live. It asks ``storage/settings/role_buttons.py``
``judge_role_buttons``, the function the dashboard's builder saves ask, over the bot's own
view of the server, and says its refusals in the same words, with a Grant permissions
link on exactly the refusals the dashboard's 422 has one (``grant_url``).

The greeting's upload has no such check: no greeting button gives a role of this bot's
(``Features/NewMembers/greeting_actions.py``; ``house`` asks TheHost, which checks its own).
"""

from __future__ import annotations

from storage.permissions.discord_facts import GuildFacts
from storage.settings.role_buttons import judge_role_buttons

from ..permission_checks import verdict_grant_link

#: The most characters of problems one notice lists. A message holds 4000, and a file can
#: hold hundreds of roles; past this the rest are counted.
_MAX_REASON = 3500


def _reason(verdict) -> str:
    """The verdict's problems as one notice text, whole ones only."""
    problems = [problem.text for problem in verdict.problems]
    shown = problems[:1]
    for text in problems[1:]:
        if len("\n\n".join([*shown, text])) > _MAX_REASON:
            break
        shown.append(text)
    left = len(problems) - len(shown)
    if left:
        shown.append(f"{left} more role{'s' if left != 1 else ''} cannot be used either.")
    return "\n\n".join(shown)


def _client_id(interaction):
    """The bot's application id, as the engine's ``permission_gate`` reads it."""
    client = getattr(interaction, "client", None)
    return getattr(client, "application_id", None) or getattr(interaction, "application_id", None)


async def _judge(feature_key: str, interaction, guild, content, read_stored) -> tuple:
    """``(ok, reason, grant link or None)`` for the role buttons ``content`` adds to what
    ``read_stored`` answers."""
    facts = GuildFacts(guild)

    async def _facts():
        return facts

    verdict = await judge_role_buttons(feature_key, content, read_stored=read_stored, read_facts=_facts)
    if verdict.ok:
        return True, "", None
    return False, _reason(verdict), verdict_grant_link(
        verdict, guild, _client_id(interaction), facts=facts)


def role_button_live_check(feature_key: str):
    """The ``PublishedContent.go_live_check`` of a publishing screen, and its
    ``upload_advice``: the roles ``content`` hands out that the published copy does not
    already. With nothing published every role is judged."""

    async def _check(interaction, guild, content, item):
        async def _live():
            return item.live or {}

        return await _judge(feature_key, interaction, guild, content, _live)

    return _check
