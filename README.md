<div align="center">

# TheCodex

**A searchable server guide, new-member screening, info boards, daily questions and a suggestion box, in one Discord bot.**

[![Add to Discord](https://img.shields.io/badge/Add_to-Discord-5865F2?style=for-the-badge&logo=discord&logoColor=white)](https://discord.com/oauth2/authorize?client_id=1372808379000684584)
[![Dashboard](https://img.shields.io/badge/Dashboard-codex.eosofficial.club-7603FF?style=for-the-badge)](https://codex.eosofficial.club)
[![Docs](https://img.shields.io/badge/Docs-Wiki-7603FF?style=for-the-badge)](https://wiki.eosofficial.club/bots/thecodex)
[![Support](https://img.shields.io/badge/Support-Server-5865F2?style=for-the-badge&logo=discord&logoColor=white)](https://discord.gg/6GBCTu84aS)

[![Python](https://img.shields.io/badge/Python-3.13-3776AB?logo=python&logoColor=white)](https://www.python.org)
[![discord.py](https://img.shields.io/badge/discord.py-2.7-5865F2?logo=discord&logoColor=white)](https://github.com/Rapptz/discord.py)
[![MongoDB](https://img.shields.io/badge/MongoDB-pymongo_async-47A248?logo=mongodb&logoColor=white)](https://www.mongodb.com)
[![RapidFuzz](https://img.shields.io/badge/Search-RapidFuzz-7603FF)](https://github.com/rapidfuzz/RapidFuzz)
[![FastAPI](https://img.shields.io/badge/FastAPI-009688?logo=fastapi&logoColor=white)](https://fastapi.tiangolo.com)
[![React](https://img.shields.io/badge/React-19-61DAFB?logo=react&logoColor=black)](https://react.dev)

</div>

TheCodex is for servers where the rules are a pinned wall of text nobody reads and staff answer the
same questions every day. Members mention the bot in plain language ("how do I get roles?") and
land on the right page of a guide your server wrote. It also screens new accounts, posts a daily
question, and runs a suggestion box.

> [!NOTE]
> TheCodex is where the Empire of Shadows ecosystem started, and it is free to add to any server.
> Its guide search is fuzzy text matching over the guide you write; there is no AI involved.

## Contents

- [Features](#features)
- [Commands](#commands)
- [Getting started](#getting-started)
- [Dashboard](#dashboard)
- [Privacy](#privacy)
- [Permissions and intents](#permissions-and-intents)
- [Development](#development)
- [Links](#links)

## Features

<table>
<tr>
<td width="50%" valign="top">

### Server guide
- Mention the bot with a question and it opens the closest matching page.
- Pages form a tree, with a breadcrumb and Back, Home and Search buttons.
- Built in a drag-and-drop editor on the dashboard, with a live preview.

</td>
<td width="50%" valign="top">

### New-member screening
- Accounts younger than your minimum age (90 days by default) can be removed on join, after a
  DM explaining why. Auto-kick is a setting you choose.
- Whitelist a specific account with `/whitelist` to let it in; it gets a temporary role that is
  removed, with a congratulations DM, once the account is old enough.
- A welcome message you design, with placeholders for the member, the member count and more.

</td>
</tr>
<tr>
<td width="50%" valign="top">

### Info boards
- One permanent message whose buttons answer common questions privately, toggle self-roles, or
  point to channels. Built in the same editor as the guide.

</td>
<td width="50%" valign="top">

### Daily Questions
- A daily Would You Rather, poll (up to 5 options) or open question, at the time and timezone you
  set, each with its own discussion thread and an optional ping role.
- Voting buttons that survive restarts, results, a leaderboard, and member submissions with
  review. NSFW questions only ever post in age-restricted channels.

</td>
</tr>
<tr>
<td width="50%" valign="top">

### Suggestions
- `/suggest` posts an idea with four vote buttons and a discussion thread, and warns about
  similar existing suggestions first. The sender's name can be hidden from other members; server
  staff still see it, unless the sender has paused data collection.
- Statuses: Pending, Under Review, Approved, Implemented, Rejected, On Hold. The author gets a
  DM when the status changes.
- `/suggestions` searches and filters them.

</td>
<td width="50%" valign="top">

### And more
- **Announcements:** opens a discussion thread under each post in your announcement channel.
- **Prime Gaming drops:** posts new free Prime Gaming games daily, and `/drop` browses them.
- **Boost log** and **server tag role** for members who wear your server's tag.
- **Gamertags:** `/gamertag` keeps a member's names for PC launchers and consoles, and each
  member chooses who sees them. Off until an admin switches it on. A button on the info board, in
  the guide or in the welcome message can open it too.
- **Embed studio:** `/embed create` builds rich embeds, with features unlocked by role.

</td>
</tr>
</table>

## Commands

| Command | Who can use it | What it does |
|---|---|---|
| *Mention the bot* | Everyone | Search the server guide. |
| `/suggest` | Everyone | Submit a suggestion, or open a form to write one. |
| `/suggestions` | Everyone | Browse and search suggestions. |
| `/question submit` `stats` `notify` `results` `leaderboard` | Everyone | Daily Questions: submit one, see stats, toggle the ping, see results and rankings. |
| `/gamertag manage` `view` `post` | Everyone | Save your gamertags and choose who sees them, see the ones a member shares with you, or post yours. |
| `/drop` | Everyone | Browse current Prime Gaming drops. |
| `/embed create` `edit` `colors` `features` | By role | Build and edit embeds. What you can use depends on your roles. |
| **Clone Embed** (right-click the message, not the person's name) | Manage Messages | Post a clean copy of an embed or Components message TheCodex made, in a channel you pick. |
| `/whitelist <user>` | Manage Server | Let an account in past the account-age check. |
| `/help` | Everyone | How everything works. |
| `/admin panel` | Manage Server or a panel admin role | Configure the bot for this server. |

There is no `/guide` command: mention the bot instead.

## Getting started

1. [Add TheCodex to your server](https://discord.com/oauth2/authorize?client_id=1372808379000684584).
2. Run `/admin panel` and switch on the features you want: screening, Daily Questions,
   suggestions, gamertags, announcements, drops.
3. Build your guide, info board and welcome message on the
   [dashboard](https://codex.eosofficial.club) with the drag-and-drop builder.
4. Publish the guide, the info board and the welcome message: members see none of them until
   you do.
5. Mention the bot with a question to try the guide.

> [!IMPORTANT]
> If you turn on auto-kick, whitelist any new account you want to let in first. With auto-kick
> off, the bot never removes anyone and does not need the Kick, Approve, and Reject Members
> permission.

## Dashboard

[codex.eosofficial.club](https://codex.eosofficial.club) signs you in with Discord, using the same
login as every Empire of Shadows site.

| Page | Who sees it |
|---|---|
| **Home** and **Privacy** - opt-outs, export and erase | You |
| **Server overview, Settings, Builder, Change History** - everything in the panel, the guide/board/greeting builder, and who changed what | Admins (Manage Server or a panel admin role) |
| **Terms**, **Privacy policy** | Anyone, no login |

## Privacy

- Members can pause data collection from the dashboard's Privacy page or with `/privacy`, for every
  server or for one, and export or erase what is held about them. A member who has paused it cannot
  vote or submit a daily question. They can still post a suggestion: it is posted anonymously, and
  nothing stored links it to them.
- A server's staff can name members in its ping settings (Ping Rules and Never Ping). Those members
  are stored by ID as part of the server's settings. Staff remove them, or they go when the server's
  data is deleted; a member erasing their own data does not remove them.
- Gamertags are private until their owner shares them: with people they choose or with everyone in
  the server. The people they choose are stored by ID in their own record, and staff have no page
  that shows gamertags. A member who has paused all data collection cannot save new ones, change
  them or share them with more people. Erasing your data deletes yours and takes your ID out of
  other members' share lists. When a member leaves, their gamertags are hidden at once and deleted
  30 days later.
- Command usage is counted in aggregate only, never per member.
- The full policy covering every Empire of Shadows bot is at
  [eosofficial.club/privacy](https://eosofficial.club/privacy).

## Permissions and intents

| Permission | Why |
|---|---|
| View Channels, Send Messages, Embed Links | Guides, boards, questions, suggestions. |
| Read Message History | Finding and updating its own boards, questions and embeds. |
| Create Public Threads, Send Messages in Threads | Suggestion, question and announcement threads. |
| Attach Files | Optional in effect. Puts the crest pictures on `/help`, the daily question posts and replies, suggestion posts (a crest for each status), the guide's "How to Use" screen and search results, the Free Gaming Drops list, the "Server Boosted" post and the `/privacy` panel. Without it every one of those is still sent, just without the picture. |

The invite link asks for exactly the permissions above, none of which lets the bot change your
server. The ones below are not part of the invite. Grant one to the bot's role only if you want
what it is for; the bot tells you when a setting needs one it does not have. In the admin panel
and on the dashboard that message has a **Grant permissions** button, which opens Discord's own
page for giving the bot just that permission (someone with Manage Server approves it).

| Optional permission | Only needed for |
|---|---|
| Manage Roles | Self-role buttons on info boards and in the guide, the whitelist role, the server tag role, the daily question ping role, and the Create Role buttons in the admin panel and the dashboard. The bot's own role must sit above every role it hands out. |
| Kick, Approve, and Reject Members | Auto-kick of accounts under your age limit. Off unless you turn it on. |
| Manage Threads | Auto-Delete Threads: removing an announcement's thread when the announcement is deleted. Off unless you turn it on. |
| Manage Channels | The Create Channel buttons in the admin panel and the dashboard. |

If one of these is taken away later and a feature stops working because of it, the admin panel
names that feature in its **Needs attention** line and the feature's page says what the bot
needs. The dashboard shows the same on that feature's settings and on the server overview. Both
carry the Grant permissions button when granting the permission would fix it.

The invite link takes its permission set from the bot's Discord Developer Portal settings.

**Intents:** Guilds, Server Members, Guild Messages and Message Content. Server Members is needed
for screening joins and the tag role; Message Content for naming announcement threads and
counting drops posts. The bot does not ask for the Mention Everyone permission. It pings the
daily question's ping role when you set one. A Components message built with `/embed create`
notifies nobody but its author, unless an admin (Manage Server or a Panel Access role) posts it:
then the members and roles it names are pinged, and `@everyone` and `@here` only if that admin
holds Mention Everyone in the channel. Three settings change this: **Ping Rules** lets chosen roles
and members ping chosen roles and members, **Ping Channels** limits where those rules count, and
**Never Ping** lists who nobody can ping this way, admins included. Who may build those messages is
set under Feature Access.

## Development

<details>
<summary><b>Running it locally</b></summary>

<br>

Requires Python 3.13 and MongoDB. Configuration is read from `docker/.env`, with an optional
`docker/.env.local` override. Both are gitignored.

```bash
pip install -r requirements.txt
python Codex.py                 # the bot, health endpoint on :50010

pip install -r dashboard/requirements.txt
python -m dashboard.app         # the dashboard API, :54010

cd dashboard/frontend
npm install && npm run build    # the React front end
```

`docker/codex.sh` deploys both services and rolls back if the new build fails its health check.

</details>

<details>
<summary><b>How the code is organised</b></summary>

<br>

| Path | What it is |
|---|---|
| `Codex.py` | Entry point: database, health endpoint, then the bot. |
| `startup/` | Bot construction and cog discovery. |
| `Features/` | Most features: guide, new members, daily questions, suggestions, gamertags, boards, announcements, trackers, embed tools. |
| `commands/` | Help, drops and owner tools. |
| `storage/` | Database layer. Shared storage engine plus TheCodex's settings in `storage/settings/`. |
| `admin/` | The `/admin panel`. Shared admin engine plus TheCodex's panel tree in `admin/settings/`. |
| `markdownfiles/` | Builder documentation the dashboard serves to the editor. |
| `dashboard/` | FastAPI backend and React front end. |

Files that start with a `# VENDORED ... DO NOT EDIT HERE` banner are copied in from the shared
engines in the `EmpireSystems` repository. Change them there and re-sync; never edit the copy.

Tests and migrations live outside this repository, in the ecosystem's `TestsAndMigrations/TheCodex/`
folder.

</details>

## Links

- [Changelog](CHANGELOG.md) - what changed, in plain language
- [TheCodex on the wiki](https://wiki.eosofficial.club/bots/thecodex)
- [All six bots](https://wiki.eosofficial.club/bots) and [the main site](https://eosofficial.club)
- [Support server](https://discord.gg/6GBCTu84aS) for help and bug reports
- [Community server](https://discord.gg/xx86YEhaYF), where the bots were built and are played

## Contributing, security and license

Contributions are welcome under the terms in [CONTRIBUTING.md](CONTRIBUTING.md). Please report
security problems privately as described in [SECURITY.md](SECURITY.md), not in a public issue.

Copyright (c) 2025-2026 Empire of Shadows. All rights reserved; see [LICENSE](LICENSE).

<div align="center">
<sub>Part of the <a href="https://eosofficial.club">Empire of Shadows</a> ecosystem</sub>
</div>
