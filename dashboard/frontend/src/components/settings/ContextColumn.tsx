import { Component, type ReactNode } from "react";
import type {
  Channel,
  GuildOverview,
  GuildSettings,
  Role,
} from "../../api/types";
import {
  optionText,
  optionsOf,
  readoutLabel,
  walkNodes,
  type LayoutFeature,
  type SettingsLayout,
} from "../../_engine/api/layout";
import { EMPTY, NOT_SET } from "../../_engine/components/settings/options";
import { timezoneLabel } from "../../_engine/components/settings/timezone";
import { PANEL_ACCESS_ROLE_MAX } from "./options";
import { greetingOn, whitelistOn } from "./requirements";
import { stateWord } from "./stateWords";

/*
 * The right-hand column: what the selected feature is doing right now.
 *
 * Two sources feed it. The settings response is always there, so the "what is
 * configured" rows always render. The guild overview endpoint is optional - it
 * can fail or come back with null sections, and when it does those rows are
 * simply left out. Nothing here may throw when `overview` is null.
 *
 * Round J4 (2026-12-25, owner ruling: the panel and the dashboard use the same names for
 * everything): a row about a setting is named by the settings layout's label
 * (`settingName` / `itemName`), a switch reads Enabled or Disabled (`stateWord`), and a
 * picked value reads in its option's words (`choice`). A number or fact the panel or the
 * overview shows too is named by the layout's readout (`readout`, round J6b).
 */

function KvCard({
  title,
  rows,
  footer,
}: {
  title: string;
  rows: [string, string][];
  footer?: string;
}) {
  if (rows.length === 0 && !footer) return null;
  return (
    <div className="ov-card">
      <div className="ov-card__head">
        <span className="ov-card__title">{title}</span>
      </div>
      <div>
        {rows.map(([k, v]) => (
          <div className="ov-kv" key={k}>
            <span className="ov-kv__k">{k}</span>
            <span className="ov-kv__v">{v}</span>
          </div>
        ))}
      </div>
      {footer && <p className="ov-muted" style={{ margin: 0 }}>{footer}</p>}
    </div>
  );
}

function pad2(n: number): string {
  return String(n).padStart(2, "0");
}

function whenText(iso: string | null): string {
  if (!iso) return "Not yet";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return "Not yet";
  return d.toLocaleString();
}

interface ContextProps {
  slug: string;
  layout: SettingsLayout;
  /** The open entry of the settings layout: its labels name the rows, its choices the
   *  stored values. */
  feature: LayoutFeature;
  draft: GuildSettings;
  channels: Channel[];
  roles: Role[];
  overview: GuildOverview | null;
}

/**
 * The settings form must survive anything the overview endpoint does.
 *
 * The types say every field is there once a section is non-null, but the
 * endpoint is new. If a section comes back a shape short, this column goes
 * quiet instead of taking the whole page down with it.
 */
class ContextBoundary extends Component<{ children: ReactNode }, { failed: boolean }> {
  state = { failed: false };

  static getDerivedStateFromError() {
    return { failed: true };
  }

  render() {
    if (this.state.failed) {
      return (
        <div className="ov-card ov-card--quiet">
          <p className="ov-muted" style={{ margin: 0 }}>
            Live details could not be shown right now. Your settings below are
            unaffected.
          </p>
        </div>
      );
    }
    return this.props.children;
  }
}

export default function ContextColumn(props: ContextProps) {
  return (
    <ContextBoundary>
      <ContextBody {...props} />
    </ContextBoundary>
  );
}

