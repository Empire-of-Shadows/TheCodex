import { Link } from "react-router-dom";
import type {
  ActivityOverview,
  ContentDoc,
  ContentOverview,
  DropsOverview,
  FeatureUsageOverview,
  GuildOverview,
  MembersOverview,
  PendingSuggestion,
  SuggestionsOverview,
  WyrOverview,
} from "../../api/types";
import AreaChart from "../../_engine/components/charts/AreaChart";
import BarChart, { type BarChartSeries } from "../../_engine/components/charts/BarChart";
import FeatureStrip, { featureCounts } from "../../_engine/components/overview/FeatureStrip";
import {
  KeyValue,
  Rule,
  SectionUnavailable,
  Stat,
  Tile,
} from "../../_engine/components/overview/Tile";
import {
  discordLink,
  formatAge,
  formatClock,
  formatCount,
  formatDateTime,
  formatDayLabel,
  formatMonthLabel,
  formatRelative,
  formatRunway,
  formatShortDate,
} from "../../_engine/format";
import { fromOverview } from "../AdminNav";
import { DAILY_QUESTIONS } from "../dailyQuestions";
import { featureGroupLabel } from "../staff/featureLabels";
import { DISABLED, ENABLED } from "../settings/stateWords";
import { BUILDER_NAMES } from "../builder/builderNames";
import { formatQuestionKind, orderedStatuses, statusColour } from "./format";

/*
 * Where this tile's deep links go.
 *
 * Codex's management pages live under `/settings/guilds/<id>/...`, not at the
 * engine's older flat `/settings/<id>` default, so the addresses are built here
 * rather than spelled out a dozen times across the tiles below. FeatureStrip is
 * handed the settings builder through its documented `settingsHref` prop for
 * the same reason - the engine component is vendored and cannot be taught this
 * bot's shape.
 *
 * Every one is marked as coming from the overview, so the admin pages' back
 * link returns here.
 */

/** One server's settings page, optionally opened on a named section. */
function settingsHref(guildId: string, section?: string): string {
  const base = `/settings/guilds/${guildId}/settings`;
  return fromOverview(section ? `${base}?s=${encodeURIComponent(section)}` : base);
}

/** One server's change history, a sibling of its settings page. */
function auditLogHref(guildId: string): string {
  return fromOverview(`/settings/guilds/${guildId}/audit-log`);
}

/** One server's component builder. Guide, board and greeting are modes of the
 *  one page rather than routes of their own, so the mode rides in the query. */
function builderHref(guildId: string, mode?: "board" | "greeting"): string {
  const base = `/settings/guilds/${guildId}/builder`;
  return fromOverview(mode ? `${base}?mode=${mode}` : base);
}

/**
 * A feature's name, as the backend answers it from the settings layout with the feature
 * strip (round J4, 2026-12-25), so a link or a sentence here never names one its own way.
 * `other` is a neutral word for an answer whose strip could not be built.
 */
function featureLabel(overview: GuildOverview, key: string, other: string): string {
  return overview.features.find((f) => f.key === key)?.label ?? other;
}

/*
 * A number or fact the panel or the settings page shows too is named by `overview.labels`,
 * the settings layout's words (round J6b, 2026-12-25), never here.
 */

/** The admin home. Every section of the payload can be null on its own. */
export default function AdminOverview({ overview }: { overview: GuildOverview }) {
  const guildId = overview.guild_id;
  const wyrLabel = featureLabel(overview, "wyr_settings", "Settings");
  return (
    <div className="ov-grid">
      <IsItWorking overview={overview} />
      <TodaysQuestion guildId={guildId} wyr={overview.wyr} settingsLabel={wyrLabel} />
      <WaitingOnYou guildId={guildId} suggestions={overview.suggestions} wyr={overview.wyr} />
      <ServerContent
        guildId={guildId}
        content={overview.content}
        boardSavedLabel={overview.labels.board_last_saved}
        noGuideLabel={overview.labels.no_guide}
        noGreetingLabel={overview.labels.no_greeting_message}
      />
      <QuestionHealth guildId={guildId} wyr={overview.wyr} settingsLabel={wyrLabel} />
      <Suggestions
        suggestions={overview.suggestions}
        totalLabel={overview.labels.suggestions_total}
      />
      <NewMembers
        guildId={guildId}
        members={overview.members}
        settingsLabel={featureLabel(overview, "new_members", "Settings")}
        whitelistedLabel={overview.labels.whitelisted_members}
      />
      <Drops
        guildId={guildId}
        drops={overview.drops}
        featureName={featureLabel(overview, "updates_drops", "This feature")}
        postsLabel={overview.labels.tracked_posts}
      />
      <FeatureUsage usage={overview.feature_usage} />
      <RecentChanges activity={overview.activity} />
    </div>
  );
}

