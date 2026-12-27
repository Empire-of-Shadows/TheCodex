"""The panel's half of the role button check (2026-12-26): the ``upload_check`` of the Guide
Builder and Board Builder uploads. It asks ``storage/settings/role_buttons.py``
``judge_role_buttons``, the function the dashboard's builder saves ask, over the bot's own
view of the server, and says its refusals in the same words.

The greeting's upload has no such check: no greeting button gives a role of this bot's
(``Features/NewMembers/greeting_actions.py``; ``house`` asks TheHost, which checks its own).
"""

from __future__ import annotations

import json

from storage.permissions.discord_facts import GuildFacts
from storage.settings.role_buttons import judge_role_buttons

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
        shown.append(f"{left} more role{'s' if left != 1 else ''} in this file cannot be used either.")
    return "\n\n".join(shown)


def role_button_upload_check(feature_key: str):
    """The ``PanelNode.upload_check`` for the ``guide`` or ``board`` upload."""

    async def _check(interaction, guild, parsed, stored):
        async def _stored():
            if stored is None:
                raise RuntimeError("the engine could not read the stored content")
            return json.loads(stored[0]) if stored else {}

        async def _facts():
            return GuildFacts(guild)

        verdict = await judge_role_buttons(feature_key, parsed, read_stored=_stored, read_facts=_facts)
        return verdict.ok, _reason(verdict)

    return _check
