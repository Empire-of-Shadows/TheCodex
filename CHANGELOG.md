# Changelog

## [Unreleased] - 2027-01-02 (roles created from the dashboard)

### Fixed
- **For admins: a role created from the dashboard now starts with no permissions.** Before, Discord
  gave it a copy of what @everyone could do at that moment, and it kept that even if you later took
  something away from @everyone. Roles you already created this way do not change, so check their
  permissions in Discord. Roles created from the admin panel were not affected.

## [Unreleased] - 2027-01-02 (boards and greetings that are too big)

### Added
- **For admins:** while you build a guide page, an info board or a welcome message, the builder now
  shows how much of one Discord message it takes, such as "38/40 components in total". It changes as
  you build and turns red when it is too much. The count beside it, out of 10, is the blocks at the
  top level, and now says so.

### Changed
- **For admins:** the builders have more room to work in. Publish, Recall and the rest now sit beside
  the Save button instead of in a block of their own. A button there says where things stand, such as
  "Published". Press it to see what members see now, who did the last step and, for the info board,
  its channel and message buttons. Anything that needs you, such as a channel to pick or a message
  that was not updated, still shows under the top bar by itself.
- **For admins:** the Save button no longer has the server's name in it. Point at the button and a
  pop-up says which server it saves to.
- **For admins:** a notice about something that stopped working in a channel now names the channel.

### Fixed
- **For admins:** an info board or welcome message with more in it than Discord takes in one
  message is now refused while you build it, and the builder says how much to remove. Before, it
  was saved and published, and then only said that something did not work. The same goes for each
  private reply of a board, which until now failed when a member pressed its button.

## [Unreleased] - 2027-01-01 (gamertags buttons)

### Added
- **A button can now open your gamertags.** Where a server has added one to its info board, its
  guide or its welcome message, one click opens the same private screen as `/gamertag manage`.
  Only you see it, and the message with the button stays as it is.
- **For admins:** the Board, Guide and Greeting builders have a new action, **Open my gamertags**,
  for a button or for an option in a dropdown. Members can use it while Gamertags are switched on.
  While they are off, a member who clicks it is told so privately.

## [Unreleased] - 2027-01-01 (gamertags)

### Added
- **Save your gamertags once and share them when you want to.** `/gamertag manage` keeps your names
  for Steam, Epic Games, Battle.net, Riot Games, EA app, Ubisoft Connect, GOG, Rockstar, Xbox,
  PlayStation and Nintendo Switch. Type your main name once, then change only the ones that differ.
- **You choose who sees each one:** only you (this is how every new gamertag starts), people you
  choose, or everyone in this server. You can set several at once and change it at any time.
- **`/gamertag view`** shows you the gamertags a member shares with you, in a message only you see.
- **`/gamertag post`** puts yours in the channel, so you do not have to type them again. Without an
  option it posts the ones everyone can see. The **Remove** button on the post is yours alone.
- **For admins:** Gamertags are off until you switch them on, in `/admin panel` or on the
  dashboard. You can also pick a role for PC, Xbox, PlayStation and Switch, so the form starts with
  the right console ticked.
- **Your privacy:** the privacy pages say what is kept. You can export and delete your gamertags,
  staff have no page that shows them, and they are deleted 30 days after you leave a server.

## [Unreleased] - 2027-01-01 (daily questions and House Points)

### Added
- **Answering the daily question can earn points for your house.** In a server that also has TheHost
  with House Points switched on, your first vote on a question counts for your house. Changing your
  vote does not count again. TheHost decides the points and shows them in `/house info`.
- **The privacy pages say what is sent to TheHost:** that you voted, in which
  server and when, never what you picked. Nothing is sent while you have paused data collection, and your data export and
  deletion cover anything not sent yet.

## [Unreleased] - 2027-01-01 (the builders on a phone)

### Changed
- **The Guide, Greeting and Board builders on the dashboard now work on a phone.** Their right side
  was cut off. On a narrow screen the page scrolls and has three tabs: what you can add, the
  message, and the settings of the part you picked. Press **Add** to put in a new part, and drag a
  part by its handle to move it. On a wide screen nothing changes.

### Fixed
- **Creating a role or a channel on the dashboard's settings page no longer undoes other changes.**
  If you left the setting before Discord answered, the new role or channel still joins the list,
  but it is not picked for you and nothing else on the page changes.

## [Unreleased] - 2026-12-30 (publish and recall the guide, the greeting and the info board)

### Added
- **The Guide and the New Members Greeting are now drafted, published and recalled.** In
  `/admin panel`, open **Guide > Guide JSON Builder** or **New Members > Greeting Message
  Builder**. An upload is saved as a draft that members do not see. **Publish** makes it live.
  **Recall** takes it back from members and keeps it, and **Restore last published** brings it
  back. Each screen says what members see now and who did the last step.
- **The Info Board is drafted, published and recalled too,** in **Info Board > Board Builder** in
  `/admin panel`. Pick a channel and press **Publish**: the board is posted there. Publishing
  again updates the same message. **Recall** deletes the message and keeps the board, and
  **Restore last published** posts it again.
- **The same screen looks after the posted board.** **Update message** repairs it, and
  **Post message** posts it again if somebody deleted it. **Move message** puts it in another
  channel. If Discord refuses, the screen says what did not happen and has a button to try again.
- **You can prepare a greeting while New Members is disabled,** and publish it before you enable
  the feature. No greeting is sent until New Members is enabled.
- **Download gives you every saved version:** the draft, the published one and the recalled one.
- **The dashboard's Guide and Greeting builders do the same.** **Save draft** keeps your work
  without showing it to members, and **Publish**, **Recall**, **Restore last published** and
  **Clear** sit under the top bar, beside what members see now. Publish waits until your changes
  are saved, so what goes live is always what you see.
- **The dashboard's Info Board builder drafts, publishes and posts too.** Save a draft, pick a
  channel and press **Publish**. **Update message**, **Post message**, **Move message**,
  **Remove message** and **Remove old copy** are there as well, and say what happened in Discord.
  If Discord refuses after the board was saved, the page says so and keeps the button to try again.
- **Two admins can no longer overwrite each other's guide, greeting or info board.** If somebody else changed
  it while you worked, on the dashboard or in the admin panel, nothing is saved over it. Your work
  stays on the page, and you can load the latest version.
- **Your data export now lists the guides, greetings and info boards you handled as staff,** with the steps
  you took and when. The Privacy page and the Privacy Policy say so too.

### Changed
- **Publishing the guide replaces its Enable button.** Members can use the guide while one is
  published. With none published, the bot does not answer mentions, and an Open Guide button says
  privately that the server has no guide yet. If your guide was enabled, members see the same
  guide as before. If it was disabled, it is kept as recalled: press **Restore last published** to
  bring it back.
- **A server no longer gets a starter guide by itself.** The starter guide is offered on the
  Guide screen, and members see it once an admin publishes it.
- **The server overview and the settings page say whether a guide and a greeting are published.**
  The Guide switch is gone from the dashboard as well. A draft never counts as published.
- **Clear now removes every saved version, for good.** A published guide, greeting or info
  board has to be recalled first. Clear no longer brings back a default guide.
- **Saving an info board in the dashboard no longer changes what members see.** It is a draft
  until you publish it, and publishing updates the posted message at once.
- **The server overview says where your info board stands:** not built, a draft, posted, published
  but not posted, or recalled.
- **Post / Update Board is gone from the admin panel.** Posting, updating and moving the board
  are now part of **Board Builder**.
- **An info board you built but never posted is kept as a draft.** Pick a channel and publish it
  when you are ready.
- **Buttons on a recalled info board say that it was recalled,** if its message is still up. You
  can still take off a role you got from it.
- **Publishing and recalling count at once.** The next member who joins, or opens the guide, gets
  what is published at that moment.
- **Buttons on a recalled greeting say that it was recalled.** On a recalled guide, the next click
  closes the guide.
- **Send a Test Greeting sends your draft** if there is one, so you can look at it before you
  publish it.
- **Role buttons in a guide or an info board are checked when you publish or restore it.** An upload with a problem
  is saved as a draft, and you are told what to fix first.
- **`/privacy` says that your ID stays on the record of a guide, greeting or info board** you
  handled as staff, until the server's data is deleted, even if it is cleared.

### Fixed
- **Changes made in the Board Builder while a save is running are no longer lost.** If you kept
  editing and switched to another builder before the save finished, the newer changes vanished.
- **Dragging a page in the Guide builder now really moves it.** Members kept seeing the old order.
  A new or duplicated page also stays where the builder shows it.
- **A guide page with only a name and a description no longer blocks saving in the dashboard**
  after you open it.

## [Unreleased] - 2026-12-30 (the privacy texts name the IP address)

### Fixed
- **The privacy texts now say that the dashboard's log files hold your IP address.** `/privacy`
  said it is not stored. When you use the dashboard, its log files hold it beside your name and
  ID for a limited time. `/privacy`, the Privacy page and the Privacy Policy now say so. What is
  logged has not changed.

## [Unreleased] - 2026-12-30 (no more "Original message was deleted")

### Fixed
- **What you post with `/embed create` no longer carries an "Original message was deleted" line**
  above it. It now goes out as an ordinary message from the bot. Where the bot may not write in
  the channel it still posts the old way, so the line can still show there.

## [Unreleased] - 2026-12-29 (Clone Embed copies Components messages)

### Fixed
- **Clone Embed now also copies Components messages.** It used to say there was no embed to
  clone. Text, dividers, containers and pictures all come along, and the copy pings nobody.

### Changed
- **Clone Embed only copies messages TheCodex posted.** It is there to give you your own embed
  without the "Original message was deleted" line above it, so other bots' messages are refused.

## [Unreleased] - 2026-12-29 (who may ping whom)

### Added
- **Admins can let members ping others in a Components message.** The new Ping Rules setting, in
  `/admin panel` and on the dashboard under Embed Settings, says which roles and members may ping
  which roles and members, for example "Events Team may ping Events". Without a rule members still
  ping only themselves, and admins need no rule. @everyone and @here stay for admins who hold
  Mention Everyone.
- **Never Ping lists roles and members nobody can ping in a Components message,** admins included.
  Add @everyone to it to stop @everyone and @here as well.
- **Ping Channels sets where members can ping others:** only in the channels you list, or
  everywhere except those. Anywhere else they ping only themselves.
- **The builder still names every ping that will not notify anyone before you post,** and a ping
  that is not allowed never stops your message.

### Changed
- **Two admins changing the same list no longer undo each other.** For Embed Channels, Ping Rules,
  Never Ping and Ping Channels, a dashboard page that was left open is told that somebody else
  changed the list, and the admin panel changes only what you picked. After a save on the
  dashboard, settings you have not touched show what is stored now, and an edit made while a save
  is running is kept.
- **The privacy pages say that staff can name members in these settings.** Your ID is then part of
  the server's settings until staff remove it or the server's data is deleted. Your data export
  says which of them name you.

## [Unreleased] - 2026-12-29 (clearer permission warnings)

### Changed
- **The warning about a Question Ping Role the bot cannot ping now starts with the smallest fix:**
  allow the ping for the bot in that one channel. Letting every member mention the role comes
  second. The Grant permissions button is gone from this warning, because it would allow the ping
  in the whole server.
- **A Guide or Info Board page with many failing role buttons stays short enough to open.** It
  explains up to three of them in full and names the rest together.

## [Unreleased] - 2026-12-29 (where embeds may be used)

### Added
- **Admins can choose where members may use `/embed create`.** The new Embed Channels setting, in
  `/admin panel` and on the dashboard under Embed Settings, takes up to 25 channels: either only
  those are allowed, or every channel except those. It covers where the command is run and where
  the message is posted. A thread follows the channel it is in. Admins are never limited. With no
  channel listed, every channel is allowed, as before.
- **You can pick the channel your embed goes to.** The builder has a Channel button, for embeds and
  for Components messages. It starts on the channel you ran the command in and lists only channels
  you can post in. Your pick is kept with your unfinished embed.
- **The builder says when a ping will not reach anyone because of the bot.** If you may ping
  everyone or a role but the bot lacks Mention Everyone in that channel, you see it before you post.
- **A reminder for admins:** Embed Settings, and the list of settings it is in, now say to set Embed
  Channels before giving members an embed tier.

### Changed
- **You need to be able to write in a channel yourself to post an embed there.** Until now
  running the command in a channel was enough. For a voice channel's chat you also need to be
  able to join it.
- **The Channel button only offers channels where you may use commands,** so it cannot get round a
  server that keeps commands out of a channel. Admins are not limited by this.
- **Only admins can post embeds in announcement channels:** the server's Announcement Channel and
  every channel of Discord's announcement type.
- **@everyone and @here in a Components message follow your permissions in the channel it is posted
  to.** A ping you may not make shows as text and never stops the post.

## [Unreleased] - 2026-12-29 (the Guide switch, Change History, quieter logs)

### Added
- **Change History now shows when someone saves the guide, the greeting or the Info Board in the
  dashboard builder,** and who did it. Until now only uploads in the admin panel were listed. It
  says that the content changed, not what changed, and a save that changed nothing is not listed.

### Changed
- **Clearing the Question Channel in the admin panel no longer switches Daily Questions off.** It
  only clears the channel, as the dashboard already did, so you can pick a new one right away.
  Nothing is posted until you do, and the page says so.
- **Switching the Guide off now switches all of it off.** Until now only mentioning the bot
  stopped working. The Open Guide button on a greeting now says the guide is switched off, and a
  guide somebody still has open closes the next time it is clicked. If your greeting has an Open
  Guide button, keep the Guide switched on in `/admin panel` or on the dashboard.
- **A role button you take out of the guide stops giving its role right away,** also for someone
  who still has the old page open, as on the Info Board. They can still remove the role from
  themselves.
- **`/whitelist` no longer gives the Whitelist Role while New Members Processing is switched
  off.** You can still put people on the list, and the card says no role is given. Somebody
  already in the server who was listed while it was off gets the role only if you remove them and
  add them again.
- **On a newly added server, picking the Announcement Channel is now enough to get discussion
  threads.** Thread Auto-Create used to start switched off there. Servers that already use the bot
  keep their setting; if your threads never opened, switch Thread Auto-Create on.
- **The bot's technical logs no longer record how you voted** on a daily question or a suggestion.
  A daily question pick was written there even while you had paused data collection. When something
  goes wrong for you, the log keeps your user ID, so we can find the fault if you report it.
- **Saving a setting in the admin panel without changing it no longer adds an entry to Change
  History.**
- **Holiday Artwork now says what it covers:** the pictures in the bot's messages. The bot's own
  avatar and banner change for the holidays in every server, whatever this setting says.

## [Unreleased] - 2026-12-28 (who a Components message can ping)

### Changed
- **A Components message you build with `/embed create` no longer pings everyone it names.** It
  can notify you if you mention yourself. Only admins (Manage Server, or a role under Panel
  Access) can notify other members and roles with it, and `@everyone` and `@here` also need the
  Mention Everyone permission in that channel. Any other mention still shows in your message, it
  just notifies nobody, and the builder tells you which ones before you press Post.

## [Unreleased] - 2026-12-27 (privacy: Codex keeps its promises and keeps less)

### Changed
- **Codex no longer keeps a link to your avatar.** The main site stopped showing members'
  pictures on its home page, and nothing else used the link.
- **Pausing the member snapshot for just one server now works.** Before, only the choice
  for all servers stopped it.
- **Codex keeps less about you.** Its copy of your server profile no longer holds your
  permissions, boost date, account age, voice channel, top role or whether you own the
  server. The channel records no longer list who is in a voice channel or which members a
  channel's permissions name.
- **If Codex cannot check your privacy choices for a moment, it treats you as paused.**
  Nothing is recorded until it can read them again, and a suggestion you send in that
  moment is posted anonymously. Messages about a vote or question that was not saved now
  say this plainly and ask you to try again in a minute if you have not paused anything.
- **When you have paused data collection, a suggestion you send is now truly anonymous:**
  nothing records who sent it, not even for server staff. Older records of this kind are
  being removed. Pausing while the "similar suggestions" question is open counts too.
- **The Anonymous option on suggestions now says exactly what it does:** it hides your name
  from other members, while server staff can still see who sent it.
- **Exporting or deleting your data now also covers when you joined or left a server and
  any guide you have open.**
- **After you leave a server, the profile Codex kept for you there is deleted
  automatically about six months later.**
- **When a question you submitted moves to the question bank all servers share, your ID is
  removed from it.**
- **When a server's data is deleted, votes on suggestions whose author had erased them now
  go too.** Delete Server Data also lists everything it keeps, including members'
  suggestion totals.
- **If a temporary problem stops Codex from checking a server's approved list, a new
  account that gets removed is now told so and asked to try again,** and staff see the
  reason in the server's audit log.
- **"Not Interested" on the question reminder no longer promises to stay quiet when your
  answer could not be saved.** It tells you it may ask again.
- **The Privacy page, the privacy policy and `/privacy` now list exactly what is stored,**
  what pausing stops, what an export holds and what stays after you delete your data.

## [Unreleased] - 2026-12-26 (one word for a setting that is not set)

### Changed
- **The Guide Builder no longer opens empty on a server that has not written a guide.** It
  now opens with the starter guide your members already see, and says so. Nothing is saved
  until you press Save, so you can keep it as it is, change it, or leave without touching
  anything.
- **The starter guide is now a guide to the guide.** Each section shows a feature in use
  (formatting, boxes, sections, buttons, dropdown menus, pages inside pages, names that
  fill themselves in) and says what servers use it for. Servers that already saved or
  opened their guide keep the one they have. The panel's Download Template hands out the
  new one.
- **A closed guide no longer points to the bot's support server.** When a guide closes after
  10 minutes without use, its card now only says to mention the bot to open it again. The
  guide belongs to your server, so the support server could not have answered questions
  about it.
- **A Guide that is switched on no longer reads "Needs setup" on the dashboard.** With no guide
  of your own written, the bot serves its starter guide, so the overview and the settings page
  now read "Enabled" with "Starter guide, not yet edited".
- **A setting that has no value yet now always reads "Not set",** in the admin panel and on the
  dashboard. The same empty channel or role used to read "Not configured", "Not assigned" or
  "-- not set --" depending on the screen. A list with nothing in it still reads "Empty". Only
  the words changed, no setting did. The Info Board's line on the panel's first screen follows
  it too: with no board built it reads "Not set", as the board's own page does.
- **The daily question feature is now called "Daily Questions" everywhere:** in the admin panel,
  on the dashboard, in `/help`, in `/privacy` and on the privacy pages. "Would You Rather" is the
  name of one of its question types, beside questions with answers and open-ended ones. Its
  settings follow: "Question Channel", "Question Ping Role", "Question Schedule", "Question
  Category", "Thread Settings" and "Cleanup". Your settings, votes and stats are unchanged.
- **The `/wyr` commands are now `/question`:** `/question submit`, `stats`, `notify`, `results`
  and `leaderboard` do what they did before. `/wyr` itself is gone.
- **Switching embeds off now switches off every embed command.** Until now the switch on Embed
  Settings stopped `/embed create` only. Now it also stops `/embed edit`, the Clone Embed
  right-click command, and the lists `/embed colors` and `/embed features`, for admins too.
  Anyone who tries is told embeds are switched off and where an admin turns them back on. A
  builder or clone screen that was already open stops as well: nothing can be posted, changed or
  copied from it. Nothing is deleted. Posted embeds, unfinished ones and every embed setting stay
  as they are, and switching embeds back on brings everything back. The usual time limits still
  run: an hour to edit your own embed, a day for an unfinished one. On a server where embeds were
  never set up, all of these commands now say so and point to the setting, as `/embed create`
  does. Your own page on the dashboard now tells the two apart as well: it says embed creation
  is switched off when an admin switched it off, and not set up only when it never was.

