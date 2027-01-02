"""
Category content for the /help command.

Plain data module (no setup(), so the cog loader leaves it alone). The view
and cog live in help_commands.py.

TextDisplay formatting rules (verified against live rendering):
  - Bold (**text**) does NOT auto-newline. Append \\n explicitly after every
    bold header.
  - Use unicode bullets instead of dash list markers.
  - Keep each body well under the 4000-char TextDisplay limit.
"""

from dataclasses import dataclass
from typing import Optional

import discord

from storage.settings.layout import DAILY_QUESTIONS, label as layout_label

DASHBOARD_URL = "https://codex.eosofficial.club"

# This bot's own invite into the Empires Support server. Joining through it gives
# the member the TheCodex role, so staff know which bot the question is about.
# The admin engine reads it through admin/settings/bindings.py
# (SUPPORT_INVITE_URL); the dashboard keeps a copy in dashboard/frontend/src/links.ts.
SUPPORT_INVITE_URL = "https://discord.gg/6GBCTu84aS"

# This bot's section of the public wiki: what it does and how to set it up. /help
# links to it; the dashboard keeps a copy in dashboard/frontend/src/links.ts
# (pinned by test_help_support_button.py).
WIKI_URL = "https://wiki.eosofficial.club/bots/thecodex"

# The line every UNEXPECTED failure ends with (a crash or exception path, never an
# expected refusal). Same wording as the admin engine's SUPPORT_LINE_TEMPLATE in
# admin/views/base.py; the <url> form stops Discord unfurling an invite card.
SUPPORT_LINE = (
    f"If this keeps happening, report it in the [support server](<{SUPPORT_INVITE_URL}>)."
)


@dataclass(frozen=True)
class HelpCategory:
    key: str
    label: str
    description: str  # select-option description, max 100 chars
    emoji: str
    accent: int
    thumbnail: Optional[str]  # asset filename; None = bot avatar
    admin_only: bool
    blurb: str  # short line beside the thumbnail
    body: str


OVERVIEW = HelpCategory(
    key="overview",
    label="Overview",
    description="What this bot does and how to use this help",
    emoji="\N{BOOKS}",
    accent=discord.Color.blue().value,
    thumbnail="help_overview.gif",
    admin_only=False,
    blurb="The server's information desk, in one place.",
    body=(
        "**What this bot does**\n"
        "TheCodex holds the information members need and hands it back on request: "
        "a searchable server guide, an info board, suggestions, gamertags, "
        f"{DAILY_QUESTIONS}, Prime Gaming drops, and boost tracking.\n"
        "\n"
        "**Things that happen without a command**\n"
        "\N{BULLET} Mention the bot and it searches the server guide for you\n"
        "\N{BULLET} New accounts are screened on join, and members get the server's "
        "greeting message\n"
        "\N{BULLET} Posts in the announcement channel get a discussion thread opened "
        "under them\n"
        "\N{BULLET} Server boosts are logged, and members who wear the server tag "
        "get its role automatically\n"
        "\n"
        "**Using this help**\n"
        "Pick a category from the dropdown below. Commands with [brackets] have "
        "optional parameters, <angle brackets> are required. Some commands are only "
        "available to certain roles, and the bot will tell you if yours is not one "
        "of them.\n"
        "\n"
        f"The web dashboard at {DASHBOARD_URL} is where server staff configure all "
        "of this in the browser.\n"
        "\n"
        "Responses to /help are only visible to you."
    ),
)

