"""Ping Rules (``ping_rules`` of Embed Settings): who may ping whom in a Components message.

Owner rulings 2026-12-29. A section of the Embed Settings page, like Color Sets
(``color_set_nodes.py``): the rules as a list, a dropdown to open one, and Add rule. An
open or new rule shows a roles-and-members picker for each side; the picks are held here
until **Save rule**, since a rule needs somebody on both sides. The rules themselves, their
limits and every refusal are ``storage/settings/embed_rules.py``'s, shared with the
dashboard and the bot.

A save is written over the list as it is stored at that moment
(``EmbedConfigActions.change_ping_rules``) and only while the opened rule is still what it
was, so a rule somebody else removed never comes back. The change history gets ids for
members and never a name (``mentionable_history``).
"""

from __future__ import annotations

import uuid
from typing import List, Optional

import discord

from storage.log import get_logger
from storage.settings.embed_rules import (
    PING_GONE_RULE,
    PING_PICKS_MAX,
    PING_ROLE_NOT_HERE,
    PING_RULES_CHANGED,
    PING_RULES_MAX,
    PING_SETTINGS_UNREAD,
    PING_RULE_DAMAGED,
    EmbedSaveRefused,
    PingRule,
    build_ping_rule,
    rules_with,
    rules_without,
)
from storage.settings.layout import PING_RULE_FROM, PING_RULE_TO, describe, label

from ..flow import PanelFlow
from ..views.base import AdminLayoutBuilder, cid, editable_container, typed_name
from ..views.panel_engine import (
    NOT_SET,
    ActionContext,
    PanelNode,
    build_mentionable_select,
    mentionable_history,
    mentionable_names,
    mentionable_values,
    mentionables_gone,
    split_mentionables,
)
from .embed_config_actions import EmbedConfigActions

logger = get_logger("PingRulesNode")

NODE_KEY = "ping_rules"
NODE_LABEL = label(f"embed_settings/{NODE_KEY}")
NODE_DESCRIPTION = describe(f"embed_settings/{NODE_KEY}")

#: The longest a name is shown, and one side of a rule in the list. Ten full rules have to
#: fit in the 4000 characters of a message beside the rest of the page.
_NAME_MAX = 40
_SIDE_MAX = 90
#: Discord's most options in a dropdown.
_OPTIONS_MAX = 25


def short_names(values, guild, *, limit: int = _SIDE_MAX, markdown: bool = True) -> str:
    """The picked roles and members by name, cut to ``limit`` with "and N more". One that is
    gone is named by its id. The first is always there."""
    names = []
    for name in mentionable_names(values, guild, markdown=False):
        if len(name) > _NAME_MAX:
            name = name[:_NAME_MAX - 3] + "..."
        names.append(typed_name(name) if markdown else name)
    for keep in range(len(names), 0, -1):
        left = len(names) - keep
        text = ", ".join(names[:keep]) + (f" and {left} more" if left else "")
        if len(text) <= limit or keep == 1:
            return text
    return ""


def _sides(rule: Optional[PingRule]) -> dict:
    if rule is None:
        return {"from": [], "to": []}
    return {"from": mentionable_values(rule.from_roles, rule.from_members),
            "to": mentionable_values(rule.to_roles, rule.to_members)}


def rule_text(rule: PingRule, guild, *, markdown: bool = True, limit: int = _SIDE_MAX) -> str:
    """``@Events Team may ping @Events, Alice (member)``."""
    if not rule.readable:
        return "Damaged rule, it allows nothing"
    sides = _sides(rule)
    who, whom = (short_names(sides[s], guild, limit=limit, markdown=markdown) for s in ("from", "to"))
    return f"{who} may ping {whom}"


def _history_text(rule: Optional[PingRule], guild) -> Optional[str]:
    """A rule as the change history stores it: members by id only."""
    if rule is None:
        return None
    if not rule.readable:
        return "Damaged rule"
    sides = _sides(rule)
    who, whom = (", ".join(mentionable_history(sides[s], guild)) for s in ("from", "to"))
    return f"{who} may ping {whom}"


async def _summary_values(guild_id: int) -> list:
    return [rule.key for rule in await EmbedConfigActions.get_ping_rules(guild_id)]


async def _summary_text(guild_id: int) -> str:
    rules = await EmbedConfigActions.get_ping_rules(guild_id)
    if not rules:
        return NOT_SET
    damaged = sum(not rule.readable for rule in rules)
    text = f"{len(rules)} rule{'' if len(rules) == 1 else 's'}"
    return f"{text}, {damaged} damaged" if damaged else text