### Fixed
- Skip First Post now works on servers that have posted daily questions before, and its
  confirmation says when posts begin: tomorrow at the scheduled time.
- The Guide Builder now tells you before you save when a page is too big for one Discord message,
  when there are more top-level pages than the Home menu can list, or when a button points at
  something that is not a real channel or role ID. Pages can be dragged or duplicated down to the
  fifth level, the same as the + button. Guides already saved keep working.
- The Board Builder's upload instructions now mention that a button or menu option can also put a
  member in one of TheHost's houses.
- View Status and the dashboard now say when a Greeting Channel is set but no greeting message is
  saved, instead of showing Greeting Messages as Enabled while nothing is posted.
- When two of your embed colors share a name, you can now use both. Before, one of them was
  refused or dropped when you posted.
- `/help` still opens when Discord refuses a page's picture: you get the page without the picture
  instead of an error.
- Suggestions View Status lists the statuses in review order, from Pending to On Hold, and no
  longer fails to load when an old suggestion has no status.
- View Status on Suggestions no longer shows zeros or an unset channel when the database cannot be
  read. It says the information could not be loaded.
- Changing a suggestion's status now tells you when its post could not be updated. The status
  itself is saved.
- Change History now shows who changed a suggestion's status, from what to what.
- Changing the Suggestion Channel no longer leaves older suggestions behind. Their posts still
  update, and the panel's link opens the right channel.
- The server guide no longer fails to open its Home page when a top-level page has no position
  set.
- The Guide Builder on the dashboard now points out an empty page straight away, instead of only
  when the save fails.
- Skip First Post now tells you when it could not be saved, and lets you try again.
- `/embed colors` now lists every color in a set, even when two share a name.
- The help page now mentions that guide buttons can also put you in one of TheHost's houses.
- Changing a suggestion's status now also updates the name of its discussion thread when that
  thread has been archived.
- Updating a suggestion that was just deleted now says it no longer exists, instead of reporting
  it as updated.
- The Suggestions status page now counts suggestions without a category under Other instead of
  showing "None".
- On the dashboard overview, a waiting suggestion now opens the right post even after the
  Suggestion Channel was changed.
- When you press a house button and the connection drops at the wrong moment, the bot now tells
  you your choice may have gone through instead of telling you to try again.
- Skip First Post now only ever skips the day you press it on. Before, switching Daily Questions
  off that day, or the bot being offline, could make a later question go missing.
- The guide, info board and greeting builders now check your work the same way saving does, so
  something the builder calls fine is no longer refused when you press Save. Text with emoji is no
  longer called too long when it fits.
- Joining a house from a button now always gives you an answer, even when the reply from the games
  bot arrives damaged.
- Exporting suggestions from the admin panel now works. The Export button on the Suggestions page
  always answered that there was nothing to export, even when the server had suggestions; it now
  sends you the CSV or JSON file, with the newest 1000 when there are more, and text that looks
  like a spreadsheet formula kept as plain text.
- Uploading a guide or Info Board in the admin panel now checks the roles its buttons give, as the
  dashboard does. A file with a new button for a role the bot should not or cannot hand out, such
  as a role with moderator powers or one above the bot, is refused with the reason and nothing is
  saved. Roles already on your saved guide or board never block an upload. The dashboard also
  catches such a role when its id is written with extra zeros in front.
- When a guide or Info Board uploaded in the admin panel is refused because the bot is missing the
  Manage Roles permission, the message now has a "Grant permissions" button, as the dashboard's
  does.
- An Info Board role button whose role ID was typed with extra zeros in front now gives the role
  instead of saying the board no longer offers it, and open permission problems for roles written
  that way, or with stray spaces, now show on both the admin panel and the dashboard.
- The dashboard's guide and board builder now shows the right role for a button whose role ID was
  typed with extra zeros in front, instead of showing no role chosen.

## [Unreleased] - 2026-12-25 (the last names that differed)

### Changed
- **The record of who changed what is called "Change History" everywhere:** on its own page, in
  the staff copy of an anonymous suggestion, in `/privacy` and on the privacy pages. Only the
  name changed. What is recorded, for how long and who can see it are the same.
- The form for a new color set is titled "Create a set", like the option that opens it, and the
  text you see before setting one up asks for the "Default color", as the setting is called.
- Notices about the whitelist call it "Whitelist", as the status screens do.
- **The same number now has the same name everywhere.** The admin panel, the dashboard's
  settings page and the server overview used to call one count by different names. For example,
  "Suggestions received" and "Submitted all time" are now "Total Suggestions", "Boosters" is
  "Active Boosters", and "Suggestions waiting" for the daily question is "Member questions
  waiting". The settings page also shows the number of pending suggestions once, not twice.
- On the dashboard's settings page, the box that shows what is set now is headed "Current
  setup", so it can no longer be mistaken for the "Set up" state beside a feature.

### Fixed
- **WYR Settings no longer reads "Enabled" while there is no question to post.** The dashboard's
  settings list now says "Needs setup", like the server overview, and View Status in the admin
  panel says that nothing can be posted and which setting to look at.
- The server overview now also says "Needs setup" when the daily question is set to use only the
  shared bank and that bank is empty, even if your server has questions of its own.
- **"Needs setup" now also shows when there are questions, but none your server would post.** For
  example, when they are all of a type you switched off, or outside your WYR Category. The server
  overview says which it is, and View Status in the admin panel names the setting to look at.
- "Questions available" on the server overview now counts only the questions your server can post.
  It used to add your own questions even when only the shared bank is used, and questions of a
  type or category you do not post. "Used" and the time left now go by the same questions.
- Saving the daily question's settings twice in a row, or while the settings page is still
  loading, can no longer bring back an older state in the settings list.

## [Unreleased] - 2026-12-25 (screens, forms and builders use the settings' own names)

### Changed
- **The dashboard's settings page is now titled "Server Configuration",** like the admin panel
  in Discord. The tab is still called "Settings".
- **Every screen and form in the admin panel is titled with the name of the setting you
  opened.** For example, the "Tag Tracker Settings" screen is now "Tag Tracker", and the form
  for a tier's limit says "Tier 1 Limit" instead of "Character Limit".
- **The three builders on the dashboard have the names they have in the settings:** Guide JSON
  Builder, Greeting Message Builder and Board Builder. The builder page and the buttons that
  open it all use them, and so do their Docs pages, which now also name the panel's buttons as
  you see them.
- **Suggestions, Info Board, Announcements and Panel Access Roles now read "Set up" or "Needs
  setup",** because they have no switch to be enabled or disabled. The settings page and the
  overview now go by the same rule. Panel Access Roles shows this where it used to show a number; the
  number is still in the box beside the settings. An Announcement Channel with Thread
  Auto-Create off now counts as set up, and the overview tells you that it is off.
- A feature that is switched on but still misses something now reads "Needs setup" in the
  settings list, where it used to read "Set up".
- The number of private responses on your Info Board is called "Private responses" everywhere,
  and the test greeting screen says "Greeting Messages", as View Status does.
- The Delete Server Data screen and the usage counts call each feature by its settings name,
  and that screen now says the "change history" is kept, the name its page has on the dashboard.
- `/help` calls the Auto-Kick setting by its full name, "Auto-Kick New Accounts", and the Guide
  JSON Builder's Docs name the Page Tree and the button actions as the builder shows them.

### Fixed
- **The upload instructions now name the button you really see,** for example "Upload Board
  Builder" instead of "Upload JSON".
- **Picking or clearing the Tracked Role or the Boost Log Channel in Discord, and refreshing
  the server tag, are now listed under those names in the Change History,** as they are when
  you change them on the dashboard. Changes made before this update keep their old name.
- **The overview no longer says an Info Board or guide "Needs setup" when it could not load
  them.** It now says nothing about the board, and shows the guide as enabled, until it can.

## [Unreleased] - 2026-12-25 (status screens use the settings' own names)

### Changed
- **Every status line now calls a setting what its settings entry calls it.** The View Status
  screens in the Discord admin panel, the "Set up" list beside the settings on the dashboard
  and the dashboard's overview all use the same names, for example "WYR Channel",
  "Drops Channel" and "Tracked Role", where they used to have names of their own.
- **A switch reads "Enabled" or "Disabled" everywhere,** instead of "On", "Off", "Yes" or
  "No". The buttons that switch the Tag Tracker, the Boost Tracker and Free colors now say
  "Enable" and "Disable".
- **WYR View Status shows the WYR Category in its own words,** for example "SFW" instead of
  "sfw".
- When a setting is locked because its feature is off, the note names the feature as the
  settings do: "WYR Settings" and "New Members".

### Fixed
- **The overview now warns you when Updates & Drops has no Drops Channel.** It used to look
  at the Tracked Channels, so a server could be told all was well while no drops were posted,
  or be told to set something up when nothing was missing.
- **The number of suggestions waiting is now the real number.** The dashboard never counted
  more than five.
- **Three counts on the dashboard now say what they count.** "Drops posted" is "Posts in
  tracked channels", because every message there is counted. "Starter role" is "Whitelisted
  Members", the people on the whitelist. "Boosts" is "Boosters", the members boosting now.
- **The Mixed choice of the WYR Category now says what really happens.** The daily question
  stays safe-for-work unless its channel is age-restricted.
- **Switching Updates & Drops on or off in Discord is now listed as "Updates & Drops" in the
  Change History,** as it is when you do it on the dashboard. Until now it was listed as a
  change to the Drops Channel. Changes made before this update keep their old name.

## [Unreleased] - 2026-12-25 (the same choices in the admin panel and on the dashboard)

### Changed
- **Settings you pick from a list now offer the same choices, in the same words, in the
  Discord admin panel and on the dashboard.** What you have already chosen stays as it is.
  - **Where Questions Come From** offers "Shared bank and this server's own", "This server's
    own only" and "Shared bank only", in that order on both sides.
  - **WYR Category** reads "SFW", "NSFW" and "Mixed" on the dashboard too, and the number of
    suggestions a member may have waiting is a plain number.
  - **Holiday Artwork** in the admin panel is now "Enabled" or "Disabled", like every other
    switch, instead of "On" or "Off".
  - The dashboard's overview pages say "Open-ended question", as the setting does, instead
    of "Open-ended".
- **The dashboard now explains the choices.** The short explanations the admin panel shows
  for the question types, the question source and the WYR category are on the dashboard as
  well, next to the choice they belong to.

### Fixed
- **The NSFW choice now says what really happens.** The daily question stays safe-for-work
  unless its channel is age-restricted; the old text said only not-safe-for-work questions
  would be posted.
- **The note beside Member Suggestions on the dashboard is now correct.** It said every
  suggestion goes to a review channel. Without a review channel, suggestions wait in the
  admin panel.

## [Unreleased] - 2026-12-25 (Change History uses the settings' own names)

### Changed
- **The dashboard's Change History page now uses the same names as the Discord admin panel
  and the settings page.** Each change shows the feature and the setting it belongs to, for
  example "WYR Settings" and "Post Hour", whether it was made in Discord or on the
  dashboard. The Section filter lists the same features in the same order as the settings,
  and the chart counts changes per feature. Hold your pointer over a name to see how the
  change was recorded.

### Fixed
- **Picking a section on the Change History page now finds the changes made in Discord
  too.** Most changes made in the admin panel were missing as soon as you picked a section,
  and they showed an internal name in the table. This also fixes the changes already in
  your history.
- **Role and channel ids in the Change History are now shown exactly.** For changes made in
  the admin panel, the last digits of an id could be wrong on the page.

## [Unreleased] - 2026-12-25 (fixes across the bot)

### Fixed
- **Suggestions keep working when their discussion thread cannot be opened.** Votes and status
  changes now reach the post, and staff get their copy.
- **The Free Gaming Drops button in the greeting shows the current drops.** It always said there
  were none.
- **A daily drops post that could not be sent is tried again the same day** instead of being
  skipped until tomorrow, and Test Drops says when a post failed or the feature is off.
- **The daily question counts as used even when its thread fails,** so it does not come back too
  soon. `/wyr results` only shows questions posted in your own server, and a suggested question
  that a reviewer left half-decided can be picked up again after 10 minutes.
- **Whitelisted new accounts are treated as promised.** They get the Whitelist Role on joining
  with Auto-Kick off too, a short database hiccup no longer gets them kicked, and after the role
  setting changes, the role they were really given is the one taken back.
- **The member number in greetings is right** after a restart and in a Test Greeting, and the count
  of active voice channels is current.
- **Accounts that keep rejoining are not messaged every time,** whatever age the server asks for.
- **Moving guide pages in the dashboard builder now changes their order in Discord.**
- **The info board is never posted twice.** If the bot cannot read the board it already posted, it
  says so. A member picture on the board shows the server's icon.
- **`/embed colors` works with very large color sets,** and Clone Embed only posts where you can
  write yourself.
- **`/help` opens when one of its pictures is missing,** and its Admin page and the quick setup
  guide describe the panel as it is now.
- **An announcement with only a picture gets a thread named "Discussion".**

## [Unreleased] - 2026-12-24 (the same descriptions in the admin panel and on the dashboard)

### Changed
- **Every setting is now explained in the same words in the Discord admin panel and on the
  dashboard.** Until now each side had its own description of most settings, and some
  settings were explained on one side only. Now there is one description per setting,
  shown on both, mostly the admin panel's wording. So a few settings and pages on the
  dashboard read differently than before, and some settings that had no explanation on one
  side now have one there. Where you use a setting differently on each side (the admin
  panel's upload buttons, the dashboard's builder), each side still tells you how it works
  there.

### Fixed
- **The dashboard no longer mentions a `/guide` command that does not exist.** The Guide
  settings now use the admin panel's words, and the Guide Channel setting says that leaving
  the channel empty lets the guide answer in any channel.
- **The dashboard's Tracked Channels setting no longer says the wrong thing.** It said each
  channel keeps a running list of drops. In fact the bot counts the drops posted in those
  channels for its statistics, which is what the admin panel always said.

## [Unreleased] - 2026-12-24 (Embed Settings refuses a tier with no roles)

### Changed
- **Embed Settings now refuses a tier that has no roles, and says why.** Giving a feature
  or a color set a tier that no role unlocks used to save anyway and then warn you. Now
  nothing is saved, and the message names the tier and tells you to give it a role in
  Role Tier Mapping first. This works the same in the Discord admin panel and on the
  dashboard, and it uses the same words as the description limit, which already worked
  this way. A tier that was already saved is never refused, and you can always remove a
  tier or clear the setting.
- **A feature cannot be left with only tiers that have no roles.** A feature limited to
  tiers nobody holds is open to everyone, so taking away its last tier that has roles
  would quietly open it. That save is now refused in the Discord admin panel and on the
  dashboard, and the message says why. To open a feature to everyone on purpose, clear it.
- **The message for a description limit on a tier with no roles is shorter.** It is now
  the same one sentence used everywhere else.
- **A tier that is still in use keeps its last role.** If you take the last role off a
  tier while its description limit, a Feature Access setting or a color set still uses
  that tier, nothing is saved and the message lists what still uses it. This works the
  same with the Clear button in the Discord admin panel and on the dashboard. On the
  dashboard you can take the tier off its description limit and its Feature Access
  settings in the same save; a color set has its own Save Color Sets button, so save that
  first. In the panel, remove them first and then press Clear. If the bot cannot check what uses the tier at that moment, it
  refuses and asks you to try again, so nothing is left half set up.

## [Unreleased] - 2026-12-24 (house buttons in the guide and the greeting)

### Added
- **The server guide and the greeting message can put you in a house too.** A server that
  runs Houses in The Host can now add "join this house" buttons and dropdown options to its
  guide pages and its greeting, as it already could on the info board. They work the same
  everywhere: the server's house rules apply exactly as with `/house join`, and the answer
  comes back privately. If Houses is switched off, or The Host cannot be reached, you are
  told so and nothing changes.
- **The guide and greeting builders have the new choice.** Admins pick "Join a House" and
  then the house's role, on the dashboard or in a guide or greeting file
  (`"action": "house"`).

## [Unreleased] - 2026-12-24 (feature usage by name)

### Changed
- **The Feature usage box on your server overview now names each feature and counts
  what was actually done.** It used to list raw internal names and count every button
  press, including paging back and forth. It now shows features by name (Guide, Would
  You Rather, Info Board and so on) and counts the things members actually did, such as
  a vote cast, a role given or a page opened. The new counts start from 2026-12-07, so
  until there are 90 days of them the box says the date counting started. Older figures
  from the previous counter are not carried over.

## [Unreleased] - 2026-12-24 (unsaved color sets on the settings page)

### Fixed
- **The Embed Settings page no longer says everything is saved while your color sets
  are not.** Color sets have their own Save button further up the page. The bar at the
  bottom used to read "Everything here is saved" even with color set changes waiting;
  it now says your color sets have unsaved changes and points you to Save Color Sets.
- **Clearer names for screen reader users in the guide and board builder.** The box for
  renaming a page or a response now says which one it renames, and the box for a new
  response says that is what it names.

## [Unreleased] - 2026-12-24 (a removed bot shows on the dashboard within seconds)

### Fixed
- **A server the bot was removed from stops showing as added on the dashboard within
  seconds.** Before, after the bot was removed from a server, the dashboard could keep
  showing that server as added, with its settings, for up to five minutes. It now shows
  it as not added within about 15 seconds, so you can invite the bot again straight away.

## [Unreleased] - 2026-12-23 (old info board buttons after a reset)

### Fixed
- **An old info board can no longer hand out roles after the board is gone.** When a
  server's board was deleted or its data reset, the message already posted stayed in
  the channel, and its role buttons still gave their roles. A press now gives nothing
  and says the board is no longer set up. The same goes for an older copy of a board
  that was edited since: a button for a role the board no longer offers gives nothing.
  A role the board gave earlier can still be taken off with the same button, and
  posting the board again makes the buttons work again.

## [Unreleased] - 2026-12-23 (a note missing since 2026-12-07)

### Added
- **Feature use is counted per server, never per person.** Since 2026-12-07 the bot counts
  how many times each of its commands and buttons is used in each server, per day, so we can
  see which parts of it get used and look after them. It does not record who used anything,
  and the counts are deleted after about 13 months. A small number of Empire of Shadows staff
  can see these counts along with each server's name and member count. The privacy policy
  explains this. This went live on 2026-12-07 and should have been noted here then.

## [Unreleased] - 2026-12-23 (settings field names for screen readers)

### Fixed
- **Screen readers now read each field's name on the dashboard's settings pages and in the
  Greeting, Guide and Info Board builders.** Before, a screen reader announced a dropdown,
  text box or list of checkboxes without saying which setting it was. Each field is now
  tied to its name, and any explanation or error shown under it is read out too. In the
  builders this covers every box in the properties panel (text, buttons, menu options,
  pictures), the page list's rename and filter boxes, the reply list's name boxes and the
  help topic picker. Nothing looks different.

## [Unreleased] - 2026-12-23 (dashboard when Discord cannot be reached)