/* ── Is it working ─────────────────────────────────────────────────── */

function IsItWorking({ overview }: { overview: GuildOverview }) {
  const guildId = overview.guild_id;
  const counts = featureCounts(overview.features);
  // A feature with no switch of its own carries its own word once it is ready: set up, never
  // enabled.
  const setUp = overview.features.filter((f) => f.state_word).length;
  const enabled = counts.on - setUp;
  return (
    <Tile
      span={12}
      title="Is it working"
      chips={
        <>
          {enabled > 0 && <span className="ov-chip ov-chip--good">{enabled} enabled</span>}
          {setUp > 0 && <span className="ov-chip ov-chip--good">{setUp} set up</span>}
          {counts.needsSetup > 0 && (
            <span className="ov-chip ov-chip--warn">{counts.needsSetup} need setting up</span>
          )}
          {counts.off > 0 && <span className="ov-chip">{counts.off} disabled</span>}
        </>
      }
      action={
        <>
          <Link className="ov-link" to={settingsHref(guildId)}>
            Change settings
          </Link>
          <Link className="ov-link" to={auditLogHref(guildId)}>
            Change history
          </Link>
        </>
      }
    >
      <FeatureStrip
        guildId={guildId}
        features={overview.features}
        settingsHref={(key) => settingsHref(guildId, key)}
        stateWords={{ on: ENABLED, off: DISABLED }}
      />
    </Tile>
  );
}

/* ── Today's question ──────────────────────────────────────────────── */

function TodaysQuestion({
  guildId,
  wyr,
  settingsLabel,
}: {
  guildId: string;
  wyr: WyrOverview | null;
  settingsLabel: string;
}) {
  if (!wyr) {
    return (
      <Tile span={7} title="Today's question">
        <SectionUnavailable what="The daily question" />
      </Tile>
    );
  }

  if (!wyr.enabled) {
    return (
      <Tile
        span={7}
        title="Today's question"
        chips={<span className="ov-chip">{DISABLED}</span>}
        action={
          <Link className="ov-link" to={settingsHref(guildId, "wyr_settings")}>
            Turn it on
          </Link>
        }
      >
        <p className="ov-body">
          {DAILY_QUESTIONS} are switched off, so nothing is being posted in this server.
        </p>
      </Tile>
    );
  }

  const today = wyr.today;
  if (!today) {
    return (
      <Tile
        span={7}
        title="Today's question"
        chips={<span className="ov-chip ov-chip--warn">Nothing posted yet</span>}
        action={
          <Link className="ov-link" to={settingsHref(guildId, "wyr_settings")}>
            {settingsLabel}
          </Link>
        }
      >
        <p className="ov-body">No question has gone out today.</p>
        <p className="ov-muted">
          {wyr.next_post_at ? `Next post ${formatDateTime(wyr.next_post_at)}.` : "No next post scheduled."}
        </p>
      </Tile>
    );
  }

  // Both halves or no link: a message jump needs the channel and the message.
  // Discord opens the thread from the post when one exists, so this is right
  // whether or not thread creation succeeded.
  const postLink =
    today.channel_id && today.message_id
      ? `${discordLink(guildId, today.channel_id)}/${today.message_id}`
      : null;

  return (
    <Tile
      span={7}
      title="Today's question"
      live
      chips={
        today.posted_at ? (
          <span className="ov-chip ov-chip--live">Posted {formatClock(today.posted_at)}</span>
        ) : null
      }
      action={
        postLink ? (
          <a className="ov-link" href={postLink} target="_blank" rel="noopener noreferrer">
            View the post
          </a>
        ) : null
      }
    >
      <p className="ov-quote">{today.text || "This question has no text on record."}</p>
      <div className="ov-statrow">
        <Stat small value={formatCount(today.votes)} label="Votes" />
        <Stat small value={formatCount(today.voters)} label="People voting" />
        {today.question_id !== null && (
          <Stat small value={`Q${today.question_id}`} label="Question" />
        )}
        <Stat small value={formatQuestionKind(today.format)} label="Format" />
      </div>
      <Rule />
      <p className="ov-muted">
        {wyr.next_post_at ? `Next post ${formatDateTime(wyr.next_post_at)}.` : "No next post scheduled."}
      </p>
    </Tile>
  );
}

