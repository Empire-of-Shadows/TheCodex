import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { api } from "../api/client";
import type { User } from "../api/types";
import AppHeader from "../components/AppHeader";
import { DAILY_QUESTIONS } from "../components/dailyQuestions";
import { DashHero } from "../_engine/components/DashHero";

// Bumped 2026-11-23: the "what we collect" list gained open-guide records
// (who a guide is for, deleted when it closes). The rule this fleet follows is
// that the date moves only when the TEXT actually changed - a date bumped for a
// markup edit claims terms changed on a day they did not. This one is a real
// change, so it moves.
//
// Bumped 2026-12-09: section 6 said a removed server's data goes "after a short
// grace period". It now says exactly when (24 hours after a removal the bot sees,
// 48 hours after it finds one that happened while it was offline, or a leftover),
// that re-adding the bot inside that time keeps everything, and what is kept
// (the audit log and members' own privacy choices).
//
// Bumped 2026-12-27: choices can be set for one server; what is still stored while
// paused; who can see an anonymous suggestion's sender; every field of the member
// snapshot; join and leave records and open guides in the export and the erasure; the
// row of a member who left; what an erasure leaves behind; the main site's avatars. The
// same day the member snapshot and the channel records got smaller, and the pausing section
// says what happens when a member's choices cannot be checked.
//
// Bumped 2026-12-29: a server's staff can name members in its ping settings (Ping Rules and
// Never Ping), stored by ID in the server's settings.
//
// Bumped 2026-12-30: the technical logs did not name the IP address. The dashboard's activity
// log (dashboard/_engine/activity.py) writes the visitor's name, ID and IP address.
//
// Bumped 2026-12-31: a server's guide and greeting are drafted and published, and their record
// names who did each step last. The export holds the member's own. The same goes for the
// server's info board.
//
// Bumped 2027-01-01: a first vote on a daily question is reported to TheHost for House Points.
// The same day: members can save gamertags and choose who sees them, and both are deleted 30
// days after the member leaves the server.
const EFFECTIVE_DATE = "January 1, 2027";