GUIDE = HelpCategory(
    key="guide",
    label="Guide & Info Board",
    description="Search the server guide and use the info board",
    emoji="\N{OPEN BOOK}",
    accent=discord.Color.from_rgb(77, 14, 179).value,  # guide accent, matches the renderer default
    thumbnail="help_guide.gif",
    admin_only=False,
    blurb="Ask the bot a question and it finds the answer for you.",
    body=(
        "**Mention the bot**\n"
        "There is no command for the guide - just mention the bot and type what you "
        "are looking for. It searches the guide your server wrote and opens the "
        "closest matching page.\n"
        "\N{BULLET} Mention it with nothing else and you get the how-to-use page\n"
        "\N{BULLET} Mention it with a word like help, info or guide and you land on "
        "the guide's home page\n"
        "\N{BULLET} Mention it with anything else and it searches, for example "
        "\"where are the rules\"\n"
        "\n"
        "**Getting around the guide**\n"
        "Every page has Back and Home buttons and a Search button, and pages with "
        "sections get a dropdown. Some pages have buttons that point you at a "
        "channel, hand you a self-assignable role, put you in one of TheHost's houses, or "
        "open your gamertags.\n"
        "\n"
        "**The info board**\n"
        "A server can post a static info board in a channel. Its buttons and "
        "dropdowns reply to you privately, so the channel stays tidy. Nothing to "
        "run - just click.\n"
        "\n"
        "The guide answers once your staff have published one. They write its pages, so "
        "what you find depends on what they have filled in."
    ),
)

SUGGESTIONS = HelpCategory(
    key="suggestions",
    label="Suggestions",
    description="Submit, search, and track suggestions",
    emoji="\N{ELECTRIC LIGHT BULB}",
    accent=discord.Color.gold().value,
    thumbnail="help_suggestions.png",
    admin_only=False,
    blurb="Put an idea in front of the people who can act on it.",
    body=(
        "**`/suggest [suggestion_text] [anonymous] [category]`**\n"
        "Submit a suggestion. Run it with nothing and you get an interactive "
        "builder to write it in; pass suggestion_text and it posts straight away. "
        "Pick a category from Bot Feature, Server Improvement, Event Idea, Rule Change, "
        "or Other.\n"
        "Set anonymous to hide your name from other members. Server staff can still see "
        "who sent it. If you have paused data collection for suggestions, yours is always "
        "anonymous and nothing records who sent it, so staff cannot see it either.\n"
        "Suggestions are capped at 2000 characters, and there is a 30 second wait "
        "between submissions.\n"
        "\n"
        "**`/suggestions [query] [category] [status] [author]`**\n"
        "Browse the server's suggestions, in a message only you can see. Filter by "
        "category, by status (Pending, Under Review, Approved, Implemented, "
        "Rejected, On Hold), or by who posted it, and page through every match "
        "rather than just the first few. You can change the filters from the "
        "message itself, and **Mine only** narrows it to your own. Each entry shows "
        "its status, category, short ID and vote count.\n"
        "Anything you sent anonymously is stored without your account, so it will not "
        "show up under Mine only.\n"
        "\n"
        "If your suggestion looks like one already posted, the bot shows you the "
        "similar ones first so you can decide whether to submit anyway."
    ),
)

GAMERTAGS = HelpCategory(
    key="gamertags",
    label=layout_label("gamertags"),
    description="Save your gamertags and choose who sees them",
    emoji="\N{VIDEO GAME}",
    accent=discord.Color.teal().value,
    thumbnail=None,
    admin_only=False,
    blurb="Save your names once, and share them when you want to.",
    body=(
        "**`/gamertag manage`**\n"
        "Add, change, remove and share your gamertags: PC launchers, Xbox, PlayStation and "
        "Nintendo Switch. Type your main name once and change the ones that differ. Nothing "
        "is stored until you press **Save**.\n"
        "A new gamertag is only for you. Under **Sharing** you choose who can see it: only "
        "you, people you choose, or everyone in this server.\n"
        "\n"
        "**`/gamertag view <member>`**\n"
        "See the gamertags a member shares with you, in a message only you can see.\n"
        "\n"
        "**`/gamertag post [tag]`**\n"
        "Post your gamertags in the channel. On its own it posts the ones you share with "
        "everyone in this server. To post another one, pick it in the tag option. **Remove** "
        "on the post takes it down, and only you can press it.\n"
        "\n"
        "Members type their gamertags in themselves, and nobody checks them. If you leave the "
        "server yours are hidden, and deleted 30 days later. The server's staff have to switch "
        "this feature on first."
    ),
)