function ContextBody({ slug, layout, feature, draft, channels, roles, overview }: ContextProps) {
  const channelName = (id: string | null | undefined): string => {
    if (!id) return NOT_SET;
    const hit = channels.find((c) => c.id === id);
    return hit ? `#${hit.name}` : "Already set";
  };
  const roleName = (id: string | null | undefined): string => {
    if (!id) return NOT_SET;
    const hit = roles.find((r) => r.id === id);
    return hit ? hit.name : "Already set";
  };

  /** A stored choice in the words its setting offers it in (round J2, 2026-12-25). */
  const choice = (key: string, value: string): string => optionText(optionsOf(feature, key), value);
  /** The same for a number, with its unit when no choice holds it (a value typed in long ago). */
  const numberChoice = (key: string, value: number, unit: string): string => {
    const options = optionsOf(feature, key);
    return options.some((o) => o.value === value) ? optionText(options, value) : `${value} ${unit}`;
  };

  const nodes = walkNodes(feature);
  /** The layout's name for a stored value: a switch is named by what it switches. */
  const settingName = (path: string): string => {
    for (const node of nodes) {
      if (node.switch?.path === path) return node.label;
      const part = node.parts.find((p) => p.path === path);
      if (part) return part.label || node.label;
    }
    return path;
  };
  /** The layout's name for an entry of its own (a group such as the schedule). */
  const itemName = (key: string): string => nodes.find((n) => n.key === key)?.label ?? key;
  /** The layout's name for a number or fact the open entry shows (round J6b). */
  const readout = (key: string): string => readoutLabel(layout, feature.key, key);

  // `slug` is the settings layout's feature key (round G1b, 2026-12-23).
  if (slug === "wyr_settings") {
    const w = draft.wyr;
    const formats = (w.question_formats ?? [])
      .map((f) => choice("wyr_question_formats", f))
      .join(", ");
    const rows: [string, string][] = [
      [settingName("wyr.enabled"), stateWord(w.enabled)],
      [settingName("wyr.channel_id"), channelName(w.channel_id)],
      [
        itemName("wyr_schedule"),
        `${pad2(w.post_hour)}:${pad2(w.post_minute)} ${timezoneLabel(w.timezone)}`,
      ],
      [settingName("wyr.question_formats"), formats || EMPTY],
      [settingName("wyr.question_source"), choice("wyr_question_source", w.question_source)],
      [settingName("wyr.default_category"), choice("wyr_category", w.default_category)],
      [settingName("wyr.submissions_enabled"), stateWord(w.submissions_enabled)],
    ];
    const ov = overview?.wyr ?? null;
    const liveRows: [string, string][] = [];
    if (ov) {
      liveRows.push([
        "Posted today",
        ov.today ? `${ov.today.votes} votes from ${ov.today.voters} members` : "Nothing yet",
      ]);
      liveRows.push(["Next post", whenText(ov.next_post_at)]);
      liveRows.push(["Days posted (30d)", String(ov.days_posted_30d)]);
      liveRows.push(["Shared questions", String(ov.bank.global)]);
      liveRows.push([readout("own_questions"), String(ov.bank.guild)]);
      if (ov.bank.unpostable > 0) {
        liveRows.push(["Cannot be posted", String(ov.bank.unpostable)]);
      }
      liveRows.push([readout("member_questions_waiting"), String(ov.submissions_pending)]);
    }
    return (
      <>
        <KvCard title="Current setup" rows={rows} />
        <KvCard
          title="Right now"
          rows={liveRows}
          footer={
            ov && ov.bank.unpostable > 0
              ? "Questions that cannot be posted are of a type this server has turned off."
              : undefined
          }
        />
      </>
    );
  }

  if (slug === "new_members") {
    const n = draft.new_members;
    // Said only once the server's content was read: a failed read claims nothing.
    const noMessage =
      greetingOn(n) && overview?.content?.greeting.exists === false
        ? overview.labels?.no_greeting_message
        : undefined;
    const rows: [string, string][] = [
      [settingName("new_members.enabled"), stateWord(n.enabled)],
      [
        settingName("new_members.account_age_requirement_days"),
        numberChoice("nm_account_age", n.account_age_requirement_days, "Days"),
      ],
      [settingName("new_members.auto_kick"), stateWord(n.auto_kick)],
      // Round E2 (owner ruling 2026-12-22): on while the channel or role is set. Neither has
      // a switch, so the names are the panel's View Status's (test_settings_layout.py).
      ["Greeting Messages", noMessage ?? stateWord(greetingOn(n))],
      [settingName("new_members.greeting_channel_id"), channelName(n.greeting_channel_id)],
      ["Whitelist", stateWord(whitelistOn(n))],
      [
        settingName("new_members.whitelist_role_id"),
        // A name with no role picked is the role the bot looks for, as the panel says it.
        !n.whitelist_role_id && (n.whitelist_role_name ?? "").trim()
          ? `Any role named ${n.whitelist_role_name.trim()}`
          : roleName(n.whitelist_role_id),
      ],
    ];
    const ov = overview?.members ?? null;
    const liveRows: [string, string][] = [];
    if (ov) {
      if (ov.total !== null) liveRows.push(["Members", String(ov.total)]);
      liveRows.push(["Joined (30d)", String(ov.joined_30d)]);
      liveRows.push(["Left (30d)", String(ov.left_30d)]);
      // The panel's Whitelisted Members list, counted: who is on it, not who holds the role.
      // That entry is not in the dashboard's layout, so test_settings_layout.py pins the name.
      liveRows.push(["Whitelisted Members", String(ov.whitelisted)]);
    }
    return (
      <>
        <KvCard title="Current setup" rows={rows} />
        <KvCard
          title="Right now"
          rows={liveRows}
          footer={
            ov && ov.snapshot_at
              ? `Counts last refreshed ${whenText(ov.snapshot_at)}.`
              : undefined
          }
        />
      </>
    );
  }

  if (slug === "suggestions") {
    const rows: [string, string][] = [
      [settingName("suggestions.channel_id"), channelName(draft.suggestions.channel_id)],
      [settingName("server.admin_channel_id"), channelName(draft.server.admin_channel_id)],
    ];
    const ov = overview?.suggestions ?? null;
    const liveRows: [string, string][] = [];
    if (ov) {
      liveRows.push([readout("total"), String(ov.total)]);
      // `pending_total` is the split's own "Pending", so that status has this one row, drawn
      // when nothing waits too.
      liveRows.push([readout("pending"), String(ov.pending_total)]);
      Object.entries(ov.by_status).forEach(([status, count]) => {
        if (status === "Pending") return;
        liveRows.push([status.charAt(0).toUpperCase() + status.slice(1), String(count)]);
      });
    }
    return (
      <>
        <KvCard title="Current setup" rows={rows} />
        <KvCard title="Right now" rows={liveRows} />
      </>
    );
  }

  if (slug === "gamertags") {
    // Settings only: no count of members or gamertags is shown to staff anywhere.
    const g = draft.gamertags;
    const rows: [string, string][] = [
      [settingName("gamertags.enabled"), stateWord(g.enabled)],
      [settingName("gamertags.pc_role_id"), roleName(g.pc_role_id)],
      [settingName("gamertags.xbox_role_id"), roleName(g.xbox_role_id)],
      [settingName("gamertags.playstation_role_id"), roleName(g.playstation_role_id)],
      [settingName("gamertags.switch_role_id"), roleName(g.switch_role_id)],
    ];
    return <KvCard title="Current setup" rows={rows} />;
  }

  if (slug === "updates_drops") {
    const d = draft.drops;
    const tracker = d.tracker_channels ?? {};
    const tracked = settingName("drops.tracker_channels");
    const rows: [string, string][] = [
      [settingName("drops.enabled"), stateWord(d.enabled)],
      [settingName("drops.channel_id"), channelName(d.channel_id)],
      [
        itemName("drops_schedule"),
        `${pad2(d.post_hour)}:${pad2(d.post_minute)} ${timezoneLabel(d.timezone)}`,
      ],
      [settingName("drops.manager_role_id"), roleName(d.manager_role_id)],
      [`${tracked} (Updates)`, channelName(tracker.Updates ?? null)],
      [`${tracked} (Free)`, channelName(tracker.Free ?? null)],
      [`${tracked} (Prime)`, channelName(tracker.Prime ?? null)],
    ];
    const ov = overview?.drops ?? null;
    const liveRows: [string, string][] = [];
    if (ov) {
      // Every message in a tracked channel is counted, not only drops.
      liveRows.push([`${readout("tracked_posts")} this month`, String(ov.this_month)]);
      liveRows.push([`${readout("tracked_posts")} all time`, String(ov.all_time)]);
    }
    return (
      <>
        <KvCard title="Current setup" rows={rows} />
        <KvCard title="Right now" rows={liveRows} />
      </>
    );
  }

  if (slug === "announcements") {
    const a = draft.announcement;
    const rows: [string, string][] = [
      [settingName("announcement.thread_auto_create"), stateWord(a.thread_auto_create)],
      [settingName("announcement.channel_id"), channelName(a.channel_id)],
      [
        settingName("announcement.thread_auto_archive_duration"),
        numberChoice("ann_thread_archive", a.thread_auto_archive_duration, "min"),
      ],
      [settingName("announcement.auto_delete_threads"), stateWord(a.auto_delete_threads)],
    ];
    return <KvCard title="Current setup" rows={rows} />;
  }

  // The Guide and the Info Board are two entries since round G1b (owner ruling 2026-12-23):
  // each shows its own rows of what the combined entry showed.
  if (slug === "guide_settings") {
    const g = draft.guide;
    const rows: [string, string][] = [
      [settingName("guide.channel_id"), channelName(g.channel_id)],
    ];
    const ov = overview?.content ?? null;
    const liveRows: [string, string][] = [];
    if (ov) {
      liveRows.push([
        "Guide pages",
        ov.guide.exists ? String(ov.guide.count) : (overview?.labels?.no_guide ?? ""),
      ]);
      // A guide published before its steps were recorded is live with no date on file.
      liveRows.push([
        "Guide last published",
        ov.guide.exists && !ov.guide.updated_at ? "Date not known" : whenText(ov.guide.updated_at),
      ]);
    }
    return (
      <>
        <KvCard title="Current setup" rows={rows} />
        <KvCard title="Right now" rows={liveRows} />
      </>
    );
  }

  if (slug === "board_settings") {
    const ov = overview?.content ?? null;
    const liveRows: [string, string][] = [];
    if (ov) {
      liveRows.push([
        "Private responses",
        ov.board.state !== "empty" ? String(ov.board.count) : "Nothing written yet",
      ]);
      // Not posted reads as where the board stands: "Recalled", "Published but not posted".
      liveRows.push([readout("posted_in"),
        ov.board.posted_channel_id ? channelName(ov.board.posted_channel_id) : ov.board.status]);
    }
    return <KvCard title="Right now" rows={liveRows} />;
  }

  if (slug === "trackers") {
    const t = draft.tag_tracker;
    const b = draft.boost;
    const rows: [string, string][] = [
      [settingName("tag_tracker.enabled"), stateWord(t.enabled)],
      [settingName("tag_tracker.server_tag"), t.server_tag ? t.server_tag : "Not seen yet"],
      [settingName("tag_tracker.role_id"), roleName(t.role_id)],
      [settingName("boost.enabled"), stateWord(b.enabled)],
      [settingName("boost.channel_id"), channelName(b.channel_id)],
    ];
    const ov = overview?.trackers ?? null;
    const liveRows: [string, string][] = [];
    if (ov) {
      if (ov.tag.wearing !== null) liveRows.push(["Wearing the tag", String(ov.tag.wearing)]);
      // Members boosting now, one each however many boosts they gave ("Boosts" is the
      // panel's word for the server's boost count).
      liveRows.push([readout("boosters"), String(ov.boost.count)]);
      if (ov.boost.tier !== null) liveRows.push([readout("boost_level"), String(ov.boost.tier)]);
    }
    return (
      <>
        <KvCard title="Current setup" rows={rows} />
        <KvCard title="Right now" rows={liveRows} />
      </>
    );
  }

  if (slug === "admin_roles") {
    const ids = draft.roles.admin_role_ids ?? [];
    const rows: [string, string][] = [
      [settingName("roles.admin_role_ids"), `${ids.length} of ${PANEL_ACCESS_ROLE_MAX}`],
    ];
    ids.forEach((id, i) => {
      rows.push([`Role ${i + 1}`, roleName(id)]);
    });
    return (
      <KvCard
        title="Current setup"
        rows={rows}
        footer="Anyone with Manage Server already has full access, with or without these roles."
      />
    );
  }

  return null;
}