/* ── Waiting on you ────────────────────────────────────────────────── */

function WaitingOnYou({
  guildId,
  suggestions,
  wyr,
}: {
  guildId: string;
  suggestions: SuggestionsOverview | null;
  wyr: WyrOverview | null;
}) {
  const pending = suggestions?.pending ?? [];
  const reviews = wyr?.submissions_pending ?? 0;
  // The list is short; the count is the backend's (round J4, 2026-12-25).
  const pendingTotal = suggestions?.pending_total ?? 0;
  const waiting = pendingTotal + reviews;
  const shown = pending.slice(0, 5);
  const postChannel = (item: PendingSuggestion) => item.channel_id ?? suggestions?.channel_id;

  return (
    <Tile
      span={5}
      title="Waiting on you"
      chips={
        waiting > 0 ? (
          <span className="ov-chip ov-chip--warn">{waiting} waiting</span>
        ) : (
          <span className="ov-chip ov-chip--good">Nothing waiting</span>
        )
      }
    >
      {suggestions === null && wyr === null ? (
        <SectionUnavailable what="Your queue" />
      ) : waiting === 0 ? (
        <p className="ov-muted">
          New suggestions and member questions appear here as they come in.
        </p>
      ) : (
        <div className="ov-queue">
          {shown.map((item) => (
            <a
              key={item.suggestion_id}
              className="ov-qrow"
              /* Land on the actual post when we can, in the channel it was made
                 in. An old record does not store that one: it opens through the
                 channel set now, and with neither, the server. */
              href={
                postChannel(item) && item.message_id
                  ? `${discordLink(guildId, postChannel(item))}/${item.message_id}`
                  : discordLink(guildId)
              }
              target="_blank"
              rel="noopener noreferrer"
            >
              <span className="ov-qrow__dot" style={{ background: statusColour("Pending") }} />
              <span className="ov-qrow__txt">{item.text || "Suggestion"}</span>
              <span className="ov-qrow__meta">
                {item.votes} up · {formatAge(item.created_at)}
              </span>
            </a>
          ))}
          {pendingTotal > shown.length && (
            <p className="ov-muted">and {pendingTotal - shown.length} more waiting</p>
          )}
          {reviews > 0 && (
            <a
              className="ov-qrow"
              href={discordLink(guildId)}
              target="_blank"
              rel="noopener noreferrer"
            >
              <span className="ov-qrow__dot" style={{ background: "var(--text-accent)" }} />
              <span className="ov-qrow__txt">
                {reviews} member question{reviews === 1 ? "" : "s"} waiting
              </span>
              <span className="ov-qrow__meta">review</span>
            </a>
          )}
        </div>
      )}
      <Rule />
      <p className="ov-muted">
        This list is read-only. Approving and rejecting happen on the post in Discord, so two
        people cannot answer the same item twice.
      </p>
    </Tile>
  );
}

/* ── Server content ────────────────────────────────────────────────── */

/** Published before publishing steps were recorded: members have it, its date is not on file. */
const PUBLISHED_UNDATED = "Published, date not known";

/** `saved` is what the line calls the last save, "Edited" unless the panel names it too;
 *  `undated` is the line when the content is there and its date is not on file. */
function EditedLine({
  doc,
  missing,
  saved = "Edited",
  undated = "No edit recorded",
}: {
  doc: ContentDoc;
  missing: string;
  saved?: string;
  undated?: string;
}) {
  if (!doc.exists) return <p className="ov-muted">{missing}</p>;
  if (!doc.updated_at) return <p className="ov-muted">{undated}</p>;
  return (
    <p className="ov-muted">
      {saved} {formatRelative(doc.updated_at)}
      {doc.updated_by ? ` by ${doc.updated_by}` : ""}
    </p>
  );
}