### Fixed
- **The dashboard no longer fails with a server error when Discord cannot be reached.**
  If Discord did not answer at all (a dropped connection or a timeout), a page or a save
  that needed to ask it something could fail outright. It now behaves as it already did
  when Discord answered with nothing useful: the page still loads, a list that could not
  be read comes up empty, and a save that could not be checked says so and can be tried
  again.
- **The same now holds when Discord answers with something unreadable.** On the rare
  occasion Discord's answer arrives garbled, the dashboard treats it the same way
  instead of failing with a server error.

## [Unreleased] - 2026-12-23 (color sets on the dashboard)

### Added
- **Color Sets can now be managed on the dashboard.** Under Embed Settings you can set the
  server default color, switch Free colors on or off, create color sets, add or remove
  colors, choose which tiers and roles can use each set, clear assignments that no longer
  do anything, and delete sets, with the same names, limits and messages as in
  `/admin panel`. Your changes are kept as a draft until you press **Save Color Sets**, so
  nothing changes on the server until you do. If the save includes something that cannot
  be undone (deleting a set, removing colors, clearing assignments, or turning Free colors
  on), you are asked to confirm once, with each change listed. If something cannot be
  saved, the message appears on the set it is about and everything you typed stays.
- A server setting its first default color on the dashboard gets the same starter
  palettes as in `/admin panel`.

## [Unreleased] - 2026-12-23 (color set names)

### Changed
- **A new color set needs a name of at least 2 characters.** Creating a color set in
  `/admin panel` with an empty name, a name of only spaces or a single character is now
  refused with a "Name Too Short" notice, and **Try Again** brings back what you typed.
  Color sets you already have keep their names.

## [Unreleased] - 2026-12-23 (embed limits and feature names)

### Fixed
- **A tier's description limit can always be cleared in `/admin panel`.** Once a tier had
  lost all its roles, its saved limit could no longer be opened, so it could not be removed
  there. Now a tier with a saved limit always opens: empty the box to clear it. Typing a new
  limit for a tier with no roles is still refused with the "Tier Not Configured" notice,
  and a tier with no roles and no saved limit is refused as soon as you pick it, as before.
- **A limit can no longer be saved for a tier that lost its last role while the box was
  open.** If someone removes a tier's last role (in the panel or on the dashboard) while you
  are typing its limit, saving now shows the "Tier Not Configured" notice instead of saving
  a limit that would do nothing.

### Changed
- **Description limits now come only from tiers and the server default.** An older,
  hidden kind of limit set on single roles could not be seen or changed in `/admin panel` or
  on the dashboard, but still counted. It is gone: a member's embed text limit is now the
  highest limit of their tiers, or the server default when none of their tiers has a limit.
  On a server that still had such a role limit saved, a member who relied on it now gets
  their tier's limit or the default instead, which can be more or less text than before.
- **"What can I use" on the dashboard now names the embed builder parts the same way
  `/admin panel` does** in Feature Access (for example "Basic Embed", "Images" and
  "Components Message"), so members and admins see one set of names.

## [Unreleased] - 2026-12-23 (dashboard pages open at the top)

### Fixed

- **A dashboard page now opens at the top.** Moving to another page, or to another entry of the settings page, used to keep the spot you had scrolled to on the last one, so the new page could open part way down. Going back or forward in your browser still returns you to where you were.

## [Unreleased] - 2026-12-23 (Embed Settings on the dashboard)

### Added
- **Embed Settings can now be changed from the web dashboard too,** under WYR Settings in
  the settings list, the same order as in `/admin panel`. Switch `/embed create` on or off,
  choose which roles unlock each tier, set the description limits, and choose which tiers
  may use each part of the builder. The dashboard follows the same rules as the panel and
  refuses the same things in the same words: a limit has to be a whole number from 1 to
  4000, a tier holds at most 25 roles, and a tier with no roles cannot have its own limit.
  Giving a tier its first role switches embed creation on, as it does in the panel, unless
  you switch it off in the same save. A limit left on a tier that has since lost all its
  roles can still be cleared there. Color sets are still set up in `/admin panel` for now.
- The dashboard's home page shows Embed Settings in its feature list, with how many tiers
  have roles.

## [Unreleased] - 2026-12-23 (every setting in both places)

### Added
- **Settings that were only on the dashboard are now in `/admin panel` too:**
  - Under WYR Settings > WYR Thread Settings, "Thread Name & Message (Polls)" and "Thread
    Name & Message (Open-Ended)" set the discussion thread's name and first message for poll
    and open-ended questions, the same way the existing one does for Would You Rather
    questions.
  - Under New Members, "Whitelist Role Name" lets you name an existing role for the
    whitelist instead of picking it. Like the other New Members settings, it shows once New
    Members is switched on.
  - Under Suggestions, "Admin Channel" picks where staff get a copy of each new suggestion.
- **Holiday Artwork can now be switched on or off from the dashboard,** at the top of the
  settings list, as it already could in `/admin panel`.

### Changed
- **The Admin Channel now has to be a channel TheCodex can post in.** In `/admin panel` and
  on the dashboard alike, picking a channel where the bot cannot see, send or embed is
  refused with the permissions it is missing, so the staff copies never quietly fail to
  arrive. The dashboard now also explains what the Admin Channel is for.
- **Opening the dashboard's settings without choosing an entry now starts at the top of
  the list,** Panel Access Roles, instead of WYR Settings.

### Fixed
- **A suggestion is no longer answered with an error when the staff copy cannot be
  delivered.** The suggestion was already posted; now the member is told so. When the copy
  could not be posted because TheCodex is missing a permission in the Admin Channel, the
  Suggestions page in `/admin panel` and on the dashboard says so, with a button to grant
  what is missing, until a copy gets through again.

## [Unreleased] - 2026-12-23 (the dashboard matches the admin panel)

### Changed
- **The web dashboard's settings now follow the same order and names as `/admin panel`.**
  The list on the left runs Panel Access Roles, then Feature Configurations (New Members,
  Guide, Info Board, Announcements, Updates & Drops, Suggestions, Trackers, WYR Settings),
  then a Danger Zone heading. Inside each feature the settings are grouped and named as
  they are in Discord, so "Mapping Cleanup" is now "WYR Cleanup", "Screening" is "General
  Settings", "Tracker Channels" is "Tracked Channels", and so on.
- **Guide and Info Board are two separate entries** on the dashboard, as they are in
  Discord, each with its own builder link (Guide JSON Builder and Board Builder). The
  greeting's builder link is now called Greeting Message Builder.
- **Every on/off switch for a whole feature now simply reads "Enabled".**
- **Would You Rather's Member Suggestions now sit inside the Question Bank group,** as in
  Discord, so they are hidden while Would You Rather is off, and their own settings stay
  hidden until Member Suggestions are switched on.
- **The dashboard has a Delete Server Data entry under Danger Zone** that explains exactly
  what is deleted and what is kept. The delete itself is still done from `/admin panel` in
  Discord (it needs Manage Server); the dashboard only points the way.
- **Saving an entry only sends the settings that entry shows.** On Suggestions the two
  buttons are now "Save Suggestion Channel" and "Save Admin Channel".
- **The dashboard home page's feature list uses the same names and order,** and the Info
  Board there now links to its own settings entry.

## [Unreleased] - 2026-12-23 (the admin panel in a new order)

### Changed
- **The `/admin panel` front screen lists everything in a new order.** Panel Access Roles
  and Holiday Artwork stay at the top. Under Feature Configurations the features now run
  New Members, Guide, Info Board, Announcements, Updates & Drops, Suggestions, Trackers,
  WYR Settings and Embed Settings. Inside each feature nothing moved.
- **Delete Server Data has its own place at the bottom,** under a new Danger Zone heading,
  so it is kept apart from everyday settings.

## [Unreleased] - 2026-12-23 (a feature's settings appear once it is on)

### Changed
- **A feature's settings stay out of the way until you switch it on.** In `/admin panel`,
  the pages for Would You Rather, Member Suggestions, New Members, Updates & Drops and the
  Guide now show only what the feature does, any notes and the Enable button while the
  feature is off. Press Enable and the page fills in with every setting, exactly as before,
  including View Status, the greeting Test, Browse Whitelist and the sub-menus. Press
  Disable and they tuck away again. The Drops Channel, Tracked Channels, Tag Tracker and
  Boost Tracker screens work the same way: their pickers and Clear buttons appear once the
  feature is on.
- **The web dashboard works the same way.** While a feature is off its section shows only
  its on switch; switch it on and every setting appears. The greeting and guide builders
  show only a line asking you to switch the feature on first.
- **Switching a feature on always works.** Something you saved earlier can no longer stop
  you. If a saved setting needs attention (for example Auto-Kick New Accounts left on while
  the bot cannot kick members, or a channel the bot cannot post in), the feature still
  switches on and its page tells you right away what is missing, with a Grant permissions
  button to fix it. On the dashboard the same message appears after you save.
- Your saved settings are kept while a feature is off. Nothing is deleted, they are only
  hidden.

## [Unreleased] - 2026-12-22 (start a server over from scratch)

### Added
- **Delete Server Data in the admin panel.** Server admins with the Manage Server permission
  can now wipe everything the bot stores for their server from `/admin panel`, without
  removing the bot. Every setting goes back to its default, so Would You Rather, New Members,
  Member Suggestions, the Guide and the trackers switch off and Panel Access Roles are
  cleared. The questions, votes, leaderboards, suggestions, guide, info board, color sets and
  stored records go too. The admin audit log, each member's own privacy choices and messages
  already posted in Discord are kept. You confirm by typing the server's ID, and it cannot be
  undone. Members who can open the panel through a Panel Access Role but do not have Manage
  Server cannot use it.

## [Unreleased] - 2026-12-22 (settings stay safe during a database hiccup)

### Fixed
- If the bot briefly could not read a server's settings and something was saved at that moment, the server's other settings could be put back to their defaults. The bot now refuses that save instead, so nothing is lost.

## [Unreleased] - 2026-12-22 (switches that guide you before you press them)

### Changed
- **A switch the bot cannot honour is greyed out before you touch it.** In the admin panel
  and on the web dashboard, every switch is now checked ahead of time against the bot's
  server, category and channel permissions. If the bot could not do the job, Enable is greyed
  out and the page says what is missing, with a Grant permissions button beside it. Once you
  grant it, the dashboard checks again and unlocks the switch by itself. A switch that is
  already on can always be switched off.
- **A feature's settings can only be changed while the feature is on.** While Would You
  Rather, Member Suggestions, New Members Processing, Updates & Drops, Tag Tracker, Boost
  Tracker or the Server Guide is off, its settings are locked, and the page says to switch it
  on first. This stops settings like Auto-Kick being switched on while New Members Processing
  is off, where they would quietly do nothing. The same goes for the dashboard's Greeting
  builder (New Members Processing) and Guide builder (the Server Guide): while the feature is
  off, the builder shows why and saves nothing. The Info Board builder is always open.
- **Switching something off or clearing it always works, even while its feature is off.**
  If a setting saved earlier is what keeps a feature from switching on (for example
  Auto-Kick New Accounts left on while the bot cannot kick, or a Greeting Channel the bot
  cannot post in), the note beside the switch now names that setting, and you can switch
  it off or clear it right there without switching the feature on first. In the admin panel
  that is the setting's Off choice or Clear (Tag Tracker, Boost Tracker and the Drops
  Channel now have a Clear button too); on the dashboard a locked section shows a button for
  each setting you can still switch off or clear. Then the feature switches on normally.
  (Changed 2026-12-23: a saved setting no longer keeps a feature from switching on at all,
  see the entry above.)
- **A switch the bot could not check is no longer greyed out on the dashboard.** If the bot
  could not read your server's roles for a moment, the switch stays usable and says the check
  will run again when you save, instead of locking you out.
- **Features switch on before you pick their channel or role.** Would You Rather, Member
  Suggestions, Updates & Drops, Tag Tracker and Boost Tracker no longer refuse to switch on
  until a channel or role is picked. They switch on, wait quietly until it is set, and the
  page tells you exactly what is still to pick before anything happens.
- **Greeting Messages and the Whitelist System no longer have their own switches.** Inside
  New Members, picking a Greeting Channel is what turns greetings on, and picking a Whitelist
  Role is what turns the whitelist on; press Clear on the channel or role to stop it. Both
  run while New Members Processing is on. Your server keeps working exactly as it did: if
  greetings or the whitelist were switched off, their channel or role was cleared for you, so
  nothing starts by itself.
- **Saving the first Would You Rather channel no longer switches Would You Rather on.**
  Switch it on with its Enable button; the offer to skip the first post now appears when you
  pick the first channel while it is on.
- **The Server Guide has a real Enable / Disable button** on its menu in the admin panel,
  like Would You Rather, instead of an Enabled / Disabled dropdown.
- **New Members has a real Enable / Disable button too.** New Members Processing is now the
  New Members menu's own button in the admin panel instead of a dropdown inside General
  Settings, and it is greyed out with the reason when the bot could not do the job.
  Auto-Kick New Accounts stays a setting inside.
- **The Server Guide starts switched off on new servers.** Servers that already had it keep
  it on.
- **Auto-Kick has one name everywhere: Auto-Kick New Accounts.** It kicks accounts younger
  than the Account Age Requirement. On the dashboard the New Members master switch now reads
  New Members Processing, as in the admin panel.

## [Unreleased] - 2026-12-21 (permission problems you can see and fix)

### Added
- **Admins are told when a missing permission stops the bot.** If the bot cannot hand out or
  take back a role (Board and Guide role buttons, the WYR ping role, the whitelist role, the
  server tag role), cannot kick a too-new account for Auto-Kick, or cannot remove an
  announcement's thread, the admin panel now shows it under "Needs attention" and on that
  feature's page with a Grant permissions button, and the web dashboard shows it on the
  server overview and on that feature's settings. Board and Guide role buttons show each
  broken role on its own, so one working role never hides another. A notice clears by itself
  once the bot manages it again, when you switch the feature off, or when you pick a
  different role or channel. A notice about the bot failing to take a role away clears once
  taking it away works again, and removing a role button clears its notice. Before, these
  failed quietly and only showed in the bot's logs.
- **A role with moderator powers that the bot refuses to hand out is reported too.** When a
  role button, the WYR ping role, the whitelist or the tag tracker would give out such a role,
  the admin panel now says so under "Needs attention". Members see the same message as
  before.

### Changed
- **The bot no longer asks for Manage Roles when it is invited.** It asks for it only when you
  use something that gives out roles, with a button to grant it. The invite now holds only the
  basic permissions every server gives.
- **Board and Guide role buttons check the bot's role first.** A role placed above the bot's
  own role is now caught before the bot tries, and the admin is told. Members see the same
  message as before.
- **Switching on Tag Tracker, Boost Tracker, Updates & Drops or Member Suggestions now checks
  the bot can do the job first,** in the admin panel and on the dashboard, and tells you what
  is missing (with a Grant permissions button) instead of switching on and quietly doing
  nothing.
- **The warning about a WYR ping role the daily question cannot ping now offers both fixes:**
  a button to let the bot mention it, or making the role mentionable.
- **The web dashboard checks settings the same way the admin panel does,** uses the same words,
  lists every problem at once, and shows a Grant permissions button. It notices within a few
  seconds when you invite the bot or grant a permission, and the embed builder page picks up a
  newly added server when you come back to it.
- **Changing a role in the panel or on the dashboard clears an old problem about the previous
  role,** so the bot judges the new one fresh.
- **The bot no longer makes a whitelist role by itself.** Pick or create one under New Members
  > Whitelist Role. The Whitelist System cannot be switched on until one is set, in the admin
  panel and on the dashboard, and `/whitelist` tells you when no role was given. A whitelist
  role the bot made earlier keeps working, and the first time it is used it is remembered as
  your Whitelist Role, so it shows in the panel and can be changed or cleared like any role
  you picked. The dashboard's Whitelist Role Name field now says what it really does: it only
  finds a role your server already has.
- **Clearing the Whitelist Role now also switches the Whitelist System off,** in the admin
  panel and on the dashboard, and tells you so. Before, the system stayed on with no role to
  give. Clearing it also clears the Whitelist Role Name, so the bot does not find the old
  role by its name and put it back.
- **`/whitelist` now says when the bot could not give the whitelist role, and why,** with a
  Grant permissions button when a permission would fix it. Before, it said no role was
  needed.
- **When a channel has more than one problem, the admin panel and dashboard list all of them
  at once.**
- **Auto-Kick and the Whitelist System are off until you switch them on.** Each has its own
  switch under New Members, and switching on New Members Processing never starts either one
  by itself.
- **Switching on New Members Processing, Auto-Kick, Greeting Messages, the Whitelist System
  or the announcement thread options** now refuses under the heading "Cannot Enable", the
  same heading every other switch uses, in the admin panel and on the dashboard. The message
  itself is unchanged.
- **The dashboard's message about Auto-Delete Threads now uses the admin panel's words.**
- **Embed builder role buttons are checked the same way the bot checks them when pressed.** A
  role above the bot's own role, a role managed by an integration, @everyone, or a missing
  Manage Roles permission is caught when you add the button and save, with every reason shown
  in the builder and a Grant permissions button. Only the buttons you add are checked, so a
  text edit still saves while an existing button needs attention.
- **On the dashboard, a problem notice goes away as soon as a save fixes it.** If a save is
  still refused after you grant a permission, the Grant permissions button shows the new
  reason and stops retrying when granting cannot fix it.
- **A dashboard section's Grant permissions button now asks only for what that section
  needs,** and a Board or Guide notice on the dashboard names its role.
- **Saving a feature off on the dashboard clears its old problem notices,** as the admin panel
  does.

### Fixed
- **A role with moderator powers is always refused as such,** even when it also sits above
  the bot's role. You are no longer told to move the bot's role higher.
- **The dashboard no longer lets an integration-managed role or @everyone open the admin
  panel.** The panel already refused these; the dashboard's Settings page accepted them.
- **The dashboard no longer saves a role setting or embed builder role buttons it could not
  check** against the server's roles. It asks you to try again instead.

## [Unreleased] - 2026-12-20 (permission names match Discord)

### Changed
- **Permission names now read the way Discord shows them.** When the admin panel says the bot
  is missing a permission, it uses the name you see in Server Settings > Roles. For example,
  Auto-Kick now asks for "Kick, Approve, and Reject Members", and "Send Messages in Threads"
  is written as Discord writes it. A role the bot will not hand out because it can kick
  members is described the same way, on the admin panel and on the Board and Guide role
  buttons. The web dashboard now uses the same names when it refuses a save.

## [Unreleased] - 2026-12-20 (Grant permissions button)

### Added
- **A Grant permissions button.** When the admin panel says the bot is missing a server
  permission, for example Kick Members for Auto-Kick, Manage Threads for Auto-Delete Threads
  or Manage Channels for the Create Channel buttons, it now shows a button that opens
  Discord's own page for giving the bot just that permission, so nobody has to find the bot's
  role in Server Settings. Someone with Manage Server approves it. If a channel's own settings
  are what block the bot, there is no button and the message says which setting to change, as
  before.

## [Unreleased] - 2026-12-20 (who can change panel access)

### Fixed
- **Only members with Manage Server can change who has panel access, on the dashboard too.**
  The admin panel already refused this to members who only have a role with access, but the
  dashboard's Settings page let them add or remove those roles. It now refuses the same way,
  so nobody can hand admin access to others without Manage Server.

## [Unreleased] - 2026-12-19 (Guide answers)