WYR = HelpCategory(
    key="wyr",
    label=DAILY_QUESTIONS,
    description="Vote on the daily question and check your stats",
    emoji="\N{BLACK QUESTION MARK ORNAMENT}",
    accent=discord.Color.green().value,
    thumbnail="help_wyr.png",
    admin_only=False,
    blurb="A question a day, with a thread to argue about it in.",
    body=(
        "**Voting**\n"
        "A question is posted on a schedule with a thread underneath it. Click an "
        "option button to vote. You can change your vote at any time, and Show "
        "Results gives you the current split with your own pick marked.\n"
        "\n"
        "**`/question stats [user]`**\n"
        "Your voting record: how many times you picked each option, your overall "
        "split, and when you first and last voted. Pass a user to look up someone "
        "else.\n"
        "\n"
        "**`/question leaderboard [limit]`**\n"
        "The server's most active voters. Shows 10 by default, up to 25.\n"
        "\n"
        "**`/question results <message_id>`**\n"
        "The results for one specific question, by the message ID of the post.\n"
        "\n"
        "**`/question notify`**\n"
        "Turn the ping for new questions on or off. One button, and it tells you "
        "which state you are in.\n"
        "\n"
        "**`/question submit`**\n"
        "Suggest a question of your own, if this server has suggestions turned on. "
        "Pick the kind of question, write it, and send it - a moderator approves it "
        "before it can be posted, and you get a DM either way.\n"
        "\n"
        "Questions come from a written question bank, and a server can add its own "
        "on top of the shared one. A question can be a Would You Rather, a question "
        "with up to five answers, or an open-ended prompt with no answers at all. "
        "Age-restricted questions are only ever posted in channels Discord marks as "
        "age-restricted."
    ),
)

DROPS = HelpCategory(
    key="drops",
    label="Drops",
    description="Free Prime Gaming drops posted to this server",
    emoji="\N{VIDEO GAME}",
    accent=discord.Color.from_rgb(0, 168, 225).value,  # prime blue
    thumbnail="help_drops.png",
    admin_only=False,
    blurb="What is free to claim right now.",
    body=(
        "**`/drop`**\n"
        "Browse the Prime Gaming drops the bot has posted to this server, newest "
        "first, a page at a time. Members with the drops manager role also get "
        "buttons to see unsent drops and to push them out.\n"
        "\n"
        "Drops need a drops channel set up before anything is posted. If the list "
        "is empty, the bot tells you which of the two it is.\n"
        "\n"
        "**About boosts**\n"
        "Server boosts are still tracked - starts and stops are posted to the "
        "server's boost log channel as they happen. There is no command for it: "
        "the full list of who is boosting lives in the admin panel, under "
        "Trackers \N{RIGHTWARDS ARROW} View Boosters."
    ),
)

EMBEDS = HelpCategory(
    key="embeds",
    label="Embeds",
    description="Build and edit embeds, if your role allows it",
    emoji="\N{ARTIST PALETTE}",
    accent=discord.Color.from_rgb(88, 101, 242).value,  # blurple
    thumbnail="help_embeds.png",
    admin_only=False,
    blurb="Embed building, handed out per role.",
    body=(
        "**`/embed create`**\n"
        "Opens the embed builder: a private preview of your embed with buttons "
        "for its text, author line, images, footer, fields, color and timestamp. "
        "Press Post when it looks right. Which parts you get, how long your "
        "description can be and which colors you can use depend on your roles. "
        "An unfinished embed is kept for a day, so if the builder scrolls away, "
        "run the command again and it reopens where you left off.\n"
        "It posts in the channel you ran it in. Press Channel to pick another one you "
        "can write in. A server can limit which channels embeds are allowed in; if "
        "yours does, the command tells you where you can use it. Only admins can post "
        "in announcement channels.\n"
        "If your roles include it, the command first asks what to build: an embed, "
        "or a Components message, which is free text you can split with dividers, "
        "group in colored containers and illustrate with image galleries.\n"
        "\n"
        "**`/embed colors`**\n"
        "The colors your roles are allowed to use.\n"
        "\n"
        "**`/embed features`**\n"
        "The embed features your roles unlock.\n"
        "\n"
        "**`/embed edit <message_link_or_channel_id> [message_id]`**\n"
        "Opens the same builder on an embed or Components message the bot posted, "
        "and Save changes updates it in place. Pass a full message link, or a channel ID "
        "plus a message ID. Unless you are an admin you must be the one who made "
        "it, and only for a limited time after creating it.\n"
        "\n"
        "Embed access is opened up per role by server staff. If none of your roles "
        "have been given a tier yet, the bot says so and points staff at the "
        "setting rather than failing silently."
    ),
)