function ServerContent({
  guildId,
  content,
  boardSavedLabel,
  noGuideLabel,
  noGreetingLabel,
}: {
  guildId: string;
  content: ContentOverview | null;
  boardSavedLabel: string;
  noGuideLabel: string;
  noGreetingLabel: string;
}) {
  if (!content) {
    return (
      <Tile span={7} title="Your server's own content">
        <SectionUnavailable what="Your guide, board and greeting" />
      </Tile>
    );
  }

  return (
    <Tile
      span={7}
      title="Your server's own content"
      action={
        <Link className="ov-link" to={builderHref(guildId)}>
          Open the builder
        </Link>
      }
    >
      <div className="ov-cols ov-cols--3">
        <div>
          <Stat small value={formatCount(content.guide.count)} label="Guide pages" />
          <EditedLine doc={content.guide} missing={noGuideLabel} saved="Published" undated={PUBLISHED_UNDATED} />
        </div>
        <div>
          <Stat small value={formatCount(content.board.count)} label="Private responses" />
          {content.board.posted_at ? (
            <p className="ov-muted">Posted {formatShortDate(content.board.posted_at)}</p>
          ) : (
            <>
              <p className="ov-muted">{content.board.status}</p>
              {content.board.state !== "empty" ? (
                <EditedLine doc={{ ...content.board, exists: true }} missing="" saved={boardSavedLabel} />
              ) : null}
            </>
          )}
        </div>
        <div>
          <Stat small value={content.greeting.exists ? "Published" : "Not published"} label="Greeting message" />
          <EditedLine doc={content.greeting} missing={noGreetingLabel} saved="Published" undated={PUBLISHED_UNDATED} />
        </div>
      </div>
      <Rule />
      <p className="ov-body">
        This is the part of your server that outlives whoever wrote it. Anyone with access can
        edit these later, so a moderator leaving does not take the rules with them.
      </p>
      <div className="admin-actions">
        <Link className="btn btn-secondary" to={builderHref(guildId)}>
          {BUILDER_NAMES.guide}
        </Link>
        <Link className="btn btn-secondary" to={builderHref(guildId, "board")}>
          {BUILDER_NAMES.board}
        </Link>
        <Link className="btn btn-secondary" to={builderHref(guildId, "greeting")}>
          {BUILDER_NAMES.greeting}
        </Link>
      </div>
    </Tile>
  );
}

/* ── Daily Questions health ─────────────────────────────────────────── */

function QuestionHealth({
  guildId,
  wyr,
  settingsLabel,
}: {
  guildId: string;
  wyr: WyrOverview | null;
  settingsLabel: string;
}) {
  if (!wyr) {
    return (
      <Tile span={5} title={`${DAILY_QUESTIONS} health`}>
        <SectionUnavailable what="Question activity" />
      </Tile>
    );
  }

  const bank = wyr.bank;
  const usedPercent = bank.available > 0 ? (bank.used_here / bank.available) * 100 : 0;
  const points = wyr.trend.map((point) => ({
    label: formatDayLabel(point.date),
    value: point.votes,
  }));

  return (
    <Tile
      span={5}
      title={`${DAILY_QUESTIONS} health`}
      action={
        <Link className="ov-link" to={settingsHref(guildId, "wyr_settings")}>
          {settingsLabel}
        </Link>
      }
    >
      <div className="ov-statrow">
        <Stat small value={wyr.avg_votes_per_day.toFixed(1)} label="Votes per day" />
        <Stat small value={formatCount(wyr.voters_30d)} label="People, 30 days" />
        <Stat small value={wyr.days_posted_30d} sub="/30" label="Days posted" />
      </div>
      <AreaChart
        points={points}
        ariaLabel="Votes on the daily question for each of the last 30 days"
        unit="votes"
        emptyLabel="No votes recorded yet, so there is no trend to draw."
      />
      <Rule />
      <div>
        <div className="ov-meter">
          <div className="ov-meter__fill" style={{ width: `${usedPercent}%` }} />
        </div>
        <p className="ov-muted">
          {formatCount(bank.available)} questions available · {formatCount(bank.used_here)} used ·{" "}
          {formatRunway(bank.left)}
        </p>
      </div>
      {bank.unpostable > 0 && (
        <p className="ov-muted">
          {formatCount(bank.unpostable)} more{" "}
          {bank.unpostable === 1
            ? "is of a type this server does not post, so it can never appear."
            : "are of a type this server does not post, so they can never appear."}
        </p>
      )}
    </Tile>
  );
}

/* ── Suggestions ───────────────────────────────────────────────────── */