### Added
- **The dashboard builder shows where a dragged item will land.** When you drag Text, a
  Section or any other item from the list onto the guide, greeting or board, a highlighted
  line with the item's name now marks the exact spot it will take, and the board is outlined
  so you can see where to drop. Hold the item over the top half of something to put it above,
  the bottom half to put it below. Before, an item could only be dropped above another one or
  at the very end, with nothing showing which.

### Fixed
- **Asking the guide a question now opens the page the question is about.** Mentioning the bot
  with "how do I start uno" or "how do I play hangman" used to open the Start Here page, and
  "how do I start a game" opened the game rules. They now open the Games page. The guide looks
  at what you are asking about and no longer gets pulled away by words like "how", "start" or
  "play".
- **A page answers to every part of its name.** A page called "Games: Uno, Hangman,
  Tic-Tac-Toe" opens for "games", "uno", "hangman" or "tic tac toe" alike, however you
  punctuate it, and "rank" finds the same page as "ranks".
- **Small typos still find the page.** "hangmn" opens the page about Hangman.
- **Asking for help with something opens that something.** "help me with counting" opens the
  Counting page. Before, the word "help" anywhere in a message always opened the guide's home
  page. "help" on its own still does.
- **A question the guide does not cover opens the home page** instead of a loosely related one.

## [Unreleased] - 2026-12-19 (Fewer permissions)

### Changed
- **The bot asks for less when you add it.** The invite no longer asks for Manage Threads or
  Kick Members. Each is only needed for one optional setting, and the bot tells you when a
  setting you switch on needs a permission it does not have.
- **Auto-Delete Threads is off until you turn it on.** It removes an announcement's thread when
  the announcement is deleted, and is the only setting that needs Manage Threads. A server that
  already has the setting saved keeps it as it is.

### Added
- **A heads-up when the daily question's ping role will not be pinged.** Discord only lets a
  bot ping a role that anyone may mention. If you pick a role that is not set up that way, the
  admin panel and the dashboard now save it and tell you what to switch on, instead of the
  ping quietly never arriving.

### Security
- **The admin panel checks your access on every action, not only when it opens.** If someone
  loses Manage Server or their Panel Access role while their panel is still open, the next
  button, menu pick or form they send is refused, nothing is saved, and their panel closes.
  Panel Access Roles also checks for Manage Server again when you save it.
- **The dashboard asks Discord again every time you save.** Saving settings, the guide, the
  greeting or the board, and creating a role or channel, now checks your access at that
  moment. Before, access that had just been taken away could still save for up to a minute.
- **Only members of a server can manage it on the dashboard.** In a server that gives
  everyone Manage Server or Administrator, someone who was not in the server could open its
  dashboard settings. They are now turned away.
- **The dashboard only saves roles that belong to your server.** The question reviewer role,
  the drops manager role and the Panel Access roles are now checked against your server's
  role list before they are saved, like every other role and channel.
- **Question reviewers are checked again when they send a decline reason.** Someone whose
  reviewer access was removed while the form was open can no longer decline a question.
- **`/help` hides the Admin page as soon as you lose access**, instead of keeping it until you
  run the command again.

### Fixed
- **The dashboard notices within seconds that you added the bot to a server.** After you
  invite TheCodex and come back to the dashboard tab, that server switches from "not added"
  to its settings on its own. Before, it could keep saying the bot was missing for up to five
  minutes, or until you reloaded the page.

## [Unreleased] - 2026-12-18 (Embed builder)

### Added
- **`/embed create` is now a builder.** Instead of one form, you get a private preview of your
  embed with buttons for each part. Change a part, watch the preview update, and press Post
  when it looks right.
- **More to put in an embed:** an author line with a small picture, a large image under the
  text, a clickable title, a picture beside the footer, and up to 25 fields that can sit side
  by side or stacked.
- **Your unfinished embed is kept for a day.** If the builder scrolls out of sight in a busy
  channel, run `/embed create` again and it reopens with everything you entered.
- **Admins can hand out the new parts per tier.** Title Link, Author Line and Fields are new
  entries in `/admin panel` -> Embed Settings -> Feature Access. Until an admin limits one, it
  is open to everyone who can build embeds.
- **A second kind of message: Components messages.** `/embed create` now asks what you want to
  build. Next to the classic embed you can build a message of free text, split by dividers and
  grouped in colored containers. You add pieces with buttons, pick one in a menu to change,
  move or remove it, and the message is shown exactly as it will be posted.
- **Components messages follow the same rules as embeds:** kept for a day while unfinished,
  editable for an hour with `/embed edit`, and handed out per tier. Components Message,
  Containers and Dividers are new entries in Feature Access.
- **Images in Components messages.** Add a gallery of up to 10 pictures, or put a small picture
  beside a piece of text, from image links or `pp` for your profile picture. Component Images
  is its own entry in Feature Access. A Components message now holds up to 20 pieces.
- **Getting in and out of a container.** The piece menu has an "End of message" entry: pick it
  and the next piece you add goes to the end, outside any container. Move up and Move down now
  carry a piece out of a container at its edge and into one it meets, so anything can be
  moved anywhere.
- **Mentions in a Components message ping.** Text you write there notifies the people and roles
  it names, like a normal message would.
- **Builder forms survive a bot restart.** If the bot restarts while you have one of the
  builder's forms open, sending it still works and nothing you typed is lost.
- **Removing a container that holds pieces asks first.** The builder says how many pieces are
  inside; press Remove again to delete the container and everything in it. An empty container
  is still removed straight away.

### Changed
- **`/embed edit` opens the same builder** on the embed you posted, so every part can be
  changed, added or removed, and Save changes updates the embed in place.
- **Mistakes are shown in the builder itself.** A wrong image link or a text that is too long
  is explained right above the preview, and nothing you typed elsewhere is lost.
- **The Privacy page and Privacy Policy now list unfinished embeds**, which you can export or
  delete like the rest of your data.
- **A refused form keeps what you typed.** Open the same form again and your text is already
  in it, ready to fix.
- **Clearer explanations.** `/embed edit` now says plainly why it cannot open a message (only
  the member who posted it or an admin can edit it, and only for an hour) and how to copy a
  message link. The builder says when a container needs two free pieces, that a picture beside
  a text counts as three, when you have work of the other kind under way and how to switch,
  and when the only thing left to do is press Discard.
- **When the builder's storage is slow,** you get a short private note to try again in a
  minute instead of an error. Your work is kept.

### Fixed
- **`/embed edit` only works on embeds in the server you run it in.** A link to an embed in
  another server is now refused.
- **An image link Discord will not take no longer breaks the builder.** Links with spaces or
  without a real web address are refused before they reach Discord, and if Discord still
  refuses a picture, the change is undone and the builder says which picture it was.
- **Post and Save never lose your work.** If sending fails, the builder comes back with
  everything as it was. When it cannot tell whether the message went out, it tells you to
  check the channel before pressing again, so nothing is posted twice.
- **If a post could not be set up for later editing,** the builder now says so and suggests
  asking an admin, instead of promising an hour of editing that will not work.
- **A description of only spaces counts as empty**, so an embed of nothing but spaces is no
  longer accepted.

## [Unreleased] - 2026-12-18 (Embed Settings on one page)

### Changed
- **Embed Settings in the admin panel now works on one message.** Picking Role Tier Mapping,
  Description Limits, Color Sets or Feature Access opens it right on the page, with a second
  menu for the tier, limit, color set or feature you want to change. No more going into a
  screen and back out for every setting.
- **The tier setup guide is behind a "How tiers work" button** and is sent to you privately,
  so it no longer fills the page.
- **The default description limit can be any number from 1 to 4000**, typed in, instead of a
  list in steps of 500.
- **"Color Tiers" is now called "Color Sets"**, and a color set can be given to several tiers
  at once from one menu. Roles are picked the same way.
- **A color set holds up to 25 colors**, the number members can pick from. An older set with
  more still works, and its page says members only see the first 25.

### Fixed
- **Every color in a set can be removed.** Colors past the 25th could not be reached before.
  Removing colors now asks you to confirm first.
- **Every color set can be reached.** Servers with more than 25 sets could not open the rest.
- **A color set name that is already in use is refused by name**, instead of a general
  "Failed to Save".
- **A color list that cannot be read keeps what you typed.** Try Again reopens the form with
  your text in it.
- **The default color form no longer suggests typing a color name**, which was never accepted.
  It asks for a hex code or `rgb()`.
- **Roles deleted from the server no longer linger on a color set unseen.** They are listed and
  can be removed.
- **A new server's Embed Settings reads "Not configured"** instead of counting the built-in
  500 character limit as something you had set.

## [Unreleased] - 2026-12-17 (the /privacy panel)

### Fixed
- **Deleting your data with `/privacy` no longer says "Deletion Failed" after it worked.** If
  the panel could not show the result (for example because it had already closed), your data
  was still removed, but the panel told you the deletion failed and to try again.
- **The `/privacy` panel answers more reliably when the bot is busy.** Opening it, switching
  tabs and flipping a privacy switch are answered straight away, so they no longer fail with
  "This interaction failed" when loading or saving your choices takes a moment.

## [Unreleased] - 2026-12-17 (redrawn avatar, banner and tab icon)

### Changed
- **The slowly turning dashed ring around Codex's avatar now loops smoothly** instead of
  skipping once a cycle, in the everyday picture and in all three holiday versions. The
  astrolabe on Codex's banner no longer jumps at the end of its loop either.
- **Codex's still pictures now match its animation.** The avatar, the banner, the dashboard's
  browser tab icon and the Codex picture in the dashboard header are taken from the middle
  of the animation, and the animated avatar starts on that same picture.

## [Unreleased] - 2026-12-17 (permission checks when a feature is switched on)

### Added
- **Codex now tells you when it cannot do what you are switching on.** In `/admin panel`,
  switching on Would You Rather, New Members Processing, Auto-Kick, Greeting Messages, the
  Whitelist System, Thread Auto-Create or Auto-Delete Threads is refused while the bot is
  missing a permission that feature needs, and the message names the permission and where
  to grant it. Before, the setting saved and the feature quietly did nothing.
- **Auto-Kick checks for Kick Members**, and **Auto-Delete Threads checks for Manage
  Threads** in the announcement channel. Neither was checked anywhere before. Picking an
  announcement channel while Auto-Delete Threads is on checks it too.
- **The web dashboard checks the same things.** Switching any of those features on from
  the dashboard is refused with the missing permission named, the same as in Discord.
- The **WYR Settings**, **Announcements** and **Suggestions** pages show a "Missing
  permissions" note while the bot is missing a permission in the channel or role already
  saved there, for example after someone changed the channel's permissions in Discord.

## [Unreleased] - 2026-12-17 (holiday artwork on the dashboard)

### Added
- **The Empire emblem on the dashboard changes with the holidays too**, on the same dates.
- **The web dashboard dresses up for the holidays too.** Its browser tab icon and the Codex
  picture in the page header and on the sign-in page now follow the same dates as the bot:
  Halloween for all of October, Christmas from December 1 to 25, and New Year from
  December 26 to January 3.

## [Unreleased] - 2026-12-17 (suggestions in the admin panel)

### Changed
- **Changing a suggestion's status no longer means copying its ID.** In `/admin panel`,
  **Suggestions**, **Update Status** now opens right on the Suggestions page. Pick the
  suggestion from a list (newest first), read it there with its votes and a link to its
  post, and press the new status. A box then asks for the reason, and that is the only
  thing you type. Servers with many suggestions get **Newer** and **Older** buttons.
- **Export and View Status open on the Suggestions page too.** No separate screen and no
  Back button: the section shows under the menu, and picking another entry replaces it.

### Fixed
- Changing the same suggestion's status several times in a few minutes could leave the
  admin panel waiting a long time for an answer. It now answers straight away. If Discord
  is limiting how often the thread can be renamed, the thread keeps its old name that
  time; the status and the post are still updated.
- When a suggestion's status was changed more than once within a few minutes, the person
  who made the suggestion was sent a message with the first status and reason, not the
  final ones. So a quick correction, such as approving by mistake and then rejecting,
  told them the wrong outcome. The message now always carries the latest status and
  reason.

## [Unreleased] - 2026-12-16 (holiday artwork)

### Added
- **Codex dresses up for the holidays.** Every picture the bot sends now has a Halloween, a
  Christmas and a New Year version, and they switch on by themselves: Halloween for all of
  October, Christmas from December 1 to December 25, and New Year from December 26 to
  January 3. On January 4 the standard pictures come back. This covers `/help`, the daily
  Would You Rather question and its results and leaderboard, the guide, suggestions and
  their status, the Free Gaming Drops list, the "Server Boosted" post and the `/privacy`
  panel.
- **Codex's profile picture and banner change with the holidays too.** They follow the same
  dates, in every server at once.
- **Admins can switch holiday pictures off.** `/admin panel` has a new **Holiday Artwork**
  entry. Set it to Off and your server keeps the standard pictures all year. It is on by
  default. The bot's own profile picture and banner are the same in every server, so they
  still change.

## [Unreleased] - 2026-12-16 (artwork without the ring)

### Changed
- **Codex's pictures no longer sit inside a dark card and ring.** Every picture the bot sends
  now stands on its own with a clear background, and the picture itself is larger and easier
  to read, on both dark and light Discord themes. The circular ring stays on the bot's profile
  picture only. A few animations move a little less far than before so the picture stays big
  for the whole loop. Nothing else about the messages changed.

## [Unreleased] - 2026-12-09 (in-bot artwork)

### Changed
- **The new artwork now actually shows up in the bot.** The daily Would You Rather question,
  its results, the Would You Rather leaderboard and the "Sent for review" note after you
  suggest a question each carry their own crest, and so do the guide's search results, the
  "How to Use the Server Guide" screen you get by mentioning Codex, the Free Gaming Drops
  list, the "Server Boosted" post and the `/privacy` panel. If Codex is not allowed to attach
  files in a channel, everything is still sent exactly as before, just without the picture.
- **Suggestions show their status at a glance.** Every new suggestion carries a Pending crest,
  and when staff change its status the crest changes with it (Under Review, Approved, On
  Hold, Implemented or Rejected), so an old status picture never lingers. Older suggestions
  pick up their crest the next time their status changes, and voting works exactly as before.

### Fixed
- **Voting on a suggestion no longer puts its old status back.** A vote cast just after staff
  changed a suggestion's status could flip the post back to the previous status and colour.
  Votes now always show the suggestion's current status.
- **Pictures never make a reply time out.** The Free Gaming Drops list, guide searches, the
  "Sent for review" note and the Would You Rather leaderboard now answer straight away and
  then show the result with its picture, so a slow upload can no longer leave you with
  "This interaction failed". If something goes wrong after the leaderboard starts loading,
  only you see the error.

## [Unreleased] - 2026-12-09 (feature counts on the staff page)

### Changed
- **The staff page's feature counts now count only what actually happened.** A button press
  or command that was refused, hit a setup notice or an error, or changed nothing is no
  longer counted, and undoing something (taking a
  role back off, turning question pings off, taking back a vote) is shown on its own line
  instead of being added to the same number.

## [Unreleased] - 2026-12-09 (servers removed while the bot was offline)

### Fixed
- **A server that removes the bot while the bot is offline now has its data deleted too.**
  Before, the bot only noticed a removal that happened while it was running, so a server
  that removed it during a restart kept its data forever. The bot now notices after it
  starts up (and checks again every few hours), and deletes that server's data 48 hours
  after it noticed. Adding the bot back within that time keeps everything. A removal the
  bot sees as it happens still deletes the data after 24 hours, as before.
- **Data left behind by servers that removed the bot earlier is now cleaned up.** Anything
  an earlier removal left behind, such as a server's daily feature counts and its stored
  name and member count, is now found by the same check and deleted 48 hours later.

## [Unreleased] - 2026-12-08 (new /help and in-bot artwork)

### Changed
- **Refreshed the `/help` menu artwork.** Every `/help` category now displays custom Empire of
  Shadows arcane crest art, including animated thumbnails on the Overview and Guide & Info Board
  pages. Matching artwork for other parts of the bot followed on 2026-12-09 (see that entry).
- **A removed server's usage counts and name now go with the rest of its data.** When the bot
  has been out of a server for 24 hours, its daily feature counts and its stored name, icon and
  member count are deleted along with everything else. Adding the bot back within 24 hours
  still keeps everything.

### Fixed
- **The Privacy & Data page now shows the choices you made for one server.** Anything you set
  for a single server with `/privacy` is listed under that server, where you can turn it off or
  on again, and it is included in your data download. Saving the page no longer undoes a
  `/privacy` change you made while the page was open.
- **Switching servers on the dashboard now loads the new server's page fresh.** A page could
  keep showing the previous server's settings while the new one loaded, or after it failed to
  load, and saving could copy those old values onto the server you had just picked.
- **The dashboard now asks before a server switch throws away unsaved changes.** If you have
  edits you have not saved yet and pick another server from the server menu, it asks first:
  Discard and switch, or Stay to keep working on them.
- **Privacy choices made for one server now work.** In `/privacy` you can turn off Would You
  Rather, suggestions, boost tracking or the member record for just the server you are in.
  Those choices were saved but not applied: only the All Servers choice had any effect. Now a
  switch set for one server is respected in that server and nothing new is stored about you
  there for that feature. Other servers are unaffected.
- **Flipping one privacy switch no longer undoes another.** If you changed a privacy setting
  on the dashboard while `/privacy` was open, flipping a different switch in `/privacy` could
  quietly put the dashboard change back. Each switch now saves on its own.

## [Unreleased] - 2026-12-07 (steady dashboard layout)

### Changed
- **Headers, hero banners, and the server picker stay in place across pages.** Moving between
  the main overview, server pages, settings, change history, privacy, and staff pages no longer
  shifts or resizes the top navigation, hero banner, or server selector.

## [Unreleased] - 2026-12-06 (privacy controls in Discord)

### Added
- **The server selector stays on screen across pages.** The server picker now remains visible
  on every per-server overview and settings page and keeps you on the same section when you
  switch servers, replacing the old `← Servers` back button.
- **Manage your privacy and data from `/privacy`.** Run `/privacy` in any server to see what
  TheCodex stores, flip your data-collection switches directly in Discord, or delete your data
  for this server or all servers (confirmed by typing `DELETE`).

## [Unreleased] - 2026-12-05 (dashboard changes apply right away)

### Changed
- **Dashboard changes apply right away.** Server settings saved on the dashboard now reach
  the bot the moment they are saved, instead of up to half a minute later, and a feature you
  just finished setting up there opens in `/admin panel` straight away instead of up to two
  minutes later. Members' privacy choices apply at once too. This works once the bot's
  database runs as a replica set; until then changes still arrive on the old timings.

### Fixed
- **The Status link in the dashboard's apps menu works.** It used to be called Health and
  pointed at an address that does not exist; it is now Status and opens eosofficial.club/status.
- **Names with symbols show correctly in admin messages.** A server owner, server, role,
  channel, category or member name with characters like `*` or `_` no longer turns the rest of
  an admin panel message, setup notice or the suggestion status page bold or italic.

## [Unreleased] - 2026-12-04 (admin panel choices on the same page)

### Added
- **Switch Would You Rather on and off from `/admin panel`.** WYR Settings now has an
  Enable/Disable button, like the other features. Switching it off stops the daily question
  and keeps everything else: the channel, your questions and the stats. Before, only the
  dashboard could switch it off. It can only be switched on once a WYR Channel is picked.
  Picking the first channel still switches WYR on, but changing the channel later no longer
  switches it back on if you turned it off, and clearing the channel switches it off.
