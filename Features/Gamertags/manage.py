"""``/gamertag manage``: the private screen where a member saves, changes and shares tags.

One ``ManageScreen`` per run, redrawn in place, with four pages: ``start`` (nothing picked),
``draft`` (picked platforms, nothing stored yet), ``saved`` and ``sharing``. What is typed in
the draft lives in the screen alone until Save.

``open_manage`` is the only way in and works for any interaction that is not answered yet, so
a button elsewhere can open the same screen (the action ``gamertags`` on the info board, in the
guide and in the greeting does). It never edits the message it was pressed on.
"""
from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass
from typing import Any, Iterable, Mapping, Optional

import discord
from discord import ui

from Features.Gamertags.access import (
    PAUSED_ADD_TEXT,
    PAUSED_TEXT,
    SWITCHED_OFF_TEXT,
    answer_switched_off,
    gamertag_settings,
    send_private,
    storing_paused,
    switched_on,
)
from Features.Gamertags.store import Shared, gamertag_store
from Features.interaction_errors import (
    SupportAwareLayoutView,
    SupportAwareModalMixin,
    send_unexpected_failure,
)
from Features.usage_tracking import record_success
from storage.log import get_logger
from storage.settings.gamertag_rules import (
    BY_KEY,
    ENTRIES,
    INPUT_MAX,
    ROLE_SETTINGS,
    SHARE_EVERYONE,
    SHARE_NONE,
    SHARE_PEOPLE,
    SHARE_PEOPLE_MAX,
    Entry,
    check_value,
    tag_people,
    tag_share,
)

logger = get_logger("Gamertags")

USAGE = "gamertags"
NO_MENTIONS = discord.AllowedMentions.none()
ACCENT = discord.Color.from_rgb(88, 101, 242)

#: Seconds a screen waits for the next press. Discord stops accepting edits of a private
#: message 15 minutes after the press it answered, and the closing text has to get in.
SCREEN_TIMEOUT = 600
#: Seconds the first answer may wait for the reads, counted from when the press arrived. Discord
#: gives three for a form, which cannot be sent after a "thinking" answer.
FIRST_ANSWER_WAIT = 1.8

NOT_CHECKED = "-# Members type these in themselves. Nobody checks them."
POSTS_STAY = "-# This does not change or remove gamertags you already posted."

SHARE_LABELS = {
    SHARE_NONE: "Only me",
    SHARE_PEOPLE: "People I choose",
    SHARE_EVERYONE: "Everyone in this server",
}

NOT_YOURS = "Only the member who opened this screen can use it."
SCREEN_CLOSED = (
    "This screen has closed, so nothing was saved. Run `/gamertag manage` to open it again."
)


def shown(value: str) -> str:
    """A tag as Discord text: its characters, never formatting, a link or a mention."""
    return discord.utils.escape_mentions(discord.utils.escape_markdown(value, ignore_links=False))


def sharing_text(tag: dict) -> str:
    """Who sees a tag, for its owner's eyes only."""
    share = tag_share(tag)
    if share == SHARE_EVERYONE:
        return "everyone in this server"
    people = len(tag_people(tag))
    if people:
        return f"you and {people} {'person' if people == 1 else 'people'} you chose"
    return "only you"


def names_of(keys: Iterable[str]) -> str:
    return ", ".join(BY_KEY[key].label for key in keys)


@dataclass
class Draft:
    """One picked platform that is not stored yet."""

    entry: Entry
    value: str = ""
    #: What was typed and could not be used, so the next try starts from it.
    typed: str = ""
    problem: str = ""

    def take(self, typed: str) -> None:
        self.value, self.problem = check_value(self.entry.key, typed)
        self.typed = "" if self.value else typed

    @property
    def line(self) -> str:
        if self.value:
            return f"- **{self.entry.label}:** {shown(self.value)}"
        if self.problem and self.problem != self.entry.needs:
            return f"- **{self.entry.label}:** not filled in. {self.problem}"
        return f"- **{self.entry.label}:** {self.entry.needs or 'not filled in yet'}"


def held_platforms(member: Any, settings: dict) -> set[str]:
    """The role settings whose role the member holds (``ROLE_SETTINGS`` keys)."""
    held = {str(role.id) for role in getattr(member, "roles", None) or ()}
    return {name for name in ROLE_SETTINGS if str(settings.get(name) or "") in held}


# -- Forms --------------------------------------------------------------------------------------