function Suggestions({
  suggestions,
  totalLabel,
}: {
  suggestions: SuggestionsOverview | null;
  totalLabel: string;
}) {
  if (!suggestions) {
    return (
      <Tile span={4} title="Suggestions">
        <SectionUnavailable what="Suggestions" />
      </Tile>
    );
  }

  const statuses = orderedStatuses(suggestions.by_status);

  return (
    <Tile span={4} title="Suggestions">
      <Stat value={formatCount(suggestions.total)} label={totalLabel} />
      {statuses.length === 0 ? (
        <p className="ov-muted">Nobody has sent a suggestion in yet.</p>
      ) : (
        <div>
          {statuses.map(([status, count]) => (
            <KeyValue key={status} k={status} v={formatCount(count)} />
          ))}
        </div>
      )}
    </Tile>
  );
}

/* ── Feature usage ───────────────────────────────── */

/**
 * Which parts of Codex are actually being used.
 *
 * Leads with what went QUIET rather than what is popular: the reason this exists
 * is "I don't remember why I stopped using those features", and a ranked
 * most-used list buries exactly those.
 *
 * The disclosure line is deliberate (owner ruling 2026-08-17): these counts are
 * per server with no member identified, said plainly where an admin actually
 * sees it rather than only in a policy document.
 *
 * Each feature is named by the staff page's `featureGroupLabel` (the one label
 * table, owner ruling 2026-12-24), and while counting began inside the window
 * (`counted_since`) the tile says so, so a short history is not read as a quiet
 * one. Dates are day keys, drawn with `formatDayLabel` so they never slip a day.
 */
function FeatureUsage({ usage }: { usage: FeatureUsageOverview | null }) {
  if (!usage) {
    return (
      <Tile span={5} title="Feature usage">
        <p className="ov-muted">
          Nothing recorded yet. Usage is counted from the day this was switched on, so this
          fills in as the server uses the bot.
        </p>
        <p className="ov-muted">Counted per server only - no member is identified.</p>
      </Tile>
    );
  }

  return (
    <Tile span={5} title="Feature usage">
      <Stat
        value={formatCount(usage.total_uses)}
        label={`Uses in the last ${usage.recent_days} days`}
      />
      {usage.counted_since && (
        <p className="ov-muted">Counted since {formatDayLabel(usage.counted_since)}.</p>
      )}
      <KeyValue k="Features used recently" v={formatCount(usage.active_features)} />

      {usage.quiet.length > 0 && (
        <>
          <Rule />
          <p className="ov-muted">
            Used before, but not once in the last {usage.recent_days} days:
          </p>
          {usage.quiet.map((row) => (
            <KeyValue
              key={row.feature}
              k={featureGroupLabel(row.feature)}
              v={
                row.last_used
                  ? `${formatCount(row.uses_before)} before - last ${formatDayLabel(row.last_used)}`
                  : formatCount(row.uses_before)
              }
            />
          ))}
        </>
      )}

      {usage.quiet.length === 0 && usage.least_used.length > 0 && (
        <>
          <Rule />
          <p className="ov-muted">Least used lately:</p>
          {usage.least_used.map((row) => (
            <KeyValue
              key={row.feature}
              k={featureGroupLabel(row.feature)}
              v={formatCount(row.uses)}
            />
          ))}
        </>
      )}

      <Rule />
      <p className="ov-muted">Counted per server only - no member is identified.</p>
    </Tile>
  );
}

/* ── Recent changes ────────────────────────────────────────────────── */

/** Plain-language label for a stored event type. */
const EVENT_LABELS: Record<string, string> = {
  member_join: "Member joined",
  member_remove: "Member left",
  role_create: "Role created",
  role_update: "Role changed",
  role_delete: "Role deleted",
  channel_update: "Channel changed",
};

function describeEvent(event: { event_type: string; name: string | null; previous_name: string | null }) {
  const label = EVENT_LABELS[event.event_type] ?? event.event_type;
  if (event.previous_name && event.name) return `${label}: ${event.previous_name} to ${event.name}`;
  if (event.name) return `${label}: ${event.name}`;
  return label;
}