- **Switch embed creation on and off from `/admin panel`.** Embed Settings now has an
  Enable/Disable button. Switching it off stops `/embed create` for everyone, admins included,
  and members who try it are told embed creation is switched off and where an admin turns it
  back on. The switch covers `/embed create` only: `/embed edit`, `/embed colors`,
  `/embed features` and the Clone Embed right-click command keep working, and every embed
  setting is kept. Before, embed creation could only be switched on. Giving a tier its first
  role still switches embeds on (including after every tier was cleared), but editing tiers
  while another tier still has roles no longer switches them back on if you turned them off.

### Changed
- **Setting choices open on the same page in `/admin panel`.** When an admin picks a setting
  such as a channel, a role, a schedule hour or an on/off switch, its choices now appear right
  under the settings list on that page, instead of on a separate screen with a Back button.
  Picking another setting swaps in its choices, and the list shows the new value as soon as it
  is saved.
- **Shorter setting notes.** Each setting's note now appears only when it tells admins
  something the name does not, such as a rule or what a change affects.

### Fixed
- **Saving a text setting keeps the page as it was.** After saving a typed-in setting, such as a
  tier's description limit or the announcement thread name, the page now keeps its path line and
  its Back button. Before, the path disappeared and the button turned into Done.
- **Clearer warning on embed Feature Access.** When every tier chosen for a feature has no roles
  yet, the warning now says the feature stays open to everyone who can use `/embed`. Before, it
  read as if the feature had been locked.
- **The admin panel responds to a click straight away.** Moving between pages, going back, or
  switching a feature on or off in `/admin panel` is now answered the moment you click, and the
  page updates right after. Opening a section from the top of the panel no longer waits for
  the bot to tidy up the panel's other messages first. This removes the main cause of the occasional "This
  interaction failed" message when the bot was slow to finish.
- **WYR View Status says whether WYR is on.** The status screen now starts with Enabled or
  Disabled. Before, it listed every setting but not whether the daily question was running.
- **Skip First Post holds past midnight UTC.** On a server whose time zone is behind UTC,
  such as one in the Americas, a skipped first Would You Rather post could still go out that
  same evening, as soon as midnight passed in UTC. Passing midnight UTC no longer sends it.
- **A vote that could not be saved is no longer confirmed.** If a vote on a Would You Rather
  question could not be saved, for example because the question was deleted from the
  question bank while its post was still up, the button used to answer "Vote Recorded!"
  anyway. Now a vote on a deleted question is told the question is no longer open for votes,
  and a vote that failed to save asks you to try again.
- **Whitelisted members get their whitelist role back when they rejoin.** A whitelisted
  member with a new account who left and came back soon after, or who was taken off the
  whitelist while away and then put back on, was let in without the whitelist role.
  They now get it every time they join.
- **Skip First Post also holds through a bot restart.** If the bot restarted later on the day
  an admin skipped the first Would You Rather post, the skipped post could still go out. A day
  with no question to post is also no longer tried again after a restart. Both now hold until
  the next day in the server's own time zone, wherever in the world it is. The skip also holds
  if the bot briefly cannot save it, and it never skips more than the one day.
- **Fast clicks on a Would You Rather vote count once.** Clicking a vote button twice very
  quickly could count the same vote twice on the question, and votes on several questions
  at the same moment could go missing from the leaderboard. Every vote now counts exactly
  once. If a vote is saved but its count could not be updated, you are asked to try again,
  and clicking again puts the count right; if nobody clicks again, the bot puts it right
  itself within a day. A count is never left below zero, even when you change your vote
  while an earlier click of yours is still being counted.
- **Fast clicks on a suggestion vote no longer show an error.** Clicking a suggestion's vote
  button twice very quickly could answer "Failed to process vote" even though the vote was
  counted. Each click now gets a proper answer.
- **The limit on messages to new accounts is per server and survives a restart.** When an
  account too new to join is removed, the bot sends it at most 2 messages an hour, then none
  for 24 hours. That limit was forgotten whenever the bot restarted, and a limit reached in
  one server also stopped the explanation message from every other server. It now counts
  separately in each server and is kept through restarts. A message that could not be
  delivered, for example because the account has DMs closed, no longer counts. Removing the
  account never waits on this limit: if it cannot be checked straight away, the message is
  skipped and the account is removed at once.
- **`/embed edit` keeps working after a bot restart.** The member who made an embed can edit
  it for an hour afterwards. A bot restart inside that hour used to tell them their session
  had expired. The hour now holds through restarts.
- **A server's data is cleaned up 24 hours after the bot leaves, even across a restart.** When
  the bot is removed from a server, that server's data is deleted a day later. A bot restart in
  between used to forget the cleanup, so the data was kept forever. The cleanup is now
  remembered and runs after a restart, promptly if it is overdue. Adding the bot back before
  the cleanup starts still keeps everything, and the bot checks with Discord right before it
  starts deleting. Nothing is ever deleted from a server the bot is in. The one exception is
  a cleanup that is already deleting when the bot is added back: it is allowed to finish,
  which takes a few seconds, and the server is set up again straight after. If that cleanup
  stopped part way, nothing more is deleted and the server keeps whatever was not yet
  removed. Each removal also gets the full 24 hours, even if an earlier removal's cleanup was
  left on file. The cleanup also covers the new records
  described above (the daily question's day, the new-account message limits and embed edit
  rights), so nothing from a departed server is kept past the 24 hours.
- **Downloading or deleting your data on the dashboard covers the new records too.** The
  Privacy page download now includes how many new-account messages the bot sent you and the
  embeds you can still edit, and deleting your data removes both straight away instead of
  waiting for them to expire. The privacy policy lists both.
- **A missed Prime Gaming drops post goes out later the same day.** If the bot was offline or
  busy at the exact minute of the daily drops post, that day was skipped. The post now goes
  out as soon as the bot is back, once, and never repeats drops already posted that day.
- **The drops counter keeps up when many servers post at once.** Counting drop posts no longer
  makes every server wait its turn, and the shared totals stay correct when several servers
  post at the same moment.

## [Unreleased] - 2026-12-04 (wiki links)

### Added
- **`/help` has a Wiki button.** It opens TheCodex's pages on the wiki, next to the Dashboard
  and Support Server buttons.
- **The dashboard now links to TheCodex's guide on the wiki.** The sign-in page and the footer
  of every dashboard page have a link to the wiki pages that explain what TheCodex does and how
  to set it up.

## [Unreleased] - 2026-12-04 (announcement channels)

### Changed
- **Announcement channels can now be picked where only the bot posts.** Admins can choose a
  server's Announcement channel for the daily Would You Rather question, the suggestion review
  channel, the greeting channel, the suggestion channel and its staff copy, the drops channel,
  the drops tracker channels and the boost log, in `/admin panel` and on the dashboard. Before,
  those pickers listed text channels only. The Guide Channel still takes a text channel only,
  because members type there.

## [Unreleased] - 2026-12-03 (house buttons on the info board)

### Added
- **Info board buttons can put you in a house.** A server that runs Houses in The Host can add
  "join this house" buttons and dropdown options to its info board. Pressing one follows the
  server's house rules exactly as `/house join` does: one house per member, and switching only
  when the server allows it. The answer comes back privately. If Houses is switched off, or The
  Host cannot be reached, you are told so and nothing changes. If no clear answer comes back,
  you are told to check `/house info` before trying again.
- **The board builder has the new button type.** Admins pick "Join a House" and then the house's
  role, on the dashboard or in a board file (`"action": "house"`).

## [Unreleased] - 2026-11-28 (dashboard sign-in limits)

### Fixed
- **The dashboard's sign-in limits count each visitor properly.** Behind our network tunnel the
  dashboard could be fooled about who was signing in, so the limits on repeated tries were easy to
  dodge. It now reads the visitor's real address, and the dashboard's activity log records it too.

## [Unreleased] - 2026-11-23 (guide closes and belongs to you)

### Changed
- **The guide closes itself after 10 minutes without use.** Each button or dropdown you use
  restarts the 10 minutes. When time is up the guide message changes to a short note saying it
  closed, with how to open it again (mention the bot) or where to ask for help (the support
  server). Guides posted before this update close the first time someone clicks them.
- **A guide belongs to the member it was opened for.** Only you can click through a guide you
  opened. If someone else clicks it, they get a private note telling them to mention the bot
  for their own, and your page stays where it was.
- **Guides can greet you by name.** A guide page that uses `{member_name}` (or `{member}`) always
  shows the person the guide was opened for, even when it was opened for you by another bot.
  The Empires Support guide now opens with "Welcome to Empires Support" and your name.
- **The privacy policy lists open guides.** While a guide you opened is open, the bot keeps
  your account ID and the pages you visited in it, and deletes them when the guide closes.

### Fixed
- **Back works separately in each guide.** If you had two guides open, pressing Back in one
  could jump to a page from the other. Each guide now remembers its own steps.

## [Unreleased] - 2026-11-23 (drops channel screen)

### Fixed
- **The Drops Channel screen opens on a server with no drops channel yet.** In the admin panel,
  Updates & Drops -> Drops Channel failed to open until a channel had been set, which meant the
  first channel could never be picked there. It now opens and lets you choose one.
- **Giving the first roles to an embed tier no longer shows an error.** Saving roles on a tier
  (for example Tier 1) switches Embed creation on. The switch worked, but the message saying so
  failed and the admin panel reported an error instead. You now get the confirmation.
- **Role and channel pickers open even when more is saved than the picker normally allows.**
  If a server had more roles or channels saved than an admin panel picker holds (for example
  more than 10 Panel Access Roles, saved before that limit existed), the screen would not
  open. It now opens showing everything that is saved, so the list can be kept or shortened.
- **Boards, guides and greetings catch dropdown mistakes when you save them.** A dropdown with
  two options that do the same thing, or one that allows more picks than it has options, used to
  save fine and then fail to post in Discord. Saving now stops and names the option to fix, both
  in the dashboard and when uploading a file in the admin panel.

## [Unreleased] - 2026-11-22 (expired drops)

### Fixed
- **Expired Prime Gaming drops are no longer posted.** A drop that had just expired could still
  go out with the next drops post, until the drop tracker's next clean-up removed it. Expired
  drops are now skipped, and `/drop`'s list of drops waiting to post leaves them out too.

## [Unreleased] - 2026-11-21 (roles with access limit)

### Fixed
- **@everyone can never open the admin panel.** If @everyone had somehow been saved as a
  role with access, every member of the server could open the full admin panel. It now grants
  nothing; members with Manage Server and real roles with access are not affected.
- **"Roles with access" stops at 10 everywhere.** The dashboard page already stopped at 10
  roles, the most the Discord admin panel can show, but a save sent another way could store
  more, and that admin panel screen then would not open. Saving more than 10 is now refused.
  A list that is already longer can still be saved as it is, or made shorter.

## [Unreleased] - 2026-11-21 (builder names the server)

### Changed
- **The dashboard builder tells you which server you are saving to.** The Save button now
  reads "Save to" and the server's name, and the messages after importing a file or saving
  name the server too. Importing a file also reminds you that nothing is kept until you press
  Save. This stops a guide, board or greeting from quietly landing on the wrong server when
  you manage more than one.

## [Unreleased] - 2026-11-21 (support server link)

### Fixed
- **The support server link works again.** The link on the Support Server button in `/help` and in the
  "report it in the support server" line of an error message pointed at an invite that has been
  replaced. It now takes you to the support server, with the TheCodex role, as before.

## [Unreleased] - 2026-11-21 (board and greeting colours, repeated buttons)

### Fixed
- **Two buttons can now do the same thing in one message.** An info board, greeting or guide
  page with two buttons opening the same answer, the same page or the same action (say a
  "Get help" button at the top and the bottom) used to fail to post, because Discord refused
  the whole message. It now posts, and both buttons work. The same goes for two dropdowns in
  one message. Boards already posted keep working as they are.
- **The guide warns you about a page name too long for a button.** A button or dropdown
  option leading to a page with a very long id could not be sent by Discord. Uploading or
  saving a guide like that now stops with a message telling you to use a shorter page id.
- **The colour you pick for an info board or a greeting now shows in Discord.** It was saved
  but never drawn. Every boxed section without a colour of its own now gets the colour
  stripe down its side, and so does every private answer a board button sends, unless that
  answer has its own colour. A board with no colour picked shows the default purple. A
  greeting with no colour picked looks the same as before.
- **The dashboard builder preview shows the same colours Discord will.** Boxed sections in
  the board and greeting preview now take the colour from the Accent picker, and the picker
  shows the default purple for boards and guides instead of a colour the bot never used.

## [Unreleased] - 2026-11-20 (dashboard settings: required channels, create roles and channels)

### Added
- **You can create a role or a channel right from the dashboard settings.** Every role and
  channel picker has a Create button next to it. Type a name, pick a category if you want
  one, and the new role or channel is made and picked for you; save the section to keep it.
  Channel names follow Discord's rules, and the form shows you the exact name Discord will
  give a text channel before you create it. Each one you create shows up in the change
  history.
- **The Create button tells you when TheCodex is not allowed to create.** If the bot does
  not have Manage Roles or Manage Channels, the button is greyed out, and hovering over it
  says which permission to give the bot. Categories the bot cannot add channels to are
  shown but cannot be picked.

### Changed
- **The Tag Tracker finds your server tag by itself.** You no longer type the tag in. The
  bot reads it from members wearing it and shows it in the admin panel and on the dashboard;
  until someone wears it, both say nobody is wearing it yet. The old Detect Tag button never
  found anything and is replaced by Refresh Tag, which reads it from your members.
- **The Tag Tracker can only be switched on in servers that can have a tag.** Server tags
  are a boost perk. In a server Discord has not unlocked them for, the switch stays off in
  both places and says why. Switching it off always works.
- **Picking a timezone on the dashboard works like it does in Discord.** Instead of a short
  list of nine places, you pick a region first and then a zone in it, from the same full list
  the admin panel uses. Each zone shows its current offset from UTC, so you can tell
  "New York - UTC-05:00" from "Chicago - UTC-06:00" at a glance. A timezone set from the
  panel that the old list did not have now shows correctly instead of looking like US Eastern.
- **A feature that is switched on cannot be saved without the channel it needs.** Would You
  Rather, greetings, drops and the boost tracker now mark the missing
  channel in red and keep the Save button off until you pick one or switch the feature off.
  The same goes for member suggestions without a review channel or reviewer role, the
  whitelist system without a role or a role name, and the tag tracker without its tag or
  role.

### Fixed
- **Nobody can sign you into the dashboard as someone else.** A login link started by
  another person could finish in your browser and sign you in on their account. The
  dashboard now only finishes a login in the browser that started it.
- **Other websites can no longer sign you out.** Logging out used to be a plain link, so any
  site could trigger it and sign you out of every dashboard. The Log out button still works
  with one click, but only from the dashboard itself.
- **Settings can only point at your own server's channels.** It was possible to save a
  channel from a different server into a setting, and the bot would then post that server's
  suggestions, questions, drops or boost messages there. The dashboard now refuses any
  channel that is not in your server, and the bot also refuses to post outside the server a
  setting belongs to.
- **Another server's tag no longer earns your tag role.** The Tag Tracker used to compare
  only the letters of a tag, so a member wearing a different server's tag that happened to
  read the same got your role. It now checks that the tag belongs to your server, and that
  the member is actually showing it.
- **You can pick an Announcement channel on the dashboard.** The Announcements setting
  only listed regular text channels, so a server's real Announcement channel could be chosen
  in Discord but not on the dashboard. It now lists both, the same as Discord does. Guide
  and info board buttons that link to a channel can point at Announcement channels too.
- **TheCodex no longer hands out roles with moderator powers.** A role that has
  Administrator, Manage Server, Manage Roles, Manage Channels, Ban Members or Kick Members
  can no longer be used as the WYR ping role, the whitelist role, the tag role, or on a
  guide or info board role button, in Discord or on the dashboard. If a role gains one of
  those permissions later, the bot refuses to give it out and tells the member to ask an
  admin. Members can still remove such a role from themselves.
- **The dashboard no longer saves a channel or role TheCodex cannot use.** Picking a channel
  where the bot is missing a permission it needs, or a role it cannot hand out (one above
  its own role, or one managed by an integration), now explains what is wrong instead of
  saving a setup that would quietly do nothing. The Discord admin panel already refused
  these.

## [Unreleased] - 2026-11-19 (support button in /help)

### Added
- **`/help` now has a Support Server button.** It sits next to the Dashboard button on every
  help page and takes you straight into our support server.

## [Unreleased] - 2026-11-09 (status page)

### Added
- **TheCodex and its dashboard report their status to the server's public status page.**
  Each one checks itself every 30 seconds and reports whether it is online, how fast it is
  responding, and in plain words what is wrong when something is: not connected to Discord,
  database unavailable, or sign-in unavailable on the dashboard. If either one stops
  reporting, the page marks it down. The bot and the dashboard report separately, so a
  problem with one never makes the other look down.

## [Unreleased] - 2026-11-07 (help when something breaks)

### Changed
- **When something breaks, the bot tells you where to report it.** An error that is not
  your fault now ends with a link to TheCodex's own support server. Joining through it gives
  you TheCodex's role there, so the team knows which bot you mean. Ordinary "you can't do
  that" answers, like a missing permission or a cooldown, do not carry the link.
- **The support server link in the README works again.** The old shared invite had expired.

### Fixed
- **Buttons, menus and forms no longer end in Discord's bare "This interaction failed".**
  If something goes wrong behind a button on the guide, the info board, the welcome message,
  a suggestion, a daily question or the admin panel, you get a short private message saying
  it did not go through.
- **/whitelist answers when it fails.** An unexpected error used to leave the admin with no
  reply at all.
- **/embed and /suggest answer when they fail after a short wait,** instead of going quiet.
- **A command you are not allowed to use answers once,** not twice.
- **Editing an embed where the bot is missing permission says so,** instead of a generic
  failure message.
- **Exporting suggestions from the admin panel no longer says there is nothing to export
  when the export actually failed.**
- **Error messages no longer show technical error text.** The whitelist, posting the info
  board and the panel's test greeting showed the raw error; they now give a plain message.
- **The admin panel's Test Greeting tells you when the greeting was not posted,** instead of
  saying it was sent. If the cause is something you can fix, like a missing channel
  permission, it says what to fix.
- **The bot is slash commands only.** A hidden owner-only text command for reloading the
  bot's features was removed.

## [Unreleased] - 2026-09-26 (help text)

### Fixed
- **The dashboard's "add the bot" button asks for exactly the permissions the bot needs.**
  It now uses the bot's own install settings from Discord: it no longer asks for Add Reactions or Manage Messages, which the bot never used.
- **The help page says who can use the admin tools.** It said Manage Server was required;
  a role your server named as a panel admin role works too.
- **The help overview no longer promises booster perks.** Boosts are logged; what is handed
  out automatically is the server tag role, for members who wear the tag.

## [Unreleased] - 2026-09-21 (back link returns where you came from)

### Changed
- **The back link on the dashboard's admin pages now takes you back to where you came
  from.** Open Settings, Change history or the Builder from a server's overview and the link
  reads "Overview" and returns you to that server's overview, even after moving between the
  admin tabs or leaving the Builder with its Back button. Open them from Manage and it still
  returns you to your servers.

## [Unreleased] - 2026-09-13 (fixes from a full check of the bot)