class _Form(SupportAwareModalMixin, ui.Modal):
    """A form of one screen. What is typed in it is refused once that screen has closed."""

    def __init__(self, screen: "ManageScreen", title: str):
        super().__init__(title=title, timeout=SCREEN_TIMEOUT)
        self.screen = screen

    async def interaction_check(self, interaction: discord.Interaction, /) -> bool:
        return await self.screen.may_use(interaction)


class PlatformsForm(_Form):
    """Which platforms, and the name used on most of them. Platforms that already have a
    saved tag are not offered, so nothing typed here can replace one."""

    def __init__(self, screen: "ManageScreen"):
        super().__init__(screen, "Your gamertags")
        free = [e for e in ENTRIES if e.key not in screen.tags]
        picked = screen.picked
        ticked = picked if picked is not None else {
            ROLE_SETTINGS[name] for name in screen.held}
        self.consoles = self._group([e for e in free if e.console], ticked)
        self.launchers = self._group([e for e in free if not e.console], picked or set())
        if self.consoles is not None:
            self.add_item(ui.Label(text="Consoles", component=self.consoles,
                                   description="Tick every one you play on."))
        if self.launchers is not None:
            note = "Leave empty if you don't play on PC."
            if "pc_role_id" in screen.held:
                note = "You have this server's PC role. " + note
            self.add_item(ui.Label(text="PC launchers", component=self.launchers,
                                   description=note))
        self.main_name = ui.TextInput(
            required=False, max_length=INPUT_MAX, default=screen.main_name or None)
        self.add_item(ui.Label(
            text="Main name", component=self.main_name,
            description="Optional. Used for each one you ticked. You can change them one by one next."))

    @staticmethod
    def _group(entries: list[Entry], ticked: Iterable[Optional[str]]) -> Optional[ui.CheckboxGroup]:
        if not entries:
            return None
        return ui.CheckboxGroup(
            required=False, min_values=0, max_values=len(entries),
            options=[discord.CheckboxGroupOption(label=e.label, value=e.key,
                                                 default=e.key in ticked) for e in entries])

    async def on_submit(self, interaction: discord.Interaction, /) -> None:
        picked = {key for group in (self.consoles, self.launchers) if group is not None
                  for key in group.values}
        self.screen.take_form(picked, self.main_name.value or "")
        await self.screen.show(interaction)


class TagForm(_Form):
    """One box for one platform, filled with what is there now."""

    def __init__(self, screen: "ManageScreen", entry: Entry, current: str, *, saved: bool):
        super().__init__(screen, entry.label)
        self.entry, self.saved = entry, saved
        self.box = ui.TextInput(required=False, max_length=INPUT_MAX, default=current or None,
                                placeholder=entry.example or None)
        clears = "Clear it to delete this gamertag." if saved \
            else "Clear it to take this one off the list."
        self.add_item(ui.Label(text="Your name there", component=self.box, description=clears))

    async def on_submit(self, interaction: discord.Interaction, /) -> None:
        typed = self.box.value or ""
        if self.saved:
            await self.screen.change_saved(interaction, self.entry, typed)
        else:
            await self.screen.change_draft(interaction, self.entry, typed)


# -- The screen ----------------------------------------------------------------------------------


