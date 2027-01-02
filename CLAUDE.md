# CLAUDE.md

Guidance for Claude Code when working in TheCodex (`codex`).

This file deliberately does **not** restate what you can read from the repo - there is no
directory tour, no entry-point walkthrough, no changelog format block. Read the code for
those. What is here is the stuff that is expensive or impossible to discover by reading:
ownership boundaries, invariants, and the specific things that have already gone wrong.

Root `../../CLAUDE.md` holds the ecosystem-wide rules (no gambling, hyphen-minus only,
changelog mandate, migrations over fresh starts, no compat shims). They apply here.

## The one thing the name gets wrong

**TheCodex does not use an LLM.** Its knowledge base is RapidFuzz fuzzy search over curated
markdown. Do not reach for the Claude API here.

## Engine distribution: vendored, never edit the copy

Both shared engines are **vendored copies**; codex does not pip-install `EmpireSystems`.
Files with a `# VENDORED ... DO NOT EDIT HERE` banner are generated - edit the master in
`../../EmpireSystems/` and re-run the sync tool. `--check` gates drift:

```bash
# from the monorepo root
python EmpireSystems/tools/sync_admin_engine.py   --check --bot codex
python EmpireSystems/tools/sync_storage_engine.py --check --bot codex
```

**The seam** (codex's to hand-edit inside the engine dirs) is exactly:
`storage/settings/`, `admin/settings/`, and the bot-owned modules in `admin/actions/` and
`admin/views/`. Everything else under `storage/` and `admin/` is generated, including the
master-owned `admin/bot_specific/codex/` subtree (edit that at
`EmpireSystems/admin_engine/bot_specific/codex/`; a file here the master lacks is `[ORPHAN]`).

**Two MIXED directories** - the banner is the only reliable signal, so check it before editing:

| Dir | Vendored | Bot-owned |
|---|---|---|
| `admin/actions/` | the subpackages `collections/ config/ data/ discord_objects/ features/ structure/` | `__init__.py`, `*_actions.py`, `*_nodes.py` |
| `admin/views/` | `__init__.py`, `base.py`, `panel_engine.py`, `panel_views.py` | the per-feature view modules |

**Changing an engine master is a 7-repo operation.** `EmpireSystems/` is its **own git repo**,
and all **6** bots vendor the admin engine on the same `settings` layout - so a master edit means
`sync_admin_engine.py` (no `--check`) plus a commit in EmpireSystems *and* in every bot repo
whose vendored copy changed. Prefer **additive, opt-in-defaulted** changes so no other bot's
behavior moves, and prove it: diff old-rule vs new-rule over each bot's `MAIN_PANEL` rather than
assuming.

**Adopt engine services, do not re-roll them.** Codex uses the engine `AuditLog` and `SetupGate`
(the old hand-rolled `AuditLogger` / `SetupGatekeeper` are gone). Every "not configured yet" and
"you do not have the tier" message comes from `admin/setup_notice.py` - do not hand-write one; it
names the panel breadcrumb *and* who can actually open the panel, which on a fresh guild is only
the owner and Manage Server holders.

## Cross-service calls: `ipc/`: the house buttons and the first vote

Added 2026-12-03. `ipc/__init__.py` and `ipc/_engine/` are vendored from the runtime engine
(`sync_runtime_engine.py --check --bot codex`); `ipc/settings/bindings.py` is the hand-written
seam (`SERVICE_NAME="codex"`, peer `host` at `http://host:51011`, the reserved 51010 slot).
Codex is a pure CONSUMER: no `ipc/capabilities/`, no listener. `Codex.py` closes the shared
client in `shutdown_handler` before the database.

**A first vote on a daily question is reported to TheHost** (2027-01-01,
`Features/daily/house_vote.py`, called by `record_vote` where the leaderboard counts a first
vote): one `houses.activity` report in the stored outbox (`Settings.IpcOutbox`, registry key
`ipc_outbox`, no TTL), never the option picked. Facts only; TheHost owns every rule. Only the
production application sends (`start_outbox` in `on_ready`, before the cogs; stopped before the
client closes), and only for a server TheHost's bot is in. Every place that saves a pause
of `wyr` or `all` drops what is queued. Queued reports name a member, so both
erasures, the export and the server wipe include them. Pinned by `test_house_vote.py`.

The other call is the action `house` on the board, in the guide and in the greeting
(`b:house:` / `g:house:` / `gr:house:<role id>`; the guide and greeting since 2026-12-24). All
three go through `join_house(interaction, role_id, feature=)` in `Features/house_join.py`, the
only home of the call, its timeout and its sentences:
defer privately, call TheHost's `houses.join` with key `codex:houses.join:<interaction id>`,
show TheHost's sentence. **Codex never gives or removes a house role itself**, not even when
TheHost gives no answer: the member reads `HOUSES_UNAVAILABLE` when the call never ran and
`HOUSES_UNCLEAR` when it may have (a timeout - TheHost finishes a join even after Codex stops
waiting, which is why `HOUSE_TIMEOUT` is 10 s and must not be shortened). Do not copy TheHost's
house rules here, and do not add `house` targets to the dashboard's dangerous-role guard:
TheHost owns those checks. In the guide a house press follows the session rules (closed, or
someone else's, asks nothing) but runs AFTER the per-message lock is released, so a slow
TheHost never blocks the guide's other buttons, and it renews a private guide only as far as
its token lasts (`edits_guide=False`, as the search form). `IPC_SHARED_SECRET` in `docker/.env` must be byte-identical to
TheHost's; unset means every house press reads as unavailable.

## Gotchas - things that have already tripped us up

### Admin panel / PanelNode

- **A childless `kind="menu"` node is a dead end.** It renders its description and a Back button
  and nothing else - no controls, no error. Six panel entries once shipped like this as
  label-only "reserved slots" (found and removed in the 2026-07-29 placeholder audit; its
  `.docs` write-up was deleted in the 2026-08-08 docs cleanup). Never create one.
- **`kind="action"` covers two unrelated things.** Stateless one-shots (View Status, Export,
  Publish, Reset) *and* bespoke settings editors that own real config. A stateful one needs
  **three** things or it half-works:
  `get_values` (so "configured" is decidable), `summary_builder` (or its summary line renders
  **blank**), and `counts_as_setting=True` (or the category's "N of M configured" badge silently
  ignores it - and a category built entirely from such nodes shows *no badge at all*).
  A `summary_builder`'s empty state **must** return one of the engine's `_UNSET_SUMMARIES`
  words or the badge over-counts: `NOT_SET` ("Not set", an unset single value) or `EMPTY`
  ("Empty", a list or map that holds nothing), imported from `admin/views/panel_engine.py`,
  never typed out. Exceptions that read "Not set" though they are maps: Tracked Channels and the
  engine's `dict_editor`. "Not configured" and "Not assigned" are no longer words for an unset value
  (round J7, owner ruling 2026-12-26) and WOULD count as configured; the dashboard imports the
  same two from `_engine/components/settings/options.ts`. Pinned by the last two tests of
  `test_settings_layout.py`, which list the texts that are not an unset value's word.
- **`action` nodes do not get the engine's permission pre-checks** that `role_select` /
  `channel_select` leaves get for free. Declare `requires_role_manage` /
  `required_channel_perms` and call `check_role_permissions` / `check_channel_permissions`
  yourself, or the setting saves and then fails silently at runtime.
- **Switching a feature on re-checks the bot's permissions against what is STORED**
  (2026-12-17, after a sibling bot's feature was enabled where the bot could not work and
  nobody was told). **Superseded in part by round F2** (2026-12-23, owner ruling "a saved
  setting never prevents enabling"; `saved_never_blocks=True` on the manifest in
  `storage/settings/permissions.py`): a switch going on is judged on its OWN needs only.
  What an already saved channel, role or sub-switch lacks no longer refuses Enable or greys
  it out, on the panel, the bespoke flows (`PanelFlow.switch_on_verdict`) or the dashboard;
  the feature switches on and its page then shows those problems with the Grant link (the
  menu's Missing permissions note, `switch_page_note` on New Members, a block per on/off
  option saved on, the flows' `readiness_notices`; the dashboard save answers them as
  `permission_warnings`). A switch's own need (Auto-Kick going on without Kick Members)
  and a setting changed in the same save are still refused. Where each check runs is as
  below. WYR's Enable button does it through `permission_feature="wyr"` on its
  menu, Member Suggestions' through `permission_feature="wyr_submissions"` on its menu
  (2026-12-21; since round F2, 2026-12-23, `saved_never_blocks`: a stored review channel the
  bot cannot post in no longer refuses Enable, it shows on the page once the feature is on);
  New Members Processing through the New Members menu's Enable / Disable button (round
  E3, 2026-12-22, owner ruling "a feature's master switch is a real button": the
  `nm_enabled` dropdown is gone; the menu carries `toggle_get` / `toggle_set` =
  `NewMemberActions.get_enabled` / `set_enabled` and `permission_switch=
  "new_members.enabled"`, judged by the engine's `menu_switch_refusal` exactly as the
  option was, its incidents closed on Disable), and the on/off options (`nm_auto_kick`,
  `ann_thread_auto_create`, `ann_auto_delete`) through the engine (2026-12-21, owner
  ruling, no drift): each names its manifest switch in `permission_switch`, and the
  engine checks every feature that switch starts (`Manifest.switch_check_features`; Thread Auto-Create through the
  Announcements feature's `rechecked_by`),
  refused "Cannot Enable" (it was "Invalid Selection" under the retired bot-owned
  `_switch_on_check`; 23 approved parity entries record the title change).
  A need is asked for only while the settings that use it are on:
  Auto-Kick New Accounts checks nothing while Processing is off, Processing going on checks
  the Greeting Channel and Whitelist Role only while they are set (round E2), and Manage
  Threads is asked for only while Auto-Delete Threads is on (on the switch, and on picking
  the Announcement Channel: the picker is a manifest save since 2026-12-21, and the
  `announcement_auto_delete` need words its refusal itself through its `Refusal`, titled
  "Invalid Selection", byte-identical to the retired `_validate_ann_channel`), never on
  the channel's own list. Announcements and Suggestions have no switch, so their flag only draws the
  "Missing permissions" note on the page. A new on/off option must be wired or listed with
  its reason in `test_panel_enable_permissions.py`, which fails otherwise. Every permission
  text the panel shows is pinned by `test_permission_adoption_parity.py` against a fixture
  recorded before the manifest (never hand-edit it); a deliberate change is an entry in
  `permission_parity_approved.json` with its reason. The Guide menu has no switch since
  2026-12-30 (publishing replaced it, see "Publishing" below); its channel
  is not checked. The dashboard reads the same
  manifest (2026-12-21, `dashboard/routers/settings.py` `_refuse_unusable`): every
  switch the panel re-checks, the Tag Tracker, Boost Tracker, Updates & Drops and Member
  Suggestions Enables included, is read from the manifest by the dashboard engine
  (`enforce_settings(switched=)`, the panel's own `Manifest.switch_check_features`; the
  one exception to its "changed values only" rule; the bot-owned `SWITCH_FEATURES` table
  is retired since the dashboard round), and every picker setting is in
  `SETTING_FEATURES`; `test_dashboard_enable_permissions.py` pins both to the panel's own
  wiring, so a switch or picker added on one side fails until the other has it.
- **Switches are judged BEFORE the press, and settings are locked while their feature is
  off** (round E1, 2026-12-22, owner rulings). `PERMISSION_READINESS = True` in
  `admin/settings/bindings.py` opts in to the admin engine's readiness: a menu whose switch
  the bot could not honour shows its "Missing permissions" note with the Grant link and
  greys Enable out before anyone presses it; an off on/off option that is not ready gets its
  own note; a feature that is on but still waits for a setting says so under "Still to set
  up" (the manifest's `Pending`, declared on WYR, Member Suggestions, the drops channel and
  tracker, Tag Tracker and Boost Tracker; the greeting has none since round E2, an unset
  Greeting Channel is simply off). Locks are the manifest's
  `SettingsLock`s (`storage/settings/permissions.py`), drawn on a menu through
  `permission_lock` (WYR groups, Member Suggestions, New Members, Updates & Drops)
  and read by the drops and tracker flows (`PanelFlow.lock_text`); while the master switch
  is off a CHANGE to its settings (picking, switching a sub-switch on) is refused
  "Setting Locked", and the switch itself stays
  usable (on the dashboard menus and View Status stay usable too; on the panel they are
  hidden since round F1, below). **No dead ends** (round E3, 2026-12-22, review fix reported to
  the owner): a lock never refuses a REDUCTION, so a sub-switch saved on can be switched
  off and a set channel or role cleared while the feature is off (the panel's Off choice
  and Clear, the Tag Tracker's Clear Role, the Boost Tracker's and Drops Channel's Clear
  Channel and the Tracked Channels' Clear buttons, the dashboard's reduction buttons above
  a locked section), and a save that switches the feature OFF may carry only reductions.
  Picking the value already saved is no change and is not refused. When a master switch
  is not ready because of a saved setting, its note names that setting ("This comes from
  **Auto-Kick New Accounts**, which is switched on: switch it off, or fix the problem
  above."), so an admin can clear it or switch it off and then switch the feature on
  (pinned end to end by `test_round_e3_codex.py`). Since round F2 there are no such causes
  for codex: nothing saved holds a master switch back, so the dead end cannot arise and
  the tests pin that Enable goes through and the page names the problem. A switch the bot could not check (an
  unreadable role list) is never greyed out on the page; the save still checks it.
  **Hidden while off, on the panel** (round F1, 2026-12-23, owner rulings "until settings
  are enabled, hide their settings"; `PERMISSION_LOCK_HIDES = True` in
  `admin/settings/bindings.py`): a locked menu drawn while its feature is off shows only
  its description, notes, Enable and Done; every child (settings, View Status, the
  greeting Test, Browse Whitelist, sub-menus) comes back when Enable is pressed. Two
  things stay: the child holding the master switch (Updates & Drops keeps the Drops
  Channel screen, which holds its Enable) and the Greeting Message Builder (owner ruling
  2026-12-30: preparing content is not locked, and Recall and Clear always work; the node
  names the master switch in `permission_switch`, which the engine never locks or hides). The engine would also keep a saved setting that
  keeps the master switch from being ready (round E3's causes, found through the node's
  `permission_setting` / `permission_switch`); under round F2 codex has none, so nothing
  else stays. A pick from a page drawn while the
  feature was on is refused "Setting Locked". The bespoke screens ask
  `PanelFlow.setting_hidden`: Drops Channel, Tag Tracker and Boost Tracker then show only
  their Status line, their switch, the notes and Back; Tracked Channels shows its lock
  line and Back. The write backstops did not change.
  Pinned by `test_round_f1_codex.py` (parity class (l), `round_f1` markers).
  **Hidden on the dashboard too** (round F2, 2026-12-23): every `LockedSettings` passes
  the engine's `hides`, so a locked section draws only its switch (no greyed fieldset, no
  lock line, no reduction buttons); a fieldset holding only locked settings sits inside it
  so its title hides too. Since round G1b the engine's `LayoutForm` draws every
  `LockedSettings` from the layout (one per run of values under a lock; a group whose
  every value is locked goes inside it), and the page passes `hides` to it (pinned by
  `test_round_f1_codex.py` and `test_settings_layout.py`).
  The dashboard's builders have no lock (since 2026-12-31, the ruling above): the Greeting
  builder says instead that a published greeting is not sent while New Members Processing is
  off or no Greeting Channel is set (pinned by `test_round_e2_codex.py`).
  Embed Settings, Announcements, Suggestions, the Guide, the Info Board and Panel Access have
  no lock.
  The dashboard reads the same: `GET /guilds/{id}/switch-readiness` (the engine's
  `add_switch_readiness_route`, read gate) feeds `ReadySwitch` / `LockedSettings` /
  `useSwitchReadiness` on `AdminSettingsPage.tsx` (every manifest switch is drawn with its
  `path=`, pinned by `test_round_e1_codex.py`), and the save refuses a locked change
  (`enforce_settings(switched=)`, "Setting Locked"). Consequence (owner rule "the bot
  ignores settings that are not set"): WYR, Member Suggestions, Updates & Drops, Tag
  Tracker and Boost Tracker switch on with no channel or role picked (the runtime does
  nothing for an unset setting; verified per feature in round E1), `_wyr_toggle_guard`, the
  dashboard's channel-first rules and its `_requirement_errors` are gone (the last, the
  Whitelist `Required`, went in round E2), and saving the first WYR channel no longer switches WYR on
  (`_FEATURE_AUTO_ENABLE` no longer lists it; the skip-first-post offer appears when the
  first channel is picked while WYR is on). Auto-Kick is "Auto-Kick
  New Accounts" in the panel, the manifest and the dashboard, described "Kicks accounts
  younger than the Account Age Requirement." Panel wording changes are approved entries
  (classes f, g, h, reason "owner ruling 2026-12-22"; round E3 adds (j), the New Members
  button, and (k), no dead ends; round F1 adds (l), hidden while off, reason "owner ruling
  2026-12-23"; round F2 adds (m), a saved setting never prevents enabling, `round_f2`
  markers, unwound by `unwind_round_f2` with `without_saved_never_blocks` for the
  unflagged control) in `permission_parity_approved.json`; dashboard ones in
  `dashboard_permission_parity_approved.json` (round E3: `lock_only`, a change the lock
  refuses is not judged further, and `reduction_allowed`; round F2: `saved_never_blocks`,
  18 `round_f2` markers, a "Cannot Enable" refusal of a stored setting became the save
  with its problems as warnings).
- **A setting that holds a channel, role or name has no switch of its own** (round E2,
  owner ruling 2026-12-22: "to use the setting the user sets it; to disable it the user
  clears it; the bot ignores unset settings"). The Greeting Messages and Whitelist System
  switches are gone (`new_members.greeting_enabled` / `whitelist_enabled`: no default, no
  `from_dict` field, no panel option, no dashboard toggle). The greeting runs exactly while
  New Members Processing is on AND a Greeting Channel is set (and, since 2026-12-30, a greeting
  is published: with none, nothing is sent); the whitelist (the Auto-Kick
  bypass, the role on join, `/whitelist`'s role, the hourly cleanup's incidents, the panel
  removal; the command's role since 2026-12-29, the entry itself is always saved) exactly
  while Processing is on AND a Whitelist Role is set: an id, or a
  `whitelist_role_name` that is not blank (the find-by-name fallback), whose default is
  now "". Every reader asks ONE helper, `greeting_is_on(new_members)` /
  `whitelist_is_on(new_members)` in `storage/settings/config_manager.py`, and the frontend's
  `greetingOn` / `whitelistOn` in `requirements.ts` answer the same. Both helpers test
  "set" with the storage engine's `has_value` (round E3; the frontend's `hasValue` mirrors
  it, compared value by value by `test_whitelist_round_c.py`), so the manifest and the bot
  can never disagree on an edge value such as a blank name. The manifest says it
  with the storage engine's opt-in `Feature.on_while_set` (`when=(Processing,)`,
  `on_while_set=(<the channel or role paths>)`), so readiness, switch checks (Processing
  going on checks a SET channel or role), incident closing and the cleanup's "an off
  feature records nothing" all follow it; the whitelist has no `Required` /
  `clear_turns_off` any more (the engine keeps both, generic). Clear on the picker is the
  switch-off (the panel's Clear saves the id None and the name "", the dashboard's
  `_clear_blanks_role_name` blanks the name). A dashboard save that still sends either
  retired key is refused 400 "Unknown field 'new_members.<key>'" (`_SECTION_EXCLUDED_KEYS`,
  which also keeps a stored leftover out of every answer). Stored documents may still
  carry both keys until the round E2 migration `$unset`s them; the code neither reads nor
  writes them (they ride along through `from_dict`'s unknown-key pass-through). Pinned by
  `test_round_e2_codex.py`, `test_whitelist_round_c.py`, `test_whitelist_role_required.py`;
  panel parity class (i) and dashboard kinds `switch_removed` / `set_is_on` /
  `builder_locked` (reason "owner ruling 2026-12-22").
- **The invite asks for nothing elevated** (owner, 2026-12-21, for the top.gg listing:
  309237763072, `INSTALL_PERMISSIONS_VALUE` in `storage/settings/permissions.py`, set in the
  Developer Portal). Manage Roles (the WYR ping role, the whitelist and tag roles, the guide
  and board role buttons), Manage Threads (Auto-Delete Threads, off by default), Kick
  Members (Auto-Kick) and Manage Channels (the Create Channel buttons) are granted by the
  admin who wants them, so a new feature must not assume any of them, and Mention Everyone
  is never asked for. That last one is why a saved WYR ping role that is not mentionable
  gets a warning, not a refusal: `wyr_ping_role_notice` (the node's `post_save_hook`) in the
  panel, the save's `permission_warnings` (the manifest's ping warning) in the dashboard.
  Codex opts in to the engine's grant links (2026-12-20, `PERMISSION_GRANT_LINKS = True` in
  `admin/settings/bindings.py`): a panel refusal or "Missing permissions" note about a
  permission the bot lacks SERVER-WIDE carries a "Grant permissions" link to Discord's
  authorize page. The engine can only link what a check NAMES, so every bot-owned check
  names its permissions from the same computation as its text: the on/off options and the
  Announcement Channel are engine checks over the manifest (2026-12-21), the PanelFlow
  screens of the drops channel and tracker and the Tag and Boost trackers refuse from the
  manifest verdict (`verdict_for` / `refuse`, `feature_save_refusal`), which carries its
  link, and the greeting test page draws its button from the same verdict
  (`PanelFlow.grant_link_for`, 2026-12-21) and answers a refused Send with the engine's
  `refuse` ("Nothing was sent"), so neither is behind `PERMISSION_GRANT_LINKS` any more.
  A new bot-owned permission refusal must do the same. Pinned by
  `test_permission_grant_links_codex.py`.
- Suggestions, 2026-12-26: a suggestion record stores `channel_id` beside `message_id`;
  `get_post_channel_id` is the one resolver (stored id, then the thread's parent, then the
  setting), used by the status change, the panel's link and the dashboard overview's link.
  A status change is audited as (`suggestions`, `sug_update_status`) with the suggestion id
  in the values. `get_overview` raises on a failed read, including a config marked
  `_load_failed` (`get_config` never raises). Export reads through the real `db_find` /
  `db_count` in `admin/settings/bindings.py` (they were inert stubs until this date); a
  feature that goes through that seam needs one test through the real bindings.
- Skip First Post, 2026-12-26: the press stores `wyr.skip_initial_post_date` (the server's
  local day, `wyr_rules.local_day()`); the tick honours the skip only on that day and clears
  a flag with another date or none without skipping.
- **Every elevated Discord call runs under the permission guard** (2026-12-21). Giving or
  taking a role, kicking and deleting a thread go through the vendored
  `storage.permissions.guard.guarded(guild, feature, action, ...)`, which checks the
  manifest feature against the cache first (a skip makes no call), turns `Forbidden` into
  a stored incident (`Settings.PermissionIncidents`, shown in the panel's "Needs
  attention" line and on the dashboard, see the dashboard paragraph below),
  and clears it on success. The one process-wide store is declared in
  `storage/settings/incidents.py` (`get_incidents = ProcessIncidents(...)`, the storage
  engine's accessor since round D3, 2026-12-22), read by the guard and by
  `PERMISSION_INCIDENTS`. Every recorded feature is shown, re-checked and closed by a
  panel page (2026-12-21): Daily Questions (`wyr`), Announcements (`announcement_auto_delete`),
  Suggestions (`suggestions`, round G2b) and, through the engine's opt-in for a menu WITHOUT a feature,
  `permission_incident_features` on New Members (Auto-Kick, Whitelist), Trackers
  (`tag_tracker`), Guide (`guide`) and Info Board (`board`); their
  "Missing permissions" notes are unchanged. `test_runtime_permission_guard.py`
  `test_every_feature_a_site_names_is_shown_by_a_page` fails on a guarded feature no page
  shows; `test_related_incident_pages.py` drives the four pages. The sites: board and
  guide role buttons (`board` / `guide`), the WYR ping role (`wyr`), the tag tracker
  (`tag_tracker`), the whitelist role on join, by `/whitelist`, by the hourly cleanup and
  by the panel's removal (`new_members_whitelist`), Auto-Kick (`new_members_auto_kick`)
  and the announcement thread delete (`announcement_auto_delete`, channel = the
  announcement channel). One guarded call is not elevated: the suggestion staff copy
  (round G2b, 2026-12-23, `suggest.py` `_send_staff_copy`, feature `suggestions`, channel
  = the Admin Channel, `GUARDED_SENDS` in the scan test), because a copy refused in a
  channel nobody watches must reach the admin as an incident. It is a courtesy to staff:
  it never raises and never fails the member's suggestion or the steps after it, a refusal or a permission the cache shows missing is an
  incident, a 404, a 5xx or any other error is logged with the suggestion and server only,
  and it is sent once, never retried (a 5xx may have landed). Pinned by
  `test_round_g2b_codex.py`. The board and guide keep one incident PER ROLE (owner ruling
  2026-12-21, "Notice per role": the manifest's `per_target`, every site passes
  `target=role`), because their roles live in the uploaded content, not the settings: a
  member given role B never closes role A's incident. Each role is its own block on the
  page; a role deleted from the server or no longer a role button in the stored board or
  guide (`PERMISSION_TARGETS` in `admin/settings/bindings.py`) is closed when the page is
  drawn (a board edited but not re-posted still has the old buttons, so a press can open
  it again). **The bot never creates the whitelist role** (owner ruling 2026-12-21, "Admin
  picks or creates", as EcomRebuild): with no Whitelist Role picked it still finds a role
  of the stored `whitelist_role_name` (servers whose role the bot created before keep
  working, no data change), else gives none: the join logs it and still bypasses the kick,
  `/whitelist` saves the entry, says no role was given and sends the setup notice. A
  BLANK stored name finds no role (round D1, B5, `find_whitelist_role_by_name`, used by
  the join, `/whitelist`, the hourly cleanup and the panel removal): the panel's Clear
  saves the id None AND the name "" in one save, and a dashboard save that empties a
  stored role blanks the name too unless it also sets a new name (`_clear_blanks_role_name`
  in `routers/settings.py`), so a cleared role is never found by its old name again.
  Stored names change only through migration m21 (round E2): where the Whitelist System
  was off it blanks the role id and the name (so nothing starts whitelisting), and where
  it was on with no name stored it writes the old default "Whitelisted New Member";
  otherwise a name stays until an admin clears the role. Since round E2 (2026-12-22) that
  Clear IS the whitelist switched off:
  there is no Whitelist System switch to refuse or turn off (the round C `Required` and
  its "Switched Off" notice and dashboard `notices` are gone; see the round E2 bullet).
  A role found by its name with no id stored has its id
  stored once (owner ruling 2026-12-21, `Features/NewMembers/whitelist_role.py`
  `remember_found_whitelist_role`, called by the join, `/whitelist`, the hourly cleanup
  and the panel's removal): one conditional `$set` (round D1, B6: `GuildConfigManager.set_if`,
  the engine's `apply(where=)`, filter "id still unset and name not blank", so a concurrent
  pick or Clear wins), only for a role whose name equals the stored name, never for a
  server with no saved config, and a failed write is logged and never fails the member
  path; `/whitelist` runs it in the background. Auto-Kick DEFAULTS OFF (owner ruling
  2026-12-21: the config defaults, the stored-document fallback, the panel's getters,
  status screen and displayed default), and so does the whitelist on a new server since
  round E2 (no role id, a blank role name). Pinned by `test_whitelist_round_c.py`. Rules: the member reads exactly what a `Forbidden` gave them (a refusal
  raises `GuardRefused` into the old `except discord.Forbidden` branch); `record_success`
  only after the change landed; `is_blocked` stays BEFORE the guard; a removal never
  clears an ADD's incident (`clear_on_success=False`), but a removal that works closes an
  incident a refused removal of the same role opened (round D1, B2, the engine's
  `removal_of`); the hourly whitelist cleanup still removes the role while the whitelist
  is off (Processing off; `whitelist_is_on`) but records and clears nothing then
  (`record_incidents=False`), so an off feature never shows a fresh notice; `/whitelist` says when the guard refused the role
  ("Role Assigned: No (the bot could not give the role, see the notice below)", then the
  engine's notice with its Grant link, `guard_refusal_notice` / `action_refusal_notice`),
  and its modal answers before any incident write (`defer_incidents=True`); a loop over many members passes
  `clear_on_success=False` and calls `clear_incident` once, only when it gave at least one
  role and every change worked (the tag sweep's `_SweepTally`); a change the guard
  refused mutated nothing, so the tag sweep does not throttle for it (`_sync_member`
  returns False, as when the 403 raised past it); Auto-Kick and the
  board, guide and WYR ping role presses pass `defer_incidents=True` so the kick or the
  member's answer never waits on the database (so does `/whitelist`), and `Codex.py` drains
  those writes after `bot.close()` and before the database closes. Where `is_blocked`
  refuses a role with moderator powers (board, guide, WYR opt-in, whitelist on join and by
  `/whitelist`, the tag tracker once per sweep), the engine's `note_refusal` records that
  refusal under the site's feature so the admin sees it; the member's words do not change.
  A switch saved OFF closes the incidents of every feature it switches off, since an off
  feature does not run: the engine does it from the manifest (2026-12-21,
  `Manifest.incidents_cleared_by_switch`) for the `permission_switch` options, the
  New Members menu's Disable (the engine toggle's `clear_node_incident`), and the Tag Tracker flow's Disable (`PanelFlow.forget_switched_off`); the
  bot-owned `admin/actions/switch_incidents.py` is retired. The dashboard's save does the
  same through the dashboard engine's `clear_incidents_after_save` (2026-12-21, the
  dashboard round; its own `_clear_switched_off_incidents` is retired), pinned to the
  manifest's rule by `test_switch_off_clears_incident.py`.
  `where=` is a short call-site note, never member data. `test_runtime_permission_guard.py` walks every
  bot-owned file (VENDORED copies and `dashboard/` left out) and fails on an elevated call
  outside the guard that is not listed in its `UNGUARDED` with a reason;
  `test_runtime_guard_sites.py` pins each site's behaviour. A WYR ping the bot
  cannot make is settled as a WARNING (the engine's ping rules), not a refusal, so it records
  no incident; the WYR page's warning block says it.
- **Panel access is checked on every press and every form submit, not only at open**
  (2026-12-19, owner requirement). A press on a session view is checked by the session
  (`synced_check` -> `auth.ensure_panel_access`): lost access answers privately, writes
  nothing and closes the member's panels. A modal submit does NOT pass through that, so
  every panel form calls `ensure_panel_access(interaction)` first in `on_submit`, on the
  SUBMIT's own interaction (a `PanelFlow` handler calls `await self._still_admin(...)`).
  A view sent outside the session carries the author lock and the check itself
  (`_SkipInitialPostView`). The WYR decline reason re-runs the reviewer gate instead,
  because reviewers who are not admins reach it. `test_panel_access_recheck.py` parses
  the tree and fails on a new panel modal with no check and no written reason. The
  dashboard twin: a write route depends on `require_guild_admin_for_write` (or
  `require_panel_access(..., fresh=True)`), which asks Discord again instead of the 60 s
  cache; read routes keep the cached gate. Changing "Roles with access"
  (`roles.admin_role_ids`) on the dashboard also needs Manage Server, as the panel node's
  engine `manage_guild_pre_check` does (2026-12-20): `routers/settings.py` calls the
  dashboard engine's `require_manage_for_access_change` (round D2a, 2026-12-22, with this
  module's `has_manage_guild`), which asks `has_manage_guild(..., fresh=True)` only when
  the set of ids changes, and refuses 403. Pinned in `test_dashboard_access_role_cap.py`.
  The three gates (`require_panel_access`, `require_guild_admin`,
  `require_guild_admin_for_write`) are the engine's `make_panel_gates` over
  `auth/panel_role.py`'s `resolve_panel_role`, with `admin_denied="Admin access required
  for this guild"` (round D2a).
- **The dashboard's settings save refuses what the panel refuses, in the panel's words**
  (2026-12-21, the engine's dashboard permission pieces). After the section checks
  (whitelists, types, list caps, the Manage Server re-ask), each changed or added role and
  channel must be one of this server's, in plain text and FAILING CLOSED
  (`_refuse_foreign_ids`, 400, each text once, through the dashboard engine's
  `permission_save` since round D2a, 2026-12-22, as are the values and what a save
  judges); then `_refuse_unusable` judges, over ONE Discord read
  (`dashboard_facts`), every changed picker setting (`SETTING_FEATURES`, the core's
  `evaluate_setting`; Panel Access judges only the roles it adds, the drops tracker only
  the channels it changes) and every switch going on (read from the manifest by the
  dashboard engine, `enforce_settings(switched=(before, after))`, against what is
  stored), with values built as the bot's `PERMISSION_VALUES` builds them. The
  Announcement Channel's Manage Threads while Auto-Delete Threads is on is the manifest
  need's `Refusal`, the panel's words and title ("Invalid Selection"; the dashboard's own
  `_ann_delete_problem` wording is retired since the dashboard round, 2026-12-21). A
  permission refusal is the engine's 422 (it was 400 until
  the dashboard round; the section checks and the foreign-id check keep their own
  statuses), with the engine's detail `{message, problems, warnings, grant_url}` (its
  message the panel's title: `refusal_message`, "Invalid Selection" when every problem is
  Panel Access's, "Cannot Enable" when every problem comes from switches going on, round
  C 2026-12-21): Panel Access refuses a managed role and @everyone, and a role the bot
  hands out fails closed when the role list or the bot's place cannot be read (a role
  tied with the bot's top role is accepted, Discord's lower-id tie-break). The board and
  guide builder (`routers/builder.py`) refuses role buttons through `judge_role_buttons`
  (`storage/settings/role_buttons.py`, 2026-12-26), the one judgement the panel asks too
  (`admin/actions/role_button_uploads.py`: for the Guide and the Info Board
  before a Publish or a Restore, against what is published; on a draft the same check only
  warns), so never add a role rule to one side only; a new upload that can hold a
  role button must carry the check (`test_role_button_uploads.py` fails otherwise); the panel's refusal carries the Grant
  permissions link exactly when the dashboard's 422 has a `grant_url`, with the same address
  (`test_role_button_upload_grant_link.py`) (the guard's assign rules for features `board` / `guide`:
  Manage Roles, @everyone, a managed role, a role at or above the bot, a dangerous role,
  failing closed when the role list cannot be read), the 422 detail with its Grant link,
  shown in the builder's side panel (`BuilderPage.tsx`, its Grant button re-sends the
  same save while the builder still holds it; a re-send refused again shows the NEW
  refusal and stops once nothing a grant fixes is left, round D1 B9; held by the engine's
  `useRefusedSave` since 2026-12-22). The Guide and the
  Info Board are judged at Publish and Restore, against what is published; a draft save only advises, and
  Grant sends the refused Publish again. Only the role
  buttons a publish ADDS to what is published are judged (round D1, B11: a text edit
  goes live although a stored button is refused today; stored content that cannot be read stops
  the step with a 503 and nothing is written), and a publish,
  restore, recall or clear of either (never a draft) closes
  the incidents of the role buttons it no longer has (B12, the engine's
  `clear_absent_target_incidents`); the incidents route leaves out a record whose role is
  on no stored button (`present_targets=present_role_targets` in `app.py`, read only).
  Pinned by `test_builder_round_d1.py`. A save that went through answers
  `permission_warnings` (the manifest's ping warning), and one that CHANGED the WYR ping
  role, whitelist role or tag role, or saved a switch off, clears those features'
  incidents through the dashboard engine's `clear_incidents_after_save` (one
  `delete_one` per feature, never failing the save; the dashboard's own
  `_clear_changed_role_incidents` and `db.clear_permission_incident` are retired). The
  panel does the same
  (owner ruling 2026-12-21, as TheHost), through the engine since 2026-12-21: the Question Ping
  Role and Whitelist Role pickers' save, Clear and Create (`feature_after_save` /
  `feature_after_clear`) and the Tag Tracker flow's role pick
  (`PanelFlow.forget_changed_setting`) close the incidents of the features the manifest names
  (`Manifest.incidents_cleared_by_setting`: a changed role, and since round D1 (owner
  ruling R2) a changed CHANNEL too, panel picker save/Clear/Create, the flows and the
  dashboard), only after a save that went through and
  only when the stored ids changed, through the guard's write ordering; the bot-owned
  `admin/actions/role_incidents.py` is retired. The dashboard reads the same manifest rule
  through the engine (`incidents_cleared_by_save`), pinned by
  `test_role_change_clears_incident.py`. `GET /guilds/{id}/permission-warnings?features=` (read gate) answers the warnings
  of the named features that are on (the engine's `add_permission_warnings_route`, round
  D2a, kept as `get_permission_warnings` on the settings router). `app.py` mounts the engine's
  `make_permission_router` (incidents, read-only through `db.permission_incidents()`, at
  most 100, with `record_grant_urls=True` so each record carries its own link) and
  `make_freshness_router` (forget-cache, refresh-guilds). The page shows a
  refusal or warnings under the section through the engine `PermissionProblem`, all of
  that state held by the engine's `usePermissionSave` and drawn by `PermissionSaveNotices`
  since 2026-12-22 (the page keeps its save, messages and layout; the notices' styles are
  the engine's `PermissionProblem.css`, `discord-theme.css` only sets
  `--eos-permission-muted`; `client.ts` hands on the engine's `freshnessRoutes.ts`) (Grant
  permissions is a `WatchedLink` that re-sends the exact refused save while the section is
  unchanged; refused again it shows the new refusal and stops when nothing a grant fixes
  is left, round D1 B9; a late warnings answer for one section never replaces another's,
  B10), each section's open incidents (reloaded after every save that went through, B8; `SECTION_FEATURES` in `AdminSettingsPage.tsx`,
  the engine's `_engine/components/permissions/PermissionIncidents.tsx` since 2026-12-21;
  a section's Grant link asks only for what its own incidents lack, and a role button's
  incident is headed with its role, "Info Board (@Members)") and every incident on the
  server overview; the
  invite links are `WatchedLink`s and `GET /guilds?prefer=` asks Discord about that server
  first (`bot_guild_ids_with`, through the engine's `bot_guild_ids_for_session`, round D2a). Pinned by `test_dashboard_permission_parity.py` (153 cases
  recorded from the code before the move; a change is an entry in
  `dashboard_permission_parity_approved.json` of an allowed kind, never a re-record; an
  entry a later round changed keeps its kind and records `round_c: {before, classes}` or
  `round_d1: {before, ruling, classes, why}` (rounds E1, E2, E3 and F2 likewise, `round_e1` /
  `round_e2` / `round_e3` / `round_f2`, each checked by its own test); a `core_wording` change must keep the
  recording's reasons, as many of each, B14),
  `test_dashboard_enable_permissions.py`, `test_dashboard_required_and_create.py` and
  `test_dashboard_permission_routes.py`.
- **A text setting's limit is declared once, and the dashboard save enforces it** (round
  G2b, 2026-12-23). `storage/settings/text_limits.py` `TEXT_LIMITS` (no discord) holds the
  most characters each free-text setting may hold (the three WYR thread name / starter
  message pairs 100 / 500, the announcement thread name format 100 and welcome message
  500, the Whitelist Role Name 100); the panel's forms take `modal_max_length` from it,
  and `dashboard/routers/settings.py` `_refuse_bad_values` refuses a longer value 400,
  naming the field by its layout label (`setting_name`: "Daily Questions > Thread Name
  Format (Polls)") and the limit. The same check refuses a value of any key whose
  `DEFAULT_CONFIG` default is a bool unless it is true or false ("... can only be switched
  on or off."). Both run on CHANGED values only, as the time zone check does (a value
  equal to the stored one and of the same type is skipped; it is never written anyway), so
  a value stored before them never blocks an unrelated save. The page's `maxLength`
  values in `sections.tsx` are pinned equal to the table, and a new panel text form whose
  setting is text fails `test_round_g2b_codex.py` until it is in the table. No recorded
  dashboard parity case changed with these checks.
- **Embed Settings' rules are declared once, and the dashboard saves the section leaf by
  leaf** (round G3a, 2026-12-23, owner ruling "the dashboard gets all of the panel's Embed
  Settings"; Color Sets followed in round G3b, below). `storage/settings/embed_rules.py` (no discord)
  holds the tiers and the builder parts (keys read from the layout's Role Tier Mapping and
  Feature Access entries), `RETIRED_EMBED_FEATURES`, the limits (500 default, 1 to 4000,
  `validate_char_limit` is the panel's form validator), `TIER_ROLE_MAX` (25), and the
  panel's words: `AUTO_ENABLED_MESSAGE`, `tier_not_configured` and `tier_still_in_use`
  (below); `plain` strips their Discord marks for the web page. The panel, the loader, `create_embed.py`,
  `embed_views` / `color_views`, `EmbedConfigActions`, the gatekeeper, `config_manager`'s
  defaults and `entitlements.py` read it (the copies are gone, pinned by
  `test_round_g3a_codex.py`). The layout claims what each entry really writes: Role Tier
  Mapping the one role-keyed map `embed.role_tier` (its tiers claim nothing, a tier picker
  rewrites the lists of every role it touches), each limit and each feature its own leaf.
  The settings PUT takes `embed` (`_SECTION_EXCLUDED_KEYS` keeps `default_color` /
  `free_color_access` out for good: since G3b they have their own route and Save, below)
  and hands it to `plan_dashboard_save`: one `$set` or
  `$unset` per stored leaf that changes (a role's tier list, a tier's limit, a feature's
  tiers; the PUT gained `$unset` for this), a map stored as something other than an object
  written whole, one audit entry per changed top-level key, refusals in the panel's words
  ("Embed Settings > Default Limit: Limit must be between 1 and 4000."; the tier gate as
  "Tier Not Configured: <the sentence>", judged against the roles AFTER the save, so a limit
  and its tier's first role can go in one save; a CLEAR is always allowed, and since round
  H1 the panel agrees, below), a role the save adds checked as one
  of the server's (failing closed), and the first tier save switching Embed creation on
  unless the same save sets the switch. The answer carries `notices` (the auto-enable
  message) that the page shows under "Saved".
- **A save naming a tier with no role is REFUSED, saying why** (owner ruling 2026-12-23,
  confirmed 2026-12-24; until then Feature Access and Color Sets saved and warned). One
  sentence for the three subjects and both surfaces, `embed_rules.tier_not_configured(tiers,
  TIER_SUBJECT_LIMIT | _FEATURE | _COLOR_SET, attempted=)`: title "Tier Not Configured",
  body "**Tier 2** has no roles assigned, so it cannot be chosen for this feature. Nothing
  was saved. Assign at least one role to Tier 2 in **Role Tier Mapping**, then choose it
  again." (several tiers named together; "be given a description limit ... then set the
  limit again" for a limit). `tier_gate_notice` (the tier limit's gate on pick, drawn by the
  gatekeeper) is the same sentence without "Nothing was saved.". Only the tiers a save ADDS
  are judged (`added_tiers_without_roles`): a tier already stored never blocks, removing
  tiers and Clear always go through. The panel judges on FRESH state
  (`embed_section_nodes.refused_tiers` / `fresh_embed_section`, `use_cache=False`, a failed
  read judges nothing): Feature Access through its picker's `value_validator`
  (`panel_configs._feature_tiers_validator`, carrying `title="Tier Not Configured"`, the
  admin engine's opt-in refusal title), Color Sets in `color_set_nodes._save_tiers` (the
  section redrawn from stored values, the reason as a private followup, nothing written or
  audited), Tier Limits by `_tier_limit_submit_check`. The dashboard: `plan_dashboard_save`
  ("Embed Settings > Feature Access > <feature>: Tier Not Configured: ...", against the
  roles after the save) and `plan_color_save` (`ColorSaveRefused(..., "tier_not_configured")`,
  against the stored roles). The runtime reading is unchanged: a feature whose stored
  tiers all hold no role still reads as open. Pinned by `test_refuse_tier_saves.py`.
  Because of that reading, Feature Access has a second refusal (owner ruling 2026-12-24,
  after the security review of f127f70): a CHANGED tier list that is not empty and holds
  no tier with a role (`embed_rules.feature_left_open`, same title, sentence
  `feature_open_refusal`), so removing the last tier that has roles from a feature that
  also holds an older empty tier cannot open it silently. Both refusals are one call,
  `feature_tiers_refusal`, asked by the picker (`embed_section_nodes.refused_feature_tiers`,
  one fresh read) and by `plan_dashboard_save`. An unchanged list is never judged, and a
  Clear (no tier) is the deliberate way to open a feature. Pinned by
  `test_refuse_feature_left_open.py`.
- **A tier still in use keeps its last role, on the dashboard and the panel** (owner ruling
  2026-12-24, "last-role removal in"): a save that takes a tier from holding roles to none is refused
  `tier_still_in_use` ("Tier Still In Use: **Tier 2** cannot lose its last role while it
  is still used by: its description limit, Feature Access > Images, the color set "Sunset".
  Nothing was saved. Remove those first, or leave a role on Tier 2.") while its limit, a
  Feature Access entry or a color set uses it AFTER the same save (checked after the limits
  and features are planned, so one save may remove a limit or a feature use and the last
  role together; a color set's use is stored by its own Save Color Sets, so that must be
  saved first). The
  settings route reads the color sets' tier assignments (`_tier_color_sets`, through
  `color_store.tier_color_set_names` over `db.color_sets()` / `color_set_assignments()`)
  only when `tiers_emptied_by` names a tier, and refuses in plain words when they cannot be
  read (`tier_uses_unreadable`, failing closed). A tier already empty is never judged. On
  the PANEL the five Role Tier Mapping pickers carry the admin engine's `clear_check`
  (`embed_section_nodes.tier_clear_check`): their Clear is refused with the same sentence
  (`embed_rules.tier_clear_refusal`, which reads the uses through `tier_uses_in`, as the
  dashboard's planner does) while the tier holds a role NOW and something uses it, judged
  on the config read with `use_cache=False` and the color sets through
  `color_set_actions.tier_color_set_names` (a module function: `ColorSetActions`' methods
  are pinned to the round G3b2 recording; it answers None on a failed read, where the
  class's reads answer empty). A read that fails REFUSES the Clear ("Could Not Check",
  `tier_uses_unchecked`, a failure notice), unlike the pickers' save checks, which judge
  nothing on a failed read: a Clear let through blind could leave a feature limited to a
  tier nobody holds, which reads as open. A picker save cannot empty a tier
  (`min_values=1`); `EmbedConfigActions.set_role_tiers` / `remove_role_tier` could, and
  nothing calls them. Pinned by `test_refuse_tier_clear_panel.py`. The GET resolves the
  switch as `from_dict` does (`resolve_embed`: never set means on while a tier holds a
  role). The bot has no embed cache of its own: `EmbedConfigLoader` reads the config on
  each use, which the guild config watcher refreshes. No lock (as on the panel): the page
  draws everything while Embed creation is off. The tier renderers are keyed `tier_1` ...
  `tier_5` for BOTH groups (`LayoutForm`'s flat map), so `tierEntry` draws Role Tier
  Mapping's picker for an entry without parts and Description Limits' box for one with.
  The page's tiers come from the layout (`embedTiers`). No recorded dashboard parity case
  changed.
- **A tier's stored description limit can always be cleared, and the per-role limits are
  gone** (round H1, 2026-12-23, owner rulings). The rule is `embed_rules.tier_limit_opens`
  (open while the tier holds a role or a limit is stored for it) and `tier_limit_refusal`
  (a clear always goes through; a value only while the tier holds a role, "Tier Not
  Configured"), asked by the panel and by `plan_dashboard_save`. On the panel the Tier N
  Limit nodes' `pre_check` is `_tier_limit_gate` (the setup gate's cached roles answer, then
  the stored limit) and their `submit_check` (the admin engine's opt-in form submit gate,
  round H1) is `_tier_limit_submit_check`, which judges the stored document read with
  `use_cache=False`, so a form left open while the tier lost its last role is refused; a
  failed read judges nothing (the setup gates fail open too). Pinned by
  `test_round_h1_codex.py`. The per-role map `embed.description_limits.limits` is read by
  nothing and written by no default (`config_manager`, `resolve_embed`,
  `EmbedConfigActions._DL_DEFAULT`; its dead writers `set_description_limit` /
  `remove_limit` are deleted): a member's limit is the highest limit of their tiers, else
  the default. Stored copies ride along through `from_dict` until migration m23 unsets
  them (after the deploy; `--apply` saves a rollback record first, `--rollback <record>`
  restores). The dashboard's save still refuses a CHANGED value under that key (the
  generic unknown-key rule of `plan_dashboard_save`), and accepts it sent back unchanged.
  "What can I use" names each embed feature by the layout's Feature Access label
  (`embed_rules.feature_label`); its member-worded `FEATURE_LABELS` list is gone.
- **Color Sets' rules and words are declared once** (round G3b step 1, 2026-12-23; the
  dashboard half is steps 4 and 5 below, with a draft and a Save button there, owner ruling
  2026-12-23).
  `storage/settings/color_rules.py` (no discord, no database seam) holds the limits
  (`MAX_COLORS_PER_SET` 25, pinned equal to the builder's `MAX_SELECT_OPTIONS`; at least
  one color; name 50, colors text 500, default color text 50, the panel forms' limits),
  `DEFAULT_TIER_PRESETS` / `seed_presets` / `normalize_colors`, every refusal, notice and
  confirmation the section shows (`(title, body)` pairs or small format functions), and
  pure planners raising `ColorRefused` (`title`, `body`, `code`): `read_default_color`,
  `read_colors`, `check_new_set_size`, `check_name_free`, `plan_create`, `plan_add` /
  `plan_add_colors`, `pick_removal`, `plan_remove`, `plan_tier_change` /
  `plan_role_change` (only what the picker showed is removed), `missing_targets`. Each
  step stands alone so a panel action calls them in its old order (the name is read only
  once the colors pass) and a batched save can call the composites; the panel routes on
  `code` (Already Present is a plain notice, the rest keep Try Again). `color_set_nodes`,
  `color_views` and `color_set_actions` read it, with no change in behaviour or wording;
  discord components and database calls stay where they were.
  Pinned by `test_round_g3b1_codex.py` (the old literals copied in and compared, the
  planners, panel flows whose whole bodies are checked).
  **A new set's name holds at least `SET_NAME_MIN` (2) characters once trimmed** (owner
  ruling 2026-12-23): `check_name_length` ("Name Too Short", code `name_too_short`) is judged
  FIRST on create, before the colors are read, by `plan_create` and by the panel's
  `_submit_create` (Try Again keeps what was typed); the create form's name box has
  `min_length=SET_NAME_MIN` (Discord counts spaces, so the trimmed check is the rule). Create
  only: saved sets keep their names (there is no rename).
  **One store for both processes** (step 2): `storage/settings/color_store.py` makes every read
  and write of the two collections on RAW async collections (the bot passes
  `get_collection_manager(key).collection`, the dashboard `dashboard/db.py`
  `color_sets()` / `color_set_assignments()`), doing what the collection manager did call for
  call (`with_retry` 3 / 2, the `created_at` / `updated_at` stamps, its success rules) and
  raising on failure; `ColorSetActions` is a thin delegate that keeps every name, signature
  and failure value. The manager's cache drop after a write is not repeated: nothing reads
  these collections through the cache (pinned). `claim_seed_and_seed` is the dashboard's
  starter palettes: one conditional write claims `color_tiers_seeded` (with `updated_at`), only
  its winner seeds, a server holding a set is only marked. The panel keeps `ensure_seeded`
  (flag through the config cache, seed, mark through `GuildConfigManager`); the unique
  `(guild_id, name)` index stops a second copy when both seed at once. Pinned by
  `test_round_g3b2_codex.py`, whose call log `round_g3b2_color_store_parity.json` was recorded
  once from commit ba34683's `ColorSetActions` and is never re-recorded.
  **The dashboard's save planner** (step 3): `plan_color_save(stored, sent, live_role_ids=)`
  judges the whole draft before any write (shape, then the setup gate, the default color, Free
  colors, then each set in draft order) with the step 1 planners and answers a
  `ColorSavePlan` (config `$set`s, set deletes before inserts, color updates with the colors as
  read, assignment changes, `added_roles` for the route's role check, the panel's audit
  entries, notices, `seed`, `confirmations` in the panel's words); the first refusal raises
  `ColorSaveRefused(set_key, title, body, code)`. A set's role pick holds at most
  `SET_ROLE_PICK_MAX` (25, the panel's picker) unless the list was already longer. Pinned by
  `test_round_g3b3_codex.py`.
  **The dashboard's routes** (step 4, `dashboard/routers/color_sets.py`, mounted in `app.py`;
  never `db_manager`, only `db.color_sets()` / `color_set_assignments()` / `guild_config()`).
  The settings GET carries `color_sets` BESIDE `config` (never in `config.embed`; null when it
  could not be read, the rest still loads; never seeds): the panel's view of the same data
  (sets by name, each set's tiers of the five and its roles still on the server, `missing` by
  `missing_targets`; an unreadable role list calls only a non-digit id missing), plus
  `limits` and the panel's `words`. `PUT .../settings/color-sets` (fresh write gate) reads the
  state fresh, plans, refuses 400 `{set, title, body, code}` in the panel's words (marks
  stripped), checks every role a set gains as one of the server's per set (failing closed),
  answers 409 `{confirmations}` and writes nothing unless the body says `confirmed: true`, then
  writes in order: config `$set`, deletes (assignments first), inserts (a `DuplicateKeyError` is
  Name Already Used), colors by compare-and-set (`color_store.update_color_set_colors_if`, the
  filter holds the colors as read; a miss is Colors Changed, and the save stops there),
  assignment deletes then upserts, then `claim_seed_and_seed` when the first default color was
  set (a failed seed is logged, never fails the save). Audit: one entry per write that
  happened, section `embed_settings`, key `color_tiers` (the panel's own), source "dashboard".
  A write failing midway answers 503 `{message, applied, color_sets}` (`applied`: "config" and
  each set key whose delete, insert or color change landed; assignment changes are re-applied
  by the page over the fresh state); a race found during the writes answers the 400 with
  `applied` and `color_sets` too. `POST .../color-sets/seed` hands out the palettes once.
  Pinned by `test_round_g3b4_codex.py`.
  **The page** (step 5): Color Sets is on both sides of the layout (its parts named "Default
  color" / "Free colors" as the panel's dropdown names them). `colorSetsDraft.ts` (no React)
  holds the draft, `buildSave` (only what changed; a set's tiers or roles only when they
  changed, with what was shown) and `rebaseDraft` (a 400 race or a 503 carried over the fresh
  state); `ColorSetsEditor.tsx` holds `useColorSets` and the drawing. The renderers draw it in
  the panel's order: `embed.default_color` (the setup text while unset), then
  `embed.free_color_access`, whose trailing pieces are the sets, Create a set and **Save
  Color Sets** (the group had no intro until round J1; since then its intro is the layout's
  description, "Manage per-guild color palettes."). One confirm dialog (the engine `ConfirmDialog`)
  lists the server's texts and resends with `confirmed`; a refusal is drawn on its set's
  card. The page's unsaved guard and the rail's "Unsaved" badge count the draft
  (`entryDirty`), and `entrySaves` leaves `COLOR_SET_PATHS` out, so the Embed Settings save
  never carries them. Pinned by `test_round_g3b5_codex.py` (the draft functions run under
  node against the real route).
- **Render bespoke flows through `cog._rebind_session_view(ctx.session, layout)`.** A freshly
  built `LayoutView` otherwise loses the panel's author lock and runs on its own 300s timeout
  instead of the session's shared idle timer. (The vendored `info_action` does not do this -
  do not take it as the example.)
- **An action can draw on its menu's page instead of a screen of its own** (2026-12-17). On
  an `inline_pickers` menu, an `action` child with `inline_action=True` is handed
  `ctx.inline_host(items, owner, opening)` and gets back the menu page with its items under
  the category dropdown, where a value picker would be. The Suggestions page's Update
  Status, Export and View Status do this (`_Section` in the codex-only engine master
  `bot_specific/codex/suggestions/suggestion_nodes.py`): the reference for the next one.
  `owner` must be the SAME object on every call (store the bound method once; a bound
  method is a new object on each attribute access), because the page recognises the open
  section by identity and otherwise redraws the page without it. A modal submit from a
  button on that page is answered with a plain `defer()` (a deferred update of the page),
  then `edit_original_response`, then followups. Without a host (`ctx.inline_host` is None)
  the handler must still draw a screen of its own.
- **Embed Settings is one message, and its leaves are not in the tree** (2026-12-18). Its four
  entries are `inline_action` sections (`admin/actions/embed_section_nodes.py` `MenuSection`
  for Role Tier Mapping, Description Limits and Feature Access; `color_set_nodes.py` for
  Color Sets, key still `color_tiers`). `MenuSection` draws an existing child menu's leaves
  through the engine's own `_show_select` and `_handle_inline_modal`, so never re-implement
  a picker there. The tier, limit and feature leaves are NOT under `MAIN_PANEL.children`:
  code that walks the tree must follow `section_menu(node)`. The page opts into the engine's
  `PanelNode.section_layout` (buttons under the dropdown, the open section in its own block).
- **The order and the names of every panel entry come from the settings layout**
  (round G1a, 2026-12-23, owner rulings: the panel and the dashboard list the same
  settings in the same order with the panel's names, declared once).
  `storage/settings/layout.py` (`LAYOUT`, the storage engine's opt-in `storage.layout`;
  no discord, so the dashboard can import it) declares the top level in the owner's order
  (Panel Access Roles, Holiday Artwork; "Feature Configurations": New Members, Guide, Info
  Board, Announcements, Updates & Drops, Suggestions, Trackers, Daily Questions, Embed
  Settings; "Danger Zone": Delete Server Data), each feature's entries in the panel's
  order, every label and the config paths each entry stores, with `sides` saying which
  surface has it today. Node constructors read their label from it (`label("feature/item")`,
  `NODE_LABEL = label(...)`, `embed_views.TIER_LABELS` / `FEATURE_OPTIONS`), never a
  literal; `panel_configs.py` ends with `LAYOUT_PROBLEMS = apply_layout(MAIN_PANEL,
  LAYOUT)` (the admin engine's `layout.py`), which orders every menu in place (the Embed
  Settings sections' leaves through `section_menu`), sets each top-level
  `category_group` and draws the dividers; no node sets `category_group` by hand any
  more. A mismatch is logged, never raised. To add or move an entry, change the layout
  and the node together: `test_settings_layout.py` fails on a node the layout lacks, a
  layout entry with no node, a label or an order that differs, a stored setting nobody
  claims (or listed in `UNCLAIMED` with its reason) and a node's `permission_setting` /
  `permission_switch` declared somewhere else. The Suggestions page's three actions are
  built by the codex-only engine master, so their labels stay literals there and the
  test pins them to the layout. **The dashboard draws the same layout** (round G1b,
  2026-12-23): `GET /guilds/{id}/settings` carries `layout` (`settings_layout()`, the
  dashboard engine's `layout_payload(LAYOUT, MANIFEST)`: the dashboard side, each value
  with the manifest lock covering it), `AdminSettingsPage.tsx` draws the rail with the
  engine's `LayoutRail` and each entry with `LayoutForm` (`hides`), and
  `components/settings/sections.tsx` is `settingsRenderers(ctx)`: one renderer per
  layout entry, keyed by item key (or a switch's or a group's own value's path, or a
  feature's or group's key for an intro), drawing the layout's `t.label`, never a name of
  its own. Master switches read "Enabled". Saves are path-scoped (each entry sends only
  the values it draws, one Save per config section, `entrySaves`; no VALUE is saved by
  two entries, but since round G2 one SECTION is: Holiday Artwork and the Suggestions
  Admin Channel both save into `server`, each sending only its own key), and the engine's
  Grant re-send is handed the draft keyed by the REFUSED patch's own keys (`saveDraft` =
  `refusedDraft(draft, refusedShape)` from `components/settings/refusedDraft.ts`, set
  when `save.refuse` takes a refusal; a union per entry would never equal a one-value
  patch, so Grant permissions would never re-send). A missing or unknown `?s=` opens the
  layout's first entry, Panel Access Roles (round G2). `?s=` takes the layout's feature keys (`wyr_settings`,
  `updates_drops`, `guide_settings`, `board_settings`, ...), as do `SECTION_FEATURES`,
  `ContextColumn`, `AdminOverview`'s links and the overview strip
  (`services/overview.py` builds its rows from `LAYOUT.features("dashboard")`). **Every
  setting is on both sides since round G2** (owner ruling 2026-12-23): the panel got the
  poll and open-ended WYR thread texts (`_wyr_thread_text_node`, one factory for the three
  question types and their 100 / 500 limits, getters and setters in `wyr_actions.py`), the
  Whitelist Role Name (a text form, empty or Clear stores "", locked and hidden with New
  Members, round E2's rules unchanged) and the Suggestions Admin Channel
  (`admin/actions/admin_channel_actions.py`; Clear stores None through `set_channel`,
  never the engine's `channel_leaf` clear, which pops the key that `suggest.py` reads
  directly); the dashboard got Holiday Artwork (`server.holiday_art_enabled`, on when
  never set). The Admin Channel carries the staff copy's manifest need (View Channel, Send
  Messages, Embed Links, on the Suggestions feature), in `SETTING_FEATURES` too, so both
  sides refuse the same channels in the same words. Panel only: the actions and status
  screens (`test_the_one_sided_entries_are_the_known_ones` lists them; Embed Settings is on
  both since round G3a, its Color Sets since round G3b, above). Pinned by `test_round_g2_codex.py`; panel parity class (n), `round_g2`
  markers unwound first by `unwind_round_g2`; dashboard kind `staff_copy_need`. Delete
  Server Data is a Danger Zone entry that explains the action and points to the panel (no
  delete route). A new dashboard field is a layout entry plus a renderer:
  `test_settings_layout.py` fails on an entry without a renderer, a renderer without an
  entry, a literal `label="..."` in a renderer, and a dashboard order that differs from
  the panel's.
- **The feature is called "Daily Questions"** (round J8, 2026-12-26, owner ruling); one post is
  "the daily question", and "Would You Rather" / "WYR" names only one of its question types.
  The name is `DAILY_QUESTIONS` in `storage/settings/layout.py`; pages that get no layout read
  `dashboard/frontend/src/components/dailyQuestions.ts` (pinned equal). The commands are
  `/question` and the owner's `/questionbank`. Identifiers keep `wyr` (config keys, collections,
  custom ids, layout / audit / usage keys, file and class names), and usage days counted before
  the rename stay stored under the old command names (`featureLabels.ts` words them).
  `test_settings_layout.py` fails on a text that calls the feature by its old name.
- **Every description comes from the settings layout too** (round J1, 2026-12-24, owner
  ruling 2026-12-23: the same descriptions on the panel and the dashboard, declared once).
  Each layout entry carries `description` (what it is or does, the one text both sides
  show; the panel's wording, the dashboard's only where the panel had none), and
  `panel_extra` / `dashboard_extra` (ONLY how to operate that one surface: the panel's
  upload instructions and "Each field autosaves independently.", the drops tracker's
  "Leave one blank to skip it."; never a second description). Panel nodes read
  `describe("feature/item")` (description, then the panel extra, a blank line between),
  never a literal: `panel_configs.py` (as `_describe`), the bot-owned `*_nodes.py`, the
  Panel Access factory's `admin_description`, and the bespoke screens of `drops_views.py`
  and `tracker_views.py` (their hidden-state texts stay their own). `apply_layout` reports
  a node whose description differs. The dashboard draws the payload's `description` and
  `extra`: `sections.tsx` through `described(t)` / `describedText(t)` (the switches and the
  time zone picker take only a string) and `intro(t)` for every described group;
  `AdminSettingsPage.tsx` draws the feature's under its name (`ENTRY_BLURBS` is gone) and
  the rail searches every description (`searchDescriptions`; `SEARCH_WORDS` keeps only the
  words that are in no text). Still written in `sections.tsx`, by design: state texts (a
  tier limit with or without roles, the server tag readout, pending and error notes), the
  switches' and the parts' notes (the layout has no slot for either), the builder links
  and the Danger Zone's explanation. One stop: the
  Feature Access leaves (shared sentence plus the panel's own is 101 characters, over the
  100 the section menu's validation allows) keep each side's own text. Clearing the Question
  Channel clears only the channel on both sides (owner ruling 2026-12-29; the panel's Clear
  also switched Daily Questions off until then), so it has the shared text. The Suggestions
  page's three actions (codex-only engine master) keep literals equal to the layout's, pinned by the test.
  `test_settings_layout.py` fails on a panel description that is not the layout's (or not
  in `PANEL_OWN_DESCRIPTIONS`), a literal description in a renderer of a described entry
  (every literal left is in `DASHBOARD_OWN_DESCRIPTIONS`), a described group without an
  intro and a both-sided entry without a shared description that is not in
  `NO_SHARED_DESCRIPTION`.
- **Every list of choices comes from the settings layout too** (round J2, 2026-12-25, same
  owner ruling; the words ruled 2026-12-25: neutral, the same on both sides). An entry both
  sides offer as a choice declares `options` in `storage/settings/layout.py` (`Option(value,
  label, description, default)`, values in their stored type; `multiple=True` for Question
  Types). Panel nodes take `_options("feature/item")` (`admin.layout.panel_options`), the
  dashboard's renderers `textOptions(t.options)` / `numberOptions(t.options)`, and any other
  text naming a stored value `option_labels("feature/item")` (`wyr_bank.FORMAT_LABELS`, the
  status views' archive, question source and, since round J4, Question Category lines).
  `default=True` only where the panel has always marked the default (Question
  Types, Where Questions Come From, Suggestions Per Member): the engine finds a default by
  the " (Default)" the helper adds, and the summary line and the configured count follow it.
  Never write a list in a node, a renderer or `options.ts`. On/off settings declare none:
  the panel's choice reads "Enabled" / "Disabled" (Holiday Artwork too), the dashboard draws
  a checkbox. The dashboard shows an option's description under the select, or under its
  checkbox. `components/overview/format.ts` still writes the three question type names (its
  pages get no layout), pinned to the layout by `test_settings_layout.py`, which also fails
  on a literal list; `test_round_j2_codex.py` pins the panel against a recording from
  before the round and draws the real renderers.
- **The Change History page is named from the settings layout, when it is read** (round J3,
  2026-12-25, same owner ruling). Audit entries are stored as they always were: the panel as
  (menu key, node key), a flow under its `audit_section`, the dashboard as (config section,
  dotted path), Color Sets as (`embed_settings`, `color_tiers`) from both. The
  dashboard builders store the panel upload's own pair since 2026-12-29
  (owner ruling; `HISTORY_PAIRS` in `routers/builder.py`), never the content
  (`test_builder_change_history.py`). The Guide, the greeting and
  the board store one entry per publishing step under their pair, from the panel and
  the dashboard alike, in the engine's words ("Draft saved", "Published",
  "Recalled", "Restored", "Cleared"), and the board one per message step that worked
  (`board_message_update` / `board_message_remove`; the history page words them in `ACTION_WORDS`). No migration, and
  do not change a writer to "fix" a name. `dashboard/routers/audit_log.py` names each entry
  through the dashboard engine's `ChangeHistory(LAYOUT, sections={"discord": ...})`:
  `feature`, `feature_label`, `setting_label` beside the stored `section` and `key`;
  `?feature=<layout feature key>` (it replaced `?section=`, no alias) finds both sides'
  changes; the list answers `features` (the filter's options) and the summary `by_feature`.
  What the layout does not know is shown and counted under its stored names. An entry in
  `layout.py` carries `history=((section, key),)` ONLY where its pair cannot be derived: the
  two WYR flows that audit under "wyr", the five Tier N Limit nodes (their node key is
  `tier_N_limit`, their place `tier_N`) and the two embed maps a dashboard save records as
  one change. `test_round_j3_codex.py` walks the panel tree, the flows and every key the
  settings save accepts, and fails on a pair that does not resolve to its entry and on a
  writer of the history it does not list. The panel stores role and channel ids as integers
  in an entry's old and new values, so the route hands ids out through the engine's
  `json_safe`; any new route answering stored values must too.
- **A status readout names a setting by the settings layout, and a switch reads Enabled or
  Disabled** (round J4, 2026-12-25, same owner ruling). Panel View Status bodies, bespoke
  screens and summary lines read `label("feature/item")` or, for a value stored inside an
  entry, `part_label(path, "section.key")` (`storage/settings/layout.py`), a picked value
  through `option_labels(path)`; the manifest's lock lines read their feature's label. On the
  dashboard `ContextColumn.tsx` reads the payload (`settingName(path)`, `itemName(key)`,
  `choice` / `numberChoice`) and `components/settings/stateWords.ts` holds the two words; the
  overview gets no layout payload, so `build_features` answers labels in its details and
  `AdminOverview.tsx` takes a feature's name from the strip it was sent (`featureLabel`). The
  strip's words are passed to the engine's `FeatureStrip` (`stateWords`). "On" / "Off" and
  "Yes" / "No" stay only for facts that are no switch (`NOT_A_SWITCH_STATE` in
  `test_settings_layout.py`, and what a member may do on the member overview). Written out,
  because the layout is out of reach, and pinned by that test: "Suggestion Channel" in the
  engine's codex-only suggestion view, and "Whitelisted Members" (a panel-only entry) in the
  context column. "Greeting Messages" and "Whitelist" are computed states with no entry.
  Counts say what they count: the drops tracker counts every message in the tracked channels,
  `suggestions.pending` is a short list and `pending_total` the count, and the strip judges
  Updates & Drops by its Drops Channel. The Updates & Drops switch sits on the Drops Channel's
  screen, so its press passes `_after_write(..., key="updates_drops")`; a bespoke screen that
  holds another entry's switch must do the same (`test_round_j3_codex.py` presses each).
- **A screen, form or page that edits one layout entry is titled with that entry's name**
  (round J5, 2026-12-25, owner rulings). A header is `f"## {label(...)}"`; a form's title is the
  engine's "Set <label>" (leave `modal_title` out) or the label itself, and its box's label the
  entry's or the part's. An instruction names a button as it is drawn: the engine draws
  "Upload <label>", so `layout.py` builds the upload texts from the same constant as the label.
  The dashboard's page is `PAGE_TITLE`, equal to `PANEL_TITLE`; the builders' names
  (`components/builder/builderNames.ts`) and the usage features' (`featureLabels.ts`) are
  written out, since those pages get no layout, and pinned by `test_settings_layout.py`, as
  are the builders' Docs pages (`markdownfiles/`, drawn inside the builder page: include them
  in any name sweep).
  A feature with no switch of its own (Suggestions, Guide, Info Board, Announcements, Panel Access
  Roles) is never Enabled or Disabled: it reads "Set up" or "Needs setup", by one rule in
  `railBadge` (`AdminSettingsPage.tsx`) and `build_features` (`NO_SWITCH_FEATURES`, the
  engine strip's `state_word`), which one test drives over the same servers; change both
  together. The Info Board is set up when built and posted, the Guide when one is published, the others when their channel or a
  role is set. Trackers and Holiday Artwork have no feature switch either but keep Enabled /
  Disabled: their parts are switches. A tracker's part is stored in the change history as the
  dashboard stores it (`audit_section` "tag_tracker" / "boost", `key="tag_tracker.role_id"`);
  entries stored under ("trackers", "tag_tracker") before still resolve.
- **Whether the daily question has anything to post is one rule, and it is the daily post's own
  query** (rounds J6a and J6c, 2026-12-25): `storage/settings/wyr_rules.py`, no discord and no
  database. `question_query` (category, scope, format and usage clauses) is what `WYR.py`
  selects by; `daily_query(gid, wyr, allow_nsfw=)` is every question the post could pick now.
  Questions already posted count, since the post starts over with the least used.
  `read_daily_bank(count, gid, wyr, allow_nsfw=)` counts by it and says why there is none
  (`DailyBank.blocked_by`: empty, type, category, channel). Change selection there and nowhere
  else. The overview strip says the reason (`NOTHING_TO_POST`), the settings rail reads the
  overview's answer (`wyr.bank.nothing_to_post`; `railBadge` claims nothing while that is
  unknown), and the panel's WYR View Status warns by it (`_NOTHING_TO_POST` in `wyr_views.py`)
  through `WYRBank.count_banks`, which RAISES on a failed read: the bank's other counts answer 0
  then, which would read as empty. A new reason needs its line in both maps. Whether the WYR
  Channel is age-restricted both ask Discord (round J6d): the panel through the bot, the dashboard
  through the engine's `discord_cache.channel_is_age_restricted` (up to a minute old), waiting at
  most `_DISCORD_WAIT`. Only when Discord does not say does the dashboard use the flag the bot
  stored in `ServerData.Channels` (written when a channel of that server changes, so it can be
  old), and None (not known) counts a question postable either way. A test that reaches
  `_wyr_bank` with a category other than SFW must fake the engine cache (`_discord_says` in
  `test_round_j6a_codex.py`). The overview's question tile draws `available`,
  `used_here` and `left`, counted by the same query. The settings page reads the overview only
  through `useServerOverview`, where the latest read wins. Pinned over the same servers, the
  real daily post included, by `test_round_j6a_codex.py`.
- **The name beside a number or fact more than one surface shows is a readout of the settings
  layout** (round J6b, 2026-12-25, owner ruling: the panel's words). `Feature.readouts` in
  `storage/settings/layout.py`, always on the FEATURE (a panel-only item's readouts never reach
  the dashboard) with keys distinct within it. Panel views ask `readout("suggestions", "total")`,
  `ContextColumn.tsx` `readout("total")` (the engine's `readoutLabel` over the payload), and the
  server overview, which gets no layout, draws `overview.labels` (`overview_labels()` in
  `services/overview.py`, `OverviewLabels` in `types.ts`). The engine's codex-only suggestion
  view keeps "Total Suggestions" and "Pending" written out, pinned by `test_settings_layout.py`,
  which fails on a readout's name written in any bot-owned file, a key nothing declares and a
  declared one nothing reads. Give two numbers one name only when they are the same number: the
  panel's "N not being posted" and the page's "Cannot be posted" are not, nor are "Active
  entries" and "Whitelisted Members".
- **Modal submits: respond with `modal_interaction.response.edit_message(...)`.** UPDATE_MESSAGE
  is legal because every panel modal opens from a component on message 2. Do **not** copy
  `_handle_inline_modal`'s pattern of deferring the modal interaction and then calling
  `edit_original_response` on the component interaction whose response was already consumed by
  `send_modal` - the engine wraps that call in `try/except HTTPException`, which suggests it does
  not reliably land.
- **One response per interaction.** To both refresh a screen and explain something, spend the
  response on the re-render and deliver the explanation as a `followup`.
- `PanelFlow` (`from admin.flow import PanelFlow`; engine-owned and VENDORED since
  2026-12-21, it was the bot-owned `admin/actions/panel_flow.py`) exists so you do not
  re-derive the six points above. Subclass it for any new bespoke action flow; change it in
  the engine master.

### Storage / config

- **Stored IDs are STRINGS, everywhere.** Migrations m4-m10 ran 2026-07-21; every `guild_id` /
  `user_id` / snowflake in every collection is a string today (verified against production).
  Querying with an `int` matches nothing, silently. In *memory*, `from_dict` coerces the role
  lists back to `int` for comparisons against discord.py's int ids - storage is string, memory is
  whatever the consumer needs.
- **`from_dict` is NOT a fixed-key whitelist.** Every section runs through
  `_merge_unknown_keys`, which preserves stored subkeys the dataclass does not model, so
  load -> save is lossless and a new subkey needs no whitelisting to survive. The corollary is
  the one that bites: a field you *delete from the code* still round-trips from storage until a
  migration `$unset`s it.
- **`save_config` diffs against `_loaded_snapshot` and writes just the changed leaves**, so
  always mutate a config you got from `get_config` / `manager.get_config`. Without a snapshot
  (a hand-constructed `GuildConfig`, or a document that appeared after the load) it writes
  only the leaves that differ from the DEFAULTS and unsets nothing (2026-12-22; it used to be
  a full write of every top-level section, which put defaults over every stored value the
  caller never touched and dropped unmodelled keys), so a change back TO a default is not
  written on that path. A config `get_config` built after a FAILED database read carries
  `_load_failed` and `save_config` refuses it (returns False, writes nothing): those are
  defaults, not the server's settings. Pinned by `test_config_save_fallback.py`.
- **Short-lived state lives in Mongo, never in a process dict** (owner decision; no Redis). A
  restart must not hand anyone a fresh allowance or forget a promise. Stored since 2026-12-04:
  `Daily.WYR_Schedule` (each guild's settled WYR day, by the guild's LOCAL date),
  `ServerData.DmRateLimits` (new-account DM limit per guild+user), `Settings.EmbedEditRights`
  (the one-hour `/embed edit` right), `Settings.EmbedDrafts` (a member's unfinished embed in
  the builder, 24 h after the last change), `Settings.PendingGuildWipes` (the 24 h
  departed-server wipe, re-armed at startup by `restore_pending_cleanups`).
- **A TTL index only works on a BSON date.** An int Unix-seconds field never expires, silently.
  Keep the int field if the code compares it, add a `datetime` (`expire_at` /
  `recorded_at`) for the TTL, and still filter on expiry in every read (TTL deletion lags).
  `PendingGuildWipes` has **no** TTL on purpose: an expiring wipe promise would keep a departed
  server's data forever. `test_ttl_collections.py` pins all of this.
- **Decide inside the write, not from a read before it.** Two clicks or joins interleave at every
  `await`. WYR votes use `find_one_and_update` with the BEFORE image, the leaderboard and drops
  totals use `$inc` upserts, the DM limit and suggestion toggle use conditional filters. Back every
  upsert with a unique index and retry once on `DuplicateKeyError`. Each WYR vote carries
  `counted_option` (what the question's tally holds for it; `""` = not counted, missing = an
  old vote counted under its option). The tally only moves by a recorded `count_move`
  `{id, from, to}` on the vote, written before the `$inc`; the `$inc` also sets
  `vote_moves.<id>` on the question and only matches while that id is absent, so a move lands
  at most once and anyone (the next click, `repair_vote_counts` daily) can finish it. There is
  no undo step. A move id is never forgotten while a vote points at it, and then only in two
  daily steps (`forget_at`, then removal). m18's recount also resets these notes. Removals capture each vote with `find_one_and_delete` and take back
  `counted_option`, never `option`; a captured in-flight move is voided on the question
  (lands never) or, if its id is already there, its `to` is taken back. The new-account DM limit
  gets `DM_LIMIT_TIMEOUT_SECONDS` and fails closed: the kick never waits on the database. The drops tracker has no lock
  and needs none; do not add a global one back. Concurrency tests run on
  `TestsAndMigrations/TheCodex/tests/mongo_fake.py` (`AtomicCollection`).
- **The departed-server wipe checks Discord last.** Only `NotFound`/`Forbidden` from
  `fetch_guild` counts as gone; any other error keeps the data and retries hourly.
- **Data is never deleted from a server the bot is in**, except by the one delete pass already
  running when it was added back (seconds long), and the two owner-approved clean-ups of
  members who LEFT the server (their snapshot row after 184 days, their gamertags after 30;
  both under Privacy below). That rule outranks finishing a wipe.
  `mark_started` is update-only and stamps only a record that is due or already started, so a
  rejoin that removed the record (`remove_unstarted`) stops the wipe with nothing deleted, in
  any process. A stamp that misses re-reads the record: gone means kept, on file means this
  clock is behind `due_at`, so the timer waits for it (`WIPE_NOT_DUE`), never ends. A pass runs
  as its own task (`_wipe_pass`); the FIRST pass is registered before the stamp and reads the
  guild cache after it with no await before deleting, so a rejoin in that gap deletes nothing.
  The join waits for that pass only (`wait_for_running_wipe`), never for retries. Before every
  later pass `_finish_wipe` asks `_guild_membership` (cache, then Discord): back in the server
  means drop the record, one ERROR naming the failed step, keep the rest, and set the server up
  (a rejoin inside READY fires no `on_guild_join`). Retries go 3 x 60 s then hourly. At startup a
  started record is finished only if the bot is gone; if it is back, the record is dropped and
  the server set up (`_resume_started_wipe`). `schedule` replaces a record that is overdue or
  older than the last join, so every removal gets a full 24 h. No cross-process wipe lease is
  needed (checked 2026-12-05 in `docker/codex.sh`): the deploy script stops the old container before starting
  the new one, so two bot processes never overlap.
- **Removals the bot never saw, and leftovers, get a 48 h wipe record** (owner decisions
  2026-12-09). `reconcile_departed_guilds` (joining.py; `reconcile_forever` runs it once the
  gateway is ready AND `bot._init_done`, after the restore, then every 6 h) takes the distinct
  `guild_id`s of `settings_guild_config`, `guild_directory` (left rows included) and
  `usage_daily` (`RECONCILE_SOURCES`, all indexed), and gives each server the bot is not in
  (`bot.guilds`, unavailable servers counted as in) and with no `PendingGuildWipes` record a
  record due `RECONCILED_WIPE_GRACE_SECONDS` (48 h) from detection, plus a timer. Never an
  immediate delete; the wipe itself is the usual `_run_due_wipe` (record, cache, then Discord).
  A bot reporting no servers judges nothing gone; at most `RECONCILE_MAX_NEW_PER_RUN` (100) new
  records per run; an existing record (a live removal's 24 h) is never moved. Every stored id
  goes through `stored_guild_id` (ASCII digits, no zero/negative/padding/leading zero) before
  any filter, in the restore and in `_cleanup_guild_data` too. Kept on a wipe, by design:
  `settings_audit_log` (its 365-day TTL) and `settings_user_privacy`, including its per-server
  `guilds.<id>` choices (a member's opt-out, deleting it would opt them back in on a re-invite).
  Pinned by `test_departed_server_reconcile.py`.
- **Only the production application records, re-arms or wipes** (addendum 2026-12-09). "The
  bot left" comes from the guild cache and `fetch_guild`, which answer for whichever
  application is logged in; a development bot pointed at the production database is in none
  of its servers, so it would give every community a record and wipe it 48 h later, and its
  restore would re-arm every stored record. `storage/settings/production_app.py` holds
  `PRODUCTION_APPLICATION_ID` (a CONSTANT, the `client_id` of the README invite, never env)
  and `owns_stored_data(bot)` (True only when `bot.application_id` equals it; None anywhere
  refuses; one warning per process). Gated in `joining.py`: `reconcile_departed_guilds`,
  `restore_pending_cleanups`, `_run_due_wipe` (every timer's wipe), `_resume_started_wipe`
  and `_finish_wipe` (the delete phase, the only way into `_cleanup_guild_data`); a refusal
  is `WIPE_REFUSED` and touches nothing, the record stays for the production bot. The LIVE
  paths are gated too (final review 2026-12-09): a development bot can be invited to a
  production server and removed from it while the production bot stays, so
  `schedule_guild_cleanup` (the live `on_guild_remove`) writes no record and arms no timer,
  and `cancel_pending_cleanup` (the join, and the restore) cancels nothing in a
  non-production process (a dev bot joining a server production has LEFT would cancel
  production's wipe). The production bot's own removal and join behave as before, so a
  development bot never wipes anything, not even its own test server. Each comparison
  (`reconcile_departed_guilds`) also cancels, timer and record, every record of a server the
  bot IS in, due or not. One whose wipe has STARTED (`started_at` on file, or a wipe running
  here) may have deleted part of the server, so it ends like a join that no
  `on_guild_join` reported (`_stop_started_wipe_and_set_up`): the timer and the wipe's
  retry loop are stopped, the pass in flight finishes (it is taken before the loop is
  cancelled, because the loop forgets it when stopped), nothing more is deleted, the record
  is dropped and the server is set up once. The bot constructor must not pass `application_id=`: discord.py
  would then report that value instead of the logged-in application's. Test fakes carry the
  production id; `test_departed_server_reconcile.py` pins the refusals. The same guard
  covers every `guild_directory` write in `Features/usage_tracking.py` (2026-12-09): the
  ready sync and the hourly refresh both mark every server missing from this application's
  list as left, so another process skips them (the refresh fetches nothing), and the join,
  rename and leave writes too; its directory stays empty. Usage counts are recorded by any
  application.
- **A direct action's usage count is recorded where it SUCCEEDED, never on the press** (owner
  rulings 2026-12-09). `Features/usage_tracking.py`'s maps hold only views and navigation; a
  role, house, vote, ping, review switch, form opening or bank add calls
  `record_success(interaction, feature, metric)` after the change landed, so a refused press
  and one that changed nothing count nothing, and an undo has its own metric (`role_added` /
  `role_removed`, `vote_cast` / `vote_changed` / `vote_removed`, `pings_on` / `pings_off`,
  `review_marked_nsfw` / `review_unmarked_nsfw`). Such a custom id goes in
  `SUCCESS_COUNTED_COMPONENTS` (or a select value in `SUCCESS_COUNTED_SELECT_ACTIONS`) or the
  `g:` / `b:` fallbacks count the press again. A command that sends a refusal, setup notice or
  error from inside its own body completes like a success, so it cannot stay on
  `COMMAND_FEATURE_MAP` either: it goes in `SUCCESS_COUNTED_COMMANDS` and calls
  `record_success` once its answer was shown (`/whitelist`, `/suggestions`, `/question stats`,
  `leaderboard`, `notify`, `results`, `/questionbank review`, each under its old metric). Only a
  refusal through an `app_commands` check (the `/status` and `/questionbank` owner checks, the
  embed and whitelist permission checks) never reaches the completion event. The same holds
  for a button whose handler answers a refusal itself: the WYR Show Results button, every
  guide click (a closed guide and someone else's guide are answered in `_open_session`), a
  board reply and every greeting button or menu pick (`greeting_actions._answered`) are
  counted where they were answered, under the metric the press had (a house press counts only
  `house_join`, in `join_house`, a gamertags press only `gamertags:manage_opened`, in
  `open_manage`). `record_success` sets `event` only when the
  click itself is not already counted, so the headline stays one per click; a plain
  `record_feature` reached from a counted command or click passes `event=False` the same way
  (WYR approval, `/suggest`'s builder, `/suggest <text>`'s stored suggestion). Admin panel,
  privacy panel and `/help` presses stay raw press counts. Every new metric needs a label in
  `dashboard/frontend/src/components/staff/featureLabels.ts`, looked up by metric alone across
  features. Pinned by `test_usage_success_counts.py`.
- **There is ONE usage tracker: `ServerData.UsageDaily`** (owner rulings 2026-12-24). The
  older `UsageTracker` cog (`Features/trackers/usage/`, registry key `serverdata_feature_usage`,
  `ServerData.FeatureUsage`, which counted every completed command and every press by its id,
  navigation and random-id buttons included) is gone, and its history is DROPPED, not
  converted: migration m24 saves a rollback record and drops the collection, after the deploy
  and on the owner's go (before it, the old build's cog would recreate the collection on the
  next press). The server overview's Feature usage tile (`services/overview.py`
  `build_feature_usage`) reads UsageDaily for the one server, groups the `features` map by
  feature (`split_feature_key`, the part before the first colon), over exactly 30 and 90 UTC
  dates (the staff page's `window_dates`), and answers `counted_since` (the server's first
  usage date while it is inside the 90-day window, else null; the tile then says "Counted
  since <date>."). The tile names each feature through `featureGroupLabel` in the same
  `featureLabels.ts`, never a table of its own, so every new FEATURE key needs a
  `FEATURE_GROUP_LABELS` entry too (`test_overview_feature_usage_tile.py` fails otherwise).
  `test_feature_usage_tracking.py` fails if any bot-owned code names the old tracker or its
  collection again.
- **New stored state goes in the wipe AND the privacy paths in the same pass.** A TTL is no
  reason to keep a departed server's or an erasing member's data a minute longer.
  `_cleanup_guild_data` deletes the four collections above, `PendingGuildWipes` LAST (a failed
  wipe keeps its record for the retry); since 2026-12-08 it also deletes the server's
  `ServerData.UsageDaily` rows (otherwise kept 400 days by their TTL) and its
  `ServerData.GuildDirectory` record, and since 2026-12-21 its open permission incidents
  (`Settings.PermissionIncidents`); m19's `FULL_WIPE` mirrors the list and
  `test_m19_full_wipe.py` pins the parity. Since 2026-12-24 the wipe no longer deletes
  `ServerData.FeatureUsage` (the old usage tracker is gone, m24 drops that collection whole);
  m19, which has already run, keeps its row so a run before m24 still clears it, and the
  parity test lists it in `RETIRED_FROM_BOT_WIPE`, which only admits a row whose data no
  registry key stores any more and a migration removes. Per-member documents (`DmRateLimits`,
  `EmbedEditRights`, `EmbedDrafts`) are in the dashboard's `distinct_guild_ids` / `export_all` / `delete_all`
  (`dashboard/services/user_data.py`, accessors in `dashboard/db.py`) and on the Privacy and
  Privacy Policy pages. `WYR_Schedule` and `PendingGuildWipes` hold nothing about a member.
- **Delete Server Data (admin panel, 2026-12-22) shares the wipe's list.** `/admin panel` >
  Delete Server Data (`admin/actions/server_data_nodes.py`, the engine's `scoped_guild_action`
  with `runner=`) empties a server the bot is STILL in through
  `GuildEventHandler.reset_guild_data`, which runs `_cleanup_guild_data` itself (never a copy of
  its list), then drops the handler's memory for the server and runs `setup_joined_guild`, as a
  rejoin does; the runner then writes the guild directory row back
  (`UsageTracking.on_guild_join`) and clears the other features' memory (WYR and PrimeDrops
  `forget_guild`, the guide cache, the incident store). It keeps what the wipe keeps
  (`settings_audit_log`, `settings_user_privacy`) and posted Discord messages, touches no
  pending-wipe record, timer or retry, is not gated by `owns_stored_data` (an admin's own
  request in a server this process is in; owner ruling 2026-12-23, "leave it ungated", after
  the commit's security review suggested the gate: do not add it), and needs Manage Server on pick, Confirm and the
  typed form's submit. Because it calls the wipe, the rule above covers it automatically: new
  stored state added to `_cleanup_guild_data` is deleted here too. Pinned by
  `test_delete_server_data.py`.
- **A posted board outlives its stored board, so a press asks first** (owner
  ruling 2026-12-23, "a reset should stop them"). A board role button carries its role
  id in the button, and Delete Server Data cannot remove the message already posted; a Recall
  deletes it, but the delete can fail. While a board is recalled (`was_recalled`) every press
  answers `BOARD_RECALLED` and gives nothing, a channel link, a house and gamertags included, and
  counts as no use; those three still work on a board that is gone altogether. `board_actions._handle_role` therefore GIVES a role only while
  `board_store.get_board` answers a board (`BOARD_GONE_NO_ROLE` otherwise, counted as
  nothing); taking a role off needs no board. The role must also still be a role button
  or menu option on the stored board (`role_targets` in `storage/settings/role_buttons.py`, the ONE scanner of role buttons,
  also read by `PERMISSION_TARGETS`, the save checks, the dashboard's incidents route and
  the member page; it answers ids as `canonical_role_id` writes them, no spaces and no
  leading zeros, so compare a role id only in that form (the builder page does the same
  through `canonicalRoleId` in `components/builder/roleId.ts`); `test_one_role_scanner.py`
  fails on a second scanner; `BOARD_ROLE_REMOVED` otherwise), so an older copy of an
  edited board cannot hand out a role the admin took off it. Pinned by
  `test_board_role_after_reset.py`. The guide does the same since 2026-12-29 (owner ruling):
  `_handle_role_action` gives a role only while the saved guide, read fresh through
  `guide_store.get_guide`, still has a button for it (`GUIDE_ROLE_REMOVED`; pinned by
  `test_guide_role_still_offered.py`).

### Privacy: what the code promises (round of 2026-12-27, owner-approved after research)

The Privacy page, the policy, `/privacy` and the README were rewritten to say exactly what
the code does; `test_privacy_texts.py` and `test_privacy_texts_statements.py` pin them to
the code (stored fields, time limits, the statements), so a behaviour change here fails
until the texts follow. The rules behind them:

- **Every privacy gate fails closed.** `bot.privacy_prefs` is built with
  `unknown_opts_out=True` (`startup/sync.py`): a failed read, and a cache that never
  attached, answer "opted out", and for 15 s after a failed read everyone without a cached
  answer is answered so without a read. So "opted out" can mean "unknown": no member or
  staff text may say the member chose it (the sentences read "Data collection is paused for
  you, or Codex could not check your choices just now"). Test fakes with no cache need
  `conftest.NothingPaused`. The member snapshot's filter (`_snapshot_opt_outs`) honours the
  account-wide and the per-server choice, and on a failed read excludes every member, so
  that refresh writes nobody.
- **The member snapshot stores only `MEMBER_SNAPSHOT_FIELDS`** (`startup/sync.py`: ids,
  names, roles, bot, joined_at, plus the store's `updated_at`; no avatar link since the
  main site's avatar strip, its one reader, was removed), and channel
  rows hold no voice member lists and no member-specific overwrites. Changing the list
  means changing the three privacy texts and writing a migration (the snapshot only
  upserts). EmpiresWeb no longer shows member avatars (owner ruling 2026-12-27): it
  reads only `id` and `guild_id` from the snapshot, for a signed-in member's own overview,
  and never `Settings.UserPrivacy`.
- **Nothing stores or logs who sent an anonymous suggestion while data collection is
  paused for them** (owner ruling A): there is no author audit, the staff copy says the
  author is not stored, and Submit Anyway on the similar-suggestions prompt reads the
  choice again. A member who only ticks Anonymous is hidden from members and still named
  on the staff copy; the form, option and confirmation say so. No `suggest.py` log line
  names an anonymous sender, and `wyr_notify.py` logs no member id on its preference reads,
  writes or the dismissal.
- **A guide, greeting or info board names the admins who handled it** (2026-12-30, the board
  2026-12-31): `guide_publishing`, `new_members.greeting_publishing` and `board_publishing` hold
  who drafted, published, recalled and restored it last, and the guide's and the board's
  `updated_by` who did the last step. Clear removes the content, not these.
  They are treated as the change history is: named in the privacy texts, part of the member's
  data export (`dashboard/services/user_data.py`), kept by a member's own delete (the guide is the server's), gone with the server's
  data.
- **Export and both erase paths** (`dashboard/services/user_data.py` and the separate copy
  in `commands/privacy/privacy_actions.py`) cover `ServerData.Events` (`data.user_id`) and
  `Guide.Sessions` (`owner_id`) too. An erased guide session closes that guide on its next
  click.
- **The log finds a member's failure, never their vote** (owner ruling 2026-12-29). An error or
  warning a member ran into carries their id through `who(interaction)`
  (`Features/interaction_errors.py`), never the choice; a line about a vote that worked, a timing
  label included, holds neither the member nor the choice, and no line before the privacy check
  names them. The suggestion form's views and modals set `names_member = False` (the sender may be
  anonymous), and a failed read of someone's privacy choices names nobody. Never claim the logs
  hold no member ids: other lines (joins, commands, roles) do, and the policy says so. Pinned by
  `test_logs_find_a_member_not_a_vote.py`.
- **A vote names its server.** A new suggestion vote stores `guild_id` (text); an erasure
  writes it onto other members' older votes before deleting the suggestions; the wipe (and
  m19's `full_wipe`) finds votes through the server's suggestions and through votes naming
  the server.
- **A question promoted to the shared bank holds no `submitted_by`.** Nothing credits a
  submitter.
- **A departed member's snapshot row is deleted 184 days after its last refresh**
  (`Features/NewMembers/tasks/departed_member_cleanup.py`, daily, production application
  only, measured against that server's newest refresh, never a member still in the cache).
  An owner-approved exception to "data is never deleted from a server the bot is in". 184,
  never lower: the overview's six calendar months can span 184 days.
- **A departed member's gamertags are deleted 30 days after they left**, the second such
  exception (owner ruling 2027-01-01; `Features/Gamertags/departed.py`, see Gamertags below).
- **Whitelist unreadable after three tries: the kick stays** (owner ruling D), with its own
  DM (a temporary problem, try again) and its own audit-log reason.
- **Delete Server Data and the departed-server wipe keep** members' account-wide suggestion
  totals (`suggestions_userstats`, no server field) and shared-bank questions, beside the
  change history and privacy choices; the confirmation lists them.
- **Migrations m26 to m29 are written and go AFTER the deploy** (the old build writes the
  old shapes back): m26 unsets `submitted_by` on promoted questions, m27 deletes the
  (`suggestions`, `anonymous_author`) audit entries, m28 deletes votes with no suggestion
  and no server, m29 unsets the dropped snapshot fields. Each saves a rollback record that
  holds member data: delete it once the result is confirmed. The texts are true of old
  rows only once they have run.

### The embed builder

Built 2026-12-18 (`Features/ce_utilities/`): `/embed create` and `/embed edit` open ONE private
reply with the real embed as a live preview, edited in place. `helpers/embed_builder.py` is the
model and layout (no Discord calls), `helpers/embed_builder_flow.py` the presses and forms,
`embed_drafts.py` the stored draft. The one-form `EmbedModal`, `EmbedConfirmView` and
`EditEmbedModal` are gone.

- **The Embed Settings switch covers everything** (owner ruling 2026-12-26, "off should cover
  everything"; until then it stopped `/embed create` only). `Features/ce_utilities/embed_switch.py`
  is the one home of the rule and the message (`EMBEDS_SWITCHED_OFF_NOTICE`): tiers mapped but off
  reads "switched off", never set up reads the setup notice. `/embed` commands are refused in
  `EmbedGroup.interaction_check`, which discord.py runs BEFORE the tier check, so a new `/embed`
  subcommand is covered by itself (and a test that calls `command.callback` directly skips it);
  Clone Embed is a context menu with no cog, so it asks first in its body and again in
  `_clone_to`. A builder already open is refused in the dispatcher, in the chooser and in every
  form's `on_submit`, and once more just before Post / Save takes the draft: the notice is drawn on
  the builder and nothing is stored, not even what a form had typed. Only Discard still works
  (`_PRESSES_WHILE_OFF`). A new way into embeds that is not one of these must ask `embed_switch`.
  Settings that could not be read (`_load_failed`) RAISE there, so an outage is answered as an
  unexpected failure, never as "switched off" or "not set up", and opens nothing.
  Pinned by `test_embed_switch_covers_everything.py`.
- **Where embeds may be used and posted** (owner rulings 2026-12-29). `embed.channels` =
  `{"mode": "only" | "except", "ids": [str]}`; no ids = every channel, so there is no migration.
  `Features/ce_utilities/embed_channels.py` is the one home of the rules: Embed Channels and the
  announcement rule (the Announcement Channel and every news channel) limit members, never embed
  admins; everyone needs their OWN View Channel and Send Messages there, and the bot its own in any
  channel but that of the press (there it falls back to the interaction's reply); a voice or stage channel also
  needs Connect, and a member (not an admin) needs Use Application Commands in another channel,
  or the Channel button would get round a server that denies commands there.
  A thread counts as its parent. `create` asks `channel_refusal` before anything opens; Post asks
  `_post_target` last, before the draft is taken, and a refusal keeps the draft and opens the
  picker. The pick is the draft's `channel_id` (None until something is picked: the channel of the
  press). Read the setting only through `read_embed_channels`: missing is open, malformed is
  closed, a listed channel that was deleted still counts. Unreadable settings raise.
  `mention_rights(target=)` judges @everyone in the channel posted to. Edits have no channel and
  no warning. Pinned by `test_embed_channels.py` and `test_embed_channels_settings.py`.
- **Who may ping whom is a setting** (owner rulings 2026-12-29; Components messages only). Under
  `embed`: `ping_rules` = `[{"id", "from": {"roles", "members"}, "to": {...}}]`, `never_ping` =
  `{"roles", "members"}`, `ping_channels` = the shape of `embed.channels`; nothing stored is the
  behaviour before them, so no migration. `storage/settings/embed_rules.py` holds the readers,
  limits (10 rules, 25 picks a side, 25 channels), refusals and planners for the panel, the
  dashboard and the runtime; never judge a rule elsewhere. `mention_rights(target=)` asks
  `may_ping` for the channel posted to (a thread: its parent) on every press and on Post; an edit
  has no target, so no rule. Rules and Ping Channels limit members only, Never Ping holds for
  admins and the author too. A rule names exactly who it says: a role in it or in Never Ping is
  not its members; @everyone is the server's role id, fine as a sender and in Never Ping (it
  blocks `@everyone` / `@here`), refused as a target. Fails closed: a damaged rule grants nothing
  and can only be removed, damaged Ping Channels are closed, an unreadable Never Ping reaches the
  engine as None ("no list"), never as empty. **A rule somebody else removed never comes back:**
  the panel writes the whole list by compare-and-set (`EmbedConfigActions.change_ping_rules`), the
  dashboard sends `{rules, was}` and is refused when `was` is not what is stored (400, or 409 in
  the write). Never Ping and the two channel lists are held the same way: on the dashboard by
  `was` inside the value, on the panel by the engine's `merge_picks` (a pick changes only what the
  admin changed). Post and the panel's getters
  read these past the 30 s cache. The page leaves an unchanged ping setting out of its save (`pingRules.ts`
  `embedPatch`) and gets its roles from `ping_role_choices` (managed ones included; the other
  pickers still hide them). A newly added member is checked with Discord on a dashboard save and
  "could not ask" refuses in its own words. Change history stores members by id only
  (`mentionable_history`), never a name. For privacy a named member is treated as a whitelist
  entry is: exported (`ping_settings_entries`: which settings name them, nobody else), kept by
  their own delete, gone with the server's config. Pinned by `test_ping_settings.py`.
- **The draft is the state, the message is only a view of it.** A press is answered by the raw
  listener `dispatch_builder_interaction` from `Settings.EmbedDrafts` (custom ids
  `eb:<action>:<slot>`; slot `new`, or the id of the message being edited), never from a view
  object. So a press works after a restart and on an older copy of the builder, and running the
  command again reopens the draft: that is the answer to a private reply lost in a busy channel.
  Do not put state on the view or add an in-memory timeout.
- **Everything is an edit of the builder message.** A step, a refusal and a mistake are a
  notice written above the preview (`_redraw(..., notice=)`), never a second private message.
  The only new message is the finished embed. One response per interaction still holds.
- **Writes name the revision they read** (`rev`): `update` returns None when another press got
  there first, and the member is shown the draft as it stands. Post takes the draft with
  `claim` before sending, which is what makes two presses one embed; a Discord failure puts
  the draft back.
- **Errors lose nothing** (2026-12-19, both kinds). A member's mistake is a notice (what is
  wrong, what to do); only a bug or an outage carries the support line. `_redraw` takes a
  stored change back when Discord refuses to draw it (HTTP 400) and names the part
  (`_discord_said`); a second refusal raises. Post and Save go through `_take_draft`, which
  answers the press (`defer`) BEFORE `claim`, so a failed answer leaves the draft stored; any
  exception while sending goes to `_hand_back`, which puts the draft back (or closes the
  builder saying the work could not be kept). A failure other than a 400 may have landed, so
  the member is told to check the channel before pressing again. A refused form stores what
  was typed in `ui["retry"]` and redraws the draft as STORED now; every form is sent through
  `_send_form`, which prefills from it, and any successful submit, Start over and Discard
  clear it. Storage that does not answer in `STORAGE_WAIT_SECONDS` is the one second private
  message (`STORAGE_SLOW_NOTICE`); `open_create` / `open_edit` then return False and the
  commands count nothing.
- **Forms survive a restart.** A form's id is `ebf:<FormClass>:<slot>:<key or ->:<nonce>`
  and each box's id is its attribute name. `_live_forms` (capped at 2000, a nonce forgotten
  on the 15 minute timeout) holds what this process sent: the listener leaves those to the
  form object and rebuilds any other from the stored draft (`_rebuild_form`, values fed
  through `feed`). So a form reads its boxes ONLY through `self.typed(name)`, never `.value`,
  and a new form class goes in `_FORMS` (and `_FORM_PIECE` when a piece id is its key).
  Usage tracking counts no `ebf:` id (no rule names it), as it counted no form before.
- **Tiers are enforced on what goes out, not by hiding buttons.** `effective_data(data, base,
  access)` is what the preview AND Post use: a part the member's roles do not include goes out
  as `base` has it (empty for a new embed, the posted embed's own on an edit). Access is
  resolved again on every press and form submit. A new gated part needs: its key and label
  in the settings layout's `_EMBED_FEATURES` (`storage/settings/layout.py`; that is what
  `storage/settings/embed_rules.py` `EMBED_FEATURES` reads, and with it the loader,
  `create_embed.py`, the panel's Feature Access and the dashboard, since round G3a),
  `FEATURE_DESCRIPTIONS` (`create_embed.py`), `_FEATURE_DESCRIPTIONS`
  (`admin/views/embed_views.py`, a missing key fails at import),
  a `<key>: featureEntry,` line in the dashboard's `sections.tsx` (`test_settings_layout.py`
  fails without it), and `GATED_PARTS` + `_part` / `_restore_part` in the builder.
  `author_field` stays retired (`embed_rules.RETIRED_EMBED_FEATURES`); the author line is
  `author_line`.
- **A classic View, on purpose:** a Components v2 message cannot carry an embed. Five rows is
  the budget: rows 0 and 1 are fixed, Fields and Color are panels in rows 2 to 4.
- **Part buttons are buttons, not a dropdown**, because a dropdown keeps a pick highlighted and
  cannot be picked twice in a row after its form was cancelled.
- Post goes out as the bot's ordinary message (`channel.send`, `allowed_mentions` always named) in
  every channel: `_send_new`. Only in the channel the builder is open in, and only when the bot may
  not write there (`bot_missing`) or Discord answers 403, is it a followup of the Post press:
  Discord draws "Original message was deleted" above that one (owner, 2026-12-30). Never fall back
  on any other failure, it may have landed. Save
  replaces only the first embed of the message, and a Save that changes nothing edits nothing
  and counts nothing.
- **The one-hour edit right has a 15 minute Save grace** (`SAVE_GRACE_SECONDS` in
  `embed_edit_rights.py`). `/embed edit` refuses a NEW edit exactly at the hour
  (`expires_at`); the stored right is only removed after the grace (TTL date and sweep), so a
  builder opened inside the hour can still save. Inside the grace, `/embed edit` on an embed
  the member already has a draft for reopens that builder and revokes nothing: that rerun is
  how a lost builder is found again. Do not make the removal exact again.
- **`/embed edit` is same-server only** (2026-12-18). A message link can name a channel in any
  server the bot is in, and the admin check is about the server the command ran in, so the
  command and `_fetch_target` (Save, Start over) both refuse a message whose guild is not the
  interaction's. Any new command that fetches a message from a link needs the same check.
- Color sets reach the builder in the server's own order (`_resolve_user_color_sets`); the
  open set is stored by position, so never iterate a `set` there.

**The Components message builder** (2026-12-18, `helpers/components_builder.py`) is the second
kind `/embed create` builds: text, dividers, containers (one level) and pictures (a gallery of
up to 10 links, or a `thumb` link on a text piece, sent as a Section with a Thumbnail); no buttons.
It shares the draft store, the listener and the rules above. What differs:

- **Which kind:** `KIND_FEATURES` in the flow (`basic_embed`, `component_message`). Work under
  way reopens; one allowed kind opens straight; two shows the chooser (`eb:kemb` / `eb:kcmp`,
  a classic message, no draft yet). The draft's `data["kind"] == "components"` says which.
- **The builder IS a Components v2 message** (header, divider, the member's message, divider,
  controls), because a v2 message cannot carry content or an embed and can never go back to a
  classic one. So: the chooser becomes it with one edit that clears content, embeds and
  attachments (`_show`), a closed builder is a text-only LayoutView (`_show_closed`), and
  `_is_v2` must stay true for every Components press and form (`_mark_v2`).
- **Its actions are the ones in `_COMPONENT_PRESSES`** (all start with `b`, own Post / Start
  over / Discard ids). A press from a copy of the other kind than the stored draft never acts:
  the dispatcher redraws or closes it. Keep new actions in the right table.
- **Limits are the builder's, not Discord's full ones.** One message holds 40 components and
  4000 characters and the preview shares both with the controls: `MAX_PIECES` and
  `MAX_MEMBER_TEXT` are what is left. A new control row or longer header text has to come out
  of `BUILDER_COMPONENTS` / `BUILDER_TEXT`. The member's tier limit (`max_length`) caps the
  text of the whole message. A piece costs what Discord counts (`block_cost`): a text with a
  picture beside it is 3, a gallery is 1 whatever it holds.
- **Gating on output** is `effective_components`: a divider outside the member's roles is left
  out, a container is opened up and its text kept, pieces the posted message already had stay.
  Gated keys: `component_containers`, `component_dividers`, `component_images`
  (`COMPONENT_GATES`). Image links go through the same check as embed images (`_resolve_image`).
- **Where a piece lands and how it moves** (2026-12-19, after the owner got stuck inside a
  container): a new piece goes beside the picked one (`insert_block`), and the menu's first
  entry, End of message (`END_VALUE`), lets go of the pick so it goes to the end at top level.
  Move up / down is reading order (`move_block`): out of a container at its edge, into one it
  meets. Keep both; without them a last container is a dead end.
- **Remove on a container holding pieces asks twice** (owner ruling 2026-12-19). The first
  press stores `ui["confirm"] = [block_id, <the revision after that write>]`; only a second
  press on that same revision deletes, so any change in between asks again. An empty
  container and every other piece go at once. With one piece of room left the header says a
  container needs two (`CONTAINER_ROOM_HINT`), and a header cut for room keeps the notice
  whole and cuts the help lines (`_fit_header`).
- **Who a message may ping is decided per press** (owner ruling 2026-12-28, replacing the
  `AllowedMentions.all()` of 2026-12-18, which let anyone who may build one ping @everyone).
  A member pings only themselves and whom Ping Rules allow (above); an embed admin (`is_admin_check`) also members and roles;
  @everyone / @here only an embed admin who holds Mention Everyone in the message's channel
  (`interaction.permissions`, which is Discord's answer for the channel of the PRESS, so an
  edit pressed in another channel never has it). `mention_rights` in the flow establishes
  that, on Post / Save again and never from the draft, and fails closed to "only themselves";
  the engine's `decide_mentions` (`storage/permissions/mentions.py`) picks the ids over the
  text as posted, containers included, at most 100 each. Always pass that explicit result, on
  `message.edit` too. A mention that may not ping never stops a post: the header names it
  (`quiet_mentions_text`, at most `QUIET_MENTIONS_LIMIT`, kept whole by `_fit_header`
  like the "Your roles do not include" line and the
  notice); in an edit builder every mention is named, since Discord notifies nobody about an
  edit. The builder message itself always goes out with `AllowedMentions.none()` (`_show`,
  `_send_builder`): it holds the member's text. Pinned by `test_components_mentions.py`.
- `/embed edit` takes a posted Components message only when `data_from_components_message`
  can rebuild all of it; one with buttons, files, a spoiler, a described picture, or more
  than the builder holds is refused, because a Save would drop those parts.

### Gamertags (owner-approved 2027-01-01)

`/gamertag manage`, `view` and `post` (`Features/Gamertags/`); the platforms, the value checks and
the sharing rules are `storage/settings/gamertag_rules.py`, read by the bot and the dashboard, no
discord import. One `ServerData.Gamertags` document per member and server.

- **Private by default, and nothing may say a hidden tag exists.** `view` answers one sentence
  (`NOTHING_TO_SHOW`) for nothing saved, nothing shared with the asker, a member who left and a
  bot. Its option is a `discord.User` on purpose: a `discord.Member` option answers an error of its
  own for somebody who left. No admin page, log line or count may hold a tag, a share list or a
  per-member figure.
- **Every write names only the tags it touches, and its filter holds what must be true of them**
  (`store.py`): two screens can be open. An add never replaces a tag that is there (it may be
  public), a change never brings a removed one back. Each write answers with the tags it left.
  **A sharing Save also holds who saw each tag when its page was drawn** (`_still`): any mismatch
  writes nothing and the page is drawn again, because the old choice could open a tag made private
  since or put back somebody who erased their data. Never retry it over a re-read state. Use the raw collection for writes: the manager's `update_one` stamps `updated_at` with a
  date, and these times are whole seconds.
- **The form must be the first answer**, so `open_manage` waits `FIRST_ANSWER_WAIT` for its reads
  and then falls back to a private screen with a button. It never edits the message it was pressed
  on, so a button elsewhere can call it. `post` is never deferred: a public defer would make its
  refusals public.
- **A button elsewhere opens it too** (2027-01-01): the action `gamertags`, with no target, on the
  board, in the guide and in the greeting (`b:gamertags` / `g:gamertags` / `gr:gamertags`), follows
  the house press on each surface: recalled and session rules first, after the guide's message
  lock, `edits_guide=False`. Each dispatcher takes `time.monotonic()` before its own reads and hands
  it over as `open_manage(arrived=)`, so those reads come off the form's wait; a new way in that
  reads first must do the same. A dropdown option is stored as `gamertags:`, colon included: a bare
  word is a response or page id there. `open_manage` counts it (`gamertags:manage_opened`), never
  the press. Pinned by `test_gamertags_buttons.py`.
- **One button per platform, not a menu**: Discord keeps a menu's pick, so the same one cannot be
  picked twice running.
- **Paused, or a choice nobody can read:** new or changed tags and more people are refused
  (`_only_makes_private`, judged on the state the write replaces); viewing, posting, removing and
  sharing with fewer people go on, and from Everyone any chosen people are fewer. `PAUSED_TEXT` names both reasons, so it never claims a pause.
- **What the people list shows is what Save stores.** People the bot cannot see (left, or not in
  the member cache) are named in a line above it and not kept silently or dropped silently.
- **Everything that writes or closes the screen takes `_turn`**, so "Nothing was saved" is never
  said over a Save that is still running.
- **Platform roles are only read**, to tick the form. No Manage Roles, no role-order check; only
  @everyone is refused.
- **30 days after leaving** (`departed.py`, daily, production application only): `left_at` is set by
  the leave event or, when that was missed, on the day the pass notices, and cleared by a rejoin or
  any save. Only Discord's "unknown member" counts as gone. Someone with no record of their own is
  taken out of share lists once their snapshot row and leave event are both older than 30 days or
  missing, so a member who paused data collection goes at the next pass.
- An erase, and the departure clean-up, also take the member's id out of OTHER members' share
  lists. The export says how many lists per server, never whose.

### Publishing: the Guide, the New Members Greeting and the Info Board

Owner approved design 2026-12-30. What an admin builds is drafted, published, recalled, restored
and cleared through three vendored engine pieces: `storage/publishing/` (states, guarded writes,
words), `admin/publishing_flow.py` (the panel's screen) and, since 2026-12-31,
`dashboard/_engine/publishing_routes.py` with its frontend (`usePublishing`, `PublishingBar`).
The bot's half:

- **`storage/settings/publishing.py` is the one declaration** of where each is stored (no discord,
  for both processes): `guide_data` / `guide_draft` / `guide_last_published` / `guide_publishing`
  in `Guide.Content`, `board_data` / `board_draft` / `board_last_published` /
  `board_publishing` in `Board.Content` (key `guild_id` and `board_id` "main"), and `new_members.greeting_components` / `.greeting_draft` /
  `.greeting_last_published` / `.greeting_publishing` in the settings document. The live field is
  exactly what members get and is absent otherwise. Nothing but `storage.publishing` may write any
  of the four: a write beside it is not seen by an editor that is open elsewhere.
- **There is no Guide switch.** Whether members get a guide is `guide_store.is_published`. With
  none: a mention stays silent, `open_private_guide` answers the setup notice and returns False
  (the greeting then counts nothing), and `_open_session` and the Search form turn an open guide
  into the closed card before anything else happens, whoever clicked, so an old message never
  serves what was recalled. A guide that could not be READ raises, so an outage is an unexpected
  failure, never "not set up". A new way into the guide must ask `is_published` or handle
  `GuideNotPublished`. Tests that click a guide use conftest's `published_guide`.
- **Nothing a member does writes guide content** (`guide_store.py` only reads). The starter guide,
  `load_starter_guide()` (`Features/Guide/starter_guide.py`, no discord, shared with the
  dashboard's guide GET), is offered on the panel's Guide screen while nothing is saved, and
  members get it once an admin publishes it. Its content, `defaults/guide_template.json` (also
  Download Template), is a guide to the Guide feature itself (owner, 2026-12-26): it goes to any
  server, so it holds only navigate and link actions: no channel, role or house target, and no
  picture gallery (it has no hosted image). Houses are left out on the owner's word. The
  closed-guide card names no support server: the guide is the server's own.
- **Every step stamps the document's `updated_at`** (`guide_also` / `greeting_also`): the bot
  trusts its cached guide only while that date is the one it was read with. A writer that leaves
  it out keeps an old guide alive in the bot.
- **The greeting is content, not a setting.** `GuildConfig` leaves its four fields out on load and
  on save (`_without_greeting`), and the panel's `config_set` / `config_unset` refuse them and the
  whole `new_members` section, so no settings save can wipe a greeting or bring one back. It is
  read past the settings cache by `Features/NewMembers/greeting_store.py`. New Members Processing
  stays its master switch.
- **A press on a greeting first asks whether it was recalled** (`was_recalled`: nothing published,
  and either the recalled copy is still kept or the record holds a recall). One never published is
  not recalled: its buttons, on a test message, go on working.
- **Panel nodes are built by `admin/actions/published_content.py`.** Its `after` hooks drop the
  guide cache and search index, or the cached settings, and close the incidents of role buttons
  the published guide no longer has: after a publish, restore, recall or clear, never after a
  draft.
- **The dashboard's builder** (`GUIDE_ITEM` / `GREETING_ITEM` in `dashboard/routers/builder.py`,
  `pages/BuilderPage.tsx`) saves drafts and has Publish, Recall, Restore and Clear beside the state.
  Publish is held back while the page has unsaved work, and a page that is behind (409) keeps what
  the admin has and offers the latest version. The Info Board is the third item there
  (`BOARD_ITEM`, 2026-12-31): the same bar with the channel pick and the message buttons, through
  the routes' opt-in `own_items` / `own_steps`. A stored item that could not be READ is a 503 and
  nothing is judged or written; the page then refuses to save over what it never saw.
- **The Info Board is published AND posted** (2026-12-31). One panel screen does both
  (`admin/actions/board_content.py`; Post / Update Board is gone, its stored history resolves
  through the layout's `history=`). `Features/Board/board_posting.py` decides what to do, with no
  discord and no `db_manager`; `board_transport.py` is the bot's way to Discord and
  `dashboard/services/board_discord.py` the dashboard's (REST; `dashboard_poster(guild_id)`). Each
  is a `Transport` and holds no decision. `board_steps.py` holds what the panel's screen and the
  dashboard's page both say and ask (texts, buttons, refusals, what follows a step): change a word
  there, never in one of the two. `board_record.py` only reads where the message is (no discord, so
  the overview can import it). The dashboard's transport sends with a nonce and `enforce_nonce`;
  only a 429 (Discord did nothing) is waited out, once and for at most 3 s, and nothing else is
  sent again. The rules:
  - The state is written first, Discord is called after it, in `after`. What can be known (a
    channel, its kind, the bot's rights, a posted message that cannot be read) is judged before.
    `after` never runs when the write's answer was lost, so everything it does is also a button
    that changes no state: Update / Post / Move message, Remove message, Remove old copy.
  - `channel_id`, `message_id`, `posted_at` and `old_messages` say where it is. Only
    `BoardPoster` writes them, never with an upsert. A sent message is recorded by one write that
    still finds the version and the message id as read (`still_as_read`); the loser deletes what
    it sent. An edit is confirmed by the same write and repeated on a miss.
  - A message is written to `old_messages` BEFORE it is deleted and leaves it once it is gone.
    One on that list is never edited (a Restore posts a new one). `message_id` stays until its
    message is gone, the channel for good. Clear is refused while any message is still up.
  - A draft does not move the document's `updated_at` (`board_also`): for a board no step was ever
    recorded for, that date against `posted_at` is how the screen knows its message is out of date.
    "Layout last saved" is `board_record.last_saved` on every screen: no date rather than a later step's.
  - Known gaps: a crash, or a reply lost for good, between the send and the record leaves a
    message that nothing knows of (the nonce covers discord.py's own retries); a crash or a
    database outage between an edit and its confirming write can leave an older text up until the
    next update.
- **The steps sit beside Save** (owner ruling 2027-01-02, the engine bar's compact form, `toolbar=`):
  a block under the header was mostly empty and cost the builder its room. Only what needs the admin
  is drawn under the header. A new state of the board that an admin must act on sets
  `Screen.attention` in `board_steps.py`, or it waits unseen behind the state button. The server's
  name is in the Save button's pop-up (`.save-tip`), no longer in its label; the toasts still name it.
  Up to 1700px the page title is for screen readers only, so the header keeps to one row.
- **Every other dashboard screen reads only what is published**, never a draft or a recalled copy
  (the overview's board tile also says in words where an unpublished board stands, `status`):
  the member page (`entitlements.py`), the incidents route, the overview's tiles, strip and rail
  ("No guide is published"). The settings save refuses the greeting's four fields and the whole
  `new_members` section (`_refuse_greeting_writes`).
- **The builder on a narrow screen** (2027-01-01): up to 1000px `BuilderPage` shows one part at a
  time behind the `.builder-parts` tabs (`data-part` on `.builder-layout`), by CSS alone at the end of
  `discord-theme.css`; wider screens are as before. Dragging from the list cannot work there, so a new
  way to add or move something needs a button too (`builder-narrow-only`). A refusal and **Docs** open
  the settings part. Pinned by `test_builder_narrow_screen.py`; look at 360 and 390px when changing it.
- Migration m31 moves the stored switch into this: `--phase before` right before the deploy,
  `--phase after` once the new build runs (it unsets `guide.enabled`). Never the second phase
  first: the old build reads an unset switch as off.
- Migration m32 moves a board that was built but never posted to the draft, AFTER the deploy (the
  old build reads `board_data` alone, so earlier it would look deleted there). Until it has run
  such a board reads as published and not posted.
- Pinned by `test_publishing_guide.py`, `test_publishing_greeting.py`,
  `test_publishing_board.py`, `test_board_posting.py` (two processes at once, over
  `tests/board_world.py`), `test_publishing_board_dashboard.py` (the board's routes and transport
  over the same world, `tests/dashboard_discord.py` as Discord's REST answers), `test_m32_board_publishing.py`,
  `test_no_published_guide.py`, `test_starter_guide_builder.py`, `test_starter_guide_adoption.py`,
  `test_m31_guide_publishing.py` and `test_publishing_dashboard.py` (the dashboard's routes, and
  its real page over them through `tests/builder_page.py`).

- **What goes live fits in one Discord message** (40 components, 4000 characters). The schema
  validators refuse more: the board, each of its responses and the greeting through
  `validate_message_size` (`utils/component_validators.py`), the guide through its own
  `_validate_page_size`, which adds the navigation. `componentValidator.ts` mirrors both. Until
  2027-01-02 only the guide was checked, so a 41-component board went live and could not be
  posted. Pinned by `test_message_size.py`.

### Guide search

Rewritten 2026-12-19 (`Features/Guide/guide_search.py`, no Discord or database in it; the
mention listener and the Search form both use it). A page's score is the share of the question
it answers, 0 to 99: filler dropped, endings folded, a word worth more the fewer pages use it,
and worth more in the name than the description than the text. 150 is a question that is one
part of a page's name, 200 the whole name. `guide_mention._CONFIDENCE_THRESHOLD` (30) is on
that scale.

- **Do not score filler or the whole sentence.** The old scorer counted any word of the
  question found in a page name and added a fuzzy figure for the sentence against the page
  text, so "how do i start uno" opened Start Here. Verbs (`ACTION_VERBS`) and a plain "help"
  (`GENERIC_HELP`) count for 0.3 of a word.
- **A word the guide never uses counts against every page.** That is what sends an off-topic
  question to Home. Do not normalise over the matched words only.
- **Typos are matched word to word** against the guide's own vocabulary, four letters and up.
- A help word forces Home only when the question holds nothing else (`is_generic_help`).
- `tests/test_guide_search.py` holds the reported questions on a frozen cut of the community
  guide. To judge a change, run a list of real questions over
  `TestsAndMigrations/DiscordServer/guides/*.json` before and after.

### In-bot artwork

Wired 2026-12-09. `utils/assets.py` is the one home: an `ART_*` constant per picture (path
under `assets/`), `send_with_art` / `edit_with_art`, and `interaction_can_attach` /
`channel_can_attach`. The crest goes where `/help` puts its own: an embed's thumbnail, or a
Thumbnail accessory beside a Components v2 message's first text, as `attachment://<name>`.
Shown today: the WYR daily question post and `post_question_now` (`wyr_daily`), `/question results`
and the Show Results button (`wyr_results`), `/question leaderboard` (`wyr_leaderboard`), the "Sent
for review" screen of a question submission (`wyr_submitted`), the guide's search results
(`guide_search`), the "How to Use the Server Guide" screen of a bare mention (`guide_home`,
through `post_guide(art=)`), the greeting's Free Gaming Drops summary (`drops_prime`, only
because that embed has no thumbnail of its own), the "Server Boosted" post (`boost_celebrate`;
the boost-ended post stays plain), the `/privacy` panel (`privacy_shield`, through
`PrivacyPanelConfig.picture`, which the vendored engine draws), and the suggestion post's
status crest (the six `suggestions/status_*`, table `SUGGESTION_STATUS_ART` in
`Features/suggestion/suggest.py`).

- **The art never costs a message.** No Attach Files, a DM, or a missing file sends exactly
  what was sent before. A send or edit WITH the file that Discord answers with ANY HTTP 4xx
  is made once more without it, after the builder's placement is undone (`restore`; the
  guide hands back the same view object): a 4xx changed nothing, so this cannot
  double-post, and a 400 rejecting the thumbnail or Section layout no longer loses the
  message. 403/413/40005 are logged as info, any other 4xx as a warning with status and
  code. A 5xx or a non-HTTP error is raised as before and never retried (the request may
  have landed, so a retry could double-post); a failing plain attempt reaches the caller
  as before. Attach Files stays optional and is in no channel-save permission check.
- **An upload after database or search work is deferred first** (2026-12-09), so it never
  eats Discord's three-second window: the Free Gaming Drops summary (private
  `defer(ephemeral=True, thinking=True)`, then `followup.send`), the guide's search results
  and the WYR "Sent for review" screen (a silent `defer()` update, then
  `edit_original_response` of the guide or the builder), and `/question leaderboard` (a public
  `defer(thinking=True)`, because the leaderboard is public, then `followup.send`). Every
  refusal or setup answer is made BEFORE the defer, as a direct reply, as it always was.
  A failure after a silent update or a private defer is an ephemeral followup; after the
  leaderboard's public defer, `_private_error` in `WYR.py` deletes the placeholder first and
  then sends the ephemeral followup (sent anyway if the delete fails), so an error never
  fills the public placeholder.
- **Edits re-upload or clear, never assume.** A Components v2 edit that shows the crest
  passes `attachments=[fresh file]`; every other guide screen (nav, back, home, select, the
  closed card, the sweep's close) passes `attachments=[]` (`guide._no_art()`), so the search
  crest never stays on a later screen. The WYR question post and the boost post are never
  edited (votes answer privately), so a vote uploads nothing. The ping offer edits the
  ephemeral results reply without `attachments=`, which keeps the crest.
- **The suggestion status crest crosses the engine seam.** The post goes out with the Pending
  crest (`send_with_art`). A status change is the vendored
  `admin/bot_specific/codex/suggestions/suggestion_actions.py` (master in
  `EmpireSystems/admin_engine/bot_specific/codex/`, vendored to codex alone): it reads the
  optional `suggestion_status_crest(status)` from `admin/settings/bindings.py` and edits with
  `attachments=[fresh file]` (replaces the old crest), or clears the thumbnail and passes
  `attachments=[]` without Attach Files or a file; any 4xx on the edit with the file is
  retried once with the thumbnail cleared and `attachments=[]` (so the old status crest never
  remains), a 5xx is not. Without that binding it edits `embed=` only, as it always did. A
  binding that raises or returns something that is not a path counts as "no crest file"
  (`_status_crest_file` never raises), so it can never stop the post edit. A vote edits with
  `embed=` and NO `attachments=` (zero uploads; the file stays). It re-renders the Status
  field and colour from the STORED status through the engine's `apply_status_to_embed` (the
  same code a status change uses), because the message the button was on can predate a
  status change: after a restart the status comes with the one read that resolves the
  suggestion from the message (`get_suggestion_from_message`), otherwise one
  `get_suggestion_status` read; an unreadable status leaves the text as shown.
  `_keep_status_crest` then repoints the thumbnail at `attachment://<file>` (the URL Discord
  hands back for a stored thumbnail is not guaranteed to be the `attachment://` it was sent
  as): the stored status's crest when that file is on the message, else the crest file the
  message does carry, else a thumbnail naming a crest is cleared (its file is gone) and any
  other thumbnail is left as read. If Discord answers that vote edit with any 4xx, it is made
  once more with the thumbnail exactly as read back (the vote is saved once either way); a
  5xx is not retried. A post with no crest file (older, or posted without Attach Files)
  votes as before apart from the stored status text, and gains the crest on its next status
  change. Still unproven in the Discord client:
  that this vote edit keeps the crest as the thumbnail (not dropped, not shown as a loose
  image under the embed), including on a post days old.
- **Every picture is used.** `tests/test_codex_art.py` fails on any picture under the four art
  folders that no message outside `utils/assets.py` names, and on the return of the four the
  owner dropped on 2026-12-09 (`board_crest`, `greeting_welcome`, `screening_shield`,
  `tag_role`: no message of their own; the library copies under the umbrella `Assets/Core6/`
  stay).

- **Holiday versions switch by date, per server** (2026-12-16). Every picture has a
  version at `assets/holidays/<halloween|christmas|newyears>/<the standard path>` with the
  SAME file name, so the attachment name, the thumbnail URL and the suggestion vote's
  name-based crest logic are identical whichever version goes out. `utils/holiday_art.py`
  holds the calendar (`holiday_on`: Halloween all of October, Christmas December 1 to 25,
  New Year December 26 to January 3, by the date in the fixed `HOLIDAY_TIMEZONE`, not a
  feature's own time zone) and the per-server switch (`server.holiday_art_enabled`, on
  when missing, on when unreadable; the admin panel's top-level **Holiday Artwork** entry,
  `admin/actions/artwork_actions.py`). `art_path(art, holiday)` falls back to the standard
  picture when the holiday one is missing. `send_with_art` / `edit_with_art` take
  `guild_id=` and ask `holiday_for_guild` themselves; `tests/test_holiday_art.py` parses
  the bot and fails on any such call without `guild_id=`, because a call without it would
  ignore a server's Off. Three callers hand a path to someone else and so resolve the
  holiday first: `/help` (on open and on every category pick), `/privacy` (once, when the
  panel opens; the engine's `picture` callable takes no argument) and the suggestion
  status crest (the bindings' `suggestion_status_crest(status, guild_id)` is async now;
  the codex-only engine master passes the post's server id and awaits an awaitable). A
  post keeps the version it was sent with: nothing is re-uploaded when a holiday starts
  or ends. The dashboard's Holiday Artwork entry writes the same switch (round G2,
  2026-12-23; a missing key reads as on there too).
- **The bot's own avatar and banner follow the same calendar** (`Features/profile_art.py`,
  2026-12-16), for every server at once: a profile is not per server, so the Holiday
  Artwork switch plays no part. The cog checks at start and hourly and calls
  `bot.user.edit` ONLY when the wanted files' content hashes differ from what it last
  applied, stored per application in `Settings.ProfileArt` (`settings_profile_art`),
  never in memory: Discord allows only a few profile changes an hour, and a restart must
  not upload again. GIFs first, the PNGs once if Discord answers 4xx; any failure records
  nothing and the next check retries; an unreadable record leaves the profile alone. A
  picture uploaded by hand in the Developer Portal stays until the wanted set next
  changes. `HOLIDAY_PROFILE_ART=off` in `docker/.env` stops the cog touching the profile.
- **The dashboard's favicon and bot avatar follow the same calendar** (2026-12-17,
  `dashboard/holiday_brand.py`). The pages link fixed addresses (`/favicon.png`,
  `/favicon.ico`, `/brand/bot-avatar.svg`, `/brand/bot-avatar.png`); on a holiday
  `spa_fallback` in `dashboard/app.py` answers them with the file from
  `assets/holidays/<holiday>/` (`favicons/` and `avatars/bot-avatar-transparent.svg`, which
  also answers the `.png` address), so nothing in the frontend changes and no rebuild is
  needed. No per-server switch: a favicon is one picture for the site. Those four addresses
  are always sent `Cache-Control: no-cache`, on a holiday and off one, or the change would
  wait out a browser's cache. Off a holiday, a missing file or a failing calendar serves the
  standard file as before. The Empire emblem (`/brand/logo-mark.png`) switches the same way, from `avatars/empire-hub.png` in each holiday folder (the art library's Empire hub avatar at 512 px, the file the main site uses). The remaining brand marks (`wordmark.svg`, `artifact-*`) have no holiday versions and do not switch. Pinned by `test_dashboard_holiday_brand.py`.

### Auditing dead code

- **"Nothing writes it" does not mean "nothing reads it".** `roles.tiers` had no writers since
  the v2 collapse, so it looked like dead data - but `GuildConfig.get_all_tier_role_ids()` still
  read it, and that is a branch of the `/embed create` permission check. It returned `{}` forever,
  so tier-granted embed access silently never worked for anyone. A field with a live reader and no
  writer is **more** dangerous than one with neither, because the read returns a default that
  looks like a legitimate empty answer. When you find an unwritten field, grep its readers before
  calling it dead.

### Testing panel work

Panel flows can be verified offline, with no Discord and no Mongo, and this catches the bug class
that actually occurs. Fake the cog (`_send_or_edit`, `_rebind_session_view`, `_check_cooldown`,
`_audit`, `_invalidate_guild_caches`, `_navigate_to`) and the interaction (asserting one response
each), stub the `*Actions` class in memory, then **drive the real component callbacks off the
built `LayoutView`** rather than only calling flow methods - the `interaction.data` -> handler
boundary is where callback-arity, payload-shape and closure late-binding bugs hide. Importing
`admin.settings.panel_configs` needs `MONGO_URI` set to any value.

## Production data

Codex has **real users and real data**. Schema changes ship an idempotent migration under
`TestsAndMigrations/TheCodex/migrations/scripts/` (`_common.py` is the harness): dry-run by
default, `--apply` to write, re-runnable as a no-op. Run the dry run, read its report, then
apply. Never "drop the collection and start fresh". Once code stops reading a field, `$unset` it
via migration rather than leaving orphaned data. Prefer migrating documents over carrying
long-term `from_dict()` legacy handling;
`TestsAndMigrations/TheCodex/migrations/scripts/_guildconfig_v2.py` keeps the pre-collapse schema
frozen for reference. Each migration's runbook and run record are kept outside the vault, in
`EmpireVault_archived\04 - Informational\TheCodex Docs\TheCodex Migrations Ledger.md`
(`migrations/PENDING.md` was moved there on 2026-09-26 and no longer exists).

> The `migrations/` tree moved out of this repo to the monorepo-level
> `TestsAndMigrations/TheCodex/migrations/` on 2026-08-08. Paths above are relative to the
> monorepo root, not to this service. The package shape (`migrations.scripts.mN_...`) is
> unchanged, so scripts still run as `python -m migrations.scripts.mN_...` from
> `TestsAndMigrations/TheCodex/` with `MONGO_URI` set.

## Changelog

Mandatory for user-facing changes, written for a community member and not a programmer. The
style is the part that needs judgment:

- **DO** "The guide now understands more ways of asking the same question"
  **DON'T** "Lowered the RapidFuzz match threshold and added query normalization"
- **DO** "Added a shortcut so typing `rules` jumps straight to the server rules"
  **DON'T** "Registered a new entry in the shortcut map"
- **DO** "Fixed broken back-navigation when browsing nested guide sections"
  **DON'T** "Fixed breadcrumb stack pop on nested section traversal"

## Non-obvious conventions

- Slash commands and Components v2 only. `startup/bot.py` builds the bot with
  `when_mentioned` (a mention is the guide's trigger), but there are no text commands at all:
  the owner-only `load_cogs` mention command was removed 2026-11-08. `load_cogs()` survives
  as the plain startup loader `Codex.py` calls.
- Support links: every UNEXPECTED failure a member sees ends with the support line pointing at
  this bot's own invite into the Empires Support server (`SUPPORT_INVITE_URL` /
  `SUPPORT_LINE` in `commands/help/help_content.py`, the one Python home of the URL; the admin
  engine reads it through `admin/settings/bindings.py`). Expected refusals never carry it.
  Bot-owned Views/Modals take the mixins in `Features/interaction_errors.py`; raw
  `on_interaction` dispatchers (guide, board, greeting) must call `send_unexpected_failure`
  themselves, because no view `on_error` ever runs for them. (Added 2026-11-08.)
- Health endpoint `:50010`, dashboard `:54010`, shared external `obsidian_grid` Docker network.
- **Uptime Kuma push monitors** (first bot on them, 2026-11-09; they replace HealthCheck's
  polling). Each process pushes its OWN monitor every 30 s through the vendored
  `status_push.py`: the bot from `Codex.py` with `KUMA_PUSH_URL_BOT` (verdict =
  `health_endpoint.status_verdict`, ping = gateway latency), the dashboard from its lifespan
  with `KUMA_PUSH_URL_DASHBOARD` (verdict = `_status_verdict` in `dashboard/app.py`, same
  `_check()` as its `/health`, ping = Codex DB round trip). Both vars live in `docker/.env`;
  unset means off. Degraded is pushed as up for 120 s, then down. Both processes stop the
  pusher BEFORE closing the databases, or every redeploy would push "Database unavailable"
  to the public page. Push messages are public: plain words only.
- Codex's per-feature logic lives in `Features/` and `commands/`. There is no
  `storage/bot_specific/codex/` - unlike relay, whose feature code is master-owned under
  `storage/bot_specific/relay/<feature>/`.
- Codex is the reference for the **consolidated** storage seam (`bindings` + `collections` +
  `config_manager`). Every bot is on it now (corrected 2026-12-05: this said relay was still on
  the older `define_collections` / `manager` trio, which no bot has had since 2026-11-23).
- **Change watchers** (`storage/settings/bindings.py`, 2026-12-05): `WATCHED_COLLECTIONS` =
  `settings_guild_config` + `settings_user_privacy`. With a live change stream a dashboard save
  drops the engine's cached guild config at once (no 30 s wait), a listener in
  `admin/settings/setup_gatekeeper.py` drops that server's setup gates (120 s cache; every
  server's on a delete or a resync; it reads `fullDocument.guild_id`, which is why
  `settings_guild_config` sets `watch_full_document=True` in `storage/settings/collections.py`,
  without which every save clears every server's gates), and a listener registered in
  `attach_databases` empties
  `bot.privacy_prefs`. Without a replica set (or the changeStream privilege) the engine logs
  one warning, retries with backoff in the background, and the TTLs apply as before.
- **Console log colors** (engine feature, opt-in in `docker/.env`, fleet pass 2026-09-01):
  `LOG_COLOR=force` emits ANSI without a TTY so `docker compose logs` over SSH renders
  colored; `LOG_HIGHLIGHT=true` colors the `module:function:line` segment by FEATURE
  (this bot's logger names are in the fleet table in the engine master
  `storage_engine/log/factory.py`) and paints ids, durations, counts, `key=` labels and
  outcome words inside messages; `LOG_SOURCE_COLORS=keyword:color,...` overrides the
  table without code. Files and JSON stay plain. Stdlib `extra=` fields render as a
  trailing `| k=v` on every sink.