### Fixed
- **Approving or declining a suggested question from the admin panel works properly.** The
  panel used to say the review post could not be updated, and the post in the review channel
  kept its buttons. Now the review post shows the decision and the panel moves on to the next
  suggestion.
- **Age-restrict on a review post only affects that post.** After the bot restarted, pressing
  Age-restrict on one suggestion and then Approve on a different one could approve the first
  one instead. The choice is now saved with the suggestion, and the review post shows it.
- **Posting a question with Post a Question Now no longer cancels that day's scheduled
  question.** A test post in a staff channel used to count as the day's question.
- **Question results stay accurate after a member's stats are reset or their data is erased.**
  Their old votes used to stay in the results, and voting again counted them twice.
- **Removing the bot from a server now clears everything it stored about that server,**
  including question suggestions, notification settings, the server's own questions and usage
  counts.
- **Submit Anyway can no longer post the same suggestion twice.** The Similar Suggestions
  buttons now close as soon as you press one. Your confirmation when submitting a suggestion
  with text is also private now, instead of showing to the whole channel.
- **A mistake in the announcement thread name can no longer stop discussion threads.** An
  unknown placeholder like `{title}` or a stray brace is now refused with an explanation, in
  the panel and on the dashboard, and anything already saved falls back to the default name.
- **Whitelist Reactivate gives the whitelist role back** to a member who is in the server and
  still under the age requirement, just like adding them the first time.
- **Admin commands follow the same rule as the admin panel:** Manage Server or a Panel Access
  role. Embed editing for admins, drops management, question review and `/whitelist` used to
  demand Administrator. `/help` now shows its Admin page to Panel Access role holders too.
- **A command you can't use now says so once**, instead of stacking up to three messages.
- **`/embed` commands no longer show up in DMs**, where they could not work. `/embed edit` now
  refuses another bot's message straight away instead of failing after you fill in the form.
- **The guide only answers when you actually mention the bot.** Replying to one of the bot's
  posts no longer brings up the guide.
- **The bot keeps its status after a connection hiccup.** A status set with `/status` used to
  disappear whenever the bot reconnected. `/status` is also limited to the bot owner now.
- **`/wyrbank review` Delete removes the question.** It used to report that it could not delete.
- **Getting Started lists this bot's own commands** instead of game commands it does not have,
  and one welcome message no longer mentions a fixed account.
- **Embed edits in a tracked drops channel are only counted while Updates & Drops is on.**
- **The Quick Setup Guide no longer says settings stay locked** until a channel is picked - they
  never were.
- **Signing in from a link takes you back to that page** instead of the dashboard home.
- **The health checks report a database outage.** Both the bot and the dashboard used to keep
  saying they were healthy if the database went down after startup.

## [Unreleased] - 2026-08-31 (finding your way around the dashboard)

### Changed
- **Every server now has its own page on the dashboard.** Picking a server used to change
  what the home page was showing, so there was no address you could send someone for one
  particular server. Now choosing a server takes you to that server's own page - your
  activity there, what the server lets you use, and the server overview if you manage it -
  and the address bar says which server you are looking at. Old links that pointed at a
  server still work; they take you straight to that server's page.
- **The home page is now your picker and your totals.** It shows the server list and your
  own activity added up across every server you share with Codex. Admins get that combined
  view too, instead of being dropped straight into the server they run.
- **A server's tabs are always on screen.** Once you are on a server's page there is a row
  of tabs at the top: back to your servers, the overview, and Settings if you manage that
  server. A server the bot has not been added to shows only the invite card and no tabs that
  lead nowhere.
- **Clearer names in the top menu.** "Stats" is now "Dashboard" and "Settings" is now
  "Manage", so they no longer share a name with the tabs inside a server.
- **The management pages have their own tabs now.** Settings, Change history and the Builder
  sit next to each other on every management page, so you can move between them without
  going back to the web of servers and picking the same server again. The old back button in
  the corner of those pages is gone - it sat right next to the tabs and went somewhere else.
- **The dashboard home is at the same address as the other bots' dashboards now.** Logging in
  lands you in the same place it always did; it just has a shorter address, and every bot's
  dashboard uses the same one, so moving between them is less of a surprise.
- **The management pages moved under Manage.** Settings, Change history and the Builder for a
  server now live together under one address instead of being scattered. Anything you
  bookmarked or shared earlier still works and takes you to the matching new page, keeping
  the section or the editor you had open.

## [Unreleased] - 2026-08-28 (tidier spacing in the bot's messages)

### Fixed
- **Big empty gaps in the bot's messages are gone.** Several screens left a full blank line
  under a bulleted or numbered list, or under a heading, on top of the space Discord already
  puts there - so lists and headings floated in the middle of nowhere. Affected the admin
  panel's Quick Setup Guide, the Role Tier Mapping help text, the Trackers and Drops status
  screens, and the guide's "How to Use" page.
- **The Quick Setup Guide's step titles no longer run into their own descriptions.** Step
  headings such as "1. Panel Access Roles" were printed hard against the sentence that
  follows them; each now sits on its own line.
- **The starter guide and starter info board templates are tidier too.** The default guide
  every server starts with, and the downloadable guide and board templates, had the same
  extra gap under their headings and lists.
- **The daily question screens lost their extra gaps as well.** Reviewing a suggested
  question in the admin panel, and the suggestion preview members see while writing one,
  both showed oversized space around the answer options.

## [Unreleased] - 2026-08-26 (readable dashboard errors)

### Added
- **The guide can now be kept to one channel.** The Guide Channel setting has been in the
  admin panel and the dashboard for a while but did nothing - the guide answered a mention
  anywhere in the server. Pick a channel and the guide now replies only there, and stays
  completely quiet everywhere else rather than telling people they are in the wrong place.
  Leave it empty to carry on answering anywhere.

### Changed
- **The admin panel now checks the bot can actually do the job before it saves a channel.**
  When you pick a channel for WYR questions, greetings, announcements or suggestions, Codex
  first checks it can see the channel and post, embed and open discussion threads there as
  that feature needs. If it cannot, it tells you which permission is missing instead of
  saving happily and then failing silently every day where nobody can see it.
- **Roles the bot has to hand out are checked the same way.** The WYR notify role and the
  new-member whitelist role are given to members by Codex, so the panel now turns down a role
  it cannot manage - one sitting above Codex's own role, or when it has no permission to
  manage roles at all - rather than accepting it and quietly never assigning it.
- **Channel pickers only offer channels the feature can use.** They used to list forums,
  voice channels, stages and categories that these features cannot post in.

### Fixed
- **The boost logger and the drops tracker no longer refuse channels that work fine.** Both
  were asking for permissions they never use - the boost log posts plain text and needs no
  embed permission, and the drops tracker only watches messages arrive and never reads back
  through a channel's history - so perfectly good channels were being turned down.
- **Dashboard error messages for invalid form input are readable now.** Some validation
  errors used to render as raw data instead of a sentence naming the field and the problem.

## [Unreleased] - 2026-08-22 (admin panel pickers)

### Changed
- **A refused pick in the admin panel no longer stays selected.** When a channel, role or
  option is turned down (wrong permissions, a role the bot cannot manage, an invalid choice),
  the picker now resets to what is actually saved, so you can pick again straight away instead
  of having to choose something else first.
- **Creating a role from the admin panel now reminds you where it landed.** Discord puts a new
  role at the bottom of the role list; the confirmation says so and points you to Server
  Settings -> Roles if it needs to sit higher.

## [Unreleased] - 2026-08-19 (turning an embed's timestamp on and off)

### Added
- **You can now switch an embed's timestamp on or off after posting it.** The timestamp is the
  small time Discord shows next to the footer, in each reader's own timezone. You could turn it on
  when creating an embed but never change your mind afterwards. After you submit `/embed edit`
  there is now a Timestamp button to switch it either way, and a Done button when you have
  finished. It appears only if your roles unlock the timestamp feature, the same as when creating.
- **Turning it back on shows when the embed was actually posted**, not the moment you pressed the
  button - so an embed you edit a week later does not claim it was created today.
- The button is there even if you closed the edit box without changing any text, since wanting to
  change only the timestamp is a perfectly good reason to open it.

## [Unreleased] - 2026-08-19 (boosting, after you turn data collection off)

### Fixed
- **Pressing Escape no longer closes a confirmation box while the action is already running.**
  When you confirm something destructive, the Cancel button greys out and clicking outside the
  box does nothing, because by then there is nothing left to call off. Escape ignored that and
  closed the box anyway, so the action carried on out of sight and it looked like you had
  stopped it. Escape now behaves like the other two, and still closes the box normally before
  you confirm.
- **If you turned data collection off and later stopped boosting, the server kept showing you
  as a booster.** Turning data collection off stops Codex recording anything new about you, and
  that was being applied so strictly that it would not even remove the entry saying you are
  currently boosting - so the admin booster list, the server overview count and your own
  dashboard all carried on saying you boost, indefinitely. That entry is now cleared when you
  stop, which is a removal rather than a new record, so nothing about you is written or
  announced. Any entry left over from before is cleared the next time Codex restarts.

## [Unreleased] - 2026-08-17 (editing an embed's footer)

### Fixed
- **You can now change or remove an embed's footer after posting it.** `/embed edit` let you
  change the title, description, thumbnail and colour, but not the footer - so a footer you set
  when you created the embed was stuck there permanently. It now appears in the edit box,
  prefilled with what is already there. Leave it alone to keep it, type something new to replace
  it, or type `none` to take it off. Only members who can add a footer in the first place get the
  option, exactly as when creating.

## [Unreleased] - 2026-08-17 (your access page)

### Fixed
- **Your access page now tells you when it could not check your roles, instead of guessing.**
  Everything on it - your colour access, what you can do, and which of the self-assign roles you
  have - is worked out from your roles. If Codex could not reach Discord to read them, every one
  of those answers quietly came back as "no", so the page could tell you that you do not have a
  role you are wearing right now. It now says plainly at the top that it could not check, so you
  know not to trust the rest until you reload.

## [Unreleased] - 2026-08-17 (feature status rail)

### Fixed
- **The admin home now shows the feature status list again.** The row of features telling you
  which parts of Codex are on, off, or still need setting up was coming back empty for every
  server, so a feature you had never finished configuring looked no different from one that was
  running fine. It went blank when the two new usage panels were added and has been showing
  nothing since. It is back, and a future panel cannot knock it out the same way.

## [Unreleased] - 2026-08-17 (dashboard charts and sign-in)

### Fixed
- **Dates under the bar charts no longer overlap.** On a narrow screen, or when a chart covered a
  lot of days, the labels along the bottom could print on top of one another and become
  unreadable. The chart now shows as many labels as genuinely fit the space, and always keeps the
  first and the last so you can see the range at a glance.
- **A brief Discord outage no longer keeps you locked out of the dashboard for a full minute.**
  When Discord could not be reached to confirm your roles, the dashboard remembered that failure
  for 60 seconds, so you stayed shut out even after Discord had come back. It now tries again
  within about 10 seconds.
- **The same applies to a server admin.** The check that confirms you manage this server had the
  same problem and it locked out harder: one failed reply shut every admin of that server out for
  a full minute. It now retries after about ten seconds.
- **The dashboard no longer creeps up in memory the longer it runs.** Two internal lookup caches
  never cleared out entries that had gone stale.

## [Unreleased] - 2026-08-17 (server change history)

### Added
- **Codex now keeps a short history of what changes in your server.** Members joining and leaving, and roles and channels being created, renamed or deleted, are recorded so a server's staff can see what has happened recently instead of guessing. It covers the last **30 days** and older entries are deleted automatically. The only thing stored about you is your account ID against a join or a departure - no messages, no nicknames, nothing else. If you have turned off the member snapshot on your privacy page, your joins and departures are not recorded at all. The privacy policy has been updated to describe this, and its effective date has moved to August 17, 2026.

## [Unreleased] - 2026-08-17 (dashboard buttons)

### Fixed
- **Buttons that are switched off no longer light up when you point at them.** A greyed-out button on the dashboard still glowed as though you could press it, which made it look available when it was not. It now stays quiet until it is actually usable.

## [Unreleased] - 2026-08-17 (feature usage)

### Added
- **Your dashboard now shows which parts of the bot your server actually uses.** A new Feature usage panel on the admin home leads with the features that have gone quiet - things your server used before but has not touched in the last 30 days, with how much they used to be used and when they were last used. It is meant to answer "what did we stop using, and when", which is easy to lose track of. Alongside that it shows how many times the bot was used in the last 30 days and how many different features that covered. This is counted per server only - no member is identified, and the panel says so on itself. Nothing appears until the server uses the bot, since counting starts from today.

## [Unreleased] - 2026-08-15 (color settings in one place)

### Changed
- **Free Color Access now lives inside Color Tiers.** It is no longer a separate entry in the
  admin panel's Embed Settings list - open Color Tiers and it is a button right on the color
  sets screen, next to the palettes it affects. The screen also says plainly whether it is on
  or off and what that means for your members. Turning it on still asks you to confirm first,
  and turning it off is still instant. Nothing changes for servers that already have it on.

### Fixed
- **An anonymous suggestion is now anonymous to staff too.** If you have turned off data
  collection, your suggestions are posted anonymously - but the copy sent to the server's admin
  channel still showed your name and account ID, which is not what the privacy page promises. It
  no longer names you anywhere members or staff can read. So that a server can still deal with an
  abusive anonymous suggestion, the author is recorded in the server's change history, where an
  admin has to look it up by the suggestion ID rather than seeing it by default.
- **Description limits set on a role now actually apply.** The panel let you give a specific role
  its own embed description length, saved it, and then ignored it completely - everyone got the
  server default or their tier's limit instead. A role limit is now honoured. Where more than one
  applies, the most generous wins, and a limit set lower than the server default really does
  restrict that role rather than being quietly overruled.
- **The admin panel no longer fails to open a menu when a summary line gets long.** If a
  dropdown entry's summary grew past what Discord allows - for example a tier with many roles
  assigned to it - the whole screen failed with an error instead of showing. Long summaries now switch to a
  compact form such as "12 roles assigned" - the full list still appears in the text right
  above - and the menu always opens. Also, a few settings descriptions on the main panel screen
  were tightened so they display in full instead of being cut off mid-sentence.

## [Unreleased] - 2026-08-13 (the change history grew up)

### Changed
- **The change history page now looks like the rest of the dashboard.** It has the usual header
  and a Settings button to get back where you came from, instead of the bare page it used to be.
- **It opens with the totals for the whole log,** not just the page of changes on screen: how
  many changes have been recorded, how many people have made one, how many came from the
  dashboard and how many from the panel in Discord, a bar for each part of your settings so you
  can see what actually gets changed around here, and the date of the oldest change still held.
  Changes are kept for a year and then drop off on their own.
- **The section filter and the table now use the same names as the settings page,** so you pick
  "Would You Rather" instead of "wyr".
- On a narrow screen the table slides sideways on its own rather than stretching the whole page,
  so the rest of the page stays where you left it.
- The privacy page now shows its real effective date of August 13, 2026 - the day the data
  collection choices went in.

## [Unreleased] - 2026-08-13 (your data, your call)

### Added
- **You can now tell Codex to stop collecting data about you.** The dashboard's Privacy & Data
  page has a switch for everything at once, and one each for Would You Rather, suggestions,
  boost tracking, and the cached copy of your server profile. Your choice applies to your
  account in every server that uses Codex and takes effect within about a minute.
- **What turning collection off means, honestly:** your votes on daily questions and on
  suggestions are acknowledged but not saved; sending in a Would You Rather question is politely
  refused, because a submission has to store who sent it; your suggestions still post, but
  always anonymously - no status messages, no record tied to you, and no editing them later;
  boosts are no longer recorded or announced; and you are left out of the server member
  snapshot.
- **Turning collection off never deletes anything by itself.** It stops new records from that
  moment on. Erasing what is already stored is still the separate Delete button on the same
  page.

### Changed
- **Downloading your data now really includes everything Codex holds about you**, not just part
  of it: votes, questions you sent in, suggestions and suggestion votes, notification
  preferences, your member profile snapshot, boost history, your whitelist entry if staff added
  one, and admin changes you made.
- **Deleting your data covers all of that too**, and the page now says plainly what stays and
  why: a whitelist entry written by staff (it is also what grants your access), the admin change
  log, anonymous suggestions (nothing links them to you), and your privacy choices themselves -
  so wiping your data can never quietly turn collection back on. Questions you submitted stay in
  the question bank with your name taken off them.
- **The Privacy & Data page has been rebuilt to match the rest of the dashboard**, its delete
  confirmation still asks you to type DELETE before anything happens, and its server picker now
  lists every server where Codex holds anything of yours.

## [Unreleased] - 2026-08-13 (the settings page became a living web)

### Fixed
- On phones, the server panel on the settings hub now shows its close button and its server
  icon in full instead of cutting them off at the panel's rounded edge, and the close button
  stays put while you scroll the panel.

### Changed
- **Picking a server to manage is now a web you can play with.** The settings page fills the
  whole screen with your servers strung together on silk strands, drifting slowly and never
  quite settling. You can grab any server, or the sigil at the centre, drag it around and throw
  it - it carries on flying and bounces off the edges, and the rest of the web sways after it.
  Bigger servers feel heavier when you throw them.
- **Servers are sized by how many members they have,** so your busiest server is the biggest orb
  in the web. A server Codex has not counted yet just gets the standard size.
- **A server tells you where it stands at a glance.** Ready servers glow violet, servers that
  still need setting up have an amber pulse, and a server Codex has not been added to sits dim
  and faded until you invite it.
- **Choosing a server grows its menu out of the web itself,** on a glowing strand running back
  to the server you picked, with Edit Guide, Edit Greeting, Settings and Audit Log inside it
  (or the invite link, if Codex is not in that server yet). Close it with the x, by picking the
  same server again, or by clicking anywhere in the empty dark.
- **On a phone, the menu rises from the bottom of the screen** instead of floating over the web,
  and the web drifts upward to stay visible above it - the strand still runs from your server
  down into the menu.
- **Keyboard still works throughout** - tab to a server, press Enter or Space to open and close
  its menu. If you have asked your device to reduce motion, the web is drawn settled and still,
  with no drifting, no flight and no pulses, and everything remains selectable.

## [Unreleased] - 2026-08-12 (your stats are back, and the embed builder grew up)

### Fixed
- **Voting on the fourth or fifth answer of a poll works now.** It used to say your vote had
  failed even though it had been counted, and clicking again gave the same error every time.
- **Everyone can open the dashboard again, not just admins.** If you share a server with Codex,
  it now shows up when you log in, with your own stats - the redesign had accidentally locked
  members out entirely.

### Added
- **Your personal stats are on the dashboard for real this time** - votes cast, day streak, your
  suggestions with their outcomes, and what happened to questions you sent in. Admins see them
  too, first on the page with the server overview right below, so running the server does not
  cost you your own page.
- **Your votes are broken down by question type** - Would You Rather and answer-style polls each
  get their own count. Open-ended discussion questions do not have vote buttons, so they read
  "not counted" instead of pretending to be zero.
- **A "What you can use" section on the dashboard** shows what your roles unlock here: which
  embed features you have, your colour palettes with the actual colours shown, your description
  length limit, whether you can review questions or manage drops, the roles you can give
  yourself, and your screening status.
- **Building an embed now happens in two steps**: you fill in the text, then you get a private
  preview of the real embed - pick your colour from dropdowns, switch the timestamp on or off,
  and press Post when it looks right (or Cancel and nothing gets posted).