class ManageScreen(SupportAwareLayoutView):
    """The member's private screen. Only its owner can use it, and only while the feature is
    on; every press and every form asks both again."""

    #: A button is named after a platform the member has.
    names_item = False

    def __init__(self, *, guild: discord.Guild, owner_id: int, settings: dict, held: set[str],
                 tags: dict[str, dict]):
        super().__init__(timeout=SCREEN_TIMEOUT)
        self.guild, self.guild_id, self.owner_id = guild, guild.id, owner_id
        self.settings, self.held = settings, held
        self.store = gamertag_store()
        self.tags = tags
        self.page = "saved" if tags else "start"
        self.note = ""
        self.drafts: dict[str, Draft] = {}
        self.picked: Optional[set[str]] = None
        self.main_name = ""
        #: Names typed for a saved tag that could not be used, by platform.
        self.refused_names: dict[str, str] = {}
        self.share_keys: list[str] = []
        self.share_choice = SHARE_NONE
        #: Exactly who the people list shows, and so exactly who a Save stores.
        self.share_people: list[str] = []
        #: People who can see the picked tags now and cannot be shown in that list.
        self.share_unseen: list[str] = []
        self._people_picked = False
        #: Everything that writes, and everything that closes the screen, one at a time: the
        #: closing text says what was saved.
        self._turn = asyncio.Lock()
        self._last: Optional[discord.Interaction] = None
        self.draw()

    # -- who and when --

    async def may_use(self, interaction: discord.Interaction) -> bool:
        """Whether a press or a form of this screen goes on; answers it when not."""
        if interaction.user.id != self.owner_id:
            await send_private(interaction, NOT_YOURS)
            return False
        if self.is_finished():
            await send_private(interaction, SCREEN_CLOSED)
            return False
        if not await switched_on(self.guild_id):
            await send_private(interaction, SWITCHED_OFF_TEXT)
            return False
        return True

    async def interaction_check(self, interaction: discord.Interaction, /) -> bool:
        return await self.may_use(interaction)

    @staticmethod
    async def _answer_first(interaction: discord.Interaction) -> None:
        """Before a write: Discord waits three seconds, and a tag must not be stored behind a
        page that still says it is not."""
        if not interaction.response.is_done():
            await interaction.response.defer()

    async def _closed_meanwhile(self, interaction: discord.Interaction) -> bool:
        """Whether the screen closed while this press waited; asked again before a write."""
        if not self.is_finished():
            return False
        await send_private(interaction, SCREEN_CLOSED)
        return True

    async def show(self, interaction: discord.Interaction, *, new: bool = False) -> None:
        """Draw the page as it is now, in this screen's message (``new``: as that message)."""
        if self._last is not None and self.is_finished():
            # Closed while this press was worked on: the closing text stays.
            if not interaction.response.is_done():
                await interaction.response.defer()
            return
        self.draw()
        if new and interaction.response.is_done():
            await interaction.followup.send(view=self, ephemeral=True,
                                            allowed_mentions=NO_MENTIONS)
        elif new or self._last is None:
            # Nothing of this screen is up yet: its form was the first answer.
            await interaction.response.send_message(view=self, ephemeral=True,
                                                    allowed_mentions=NO_MENTIONS)
        elif interaction.response.is_done():
            await interaction.edit_original_response(view=self, allowed_mentions=NO_MENTIONS)
        else:
            await interaction.response.edit_message(view=self, allowed_mentions=NO_MENTIONS)
        self._last = interaction
        self.note = ""

    # -- drawing --

    def draw(self) -> None:
        self.clear_items()
        {"start": self._draw_start, "draft": self._draw_draft,
         "saved": self._draw_saved, "sharing": self._draw_sharing}[self.page]()

    def _put(self, text: str, *rows: ui.ActionRow) -> None:
        if self.note:
            text = f"{text}\n{self.note}"
        self.add_item(ui.Container(ui.TextDisplay(text), *rows, accent_color=ACCENT))

    @staticmethod
    def _button(label: str, press: Any, *, style: Any = discord.ButtonStyle.secondary,
                disabled: bool = False) -> ui.Button:
        button: ui.Button = ui.Button(label=label, style=style, disabled=disabled)
        button.callback = press
        return button

    def _tag_rows(self, entries: Iterable[Entry], press: Any) -> list[ui.ActionRow]:
        """A button per platform, five to a row. Not a menu: Discord keeps a menu's pick, and
        the same platform could not be picked twice running."""
        def pressed(entry: Entry) -> Any:
            async def callback(interaction: discord.Interaction) -> None:
                await press(interaction, entry)
            return callback

        buttons = [self._button(entry.label, pressed(entry)) for entry in entries]
        return [ui.ActionRow(*buttons[i:i + 5]) for i in range(0, len(buttons), 5)]

    def _draw_start(self) -> None:
        self._put(
            "## Your gamertags\n"
            "You have no gamertags saved in this server. Pick where you play and type your "
            "name once. Nobody else sees a gamertag until you share it.",
            ui.ActionRow(self._button("Add gamertags", self._press_add,
                                      style=discord.ButtonStyle.primary)))

    def _draw_draft(self) -> None:
        lines = "\n".join(draft.line for draft in self.drafts.values())
        ready = any(draft.value for draft in self.drafts.values())
        self._put(
            f"## Not saved yet\nPress a name to change it.\n{lines}\n"
            "Nothing is stored until you press **Save**. Ones that are not filled in are left "
            "out. New gamertags are only for you until you share them.",
            *self._tag_rows([d.entry for d in self.drafts.values()], self._press_draft),
            ui.ActionRow(
                self._button("Save", self._press_save, style=discord.ButtonStyle.success,
                             disabled=not ready),
                self._button("Cancel", self._press_cancel)))

    def _draw_saved(self) -> None:
        lines = "\n".join(
            f"- **{BY_KEY[key].label}:** {shown(tag['value'])} (seen by {sharing_text(tag)})"
            for key, tag in self.tags.items())
        full = len(self.tags) == len(ENTRIES)
        self._put(
            f"## Your gamertags\nPress one to change or remove it.\n{lines}",
            *self._tag_rows([BY_KEY[key] for key in self.tags], self._press_saved),
            ui.ActionRow(
                self._button("Add more", self._press_add, style=discord.ButtonStyle.primary,
                             disabled=full),
                self._button("Sharing", self._press_sharing,
                             style=discord.ButtonStyle.primary),
                self._button("Close", self._press_cancel)))

    def _draw_sharing(self) -> None:
        tags: ui.Select = ui.Select(
            placeholder="Which gamertags?", min_values=1, max_values=len(self.tags),
            options=[discord.SelectOption(
                label=BY_KEY[key].label, value=key, default=key in self.share_keys,
                description=f"Seen by {sharing_text(tag)}") for key, tag in self.tags.items()])
        choice: ui.Select = ui.Select(placeholder="Who can see them?", options=[
            discord.SelectOption(label=SHARE_LABELS[share], value=share,
                                 default=share == self.share_choice) for share in SHARE_LABELS])
        rows = [ui.ActionRow(tags), ui.ActionRow(choice)]

        async def picked_tags(interaction: discord.Interaction) -> None:
            self.share_keys = [key for key in self.tags if key in tags.values]
            self._suggest_people()
            await self.show(interaction)

        async def picked_choice(interaction: discord.Interaction) -> None:
            self.share_choice = choice.values[0]
            self._suggest_people()
            await self.show(interaction)

        tags.callback, choice.callback = picked_tags, picked_choice
        unseen = ""
        if self.share_choice == SHARE_PEOPLE:
            who: ui.UserSelect = ui.UserSelect(
                placeholder="Who may see them?", min_values=0, max_values=SHARE_PEOPLE_MAX,
                default_values=[discord.SelectDefaultValue(
                    id=int(p), type=discord.SelectDefaultValueType.user)
                    for p in self.share_people])

            async def picked_people(interaction: discord.Interaction) -> None:
                self._take_people(who.values)
                await self.show(interaction)

            who.callback = picked_people
            rows.append(ui.ActionRow(who))
            if self.share_unseen:
                gone = ", ".join(f"<@{p}>" for p in self.share_unseen)
                unseen = (
                    f"\n**Not in the list below:** {gone}. They left this server, or the bot "
                    "cannot see them right now. They lose access when you press **Save**, unless "
                    "you pick them again.")
        # Save stores what this page shows, over what this page was drawn from.
        drawn = {key: self.tags[key] for key in self.share_keys if key in self.tags}
        choice_made, people = self.share_choice, list(self.share_people)
        ready = bool(drawn) and (choice_made != SHARE_PEOPLE or bool(people))

        async def save(interaction: discord.Interaction) -> None:
            await self._press_share(interaction, drawn, choice_made, people)

        self._put(
            "## Who can see your gamertags\n"
            "Pick one or more gamertags, then who can see them. This replaces who could see "
            f"them before. Nobody is told that you shared with them.\n{POSTS_STAY}{unseen}",
            *rows,
            ui.ActionRow(
                self._button("Save", save, style=discord.ButtonStyle.success,
                             disabled=not ready),
                self._button("Back", self._press_back)))

    # -- the draft --

    def take_form(self, picked: set[str], main_name: str) -> None:
        """The form's answer. Nothing picked leaves the list as it was."""
        self.picked, self.main_name = set(picked), main_name.strip()
        entries = [e for e in ENTRIES if e.key in picked and e.key not in self.tags]
        if not entries:
            self.note = "You did not tick anything, so nothing was added."
            return
        self.page = "draft"
        self.drafts = {}
        for entry in entries:
            draft = self.drafts[entry.key] = Draft(entry)
            if not self.main_name:
                continue
            draft.take(self.main_name)
            if draft.problem == entry.needs and entry.needs:
                # The main name is not in this platform's form: nothing wrong was typed.
                draft.typed = ""

    async def change_draft(self, interaction: discord.Interaction, entry: Entry, typed: str) -> None:
        if self.page != "draft" or entry.key not in self.drafts:
            self.note = f"{entry.label} is not on the list any more."
        elif typed.strip():
            self.drafts[entry.key].take(typed.strip())
        else:
            del self.drafts[entry.key]
            if self.picked:
                self.picked.discard(entry.key)
            self.note = f"{entry.label} was taken off the list."
            if not self.drafts:
                self.page = "saved" if self.tags else "start"
        await self.show(interaction)

    async def _press_add(self, interaction: discord.Interaction) -> None:
        if await storing_paused(interaction.client, self.owner_id, self.guild_id):
            await send_private(interaction, PAUSED_ADD_TEXT)
            return
        self.held = held_platforms(interaction.user, self.settings)
        await interaction.response.send_modal(PlatformsForm(self))

    async def _press_draft(self, interaction: discord.Interaction, entry: Entry) -> None:
        draft = self.drafts.get(entry.key)
        if draft is None:
            await self.show(interaction)
            return
        await interaction.response.send_modal(
            TagForm(self, entry, draft.value or draft.typed, saved=False))

    async def _press_save(self, interaction: discord.Interaction) -> None:
        if self._turn.locked():
            await interaction.response.defer()
            return
        async with self._turn:
            await self._save_draft(interaction)

    async def _save_draft(self, interaction: discord.Interaction) -> None:
        ready = {key: draft.value for key, draft in self.drafts.items() if draft.value}
        if not ready:
            # Saved already, by a press whose new page never arrived. Show what is true.
            await self.show(interaction)
            return
        await self._answer_first(interaction)
        left_out = [key for key in self.drafts if key not in ready]
        if await storing_paused(interaction.client, self.owner_id, self.guild_id):
            await send_private(interaction, PAUSED_TEXT)
            return
        if await self._closed_meanwhile(interaction):
            return
        done = await self.store.add(self.guild_id, self.owner_id, ready)
        if done.saved:
            record_success(interaction, USAGE, "tags_saved")
        self.drafts, self.picked, self.main_name = {}, None, ""
        self.tags = done.tags
        notes = []
        if done.saved:
            notes.append(f"**Saved:** {names_of(k for k in ready if k in done.saved)}. Only you "
                         "can see them until you press **Sharing**.")
        if done.kept:
            notes.append(f"**Not changed:** {names_of(k for k in ready if k in done.kept)}. You "
                         "saved another name there in the meantime.")
        if left_out:
            notes.append(f"**Left out:** {names_of(left_out)}. The name was not filled in.")
        self.note = "\n".join(notes)
        await self._show_saved(interaction)

    # -- saved tags --

    async def _show_saved(self, interaction: discord.Interaction) -> None:
        self.page = "saved" if self.tags else "start"
        await self.show(interaction)

    async def _press_saved(self, interaction: discord.Interaction, entry: Entry) -> None:
        tag = self.tags.get(entry.key)
        current = self.refused_names.get(entry.key) or (tag["value"] if tag else "")
        await interaction.response.send_modal(TagForm(self, entry, current, saved=True))

    async def change_saved(self, interaction: discord.Interaction, entry: Entry, typed: str) -> None:
        if self._turn.locked():
            # Another write is running. Discord wants an answer within three seconds.
            await interaction.response.defer()
        async with self._turn:
            if not await self._closed_meanwhile(interaction):
                await self._change_saved(interaction, entry, typed.strip())

    async def _change_saved(self, interaction: discord.Interaction, entry: Entry, typed: str) -> None:
        if not typed:
            await self._answer_first(interaction)
            left = await self.store.remove(self.guild_id, self.owner_id, entry.key)
            self.refused_names.pop(entry.key, None)
            if left is not None:
                record_success(interaction, USAGE, "tag_removed")
            self.note = f"**Removed:** {entry.label}."
        else:
            value, problem = check_value(entry.key, typed)
            if problem:
                self.refused_names[entry.key] = typed
                self.note = (f"**Not changed:** {entry.label} {problem}"
                             if problem == entry.needs
                             else f"**Not changed:** {entry.label}. {problem}")
                await self.show(interaction)
                return
            if value == (self.tags.get(entry.key) or {}).get("value"):
                self.refused_names.pop(entry.key, None)
                await self.show(interaction)
                return
            await self._answer_first(interaction)
            if await storing_paused(interaction.client, self.owner_id, self.guild_id):
                self.refused_names[entry.key] = typed
                await send_private(interaction, PAUSED_TEXT)
                return
            if await self._closed_meanwhile(interaction):
                return
            self.refused_names.pop(entry.key, None)
            left = await self.store.change(self.guild_id, self.owner_id, entry.key, value)
            if left is not None:
                record_success(interaction, USAGE, "tag_changed")
                self.note = f"**Changed:** {entry.label}. The same people see it as before."
            else:
                self.note = (f"**Not changed:** {entry.label} was removed in the meantime. Add it "
                             "again with **Add more**.")
        self.tags = left if left is not None else await self.store.tags(
            self.guild_id, self.owner_id)
        await self._show_saved(interaction)

    # -- sharing --

    async def _press_sharing(self, interaction: discord.Interaction) -> None:
        self.tags = await self.store.tags(self.guild_id, self.owner_id)
        if not self.tags:
            await self._show_saved(interaction)
            return
        self._start_sharing()
        await self.show(interaction)

    def _start_sharing(self) -> None:
        """A sharing page with nothing chosen yet, over the tags as they were just read."""
        self.page = "sharing"
        self.share_keys = list(self.tags) if len(self.tags) == 1 else []
        self.share_choice = tag_share(self.tags[self.share_keys[0]]) if self.share_keys else SHARE_NONE
        self._people_picked = False
        self._suggest_people()

    def _suggest_people(self) -> None:
        """Until the member picks people: who sees the picked tags now, when that is the same
        for all of them. Somebody the bot cannot see is named beside the list, not in it."""
        if self._people_picked:
            return
        lists = [tag_people(self.tags[key]) for key in self.share_keys]
        same = bool(lists) and all(set(p) == set(lists[0]) for p in lists)
        now = [p for p in lists[0] if p.isdigit()] if same else []
        self.share_people = [p for p in now if self.guild.get_member(int(p)) is not None][
            :SHARE_PEOPLE_MAX]
        self.share_unseen = [p for p in now if p not in self.share_people]

    def _take_people(self, picked: Iterable[Any]) -> None:
        """Members of this server only, and no bots."""
        picked = list(picked)
        self._people_picked = True
        self.share_unseen = []
        self.share_people = [
            str(person.id) for person in picked
            if isinstance(person, discord.Member) and not person.bot
            and person.id != self.owner_id]
        if len(self.share_people) < len(picked):
            self.note = "Left out: yourself, bots and people who are not in this server."

    async def _press_share(self, interaction: discord.Interaction, drawn: Mapping[str, dict],
                           choice: str, people: list[str]) -> None:
        if self._turn.locked() or not drawn or (choice == SHARE_PEOPLE and not people):
            await interaction.response.defer()
            return
        async with self._turn:
            await self._save_sharing(interaction, drawn, choice, people)

    async def _save_sharing(self, interaction: discord.Interaction, drawn: Mapping[str, dict],
                            choice: str, people: list[str]) -> None:
        await self._answer_first(interaction)
        paused = await storing_paused(interaction.client, self.owner_id, self.guild_id)
        if await self._closed_meanwhile(interaction):
            return
        done: Shared = await self.store.share(
            self.guild_id, self.owner_id, drawn, choice, people, paused=paused)
        if done.changed:
            await self._choose_again(interaction, done.tags)
            return
        if not done.shared:
            await send_private(interaction, PAUSED_TEXT)
            return
        record_success(interaction, USAGE, "sharing_set")
        self.tags = done.tags
        notes = [f"**Sharing changed:** {names_of(done.shared)}."]
        if done.refused:
            notes.append(f"**Not changed:** {names_of(done.refused)}. {PAUSED_TEXT}")
        self.note = "\n".join(notes)
        await self._show_saved(interaction)

    async def _choose_again(self, interaction: discord.Interaction, tags: dict[str, dict]) -> None:
        """Another screen, an erase or a removal was quicker. Show what is true now and keep
        nothing of the old choice."""
        self.tags = tags
        if not tags:
            self.note = "**Nothing was saved.** Your gamertags were removed in the meantime."
            await self._show_saved(interaction)
            return
        self._start_sharing()
        now = "\n".join(f"- **{BY_KEY[key].label}:** {sharing_text(tag)}"
                        for key, tag in tags.items())
        self.note = ("**Nothing was saved.** Your gamertags or who can see them changed in the "
                     f"meantime. Who can see them now:\n{now}\nChoose again and press **Save**.")
        await self.show(interaction)

    async def _press_back(self, interaction: discord.Interaction) -> None:
        self.tags = await self.store.tags(self.guild_id, self.owner_id)
        await self._show_saved(interaction)

    # -- closing --

    def _closing_text(self, *, timed_out: bool) -> str:
        why = "This screen closed because it was not used for 10 minutes." if timed_out \
            else "This screen is closed."
        if self.page == "draft":
            what = "Nothing was saved."
            if self.tags:
                what = "Nothing new was saved. The gamertags you saved before are kept."
        elif self.page == "sharing":
            what = "Nothing you picked on the sharing screen was saved. Your saved gamertags are kept."
        elif self.tags:
            what = "Your saved gamertags are kept."
        else:
            what = "Nothing was saved."
        return f"{what} {why} Run `/gamertag manage` to open it again."

    def _closed(self, *, timed_out: bool) -> ui.LayoutView:
        view = ui.LayoutView(timeout=None)
        view.add_item(ui.Container(ui.TextDisplay(self._closing_text(timed_out=timed_out)),
                                   accent_color=ACCENT))
        return view

    async def _press_cancel(self, interaction: discord.Interaction) -> None:
        if self._turn.locked():
            # A Save is running. What to say is known once it is done, which may take a while.
            await interaction.response.defer()
        async with self._turn:
            if self.is_finished():
                if not interaction.response.is_done():
                    await interaction.response.defer()
                return
            self.stop()
            send = (interaction.edit_original_response if interaction.response.is_done()
                    else interaction.response.edit_message)
            await send(view=self._closed(timed_out=False), allowed_mentions=NO_MENTIONS)

    async def on_timeout(self) -> None:
        if self._last is None:
            return
        try:
            async with self._turn:
                await self._last.edit_original_response(view=self._closed(timed_out=True),
                                                        allowed_mentions=NO_MENTIONS)
        except discord.HTTPException as e:
            # Dismissed by the member, or Discord's 15 minutes are over.
            logger.debug(f"A closed gamertag screen could not say so ({type(e).__name__})")