function RecentChanges({ activity }: { activity: ActivityOverview | null }) {
  if (!activity) {
    return (
      <Tile span={5} title="Recent changes">
        <p className="ov-muted">
          Nothing recorded yet. This starts filling in from the day it was switched on, so a
          quiet server or a fresh install shows nothing here.
        </p>
      </Tile>
    );
  }

  return (
    <Tile span={5} title="Recent changes">
      <Stat
        value={formatCount(activity.total_events)}
        label={`Changes in the last ${activity.window_days} days`}
      />
      {/* Deliberately labelled as churn. Joins minus departures over a window is
          not the member count - the New members tile owns that, from the
          snapshot, and the two will not agree. */}
      <KeyValue
        k="Members joined / left"
        v={`${formatCount(activity.joins)} / ${formatCount(activity.departures)}`}
      />
      <KeyValue k="Role and channel changes" v={formatCount(activity.structural_changes)} />

      {activity.recent.length > 0 && (
        <>
          <Rule />
          <p className="ov-muted">Most recent:</p>
          {activity.recent.map((event, i) => (
            <KeyValue
              key={`${event.at}-${i}`}
              k={describeEvent(event)}
              v={formatRelative(event.at)}
            />
          ))}
        </>
      )}

      <Rule />
      <p className="ov-muted">
        Kept for {activity.window_days} days, then deleted automatically. Members who turned off
        the member snapshot are not recorded here.
      </p>
    </Tile>
  );
}

/* ── New members ───────────────────────────────────────────────────── */

function NewMembers({
  guildId,
  members,
  settingsLabel,
  whitelistedLabel,
}: {
  guildId: string;
  members: MembersOverview | null;
  settingsLabel: string;
  whitelistedLabel: string;
}) {
  if (!members) {
    return (
      <Tile span={4} title="New members">
        <SectionUnavailable what="Member counts" />
      </Tile>
    );
  }

  const groups = members.monthly.map((m) => formatMonthLabel(m.month));
  const series: BarChartSeries[] = [
    { key: "joined", label: "Joined", values: members.monthly.map((m) => m.joined) },
  ];

  return (
    <Tile
      span={4}
      title="New members, 30 days"
      action={
        <Link className="ov-link" to={settingsHref(guildId, "new_members")}>
          {settingsLabel}
        </Link>
      }
    >
      <div className="ov-statrow">
        <Stat small value={formatCount(members.joined_30d)} label="Joined" />
        <Stat small value={formatCount(members.left_30d)} label="Left" />
        <Stat small value={formatCount(members.whitelisted)} label={whitelistedLabel} />
      </div>
      <BarChart
        groups={groups}
        series={series}
        ariaLabel="People who joined each month"
        unit="joined"
        emptyLabel="No joins recorded yet."
      />
      <Rule />
      <KeyValue
        k="Members"
        v={members.total === null ? "not counted yet" : formatCount(members.total)}
      />
      <KeyValue
        k="Counted"
        v={members.snapshot_at ? formatRelative(members.snapshot_at) : "never"}
      />
    </Tile>
  );
}

/* ── Drops ─────────────────────────────────────────────────────────── */

/** The counts are every message in the tracked channels (`DropsOverview`), so the tile is
 *  named for that (`postsLabel`), not for drops posted (round J4, 2026-12-25). */
function Drops({
  guildId,
  drops,
  featureName,
  postsLabel,
}: {
  guildId: string;
  drops: DropsOverview | null;
  featureName: string;
  postsLabel: string;
}) {
  if (!drops) {
    return (
      <Tile span={4} title={postsLabel}>
        <SectionUnavailable what="These counts" />
      </Tile>
    );
  }

  if (!drops.enabled) {
    return (
      <Tile
        span={4}
        title={postsLabel}
        chips={<span className="ov-chip">{DISABLED}</span>}
        action={
          <Link className="ov-link" to={settingsHref(guildId, "updates_drops")}>
            Turn it on
          </Link>
        }
      >
        <p className="ov-body">
          {featureName} is switched off, so no drops are posted and nothing is counted.
        </p>
      </Tile>
    );
  }

  const groups = drops.monthly.map((m) => formatMonthLabel(m.month));
  const series: BarChartSeries[] = drops.categories.map((category) => ({
    key: category,
    label: category.charAt(0).toUpperCase() + category.slice(1),
    values: drops.monthly.map((m) => m.counts[category] ?? 0),
  }));

  return (
    <Tile
      span={4}
      title={postsLabel}
      action={
        <Link className="ov-link" to={settingsHref(guildId, "updates_drops")}>
          Configure
        </Link>
      }
    >
      <div>
        <Stat value={formatCount(drops.this_month)} label="This month" />
        <p className="ov-muted">{formatCount(drops.all_time)} all time</p>
      </div>
      <BarChart
        groups={groups}
        series={series}
        ariaLabel={`${postsLabel} each month, split by category`}
        unit="posts"
        emptyLabel="No posts counted yet."
      />
    </Tile>
  );
}