- **Footers work now.** If your roles allow it, there is a Footer box in the embed builder.
- **Embeds can show the time they were created**, next to the footer, if your roles allow it.
- **New server setting: "Free Color Access".** Admins can let everyone pick any colour they
  like. It is off to begin with, and the panel asks for confirmation before turning it on.

### Changed
- **Embed features are handed out per feature.** Anything an admin has not restricted is open to
  everyone; anything they have restricted belongs to those roles only. `/embed features` now
  tells you which is which instead of listing switches that did nothing.
- **Embed colours follow the palettes your roles give you.** If none of your roles has a
  palette, your embeds use the server's default colour, and `/embed colors` explains that
  instead of showing an empty list.
- **"Author Field" is gone from the embed feature list** - it never did anything.
- **Resetting a member's voting record in the admin panel now clears everything it should**:
  their leaderboard totals, the individual votes behind them, and their notification prompt
  settings. Questions they suggested are kept, since those belong to the server.

## [Unreleased] - 2026-08-12 (the dashboard fits a phone again)

### Fixed
- **The dashboard is readable on a phone.** Every panel was being squeezed into half the width of
  the screen, so headings wrapped mid-word and suggestion titles were cut off after a few letters
  ("Add a cha..."). On a narrow screen each panel now takes the full width and reads normally.

## [Unreleased] - 2026-08-11 (the dashboard tells you what your server is doing)

### Added
- **Your server's dashboard now opens on a real overview instead of a row of links.** The first
  thing on the page is a line for every part of Codex - the daily question, suggestions, new
  members, the guide, the info board, drops, trackers and announcement threads - each saying
  whether it is on, off, or switched on but still missing something it needs. That last one
  matters most: a feature that looks enabled while quietly doing nothing now says so, and takes
  you straight to the setting that fixes it.
- **The daily question shows real history.** A day-by-day chart of the last 30 days, including
  the days nobody voted so a quiet stretch actually looks like one. Alongside it: today's
  question with its votes and how many people voted, when the next one goes out, and how healthy
  your question bank is - including how many questions can never be posted because they are in a
  format your server has switched off.
- **A "waiting on you" list.** Suggestions still needing a decision and member questions awaiting
  review, in one place with how long they have been sitting. It links into Discord rather than
  answering them for you, so there is still only one place a decision gets made.
- **Your server's own content is on the front page** - how many guide pages and board responses
  you have, when each was last edited and by whom, and a way straight into the editor.
- **Your own activity page now shows a real voting streak** as a run of consecutive days, plus a
  chart of your last 30 days.
- **You can finally see what happened to questions you sent in.** How many were used, how many
  are still waiting on a moderator, how many were turned down, and for the most recent one that
  was used, when it went up and how many people voted on it.
- **Your suggestions are listed with their outcome and vote count**, instead of just a total.
- **Boosters can see how long they have been boosting.**
- **You can search your settings.** Type in the box above the settings list and it narrows to the
  sections holding a matching setting, by name or by description.

### Changed
- **The dashboard uses the space on a wide screen.** Everything used to stretch to whatever width
  your monitor was, so a card holding two numbers could be over a thousand pixels wide and mostly
  empty. Sections are now sized to what they actually contain, and things that are only a single
  number - members, boosters, people wearing the server tag - sit together on one line instead of
  each taking a whole panel.
- **Server settings is easier to get around.** The row of nine tabs is gone, replaced by a list
  down the side grouped by what it affects, where each entry shows at a glance whether that
  feature is on, off, or still missing something. The settings themselves sit in a readable
  column, and a panel on the right shows what the feature you are looking at is currently doing.
- **Nothing moved out of reach.** Every setting is still there. The admin channel that used to sit
  under "General" now lives with Suggestions, which is what it is actually used for. Saving works
  exactly as before: nothing saves itself, each part has its own Save button, and you are warned
  before leaving with unsaved edits.
- **Links into settings land where they should.** The section you are on is part of the page
  address now, so a link from the overview opens straight to it and a reload keeps you there.
- **Picking a server is a menu rather than a row of buttons** that ran off the edge of the screen
  once you were in more than a handful of servers.

### Fixed
- **Admins who get access through a Panel Access role can use the settings form again.** The
  channel and role dropdowns came up empty for them with no error to explain why, because those
  two lists only accepted Manage Server holders while the page around them accepted the role.
  Both now accept exactly the same people the settings page does.
- **The channel and role pickers are honest when they cannot load.** They now say so, and keep
  whatever you already had saved, instead of showing an empty list that reads as "this server has
  no channels".
- **The activity chart on your dashboard shows your real voting history.** It was previously a
  fixed decorative shape that never changed, no matter how much or how little you had voted.
- **Removed a vote breakdown that never meant anything.** It added up how often you picked "the
  first option" across every question you had ever answered, but which option comes first is
  arbitrary from one question to the next, so the bar was showing noise.

## [Unreleased] - 2026-08-11 (buttons built in the dashboard save again)

### Added
- **An "Edit Board" button on the dashboard.** Your server's page already had shortcuts straight
  into the guide and the welcome message; the info board now has one too, so you no longer have
  to open the guide editor first and switch over to the board by hand.

### Fixed
- **The builder no longer refuses to save a button that jumps to another page or hands out a
  role.** Once you picked what a button should do, the builder complained that the button "must
  not have a url" - even though you had never given it one - and the Save button stayed greyed
  out. Pasting the very same layout in as JSON worked, which made the whole thing look
  arbitrary. Choosing a button's action now properly clears the leftover link address, so what
  you see in the builder is exactly what gets saved.
- **Link buttons save properly too.** The same fault hit them from the other side: typing a web
  address into a link button made the builder insist the button "must not have an action", and
  again refuse to save. Both info boards and the welcome message were affected.
- **You can read the "Unsaved changes" warning again.** When you left the builder with work you
  had not saved, the pop-up asking whether to stay or leave showed its two buttons as pale
  boxes with near-invisible white labels, so you had to guess which one was Leave and which was
  Stay. They now use the same colours as every other button in the dashboard.

## [Unreleased] - 2026-08-10 (two pairs of commands became one each)

### Changed
- **Browsing suggestions is now one command, `/suggestions`.** It replaces `/suggest-search`
  and `/suggest-mine`. It opens a private list only you can see, and you can change the
  category and status filters right there instead of running the command again. **Mine only**
  narrows it to your own suggestions. Every entry shows its status, category, short ID and
  vote count. Submitting a suggestion has not changed - `/suggest` works exactly as before.
- Anything you sent in anonymously is not tied to your account, so it will not appear under
  **Mine only**. That is what anonymous means, and the list says so rather than leaving you
  wondering where it went.
- **The member whitelist is now one command, `/whitelist <user>`.** It replaces
  `/whitelist add` and `/whitelist remove`. Give it a user ID or an exact username and it
  tells you where that person stands - whether they are on the list, who put them there and
  why, or that they were taken off before - and offers only the button that fits: Add, Remove
  or Reactivate. It also shows how old their account is against what this server asks for and
  whether they would be turned away without a whitelist entry, which you previously had to
  work out yourself.
- Removing someone from the whitelist now asks you to confirm first, and the screen updates
  itself afterwards instead of leaving you looking at information that is already out of date.

### Fixed
- **You can now reach every suggestion.** The old search showed the first five matches and
  there was no way to see the sixth, and the count underneath was wrong - it would say
  something like "showing 5 of 10" no matter how many suggestions actually matched. It now
  reports the true number of matches and lets you page through all of them.
- **The whitelist no longer claims to have removed a role when it did not.** If the bot cannot
  take the whitelist role off someone - usually because the role sits above the bot's own - it
  now says so and tells you to remove it by hand, instead of reporting a clean removal.
- Removing someone from the whitelist is recorded the same way whether you did it from the
  command or from the panel, and the entry in your server's audit log now names the command
  you actually used.

## [Unreleased] - 2026-08-10 (your own questions come first)

### Changed
- **Your server's own questions now get posted before the shared ones.** If you are drawing
  from both, the daily question is picked from the questions you added yourself for as long
  as there are any your server has not seen yet. Only once you have worked through your own
  does it start using the shared bank, and only once everything has been posted at least
  once does it begin repeating - the least-seen question first, so the rotation never
  stalls. Before this, your questions simply queued up alongside the shared ones and a
  server that wrote its own could go a long time without seeing one.
- A question of your own that has already run several times does not jump ahead of a shared
  question your server has never seen. "Yours first" means the ones you have not used yet,
  otherwise the shared bank would never be reached at all.
- Nothing changes for a server that has not added any questions of its own.

## [Unreleased] - 2026-08-10 (command list cleanup)

### Changed
- **The slash command list is a lot shorter, and members only see commands they can
  actually use.** Several staff commands were showing up for everyone and simply refusing
  to run - Discord had no way to know they were restricted. Those are now hidden from
  members who cannot use them, and the ones that were really admin screens have moved into
  `/admin panel` where the rest of the settings already live.
- **The info board commands are gone.** `/board post`, `/board refresh` and `/board info`
  all now live in the panel under **Info Board**. **Post / Update Board** puts the board up
  in a channel you pick, moves it somewhere else, or refreshes the copy that is already
  posted; **Board Status** shows where it lives and whether the layout is valid. Posted
  boards keep working exactly as before - nothing needs re-posting.
- **Reviewing question suggestions and clearing a member's voting record moved to the
  panel**, under **WYR Settings -> Question Bank**. `/wyr queue` and `/wyr reset_stats` are
  gone; **Review Suggestions** walks you through what is waiting one at a time, and
  **Reset Member Stats** has a member picker and a confirmation step.
- **Whitelist and greeting commands are now hidden from ordinary members.** If you give
  Panel Access to a role that does not have Manage Server, you can still hand that role the
  commands under **Server Settings -> Integrations**.
- **The whitelist and greeting screens moved into the panel.** `/whitelist list` and
  `/whitelist check` are gone - **New Members -> Whitelisted Members** shows everyone on the
  list a page at a time instead of stopping at 25, with who added them, when and why, and a
  Remove button that also takes the whitelist role back off them. Since the list shows
  everybody, there is nothing left to look one person up for. Acting on one person is
  still a command.
- **Testing your greeting now tells you where it is going.** `/greeting test` has become
  **New Members -> Send a Test Greeting**. It names the channel the test will be posted in
  before you send it, lets you pick who gets greeted, and refuses with a clear reason when
  the greeting could not arrive - no greeting channel, a channel that has been deleted, no
  greeting built yet, a layout with a mistake in it, or the bot not being allowed to post
  there. `/greeting info` is gone; **New Members -> View Status** already showed everything
  it did.
- **The boost commands are gone, and boost information moved into the panel.** `/boosters`
  and `/boosthistory` have been replaced by **Trackers -> View Boosters**, which shows the
  server's boost count and level, everyone boosting right now with how long they have been
  at it, and the recent boost starts and stops in one screen instead of two commands. Who
  is boosting is now something staff look up rather than anything a member can pull into
  chat. Boost tracking itself is unchanged - starts and stops are still posted to your
  boost log channel as they happen.
- The `/help` menu's "Boosts & Drops" section is now just **Drops**, since `/drop` is the
  only command left in it. It still explains where boost information lives.

### Fixed
- **Boost history could come back blank after a restart.** When the bot came back online it
  compares who is boosting against what it recorded, and working out how long a member had
  boosted before they stopped could fail outright - so anyone who stopped boosting while the
  bot was offline was never written into the history. Those catch-ups now go through
  correctly.
- **Owner-only tools no longer appear in the command list of every server.** They now
  register to a single private server. If that server is not configured they simply do not
  load, instead of quietly falling back to being visible everywhere.
- **A denied whitelist command used to point you at a command that does not exist.** It said
  to run `/config view` to see who has access. It now names the Panel Access role and where
  it is granted, the same way every other permission message does.

## [Unreleased] - 2026-08-10

### Added
- **You can now fill the daily question bank with your own questions.** Until now every daily
  question came from one shared pool and there was no way to add to it. Under **WYR Settings ->
  Question Bank** in the admin panel you can now write questions one at a time, or upload a whole
  file of them at once with **Import Questions** (there is a Download Template button so you can
  see the shape before you start). Questions you add are private to your server - no other server
  will ever post them - and a question you already have is skipped rather than added twice.
- **You can choose where your daily questions come from.** Keep drawing from the shared pool plus
  your own questions, use only your own, or use only the shared pool. If you pick "only my own"
  before adding any questions, nothing will post until you add some.
- **Daily questions no longer have to be a choice between two things.** Alongside Would You
  Rather, a server can post a general question with up to five answers, or an open-ended prompt
  with no answers at all where the thread is the whole point. Pick which kinds your server posts
  under **Question Types**; servers keep posting Would You Rather only until you change it.
- **Browse and delete your own questions** from the panel, a page at a time, with a confirmation
  step before anything is removed.
- **Members can suggest questions, and a moderator approves them.** Turn on **Member Suggestions**,
  pick a channel for the review posts (or a reviewer role), and members can send in their own
  questions with `/wyr submit`. Each one arrives with Approve and Decline buttons; approving it
  puts it straight into your server's rotation, and the member gets a DM either way. You can cap
  how many suggestions one member can have waiting, and `/wyr queue` lists what is outstanding.
  If nobody is set up to review them, a member is told so up front rather than sending a
  suggestion into a queue nobody will read.
- **The settings pages now warn you when a question will not be posted.** Adding, importing or
  approving a question of a type your server does not currently post says so, and offers a single
  button to turn that type on - so a question can never quietly sit in the bank unused.
- **The web dashboard covers all of it too**, including separate thread wording for each question
  type, and the vote breakdown now counts every answer on questions with four or five options.

### Fixed
- **A question posted by hand now counts toward the rotation.** Posting one with `/wyr post` used
  to leave it looking unused, so the same question could come back again the next morning.

## [Unreleased] - 2026-08-07

### Added
- **The dashboard now links to the project's new About page.** The login page and the footer
  both point to a new page on the main site (eosofficial.club/about) explaining the whole
  Empire of Shadows project - what each bot does, why it is built as six separate bots instead
  of one big one, and how to report problems.

## [Unreleased] - 2026-08-06

### Changed
- **The separate moderator access level is gone.** The admin panel and the web dashboard now
  need **Manage Server** or a **Panel Access** role - there is no longer a lesser "mod" tier that
  could open them with a limited view. Anyone who was reaching the panel or the dashboard through
  a Mod Access role will find they no longer can; give them a Panel Access role if you want them
  to keep getting in, and remember that grants full access. The same applies to the staff-only
  commands: the info board, the greeting commands, and the whitelist (including `/whitelist list`
  and `/whitelist check`, which mods could previously view) are all admin-only now.
- **The Mod Access Roles picker has been removed** from both the admin panel and the dashboard,
  and any roles you had listed there no longer grant anything.
- **"Role Configuration" is now just "Panel Access Roles".** With only one setting left inside it,
  the extra menu step was pointless - picking it from the panel's main list opens the role picker
  straight away instead of a menu holding a single entry.

## [Unreleased] - 2026-08-05

### Added
- **Create roles and channels straight from the picker.** Every role and channel picker in the
  admin panel now carries a Create button: type a name and the new role or channel is created and
  selected in one step, without leaving the panel. The button first checks that the bot itself is
  allowed to create it and tells you which permission is missing instead of failing afterwards.
  Text channel names follow Discord's rules (lowercase letters, digits and dashes), and a rejected
  name comes back with a Try Again button that keeps what you typed.
- **Pick a category when creating a channel.** The Create Channel button in the admin panel now
  lets you choose which category the new channel goes under - or leave the picker empty to create
  it at the top of the channel list. If something goes wrong, Try Again keeps both the name you
  typed and the category you picked.

### Changed
- **The panel now refuses roles that would not actually work.** The pickers that decide who can
  open the admin panel no longer accept @everyone or roles managed by an integration (bot roles,
  booster roles) - membership of those is outside the server's control, so allowing them would
  open the panel wider than intended. Regular admin roles still work, including ones that sit
  above the bot. Every refusal explains itself.

## [Unreleased] - 2026-08-02

### Added
- **There is now a `/help` menu.** Run `/help` and you get a browsable panel covering
  everything the bot can do, one category at a time: the server guide and info board,
  suggestions, Would You Rather, boosts and Prime Gaming drops, and embed building. Each
  page lists the commands it covers and what they take. Pick a category from the dropdown
  to switch pages, and there is a button straight through to the web dashboard. Only you
  can see it. If you can manage the server you also get an Admin page covering the admin
  panel, the board, greeting, whitelist and Would You Rather staff commands.

## [Unreleased] - 2026-08-01

### Changed
- **The bot now asks Discord for far less than it used to.** TheCodex was subscribed to a broad
  default set of server events, most of which it never did anything with - reactions, emoji and
  sticker changes, voice activity, typing, invites, webhooks, integrations, bans, scheduled events
  and automod. It now asks only for the four it actually uses. Nothing you can see changes; the
  bot simply stops being told about things it was ignoring anyway.

### Fixed
- **The privacy policy was wrong about how your suggestions reach us.** It said the bot reads your
  messages and stores the text when it is part of a submission. That is not what happens.
  Suggestions are typed into a pop-up form, and that form's contents are what get stored - the bot
  is not reading your messages to find them. Would-You-Rather was described the same wrong way; all
  that is stored there is which of the two options you picked, and the questions come from a
  question bank we write rather than from members.
- **It also never explained what the bot does read.** TheCodex can see message text, and the policy
  now says exactly where that is used and that none of it is kept: the words you type after
  mentioning the bot become a search of the guide, an announcement's text is used to name the
  discussion thread opened underneath it, and posts in channels set up for drop tracking are only
  counted. None of that text is written down anywhere.

### Changed
- **The policy you agree to when you sign in now covers every Empire of Shadows service.** One
  login signs you in to all of the bot dashboards, but the login screen only ever pointed at
  TheCodex's own privacy policy, which does not describe what the other bots do with your data.
  Signing in now points you to a single combined Empire of Shadows privacy policy covering every
  bot, dashboard and tool. TheCodex's own privacy page has not gone anywhere - it is linked from
  the same line and from the footer, and still holds the detail specific to this bot.

## [Unreleased] - 2026-07-29

### Fixed
- **You can pick your actual timezone again for scheduled posts.** The Timezone setting for both
  Would You Rather and Prime Drops only offered nine choices, so if your server was not in one of
  those nine the closest you could get was "near enough". It is back to the two-step picker: choose
  a region first (Americas, Europe, Asia, Africa, Australia, Pacific and so on), then page through
  the cities in it and pick yours - for example Americas, then Chicago. Each city shows its current
  UTC offset next to it so you can confirm you have the right one. Posts land at the hour you set
  in your own local time, daylight saving included.

- **The builder preview now shows spacing the way Discord actually will.** If you left an
  empty line between two paragraphs, the preview closed the gap up and showed them stacked
  together - then the real message in Discord had the empty line after all. Text that looked
  right while you were writing it came out looking stretched. The preview now leaves the same
  gap Discord does, so what you see while building is what members see.

- **Color Tiers in the admin panel now actually opens.** Picking **Embed Settings -> Color Tiers**
  used to show a short description and a Back button and nothing else, so there was no way to set
  up member colors from Discord at all. It now opens the full Color Sets manager.
