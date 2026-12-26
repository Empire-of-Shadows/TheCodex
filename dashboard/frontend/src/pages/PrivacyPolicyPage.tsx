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
const EFFECTIVE_DATE = "December 18, 2026";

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
              you fill in, not from reading your messages.
            </li>
            <li>
              <strong>{DAILY_QUESTIONS} votes:</strong> which option you picked, when
              you picked it, and the running totals. Questions come from a question bank we write
              and from members: a question you submit is{" "}
              <strong>stored</strong> with your Discord ID so staff can review it and so you can
              be credited if it goes out.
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
              <strong>A change history</strong> of admin actions, recording who changed a setting and
              when, for servers you help manage.
            </li>
            <li>
              <strong>A cached copy of server structure</strong> - member, role, and channel lists
              for the servers the bot is in - kept so the dashboard and bot can resolve names and
              permissions quickly, along with usage analytics. Your part of that cache is a
              snapshot of your server profile: your nickname, your roles, and when you joined.
            </li>
            <li>
              <strong>A short record of what changed in a server</strong> - members joining and
              leaving, and roles and channels being created, renamed or deleted - so staff can see
              recent activity in their own server. Your part of that is your account ID against a
              join or a departure, and nothing else. It is <strong>deleted automatically after 30
              days</strong>, and turning off the member snapshot stops it being written for you at
              all.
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
              <strong>deleted automatically after one hour</strong>.
            </li>
            <li>
              <strong>Embed drafts:</strong> when you start an embed in the builder and have not
              posted it yet, the bot keeps what you wrote (text, image links and fields) against your
              account ID and the server, so a restart or a lost builder message does not lose your
              work. It is <strong>deleted automatically 24 hours after your last change</strong>,
              and you can export or delete it from the Privacy page.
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
        </section>

        <section className="section card">
          <h2 className="section-title" style={{ marginTop: 0 }}>6. Data retention</h2>
          <p>
            We keep the records described above until you delete them from the Privacy &amp; Data
            panel (see your choices below). Two kinds of records are kept even then: whitelist
            entries, which are written by staff and also control your access to the server, and
            the change history of admin actions, which expires on its own after one year. Turning
            data collection off stops new records from being written but does not remove existing ones. Login
            sessions expire automatically.
          </p>
          <p>
            <strong>If the bot is removed from a server,</strong> everything it stored for that
            server is deleted 24 hours later, including the server's settings, guides and
            info board, {DAILY_QUESTIONS} votes, scores, questions and submissions, suggestions and their votes, boost
            and drop records, the whitelist, its color sets, the member, role and channel records,
            its daily feature counts, and its name, icon and member count. If the bot was removed
            while it was offline, or something from an earlier removal was left behind, the bot
            finds it after it starts up (and checks again every few hours) and deletes it 48 hours
            after it finds it. Adding the bot back within that time keeps everything. Two things
            are kept: the change history of admin actions, which expires on its own after one year,
            and your own privacy choices, which stay so that the bot keeps respecting them if it is added back.
          </p>
        </section>

        <section className="section card">
          <h2 className="section-title" style={{ marginTop: 0 }}>7. Your choices and rights</h2>
          <p>From the dashboard you can:</p>
          <ul>
            <li>Turn off data collection, for one feature or for everything.</li>
            <li>Export a copy of the data we hold for you.</li>
            <li>Delete your data, for one server or across all servers.</li>
          </ul>

          <h3 className="section-title" style={{ fontSize: "1rem" }}>
            Turning off data collection
          </h3>
          <p>
            You can tell Codex to stop recording new data about you, either all of it at once or
            one feature at a time: {DAILY_QUESTIONS}, suggestions, boost tracking, and the member
            snapshot. These choices are tied to your account, so they apply in{" "}
            <strong>every server</strong> that uses Codex, and they take effect within about a
            minute.
          </p>
          <p>
            Opting out is <strong>forward-looking only</strong>. It stops future collection and
            never removes what is already stored - deleting your data is the separate control for
            that. With a feature turned off: your {DAILY_QUESTIONS} votes are acknowledged but not
            counted and you cannot submit questions; your suggestions still post but always
            anonymously, with no status messages, no record tied to you, and no editing them
            afterwards; boost records and the member snapshot simply stop being written, and the
            member snapshot switch also stops your joins and departures being added to the
            30-day record of server changes.
          </p>
          <p>
            Two things survive a delete request. Your whitelist entry, if a server's staff added
            one, is a moderation record they wrote and is also what grants your access, so only
            staff can remove it - it is still included in your export. Change history
            entries for admin actions stay so servers keep a complete history of who changed what. Suggestions you
            sent anonymously cannot be exported or deleted either, because nothing links them to
            you.
          </p>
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