class _PingRulesSection(PanelFlow):
    """One admin's Ping Rules section.

    ``editing`` is False on the list. While True, ``was`` is the rule that was opened (None:
    a new one) and ``picks`` holds both sides as the pickers' values, saved by nothing but
    Save rule. ``items`` is this section's owner on the parent page: the SAME object on every
    call (stored once), because the page recognises the open section by identity."""

    node_key = NODE_KEY
    audit_section = "embed_settings"

    def __init__(self, cog, guild: discord.Guild, ctx: ActionContext, node: PanelNode):
        super().__init__(cog, guild, ctx, node)
        self.editing = False
        self.was: Optional[PingRule] = None
        self.picks = _sides(None)
        self._owner = self.items

    @property
    def _inline(self) -> bool:
        return getattr(self.ctx, "inline_host", None) is not None

    def _open(self, rule: Optional[PingRule]) -> None:
        self.editing, self.was, self.picks = True, rule, _sides(rule)

    def _close(self) -> None:
        self.editing, self.was, self.picks = False, None, _sides(None)

    # -- building ----------------------------------------------------------------------

    def _button(self, text: str, action: str, handler, style=discord.ButtonStyle.secondary,
                *, disabled: bool = False) -> discord.ui.Button:
        button = discord.ui.Button(label=text, style=style, disabled=disabled,
                                   custom_id=cid("embed", f"ping_rule_{action}", NODE_KEY))
        button.callback = handler
        return button

    async def items(self) -> List[discord.ui.Item]:
        """The section: the open rule as picked so far, or the list from stored values."""
        return self._rule_items() if self.editing else await self._list_items()

    async def _list_items(self) -> List[discord.ui.Item]:
        rules = await EmbedConfigActions.get_ping_rules(self.guild.id)
        empty = "No rules yet."
        if not rules and await EmbedConfigActions.settings_unreadable(self.guild.id):
            empty = PING_SETTINGS_UNREAD
        lines = [f"{n}\\. {rule_text(rule, self.guild)}"
                 for n, rule in enumerate(rules[:PING_RULES_MAX], start=1)]
        if len(rules) > PING_RULES_MAX:
            lines.append(f"and {len(rules) - PING_RULES_MAX} more")
        items: List[discord.ui.Item] = [
            discord.ui.TextDisplay(f"**{NODE_LABEL}**\n{NODE_DESCRIPTION}"),
            discord.ui.TextDisplay("\n".join(lines) or empty),
        ]
        if rules:
            select = discord.ui.Select(
                placeholder="Pick a rule to change or remove...",
                # A fresh id on every draw, so an earlier pick never stays highlighted.
                custom_id=f'{cid("embed", "section", NODE_KEY)}:{uuid.uuid4().hex[:8]}',
                options=[
                    discord.SelectOption(
                        label=f"Rule {n}", value=rule.key,
                        description=rule_text(rule, self.guild, markdown=False, limit=40)[:100],
                    )
                    for n, rule in enumerate(rules[:_OPTIONS_MAX], start=1)
                ],
            )

            async def _picked(interaction: discord.Interaction):
                await self._on_pick(interaction, interaction.data["values"][0])

            select.callback = _picked
            items.append(discord.ui.ActionRow(select))
        items.append(discord.ui.ActionRow(self._button(
            "Add rule", "add", self._on_add, discord.ButtonStyle.primary,
            disabled=len(rules) >= PING_RULES_MAX)))
        return items

    def _rule_items(self) -> List[discord.ui.Item]:
        heading = f"**{NODE_LABEL}: {'new rule' if self.was is None else 'change a rule'}**"
        buttons = [self._button("Cancel", "cancel", self._on_cancel)]
        if self.was is not None:
            buttons.insert(0, self._button(
                "Remove rule", "remove", self._on_remove, discord.ButtonStyle.danger))
            if not self.was.readable:
                return [discord.ui.TextDisplay(f"{heading}\n{PING_RULE_DAMAGED}"),
                        discord.ui.ActionRow(*buttons)]
        buttons.insert(0, self._button(
            "Save rule", "save", self._on_save, discord.ButtonStyle.success))
        items: List[discord.ui.Item] = [discord.ui.TextDisplay(
            f"{heading}\nPick at least one role or member on each side, then press **Save rule**.")]
        for side, name in (("from", PING_RULE_FROM), ("to", PING_RULE_TO)):
            picked = short_names(self.picks[side], self.guild, limit=600)
            items.append(discord.ui.TextDisplay(f"**{name}**\n{picked or 'Nobody yet'}"))
            items.append(discord.ui.ActionRow(self._picker(side, name)))
        if mentionables_gone(self.picks["from"] + self.picks["to"], self.guild):
            items.append(discord.ui.TextDisplay(PING_GONE_RULE))
        items.append(discord.ui.ActionRow(*buttons))
        return items

    def _picker(self, side: str, name: str) -> discord.ui.Item:
        async def _picked(interaction: discord.Interaction, values: list):
            self.picks[side] = values
            await self.draw(interaction)

        return build_mentionable_select(
            custom_id=f'{cid("embed", f"ping_rule_{side}", NODE_KEY)}:{uuid.uuid4().hex[:8]}',
            current_values=self.picks[side],
            on_pick=_picked,
            guild=self.guild,
            placeholder=f"{name}...",
            max_values=PING_PICKS_MAX,
        )

    # -- drawing -----------------------------------------------------------------------

    async def _page(self, items: List[discord.ui.Item], opening: bool) -> discord.ui.LayoutView:
        """The parent page with ``items`` as this section, or a screen of its own."""
        if self._inline:
            return await self.ctx.inline_host(items, self._owner, opening)
        builder = AdminLayoutBuilder()
        builder.add_header(f"## {NODE_LABEL}")
        builder.add_item(editable_container(*items))
        back = discord.ui.Button(
            label=self.ctx.back_label or "Back", style=discord.ButtonStyle.secondary,
            custom_id=cid("embed", "back", NODE_KEY),
        )
        back.callback = self._back_to_parent
        builder.add_action_row(back)
        return builder.build()

    async def draw(self, interaction: discord.Interaction, *, opening: bool = False) -> None:
        """Draw the section in place. The press is answered first; the first draw of a
        standalone screen follows ``ctx.edit`` instead, since it may be a new message."""
        edit = True if (self._inline or not opening) else bool(self.ctx.edit)
        if edit:
            await self.cog._ack(interaction, NODE_KEY)
        view = self.cog._rebind_session_view(
            self.ctx.session, await self._page(await self.items(), opening))
        await self.cog._send_or_edit(interaction, view, edit)

    # -- presses -----------------------------------------------------------------------

    async def _on_add(self, interaction: discord.Interaction) -> None:
        self._open(None)
        await self.draw(interaction)

    async def _on_cancel(self, interaction: discord.Interaction) -> None:
        self._close()
        await self.draw(interaction)

    async def _on_pick(self, interaction: discord.Interaction, key: str) -> None:
        await self.cog._ack(interaction, NODE_KEY)
        rules = await EmbedConfigActions.get_ping_rules(self.guild.id, fresh=True)
        rule = next((r for r in rules if r.key == key), None)
        if rule is None:
            unread = not rules and await EmbedConfigActions.settings_unreadable(self.guild.id)
            await self._changed(interaction, PING_SETTINGS_UNREAD if unread else PING_RULES_CHANGED)
            return
        self._open(rule)
        await self.draw(interaction)

    async def _changed(self, interaction: discord.Interaction, body: str) -> None:
        """The rule is not what was opened: back to the list as it is now, then say so."""
        self.cog._invalidate_guild_caches(self.guild.id)
        self._close()
        await self.draw(interaction)
        await self._notice(interaction, "Not Saved", body)

    async def _on_save(self, interaction: discord.Interaction) -> None:
        if not self._allowed(interaction):
            await self._too_fast(interaction)
            return
        await self.cog._ack(interaction, NODE_KEY)
        was = self.was
        try:
            sides = {}
            for side in ("from", "to"):
                roles, members = split_mentionables(self.picks[side])
                sides[side] = {"roles": roles, "members": members}
            rule = build_ping_rule(sides["from"], sides["to"], guild_id=self.guild.id,
                                   key=was.key if was else None, had=was)
            had = {*was.from_roles, *was.to_roles} if was else set()
            if any(self.guild.get_role(int(r)) is None
                   for side in sides.values() for r in side["roles"] if r not in had):
                raise EmbedSaveRefused(PING_ROLE_NOT_HERE)
        except EmbedSaveRefused as refusal:
            # The picks stay on the screen.
            await self.draw(interaction)
            await self._notice(interaction, "Not Saved", str(refusal))
            return
        new = PingRule(rule["id"], *(tuple(rule[side][kind]) for side in ("from", "to")
                                     for kind in ("roles", "members")))
        await self._write(interaction, lambda stored: rules_with(stored, rule, was=was),
                          "set", was, new)

    async def _on_remove(self, interaction: discord.Interaction) -> None:
        if not self._allowed(interaction):
            await self._too_fast(interaction)
            return
        await self.cog._ack(interaction, NODE_KEY)
        was = self.was
        await self._write(interaction, lambda stored: rules_without(stored, was),
                          "clear", was, None)

    async def _write(self, interaction: discord.Interaction, change, action: str,
                     old: Optional[PingRule], new: Optional[PingRule]) -> None:
        if old != new:
            try:
                saved = await EmbedConfigActions.change_ping_rules(self.guild.id, change)
            except EmbedSaveRefused as refusal:
                await self._changed(interaction, str(refusal))
                return
            if not saved:
                await self.draw(interaction)
                await self._failure_notice(
                    interaction, "Failed to save", f"Could not save **{NODE_LABEL}**.")
                return
            await self._after_write(interaction, action, _history_text(old, self.guild),
                                    _history_text(new, self.guild))
        self._close()
        await self.draw(interaction)


def build_ping_rules_node() -> PanelNode:
    """The ``inline_action`` node behind Embed Settings -> Ping Rules."""

    async def _on_run(cog, interaction, guild, ctx: ActionContext) -> None:
        await _PingRulesSection(cog, guild, ctx, node).draw(interaction, opening=True)

    node = PanelNode(
        key=NODE_KEY,
        label=NODE_LABEL,
        kind="action",
        description=NODE_DESCRIPTION,
        on_run=_on_run,
        inline_action=True,
        get_values=_summary_values,
        summary_builder=_summary_text,
        counts_as_setting=True,
    )
    return node