- The first time you open it, it asks you to pick a **server default color** - one color everybody
  on the server can always use. Once that is saved, the server is stocked with eight ready-made
  palettes (Common through Legendary, plus Celestial, Nature and Prism) so there is something to
  work with straight away instead of an empty list.
- From there you can create your own palettes, add and remove colors by name, and hand a palette
  out either to a **tier** (everyone at that rank gets it) or directly to a **role** (for staff and
  other special cases). You can also change the server default color at any time, and delete a
  whole palette behind a confirmation step so it cannot happen by accident.
- Small guards so the setup cannot end up in a broken state: a palette always keeps at least one
  color, a palette can only belong to one tier at a time, and colors you have already added are
  skipped rather than duplicated. If a color code cannot be read, the bot now tells you which
  lines it could not understand instead of silently dropping them.

- **The whole Trackers section of the admin panel now works.** Both **Tag Tracker** and
  **Boost Tracker** used to open to a description and a Back button with no controls, so neither
  could be set up from Discord at all.
- **Tag Tracker** now lets you switch it on or off, pick the role to hand out, and set the server
  tag to watch for. There is also a **Detect Tag** button that reads your server's tag straight
  from Discord so you do not have to type it in and risk a typo - it tells you what it found, or
  says plainly if your server has no tag set.
- **Boost Tracker** now lets you switch it on or off and choose the channel where boosts get
  logged.
- Neither tracker will let you switch it on before it can actually work. Tag Tracker asks for both
  a role and a tag first, and Boost Tracker asks for a log channel, instead of turning on and
  then quietly doing nothing.
- The panel also checks the bot can do the job before saving. If the role you picked sits above
  the bot in the role list, or the bot cannot post in the channel you picked, it now says so and
  explains how to fix it rather than accepting the setting and failing later.

- **Updates & Drops can be set up from the admin panel now too.** **Drops Channel**,
  **Tracked Channels** and **Manager Role** were the last three entries that opened to nothing.
  With these done, every entry in the admin panel leads somewhere real.
- **Drops Channel** lets you pick where the daily Prime Gaming post goes, and switch the whole
  feature on or off. The on/off button only appears once a channel is chosen, so you cannot
  switch it on and then wonder why nothing is posting.
- **Tracked Channels** lets you set the channel watched for each of the Updates, Free and Prime
  categories, and there is now a **Clear** button for each one so a channel you tracked by
  mistake can be removed rather than only re-pointed.
- **Manager Role** lets you name one role that can manage drops with `/drop`, alongside admins.
  It can be cleared again to go back to admins only.
- As with the trackers, the panel checks the bot can actually see and post in a channel before
  accepting it, and explains what to fix if not.

- **Members given embed access by tier can now actually use `/embed create`.** If you granted
  a role access through **Embed Settings -> Role Tier Mapping**, that on its own was never
  enough - the command still turned people away unless they also held an admin or mod role.
  The permission check was looking at an old, empty setting instead of the tier mapping the
  panel writes. Tier-based access now works the way the panel has always said it does.

- **Every feature section can now show you its current setup at a glance.** **WYR**,
  **Announcements** and **Trackers** were missing the **View Status** entry that New Members,
  Drops, Suggestions and Info Board already had. All of them have one now, and moderators can
  read it without being able to change anything. The Trackers one also shows how many people
  are currently boosting and how many boost events have been recorded.

- **The admin panel counts the newly-added settings again.** Sections show a "3 of 5 configured"
  style progress note, and the settings added above were being left out of it: **Trackers** had
  no progress note at all, while **Updates & Drops** and **Embed Settings** undercounted. Those
  entries also showed a blank space where their current setting should be. All of them now show
  their progress and a short summary of what is set, for example "On, tag EoS, role set" for the
  Tag Tracker or "2 of 3 tracked (Free, Prime)" for the drops channels.

### Fixed (small things)
- A warning shown when a tier has no roles assigned used a dash style the rest of the bot does
  not use, and said "won't" where the surrounding text spells it out. Reworded for consistency.

## [Unreleased] - 2026-07-27

### Changed
- **Commands now tell you how to switch a feature on instead of looking broken.** Before a server
  is set up, things like `/wyr notify`, `/suggest`, `/drop`, `/embed create`, `/board info` and
  mentioning the bot for the guide all came back with a dead end - "not available", "no colors",
  or just an empty list that looked like nothing had happened. Each of them now says plainly that
  the feature has not been set up yet and names the exact place to do it, for example
  `/admin panel` -> **Suggestions -> Suggestion Channel**.
- Those messages also say **who** can do it. On a brand new server the only people who can open the
  admin panel are the server owner and anyone with Manage Server, so the notice names the owner
  rather than telling everyone else to run a command they cannot use. The owner is pointed at
  **Role Configuration -> Panel Access Roles** so they can hand panel access to their staff and
  stop being the only person who can set anything up.
- If you already have panel access, the same messages address you directly and tell you that you
  can fix it yourself right now.
- Being told "you can't use this" is more useful too. `/board`, `/whitelist` and `/greeting`
  previously answered with a bare "Command Unavailable". They now explain which staff role is
  needed, and if no staff roles exist yet they say so, instead of implying you were denied.
- An empty result no longer pretends to be an answer. `/drop` with no drops channel, an empty
  `/wyr leaderboard` on a server that never turned WYR on, and `/suggest-search` where suggestions
  were never set up now say the feature is not switched on rather than "nothing found".

### Fixed
- Submitting a suggestion on a server with no suggestions channel used to save your suggestion and
  then fail, leaving it stored with nowhere to vote on it. The bot now checks there is somewhere to
  post **before** taking your suggestion, and tells you to send it again once the channel is set,
  so nothing gets quietly swallowed.
- You also find out about a missing suggestions channel straight away, rather than after working
  through the "similar suggestions found" prompt.

## [Unreleased] - 2026-07-26

### Added
- **Info boards.** You can now build a permanent information message and post it in a channel -
  the sort of thing that usually sits pinned at the top of a welcome or info channel. The
  difference is that its buttons and dropdown actually do something: tap **Server Rules** and the
  rules appear just for you, without filling the channel with replies. One tidy message can hold
  a whole handbook.
- Everything a board button reveals is yours to write. In the new **Board** tab of the builder you
  create named responses - Rules, Roles, FAQ, whatever your server needs - and point buttons or
  dropdown options at them. Responses can have their own buttons leading to other responses, so
  you can build a small branching handbook. Buttons can also send someone to a channel or hand
  out a self-assignable role that they can tap again to remove.
- Posting a board is `/board post #channel`. After that, edit it in the builder and run
  `/board refresh` (or **Post / Update Board** in `/admin`) - it **updates the message already in
  the channel** instead of posting a duplicate. `/board info` tells you where the board lives and
  whether its layout is valid. If someone deletes the message, a refresh puts a fresh one back.
- The **Preview** button in the Board tab lets you click through the board exactly as a member
  would: pressing a button opens its private reply below, marked the way Discord marks a message
  only you can see.
- You can now sign yourself up to be pinged whenever a new **Would You Rather** question is
  posted. Every question has a **🔔 Notify Me** button, and the new `/wyr notify` command shows
  whether you're signed up with a single button to change it.
- After you vote or check the results, the bot offers you the notification role - but only if you
  don't already have it. If you'd rather not be asked, **Not Interested** stops the offer for good;
  the button on the question posts and `/wyr notify` still work if you change your mind later.
- Turning the pings back off is always one click: the same message that confirms you're signed up
  carries a **🔕 Turn Off Pings** button, and `/wyr notify` offers it too. Nobody needs to ask a
  moderator to add or remove the role.

### Changed
- **The welcome message is now called the greeting.** With info boards arriving, "welcome" meant
  two different things - the message sent when somebody joins, and the static message sitting in
  the welcome channel. The join message is now the **greeting** everywhere: `/welcome test` and
  `/welcome info` are now `/greeting test` and `/greeting info`, the builder tab reads
  **Greeting**, and the `/admin` panel shows **Greeting Channel** and **Greeting Message Builder**.
  Nothing you have set up changes - your existing layout, channel and on/off switch all carry over
  as they were.
  - One thing to know: buttons on greeting messages already sitting in your channel history will
    stop responding after this update. New greetings work normally.
- Server admins have a new **Notification Offer** switch (in `/admin` under WYR Settings, and on
  the dashboard) to stop the bot offering the role to people as they play. The role stays
  available through the question button and `/wyr notify` either way. For any of this to appear,
  the server needs a **WYR Ping Role** set, positioned below the bot's own role so the bot can
  hand it out.

### Fixed
- Builder error messages were punctuated inconsistently - the same message could mix three
  different dash and arrow characters depending on which part of the check produced it, and the
  wording did not always match between the live editor and the message you got on save. They now
  read the same everywhere: `Container #1 -> Button "Rules" - label must be a non-empty string.`
- The `/admin` panel's setup progress was counting things you cannot actually configure. Screens
  like **View Status**, **Export** and **Update Status** were being added to each category's
  "X of Y configured" total, so a category could never read as finished no matter how much you
  set up - **Suggestions** was stuck at "1 of 4" with a fully working setup, and **New Members**
  and **Updates & Drops** were each one short. Only real settings count now, and a category that
  holds nothing but action screens just shows its name instead of a meaningless total.
- A list you had not put anything in yet (such as an empty tracker list) was being counted as
  configured. An empty list now correctly reads as still needing setup.
- The **Docs** button in the guide and welcome builders only said "Documentation file not found".
  The help pages had gone missing, so there was nowhere to look up what a block does or why a
  design refused to save. All of it is back and rewritten for the builder as it works today:
  a walkthrough of the screen, a plain-language reference for every block and its limits, the
  full list of `{placeholders}` and where each one works, and six copy-and-paste example layouts
  per builder, plus a list of the errors that block saving and how to clear each one.

## [Unreleased] - 2026-07-23

### Changed
- The dashboard now keeps a readable activity log. Every settings change, sign-in and rejected
  request is recorded with who did it, which server it was for, whether it worked and how long
  it took - so an admin can look back and see what happened. Ordinary page loads stay out of the
  log unless you ask for them (set `DASHBOARD_LOG_READS=1`).
- The dashboard had been running with debug logging left on, which buried anything useful under
  a constant stream of internal chatter. It now logs at the normal level, to both the console and
  a rotating file under `logs/`. Set `LOG_LEVEL=DEBUG` if you ever need the extra detail back.

### Fixed
- In the `/admin` panel, changing a setting that opens a text box saved your value but then
  errored out instead of taking you back to the menu, and the panel stopped responding. It
  now returns you to the menu with the new value showing.
- The **Privacy Policy** link on the sign-in screen was showing in the browser's default
  blue, which is very hard to read on the dark background - and it turned an even darker
  purple once you had visited the page. It is now a light violet with an underline, so it
  reads clearly and obviously looks like a link. Any other plain link on the dashboard that
  had the same problem is fixed too.
- Links in the footer (including **Privacy Policy**) were the same grey as the text next to
  them, so they did not look clickable. They are now brighter and underline when you hover
  or tab to them.

## [Unreleased] - 2026-07-21

### Changed
- Exporting suggestions from the admin panel now uses the same exporter as the rest of the ecosystem. Exports contain the same information as before; CSV column headers now use the field names (for example `suggestion_id` instead of "ID"), and dates in the JSON export are in standard ISO format.

## [Unreleased] - 2026-07-20

### Fixed
- Uploading a custom **Welcome Message** or **Guide** JSON file in the admin panel works again. Every upload was failing behind the scenes, so custom layouts could never be saved. Uploads are now checked against the expected format before saving, and a bad or non-JSON file gives a clear explanation instead of a generic error.
- Changing a suggestion's status from the admin panel no longer throws an error when you type a status it doesn't recognise. It now replies with the list of valid statuses so you can try again.
- When you enter a value the admin panel rejects (for example a number outside the allowed range), it now shows a short "Invalid Input" note explaining the problem, instead of failing with a generic error and losing what you typed.

### Changed
- Adding or removing members from the screening whitelist is now limited to admins. Moderators can still view the whitelist (`/whitelist list` and `/whitelist check`) but can no longer change who's on it, matching the rule that moderator tools are view-only.
- The Would You Rather commands (`/wyr stats`, `/wyr leaderboard`, and the rest) no longer appear in direct messages, where they had no server to look things up in. They are server-only now, like the rest of the bot's commands.

## [Unreleased] - 2026-07-19

### Fixed
- The `/drop` command works again. It had stopped loading entirely after a recent admin-panel update, so browsing Prime Gaming drops (and the manager-only test and unsent-drops views) were unavailable. When one of these drop panels sits unused for five minutes it now shows a clear "session timed out, use `/drop` again" notice instead of leaving dead buttons.

## [Unreleased] - 2026-07-17

### Fixed
- Would You Rather now keeps adult questions out of channels that are not age-restricted. If a server's WYR channel is not marked **Age-Restricted** in Discord, the daily question is always a safe-for-work one, even if the category is set to NSFW or Mixed. Posting one by hand with `/wyr post category:nsfw` in a channel that is not age-restricted is turned down with a note explaining why, instead of posting.
- The **Mixed** WYR category works now. It was never posting anything at all, so servers using it saw no daily question. It now draws from both safe-for-work and adult questions in an age-restricted channel, and from safe-for-work questions only everywhere else.

## [Unreleased] - 2026-07-12

### Changed
- Adding TheCodex to a server from the dashboard now asks only for the permissions the bot actually uses (posting messages and embeds, managing its own discussion threads, managing the whitelist/tag/guide roles, and removing brand-new accounts) instead of requesting full Administrator access.
- If the bot is removed from a server and added back within a day, that server's settings and history are now kept instead of being wiped straight away. Previously, leaving a server - even briefly or by accident - erased all of its saved data immediately.
- Checking server boosters is now done with slash commands - `/boosters` (who's currently boosting) and `/boosthistory` (a member's boost status and recent boost activity) - instead of the old `.boosters` and `.boosthistory` text commands, matching the rest of the bot's commands.
- Cloning a bot embed is now done by right-clicking the message and choosing **Apps -> Clone Embed** (available to members who can Manage Messages). It asks where to post - this channel, or another one you pick from a menu - then re-posts the embed(s) there as a clean copy, with no "used a command" line above it, and leaves the original message in place. This replaces the old hidden `.embed clone` / `.embed preview` / `.embed batch` text commands.

### Fixed
- Tightened the safety check on where the dashboard sends you after you sign in, so a specially crafted login link can no longer bounce you to a look-alike outside site.
- When the guide is turned off for a server, mentioning the bot there no longer pops up a guide response. It now respects the guide's on/off setting.
- Searching suggestions with `/suggest-search` returns matching results again, and submitting a suggestion once more warns you when a very similar one already exists. Both had quietly stopped working and always came back empty.
- The 👍 / 👎 / ❤️ / 🤔 vote buttons on posted suggestions keep working after the bot restarts. Previously, any vote cast after a restart was recorded against the wrong place instead of the suggestion you clicked on.

## [Unreleased] - 2026-07-10

### Added
- Running `/suggest` on its own now opens an interactive suggestion form instead of asking you to fill in command options. The form has an **Edit Details** button (title, description, and optional extra details), a dropdown to pick the category, a button to turn anonymous posting on or off, and **Submit** / **Cancel** buttons. Your choices update in place as you go. You can still use `/suggest` the quick way by passing `suggestion_text` directly, which skips the form.
- The **View Status** screens for **Updates & Drops** and **New Members** now actually work instead of opening to a blank screen. For Drops it shows a live summary - the posting channel, daily post time, tracked channels, and per-category drop totals. For New Members it shows the screening settings plus whitelist counts (active, inactive, total, and how many currently have the role).

### Changed
- Removed the `template` option from `/suggest`. It overlapped with the category choices and made the command more confusing than helpful. Guided prompts still live inside the new form (and the "suggest a feature" button in the welcome flow is unchanged).
- Tidied up the admin panel by removing the leftover **View Status** entries under Embed Settings, WYR, Trackers, Announcements, and the Guide. Those entries only repeated settings you can already see, and they opened to a blank screen. The overview at the top of the panel still shows every setting when you press **Show Config Details**. The **View Status** entries that show real activity (Suggestions, Updates & Drops, and New Members) are kept and working.

### Fixed
- The admin **Suggestions** panel now works again. Viewing the suggestion stats (View Status), changing a suggestion's status (Update Status), and exporting suggestions to CSV/JSON were all silently failing behind the scenes; they now run correctly.

## [Unreleased] - 2026-07-09

### Added
- Admins can once again change a suggestion's status (Under Review, Approved, Implemented, Rejected, or On Hold) from the admin panel, under **Suggestions → Update Status**. Updating a suggestion refreshes the posted suggestion message, renames its discussion thread to show the new status, and (for non-anonymous suggestions) sends the author a direct message about the change.
- The **Suggestions** section of the admin panel now has a working **View Status** summary (totals, a breakdown by status and category, and the top contributors) and an **Export** option to download all suggestions as a CSV or JSON file.

## [Unreleased] - 2026-07-06

### Changed
- Mentioning the bot now takes you straight into the guide instead of a topic-picker menu. The old "📖 Server Guide - Select a topic below" menu has been removed. The page at the top of your guide is now its **Home page**: mentioning the bot with "help" (or "guide", "faq", "support"), or with anything that doesn't match a specific topic, opens the Home page. Mentioning it with a keyword that matches a topic still opens that topic directly.
- Mentioning the bot on its own (with no words) shows a short "How to Use the Server Guide" walkthrough with tips on the different ways to ask for help, plus quick buttons to open the guide or search.
- The "Main Menu" button on guide pages is now labelled "Home" and takes you to the guide's Home page (the page at the top of your guide). The Home page itself no longer shows the Back or Home buttons, since it's already the top of the guide.
- The Home page now automatically shows a "Jump to a section" dropdown listing the guide's other top-level sections (the Home page itself is left out), so people can reach any section from the start without you having to add links by hand.

### Fixed
- Dropdown options you add to a guide page that link to another page now work when selected. Previously they did nothing and Discord showed "Interaction failed"; they now open the linked page as expected. (Link buttons were already working - this was only the dropdowns.)

## [Unreleased] - 2026-07-03

### Added
- You can now export a guide or welcome layout to a JSON file (an "Export JSON" button next to "Import JSON"), so you can back it up or share it with another server.

### Changed
- Importing a layout now checks that the file is a valid, reasonably-sized layout before loading it, instead of loading anything and only warning you when you try to save. Files that are too large or malformed are turned away with a clear message and your current work is left untouched.
- The import button now only accepts real `.json` layout files. If you pick something else (an image, a document, a program, a zipped file, or a file just renamed to `.json`), it's turned away with a clear message instead of being loaded.
- Imports are now checked for unsafe content and turned away if found: raw HTML or script snippets in your text or labels, hidden right-to-left/invisible characters that can be used to disguise text, and a couple of special property names that could be used to tamper with the page. Normal formatting, emoji, channel/role mentions, and non-English (for example Cyrillic or Chinese) text are all still fine.

### Fixed
- The admin "Edit Welcome" button now opens the welcome-message editor instead of taking you to the guide editor. The "Edit Guide" button still opens the guide editor as before.
- In the guide builder, the delete "×" button is no longer hidden behind the preview when a component is set to a dropdown (select) menu, so you can remove it again.
- Guide and welcome messages the bot posts can no longer ping @everyone, @here, or a role even if someone puts those into the text - they now show up as plain text. (Direct mentions of the person being welcomed still work, and the daily "Would You Rather" role ping is unaffected.)