export default function PrivacyPolicyPage() {
  const [user, setUser] = useState<User | null>(null);

  useEffect(() => {
    api.me().then(setUser).catch(() => {});
  }, []);

  return (
    <div className="app-layout">
      <AppHeader user={user} />

      <div className="page">
        <DashHero
          eyebrow="Legal"
          title="Privacy Policy"
          sub={`Effective ${EFFECTIVE_DATE}`}
        />

        <div className="legal-doc">
        <section className="section card">
          <h2 className="section-title" style={{ marginTop: 0 }}>1. Overview</h2>
          <p>
            This policy explains what data TheCodex ("the bot", "we", "us") collects when you use
            the bot or the web dashboard, how we use it, and the choices you have. TheCodex is part
            of the Empire of Shadows ecosystem and is designed to work in any Discord server. The
            bot has Discord's <strong>Message Content</strong> intent enabled so it can read the
            words you type after mentioning it, but it does not store the text of your messages -
            see "Information we collect" below for exactly what is kept.
          </p>
        </section>

        <section className="section card">
          <h2 className="section-title" style={{ marginTop: 0 }}>2. Information we collect</h2>
          <ul>
            <li>
              <strong>Discord account data</strong> provided through Discord login (OAuth): your
              user ID, username, global display name, and avatar, plus the servers you are in and
              your permissions in them, which we use for access control.
            </li>
            <li>
              <strong>Suggestion text and votes:</strong> the title, description and details you
              type into the suggestion form are <strong>stored</strong> along with the suggestion's
              votes and status, so it can be reviewed and displayed. This text comes from the form
              you fill in, not from reading your messages. When the status of a suggestion you sent
              under your name changes, the message the bot sends you about it is stored with your
              ID. We also keep totals of how many suggestions you sent and votes you cast, counted
              per account across all servers.
            </li>
            <li>
              <strong>Anonymous suggestions:</strong> the stored suggestion never holds your ID.
              Who can still see that you sent it depends on your choice. If you only tick
              Anonymous, your name is hidden from other members, but server staff still see it on
              their copy in the staff channel. If you have paused data collection for suggestions,
              nothing stored links the suggestion to you, and staff cannot see who sent it either.
            </li>
            <li>
              <strong>{DAILY_QUESTIONS} votes:</strong> which option you picked, when
              you picked it, and the running totals. Questions come from a question bank we write
              and from members: a question you submit is{" "}
              <strong>stored</strong> with your Discord ID so staff can see who sent it and the
              bot can message you their decision. You are not named when the question is posted. If
              staff move it to the question bank all servers share, your ID is removed from that
              question; your original submission keeps it until you delete it.
            </li>
            <li>
              <strong>Notification preferences,</strong> such as whether you asked to be pinged
              when a new daily question is posted.
            </li>
            <li><strong>Server-boost records</strong> for the servers you boost.</li>
            <li>
              <strong>Member whitelist entries:</strong> who may join a server although their account
              is newer than it asks for. These are written by server staff, not by you.
            </li>
            <li>
              <strong>Ping settings:</strong> a server's staff can name you in its Ping Rules and
              Never Ping settings, which decide who can be pinged through messages members build
              with the bot. Your user ID is then stored as part of the server's settings. These are
              written by server staff, not by you.
            </li>
            <li>
              <strong>A change history</strong> of admin actions, recording who changed a setting and
              when, for servers you help manage.
            </li>
            <li>
              <strong>A cached copy of server structure</strong> - member, role, and channel lists
              for the servers the bot is in - kept so the dashboard and bot can resolve names and
              permissions quickly, along with usage analytics. Your part of that cache is the
              member snapshot, a copy of part of your server profile: which server it is, your
              user ID, username, display name and nickname, your roles,
              when you joined, whether the account is a bot, and when the copy was last
              refreshed.
            </li>
            <li>
              <strong>Your ID in a server's own records:</strong> the server record holds its
              owner's ID. Some records name the staff member who handled them, such as who approved
              a question or added a whitelist entry, and who last drafted, published, recalled or
              restored a server's guide, greeting or info board, and who last changed the guide or the
              info board in any way,
              clearing it included, with the time. That stays until the server's
              data is deleted, even if the content is cleared. If staff take you off the whitelist, or name
              you in a ping setting, the change history entry for that holds your ID. Pausing data collection and deleting your data do not
              cover these.
            </li>
            <li>
              <strong>Technical logs:</strong> the bot and the dashboard write log files so we can
              find and fix faults and protect the service. They can hold your user ID and name
              beside something you did, such as joining or leaving a server, also while data
              collection is paused. When you use the dashboard they also hold your IP address. Old
              log files are deleted automatically. Logs are not part of an export or a delete request.
            </li>
            <li>
              <strong>A short record of what changed in a server</strong> - members joining and
              leaving, and roles and channels being created, renamed or deleted - so staff can see
              recent activity in their own server. Your part of that is your account ID against a
              join or a departure, and nothing else. It is <strong>deleted automatically after 30
              days</strong>, and pausing the member snapshot stops this record being
              written for you.
            </li>
            <li>
              <strong>Open guides:</strong> while a guide you opened is open, the bot keeps your
              account ID against that guide message, plus the guide pages you have visited in it,
              so only you can use it and Back works. It is <strong>deleted when the guide
              closes</strong>, about 10 minutes after you last use it.
            </li>
            <li>
              <strong>New-account messages:</strong> if a server only lets in accounts older than
              a set age and removes yours, the bot messages you to explain, at most twice an hour
              and then not at all for a day. To keep to that, it records your account ID and the
              server, how many of those messages it sent you in the current hour and when that
              hour started, how many times you tried to join and when you first tried, and, once
              the limit is reached, when the one-day pause ends. It is <strong>deleted
              automatically</strong> about an hour after the last message, or when the one-day
              pause ends.
            </li>
            <li>
              <strong>Embed editing:</strong> when you make an embed with the bot, it records your
              account ID against that embed so you can edit it afterwards. It is{" "}
              <strong>deleted automatically after an hour and a quarter</strong>: you can start
              an edit for one hour, and the last 15 minutes let you save one you already opened.
            </li>
            <li>
              <strong>Embed drafts:</strong> when you start an embed in the builder and have not
              posted it yet, the bot keeps what you wrote (text, image links and fields) against your
              account ID and the server, so a restart or a lost builder message does not lose your
              work. It is <strong>deleted automatically 24 hours after your last change</strong>,
              and you can export or delete it from the Privacy page.
            </li>
            <li>
              <strong>Gamertags:</strong> if you save your gamertags in a server, the bot keeps each
              one against your account ID and the server, who you share it with, and when you saved
              or changed it. Nobody else sees a gamertag until you share it or post it. If you share
              one with people you choose, <strong>their account IDs are stored in your record</strong>,
              and your ID is stored the same way in the record of anyone who shares one with you. Who
              you chose is not shown to anyone else, and those people are not told. Server staff
              have no page that shows your gamertags.
            </li>
            <li><strong>A session cookie</strong> that keeps you signed in to the dashboard.</li>
            <li>
              <strong>Feature counts:</strong> for each server, the bot counts how many times each
              of its commands and buttons is used per day. It does not record who used them. These
              counts are kept for about 13 months and then deleted automatically.
            </li>
            <li>
              <strong>Server details:</strong> the bot keeps each server's name, icon and member
              count, and updates them while it is in that server.
            </li>
          </ul>
          <p className="eos-muted">
            Tag-tracker status is read live from your Discord roles and is not stored. The bot reads
            message text in three places and stores none of it: the words after a mention of the bot
            become a search query for the guide, an announcement's text is used to name the
            discussion thread opened under it, and posts in channels set up for drop tracking are
            counted without their text being examined. The bot does not archive chat history.
          </p>
        </section>

        <section className="section card">
          <h2 className="section-title" style={{ marginTop: 0 }}>3. How we use your data</h2>
          <p>
            We use this data to run the bot's features, power your dashboard, and gate admin
            features to the right people. We do not sell your data and we do not show
            advertising.
          </p>
          <p>
            Feature counts and server details help us see which parts of the bot are used and look
            after it. A small number of Empire of Shadows staff, given permission to do so, can see
            these server-level figures for every server the bot is in: the list of servers with
            their names and member counts, and how often each command and button is used. They
            cannot see what any individual member does.
          </p>
        </section>

        <section className="section card">
          <h2 className="section-title" style={{ marginTop: 0 }}>4. Cookies</h2>
          <p>
            We use a single session cookie to identify your signed-in session on the dashboard. It
            is required for login to work. Sessions expire automatically after about 30 days, after
            which you will need to sign in again.
          </p>
        </section>

        <section className="section card">
          <h2 className="section-title" style={{ marginTop: 0 }}>5. Third parties</h2>
          <p>
            We rely on Discord for login and as the platform the bot runs on, and on our database
            and hosting infrastructure (MongoDB) to store your data. Your dashboard session is
            shared across the Empire of Shadows ecosystem, so one login covers every bot dashboard.
            We do not share your data with advertisers or data brokers.
          </p>
          <p>
            <strong>TheHost, our games bot,</strong> runs House Points. When you first vote on one
            of the {DAILY_QUESTIONS} in a server TheHost is also in, this bot sends it your user ID,
            the server ID and when you voted. What you picked is never sent, and nothing is sent
            while you have paused data collection for them: pausing also drops a report still
            waiting. One that is already being sent at that very moment, or when you delete your
            data, can still arrive once. TheHost records it only where House Points is on and you are in a house, and its
            own privacy policy covers it from there: deleting your data here does not delete what
            TheHost keeps, which you can delete with TheHost. A report waiting to be sent is deleted
            once TheHost has answered, usually within a minute and after about 30 days at most.
          </p>
        </section>

        <section className="section card">
          <h2 className="section-title" style={{ marginTop: 0 }}>6. Data retention</h2>
          <p>
            Records with a time limit above are deleted when it ends. We keep the others until you
            delete them from the Privacy &amp; Data panel or the server's data is deleted. What a
            delete request leaves behind is listed under "Deleting your data" below. Pausing data
            collection does not remove existing records. Login sessions expire automatically.
          </p>
          <p>
            <strong>If you leave a server,</strong> your server profile there (the member snapshot)
            is kept for about six months after you leave and then deleted automatically. Deleting
            your data removes it sooner. Your gamertags there are hidden as soon as you leave and{" "}
            <strong>deleted 30 days after you leave</strong>, unless you come back before that. Your
            ID is taken out of other members' gamertag share lists by then too. If the bot was offline
            when you left, the 30 days start when it notices. Your other records there, such as votes
            and suggestions, stay until you delete them.
          </p>
          <p>
            <strong>If the bot is removed from a server,</strong> what it stored for that
            server is deleted 24 hours later, including the server's settings, guides and
            info board, {DAILY_QUESTIONS} votes, scores, questions and submissions, suggestions and their votes, boost
            and drop records, the whitelist, members' gamertags, its color sets, the member, role and channel records,
            its daily feature counts, and its name, icon and member count. If the bot was removed
            while it was offline, or something from an earlier removal was left behind, the bot
            finds it after it starts up (and checks again every few hours) and deletes it 48 hours
            after it finds it. Adding the bot back within that time keeps everything. Four things
            are kept: the change history of admin actions, which expires on its own after one year;
            your own privacy choices, so that the bot keeps respecting them if it is added back;
            your suggestion totals, which are counted per account and not per server; and questions
            staff had moved to the shared question bank, which do not hold the submitter's ID.
          </p>
        </section>

        <section className="section card">
          <h2 className="section-title" style={{ marginTop: 0 }}>7. Your choices and rights</h2>
          <p>From the dashboard you can:</p>
          <ul>
            <li>Pause optional data collection, for one feature or for all four.</li>
            <li>Export a copy of your records.</li>
            <li>Delete your data, for one server or across all servers.</li>
          </ul>

          <h3 className="section-title" style={{ fontSize: "1rem" }}>
            Pausing data collection
          </h3>
          <p>
            You can pause the optional records of four features, one at a time or all at once:{" "}
            {DAILY_QUESTIONS}, suggestions, boost tracking, and the member snapshot. You can set
            this for <strong>every server</strong> that uses Codex or, with <code>/privacy</code>{" "}
            in Discord, for <strong>one server</strong>. A choice for one server adds to your
            choices for every server. Choices take effect within about a minute. If Codex cannot
            check your choices for a moment, it treats you as paused.
          </p>
          <p>
            Pausing is <strong>forward-looking only</strong>. It stops future collection and
            never removes what is already stored - deleting your data is the separate control for
            that. With a feature paused: your {DAILY_QUESTIONS} votes are acknowledged but not
            counted and you cannot submit questions; your suggestions still post but always
            anonymously, with no status messages and nothing stored that links them to you, and
            your votes on suggestions are not recorded; boost records and the member snapshot stop
            being written, and the member snapshot switch also stops your joins and departures
            being added to the 30-day record of server changes. While everything is paused you also
            cannot save new gamertags, change them or share them with more people. You can still see,
            post and remove the ones you saved, and share them with fewer people.
          </p>
          <p>Still stored while everything is paused:</p>
          <ul>
            <li>
              what you create yourself: an unfinished embed, the right to edit an embed you posted
              (kept for an hour and a quarter) and an open guide;
            </li>
            <li>the short-lived anti-spam counter for new accounts;</li>
            <li>status messages about suggestions you sent under your name before;</li>
            <li>gamertags you saved before, until you remove them;</li>
            <li>your ID, if another member shares a gamertag with you;</li>
            <li>a whitelist entry, if staff add one;</li>
            <li>your ID in a server's ping settings, if staff name you there;</li>
            <li>the log of admin actions you take;</li>
            <li>your ID in a server's own records, as described in section 2;</li>
            <li>your login session, while you are signed in to the dashboard;</li>
            <li>technical logs, as described in section 2;</li>
            <li>your privacy choices themselves.</li>
          </ul>

          <h3 className="section-title" style={{ fontSize: "1rem" }}>
            Exporting your data
          </h3>
          <p>
            The export holds the records described in section 2 that are kept under your account,
            including your join and leave records, any open guide, and your gamertags with the IDs of
            the people you share them with. For other members' gamertags it only says how many share
            lists you are in on each server, not whose. It does not hold suggestions
            you sent anonymously, because the stored record does not say who sent it, your ID in a
            server's own records (except the steps you took on a guide, greeting or info board, which it
            does hold), technical logs or your login session. Your suggestion totals are only in an export for all servers.
          </p>

          <h3 className="section-title" style={{ fontSize: "1rem" }}>
            Deleting your data
          </h3>
          <p>
            Deleting removes the same records as the export holds, except the ones listed here.
            It does not stop collection: unless you pause the member snapshot, your server profile
            is stored again the next time the server's members are refreshed. A question of yours
            that staff approved stays in the server's question bank without your ID. Your ID is also
            taken out of other members' gamertag share lists.
          </p>
          <p>These stay after a delete request:</p>
          <ul>
            <li>
              your whitelist entry, if a server's staff added one. It is a moderation record they
              wrote and is also what grants your access. Staff can end the access, but the record
              stays until the server's data is deleted;
            </li>
            <li>
              your ID in a server's ping settings, if its staff named you there. It is part of the
              server's settings and stays until staff remove it or the server's data is deleted;
            </li>
            <li>
              change history entries for admin actions you took, which expire on their own after
              one year;
            </li>
            <li>your privacy choices, so that a pause survives a delete;</li>
            <li>your login session, until you sign out or it expires;</li>
            <li>technical logs, which are deleted on their own schedule;</li>
            <li>your ID in a server's own records, as described in section 2;</li>
            <li>suggestions you sent anonymously, because they cannot be found by sender;</li>
            <li>
              messages already posted in Discord. A suggestion's post, its thread and the copy in
              the staff channel are not removed, and neither are gamertags you posted, which have
              their own Remove button;
            </li>
            <li>
              your suggestion totals, when you delete for one server only. They are counted across
              servers, so only deleting for all servers removes them.
            </li>
          </ul>
          <p className="eos-muted">
            Manage all of these from the <Link to="/me/privacy">Privacy &amp; Data</Link> panel
            after signing in.
          </p>
        </section>

        <section className="section card">
          <h2 className="section-title" style={{ marginTop: 0 }}>8. Children</h2>
          <p>
            You must meet Discord's minimum age requirement for your region to use the bot or the
            dashboard. We do not knowingly collect data from anyone below that age.
          </p>
        </section>

        <section className="section card">
          <h2 className="section-title" style={{ marginTop: 0 }}>9. Changes to this policy</h2>
          <p>
            We may update this policy from time to time. The effective date at the top of this page
            reflects the latest version, and we will note material changes where practical.
          </p>
        </section>

        <section className="section card">
          <h2 className="section-title" style={{ marginTop: 0 }}>10. Contact</h2>
          <p>
            Questions about this policy or your data can be sent to
            <a href="mailto:support@eosofficial.club"> support@eosofficial.club</a>.
          </p>
        </section>
      </div>
      </div>
    </div>
  );
}