ADMIN = HelpCategory(
    key="admin",
    label="Admin",
    description="Server configuration and staff tools",
    emoji="\N{WRENCH}",
    accent=discord.Color.red().value,
    thumbnail="help_admin.png",
    admin_only=True,
    blurb="Configuration and staff tools. Needs Manage Server or a panel admin role.",
    body=(
        "**`/admin panel`**\n"
        "The full configuration panel: role access, embed settings, "
        f"{DAILY_QUESTIONS}, new members, trackers, updates and drops, announcements, "
        "suggestions, gamertags, the guide, the info board, holiday artwork, and deleting this "
        "server's data. Every builder (guide, "
        "greeting, info board) takes a JSON upload and offers a template to start "
        "from. What you upload is a draft: **Publish** shows it to members, "
        "**Recall** takes it back and keeps it, and **Clear** removes everything once it is "
        "recalled.\n"
        "\n"
        "**Info board** - all in the panel, under **Info Board**\n"
        "**Board Builder** posts the board in a channel you pick when you publish it, "
        "edits that message when you publish again, moves it, and deletes it when you "
        "recall the board. **View Status** shows where it lives "
        "and whether the saved layout is valid.\n"
        "\n"
        "**Member screening** - `/whitelist <user>`\n"
        "With **New Members** and its **Auto-Kick New Accounts** switched on, new accounts below the "
        "age requirement are removed on join unless they are whitelisted. One command covers it: give it a user and it shows where that "
        "person stands - on the list or not, how old their account is against what "
        "this server asks for - then offers the one action that fits, whether that "
        "is adding them, taking them off, or putting them back. Browsing the whole "
        "list is in the panel under **New Members**. Take a user ID rather than a "
        "username where you can - usernames are case sensitive.\n"
        "\n"
        "**Boosters** - in the panel, under **Trackers -> View Boosters**\n"
        "Who is boosting the server and for how long, plus the recent boost starts "
        "and stops. Members cannot pull this up themselves.\n"
        "\n"
        f"**{DAILY_QUESTIONS}** - all in the panel, under **{layout_label('wyr_settings')} -> "
        f"{layout_label('wyr_settings/wyr_questions')}**\n"
        "Add your own questions one at a time or a whole file at once, review the "
        "suggestions members have sent in, post a question straight away outside the "
        "daily schedule, and clear one member's voting record.\n"
        "\n"
        "**Clone Embed** (right-click the message, not the person's name -> Apps)\n"
        "Re-post an embed or Components message I made as a clean copy, here or in another "
        "channel. A copy never pings anyone.\n"
        "\n"
        "**Web dashboard**\n"
        f"Most settings can also be changed in the browser at {DASHBOARD_URL} - "
        "sign in with Discord.\n"
        "\n"
        "Access is Manage Server or a configured Panel Access role - nothing else "
        "opens the panel or the dashboard. Set those roles first under Panel Access "
        "Roles."
    ),
)


CATEGORIES: dict[str, HelpCategory] = {
    c.key: c
    for c in (OVERVIEW, GUIDE, SUGGESTIONS, GAMERTAGS, WYR, DROPS, EMBEDS, ADMIN)
}
CATEGORY_ORDER: list[str] = list(CATEGORIES)
DEFAULT_CATEGORY = OVERVIEW.key