# -- The way in ------------------------------------------------------------------------------------


async def _read(interaction: discord.Interaction) -> tuple[dict, dict[str, dict], bool]:
    settings = await gamertag_settings(interaction.guild_id)
    if not settings.get("enabled", False):
        return settings, {}, False
    tags, paused = await asyncio.gather(
        gamertag_store().tags(interaction.guild_id, interaction.user.id),
        storing_paused(interaction.client, interaction.user.id, interaction.guild_id))
    return settings, tags, paused


async def open_manage(interaction: discord.Interaction, *, arrived: Optional[float] = None) -> None:
    """Open the screen for the member behind an interaction that is not answered yet.

    With nothing saved the form is the first answer. A form has to be the FIRST answer and
    within three seconds, so when the reads are slower than ``FIRST_ANSWER_WAIT`` the member
    gets a private "thinking" answer and then the screen, whose button opens the same form.

    ``arrived`` (``time.monotonic()``) is for a caller that read something else first: that time
    comes off the wait. Left out, the wait starts here.
    """
    left = FIRST_ANSWER_WAIT
    if arrived is not None:
        left -= time.monotonic() - arrived
    reading = asyncio.ensure_future(_read(interaction))
    try:
        if left > 0:
            await asyncio.wait({reading}, timeout=left)
        if not reading.done():
            await interaction.response.defer(ephemeral=True, thinking=True)
        settings, tags, paused = await reading
        if not settings.get("enabled", False):
            await answer_switched_off(interaction, settings)
            return
        if paused and not tags:
            await send_private(interaction, PAUSED_ADD_TEXT)
            return
        screen = ManageScreen(
            guild=interaction.guild, owner_id=interaction.user.id, settings=settings,
            held=held_platforms(interaction.user, settings), tags=tags)
        if tags or interaction.response.is_done():
            await screen.show(interaction, new=True)
        else:
            await interaction.response.send_modal(PlatformsForm(screen))
    except Exception as e:
        await send_unexpected_failure(interaction, e, "the gamertags screen")
        return
    finally:
        if not reading.done():
            reading.cancel()
    record_success(interaction, USAGE, "manage_opened")
