import { useEffect, useMemo, useRef, useState } from "react";
import { Link } from "react-router-dom";
import {
  api,
  type PrivacyChanges,
  type PrivacyChoices,
  type PrivacyFeatures,
  type PrivacyServer,
} from "../api/client";
import type { User } from "../api/types";
import type { Guild as PickerGuild } from "../_engine/api/types";
import AppHeader from "../components/AppHeader";
import ServerPrivacyChoices, { changedSwitches } from "../components/ServerPrivacyChoices";
import { DAILY_QUESTIONS } from "../components/dailyQuestions";
import { DashHero } from "../_engine/components/DashHero";
import ServerPicker from "../_engine/components/overview/ServerPicker";
import { Rule, Tile } from "../_engine/components/overview/Tile";
import { ToggleField } from "../_engine/components/settings/fields";
import { formatError } from "../_engine/api/formatError";

/*
 * Privacy and data - the member's own control panel.
 *
 * Three things live here, and they do not share a scope, which is the one
 * thing the copy has to keep straight:
 *
 *   - The main switches are ACCOUNT-WIDE (every server using Codex) and
 *     FORWARD-ONLY. It never removes anything already stored.
 *   - Per-server choices are the same switches set for ONE server with /privacy
 *     in Discord. They are listed under their server and can be turned off or on
 *     here. A save sends only the switches that changed, so a /privacy change
 *     made while this page is open is kept.
 *   - Export and delete are scoped by the picker: one server or all of them.
 *
 * Anything that cannot be deleted is named on the page rather than quietly
 * left out of the count.
 */

/** What GET /api/user/data/guilds returns - servers Codex holds data for. */
type ScopeGuild = { id: string; name: string | null; icon: string | null };

type Feature = "wyr" | "suggestions" | "boosts" | "member_snapshot";

const FEATURES: { key: Feature; label: string; description: string }[] = [
  {
    key: "wyr",
    label: `Pause ${DAILY_QUESTIONS}`,
    description:
      "Your votes will be acknowledged but not counted, and you will not be able to submit questions.",
  },
  {
    key: "suggestions",
    label: "Pause suggestions",
    description:
      "Anything you suggest still posts, but always anonymously: nothing stored links it to you, server staff cannot see who sent it, and you get no status messages. Your votes on suggestions are not recorded.",
  },
  {
    key: "boosts",
    label: "Pause boost tracking",
    description:
      "Codex stops recording when you boost a server, so new boosts will not show on your dashboard or in your boost history.",
  },
  {
    key: "member_snapshot",
    label: "Pause member snapshot",
    description:
      "Codex stops refreshing its copy of your server profile: your user ID, names, roles, join date, whether the account is a bot, and when the copy was last refreshed. Your joins and departures are also left out of the server's 30-day record.",
  },
];

export default function PrivacyPage() {
  const [user, setUser] = useState<User | null>(null);

  // Scope for export and delete only. The opt-out switches are account-wide.
  const [guilds, setGuilds] = useState<ScopeGuild[]>([]);
  const [guildsFailed, setGuildsFailed] = useState(false);
  const [scopeGuildId, setScopeGuildId] = useState<string | null>(null);

  // Data collection choices. `saved` is the server's copy, `draft` the edits.
  const [saved, setSaved] = useState<PrivacyFeatures | null>(null);
  const [draft, setDraft] = useState<PrivacyFeatures | null>(null);
  // The same, per server (servers the member set switches for with /privacy).
  const [savedServers, setSavedServers] = useState<PrivacyServer[]>([]);
  const [draftServers, setDraftServers] = useState<PrivacyServer[]>([]);
  const [loadingPrivacy, setLoadingPrivacy] = useState(true);
  const [privacyLoadError, setPrivacyLoadError] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  const [saveMessage, setSaveMessage] = useState<
    { kind: "success" | "danger"; text: string } | null
  >(null);

  const [confirmOpen, setConfirmOpen] = useState(false);
  const [deleting, setDeleting] = useState(false);
  const [deleteResult, setDeleteResult] = useState<string | null>(null);
  const [deleteError, setDeleteError] = useState<string | null>(null);

  useEffect(() => {
    api.me().then(setUser).catch(() => {});

    api
      .userDataGuilds()
      .then((list) => {
        setGuilds(list);
        setGuildsFailed(false);
      })
      .catch(() => {
        setGuilds([]);
        setGuildsFailed(true);
      });

    api
      .getUserPrivacy()
      .then(applyChoices)
      .catch((e) => {
        if ((e as Error).message === "Unauthorized") return;
        setPrivacyLoadError(
          formatError(e, "Your data collection choices could not be loaded."),
        );
      })
      .finally(() => setLoadingPrivacy(false));
  }, []);

  const scopeGuild = useMemo(
    () => guilds.find((g) => g.id === scopeGuildId) ?? null,
    [guilds, scopeGuildId],
  );
  const scopeLabel = scopeGuild
    ? (scopeGuild.name ?? `Server ${scopeGuild.id}`)
    : "all servers";

  // ServerPicker speaks the shared Guild shape. The data-guild list carries no
  // setup state, and every server in it is one Codex is already in.
  const pickerGuilds: PickerGuild[] = useMemo(
    () =>
      guilds.map((g) => ({
        id: g.id,
        name: g.name ?? `Server ${g.id}`,
        icon: g.icon,
        bot_in_guild: true,
        has_config: true,
        setup_required: false,
      })),
    [guilds],
  );

  const scopeMeta = scopeGuild
    ? "Export and delete cover this server only"
    : guilds.length === 0
      ? "Codex holds no server data for you yet"
      : guilds.length === 1
        ? "Export and delete cover your one server"
        : `Export and delete cover all ${guilds.length} of your servers`;

  const dirty =
    (saved !== null && draft !== null && JSON.stringify(saved) !== JSON.stringify(draft)) ||
    JSON.stringify(savedServers) !== JSON.stringify(draftServers);

  function applyChoices(r: PrivacyChoices) {
    setSaved(r.features);
    setDraft(r.features);
    const servers = r.servers ?? [];
    setSavedServers(servers);
    setDraftServers(servers);
  }

  const setFeature = (key: Feature | "all", value: boolean) => {
    setSaveMessage(null);
    setDraft((prev) => (prev ? { ...prev, [key]: value } : prev));
  };

  const setServerFeature = (serverId: string, key: Feature | "all", value: boolean) => {
    setSaveMessage(null);
    setDraftServers((prev) =>
      prev.map((s) => (s.id === serverId ? { ...s, features: { ...s.features, [key]: value } } : s)),
    );
  };

  async function savePrivacy() {
    if (!draft) return;
    // Only what changed goes up, so a /privacy change made meanwhile is not undone.
    const changes: PrivacyChanges = {};
    const featureChanges = changedSwitches(saved ?? undefined, draft);
    if (Object.keys(featureChanges).length > 0) changes.features = featureChanges;
    const serverChanges: Record<string, Partial<PrivacyFeatures>> = {};
    for (const server of draftServers) {
      const before = savedServers.find((s) => s.id === server.id)?.features;
      const diff = changedSwitches(before, server.features);
      if (Object.keys(diff).length > 0) serverChanges[server.id] = diff;
    }
    if (Object.keys(serverChanges).length > 0) changes.servers = serverChanges;
    setSaving(true);
    setSaveMessage(null);
    try {
      const r = await api.saveUserPrivacy(changes);
      applyChoices(r);
      setSaveMessage({
        kind: "success",
        text: "Saved. Your choices take effect within about a minute.",
      });
    } catch (e) {
      setSaveMessage({ kind: "danger", text: formatError(e, "Your choices were not saved.") });
    } finally {
      setSaving(false);
    }
  }

  async function runDelete() {
    setDeleteResult(null);
    setDeleteError(null);
    setDeleting(true);
    try {
      const r = await api.deleteUserData(scopeGuildId);
      const total = Object.values(r.deleted).reduce((a, n) => a + n, 0);
      const where = scopeGuild ? `from ${scopeLabel}` : "across all servers";
      setDeleteResult(`Deleted ${total} record${total === 1 ? "" : "s"} ${where}.`);
    } catch (e) {
      setDeleteError(formatError(e, "Your data could not be deleted."));
    } finally {
      setDeleting(false);
      setConfirmOpen(false);
    }
  }

  const allPaused = draft?.all ?? false;

  return (
    <div className="app-layout">
      <AppHeader user={user} />

      <div className="page">
        <DashHero
          eyebrow="Account Control"
          title="Privacy & Data"
          sub="Choose what Codex records about you, download a copy of what it already has, or delete it."
        />

        <h2 className="section-title" style={{ margin: "24px 0 12px" }}>
          Data collection
        </h2>

        <div className="ov-grid">
          <Tile span={12} title="What Codex records about you">
            <p className="ov-body">
              These switches stop the optional records of the four features below. They
              apply in every server that uses Codex and take effect within about a minute.
              You can also set them for one server only: that choice adds to these.
            </p>
            <p className="ov-muted">
              They only stop future collection. Nothing already stored is removed by
              turning a switch on - use "Delete your data" below for that.
            </p>
            <p className="ov-muted">Still stored while everything is paused:</p>
            <ul className="ov-muted" style={{ margin: 0, paddingLeft: "1.1rem" }}>
              <li>
                What you create yourself: an unfinished embed, the right to edit an embed you
                posted (kept for an hour and a quarter) and an open guide
              </li>
              <li>A short-lived anti-spam counter, if your account is new</li>
              <li>Status messages about suggestions you sent under your name before</li>
              <li>
                Gamertags you saved before. You cannot save new ones, change them or share them
                with more people until you turn the pause off, but you can still remove them
              </li>
              <li>Your ID, if another member shares a gamertag with you</li>
              <li>A whitelist entry, if staff add one</li>
              <li>Your ID in a server's ping settings, if staff name you there</li>
              <li>The log of admin actions you take</li>
              <li>
                Your ID in a server's own record, if you own the server
              </li>
              <li>
                Your ID in the change history, when staff take you off the whitelist or name you
                in a ping setting
              </li>
              <li>
                Technical logs, which can hold your ID and name for a limited time, for
                example when you join or leave, and your IP address when you use this dashboard
              </li>
              <li>Your login session, while you are signed in to the dashboard</li>
              <li>These choices themselves</li>
            </ul>

            <Rule />

            {loadingPrivacy ? (
              <p className="ov-muted">Loading your choices...</p>
            ) : privacyLoadError ? (
              <p className="alert danger" role="alert">
                {privacyLoadError}
              </p>
            ) : draft ? (
              <>
                <ToggleField
                  label="Pause all data collection"
                  value={draft.all}
                  disabled={saving}
                  onChange={(v) => setFeature("all", v)}
                  description="One switch for all four below. It stops their optional records about you, and you cannot save new gamertags. What is still stored is listed above."
                />

                <Rule />

                {allPaused && (
                  <p className="ov-muted">
                    All four below are paused by the switch above. Turn it off to choose
                    feature by feature.
                  </p>
                )}

                {FEATURES.map((feature) => (
                  <ToggleField
                    key={feature.key}
                    label={feature.label}
                    value={allPaused || draft[feature.key]}
                    disabled={allPaused || saving}
                    onChange={(v) => setFeature(feature.key, v)}
                    description={feature.description}
                  />
                ))}

                <Rule />

                <h3 className="ov-card__title" style={{ margin: 0 }}>
                  Per-server choices
                </h3>
                {draftServers.length > 0 && (
                  <p className="ov-muted">
                    The same switches, set for one server only with /privacy in Discord.
                    Each applies in its own server, on top of the switches above.
                  </p>
                )}
                <ServerPrivacyChoices
                  servers={draftServers.map((s) => ({ id: s.id, name: s.name, flags: s.features }))}
                  switches={FEATURES}
                  master={{ key: "all", label: "Pause all data collection" }}
                  masterNote="All four below are paused in this server by the switch above."
                  disabled={saving}
                  onChange={setServerFeature}
                />

                <div className="admin-actions" style={{ alignItems: "center", flexWrap: "wrap" }}>
                  <button
                    type="button"
                    className="btn btn-primary"
                    disabled={!dirty || saving}
                    onClick={savePrivacy}
                  >
                    {saving ? "Saving..." : "Save choices"}
                  </button>
                  <span className="ov-muted">
                    {dirty ? "Unsaved changes" : "Everything here is saved"}
                  </span>
                </div>

                {saveMessage && (
                  <p
                    className={saveMessage.kind === "danger" ? "alert danger" : "ov-muted"}
                    role={saveMessage.kind === "danger" ? "alert" : "status"}
                  >
                    {saveMessage.text}
                  </p>
                )}
              </>
            ) : null}
          </Tile>
        </div>

        <h2 className="section-title" style={{ margin: "28px 0 0" }}>
          Export and delete
        </h2>

        <div className="ov-command">
          <ServerPicker
            guilds={pickerGuilds}
            selectedGuildId={scopeGuildId}
            onSelect={(id) => {
              setScopeGuildId(id);
              setDeleteResult(null);
              setDeleteError(null);
            }}
            meta={scopeMeta}
          />
          <span className="ov-muted">
            One choice for both sections below. It does not change any of the switches
            above.
          </span>
        </div>

        {guildsFailed && (
          <p className="ov-muted">
            Your server list could not be loaded, so only the all-servers option is
            available here. Reload the page to try again.
          </p>
        )}

        <div className="ov-grid">
          <Tile span={6} title="Export your data">
            <p className="ov-body">
              Download a JSON file with these records about you in {scopeLabel}:
            </p>
            <ul className="ov-body" style={{ margin: 0, paddingLeft: "1.1rem" }}>
              <li>{DAILY_QUESTIONS} votes and the questions you submitted</li>
              <li>
                Suggestions you sent under your name, the status messages about them, and the
                votes you cast on suggestions
              </li>
              <li>Your notification preferences</li>
              {!scopeGuild && (
                <li>Your suggestion totals, which are counted across all servers</li>
              )}
              <li>Your server profile (the member snapshot)</li>
              <li>Your boost history</li>
              <li>When you joined or left, kept for 30 days</li>
              <li>Guides you have open right now</li>
              <li>
                How many times the bot messaged you about joining with an account that is
                too new, if a server removed you for that
              </li>
              <li>
                Your right to edit an embed you posted. You can start an edit for one hour,
                and the record is removed 15 minutes later
              </li>
              <li>
                An embed you started in the builder and have not posted yet, kept up to 24
                hours after your last change
              </li>
              <li>Your gamertags, and the IDs of the people you share each one with</li>
              <li>
                How many gamertag share lists you are in on each server, but not whose
              </li>
              <li>Your whitelist entry, if staff added one</li>
              <li>Which ping settings name you, if staff added you to one</li>
              <li>
                Which steps you took on a server's guide, greeting or info board as staff, such as
                publishing it, and when
              </li>
              <li>Change history entries, if you have taken admin actions</li>
              <li>Your data collection choices</li>
            </ul>
            <p className="ov-muted">
              Not in the file: suggestions you sent anonymously, because the stored record
              does not say who sent it, and your ID where it is part of a server's own
              records, such as the server's record if you own the server, a question you
              approved as staff, or a change history entry about staff taking you off the whitelist
              or naming you in a ping setting.
              Technical logs and
              your login session are not in it either.
            </p>
            <div className="admin-actions">
              <a
                href={api.exportUserDataUrl(scopeGuildId)}
                className="btn btn-secondary"
                download
              >
                Download my data
              </a>
            </div>
          </Tile>

          <Tile span={6} title="Delete your data">
            <p className="ov-body">
              Permanently removes your {DAILY_QUESTIONS} votes and question submissions,
              the suggestions you sent under your name with their status messages, your
              suggestion votes, your notification preferences, your server profile, your
              boost history, your join and leave records, your open guides, the count of
              new-account messages the bot sent you, your right to edit embeds you just made,
              any embed you started in the builder and have not posted yet, your gamertags and
              your ID in other members' gamertag share lists in{" "}
              {scopeLabel}. This cannot be undone.
            </p>
            <p className="ov-muted">
              Deleting does not stop collection. Your server profile is stored again the next
              time the server's members are refreshed. To stop it, pause the member snapshot
              above.
            </p>

            <Rule />

            <span className="ov-card__title">What stays behind</span>
            <ul className="ov-body" style={{ margin: 0, paddingLeft: "1.1rem" }}>
              <li>
                Your whitelist entry, if staff added one. It is a moderation record staff
                wrote, and it is also what grants your access. Staff can end the access, but the
                record stays until the server's data is deleted. It is included in your export.
              </li>
              <li>
                Your ID in a server's ping settings, if staff named you there. It is part of the
                server's settings and stays until staff remove it or the server's data is deleted.
                Your export says which settings name you.
              </li>
              <li>
                Change history entries for admin actions you took, so a server keeps a complete
                history of who changed what. Each is deleted after one year.
              </li>
              <li>
                Your ID where it is part of a server's own records: something you handled as
                staff, such as a question you approved or a guide, greeting or info board you drafted,
                published, recalled, restored or cleared, the server's record if you own the server,
                or a change history entry about staff taking you off the whitelist or naming you in
                a ping setting.
              </li>
              <li>
                Questions you submitted that staff approved. They stay in the server's question
                bank without your ID.
              </li>
              <li>
                Suggestions you sent anonymously. The stored record does not say who sent it,
                so it cannot be found and removed.
              </li>
              <li>
                Your login session, until you sign out or it expires.
              </li>
              <li>
                Technical logs, which can hold your ID and name, and your IP address when you
                use this dashboard, for a limited time.
              </li>
              <li>
                Messages already posted in Discord. A suggestion's post, its thread and the
                copy in the staff channel are not removed, and neither are gamertags you posted:
                press Remove on those.
              </li>
              {scopeGuild && (
                <li>
                  Your suggestion totals. They are counted per account across servers, so only
                  deleting for all servers removes them.
                </li>
              )}
              <li>
                Your data collection choices above, so opting out survives an erasure.
              </li>
            </ul>

            <div className="admin-actions">
              <button
                type="button"
                className="btn btn-danger"
                disabled={deleting}
                onClick={() => {
                  setDeleteResult(null);
                  setDeleteError(null);
                  setConfirmOpen(true);
                }}
              >
                {deleting ? "Deleting..." : "Delete my data..."}
              </button>
            </div>

            {deleteResult && (
              <p style={{ color: "var(--success)", margin: 0 }} role="status">
                {deleteResult}
              </p>
            )}
            {deleteError && (
              <p className="alert danger" role="alert">
                {deleteError}
              </p>
            )}
          </Tile>
        </div>

        <p className="ov-muted" style={{ margin: "20px 0 28px" }}>
          The full <Link to="/privacy">privacy policy</Link> explains what Codex stores and
          why.
        </p>
      </div>

      {confirmOpen && (
        <DeleteConfirm
          scopeLabel={scopeLabel}
          deleting={deleting}
          onConfirm={runDelete}
          onCancel={() => setConfirmOpen(false)}
        />
      )}
    </div>
  );
}

/**
 * Type-DELETE confirmation for the erase button.
 *
 * Written here rather than reached for from ConfirmDialog because that shared
 * dialog has no typed-confirmation step and is not this page's file to change.
 * The behaviour it does have is kept: the same .confirm-* markup, focus moved
 * into the dialog on open and handed back to whatever opened it on close, and
 * Escape or a backdrop click cancelling. Tab is additionally kept inside the
 * dialog, which matters more here than on a one-button confirm.
 *
 * Mounted only while open, so each opening starts with an empty box.
 */
function DeleteConfirm({
  scopeLabel,
  deleting,
  onConfirm,
  onCancel,
}: {
  scopeLabel: string;
  deleting: boolean;
  onConfirm: () => void;
  onCancel: () => void;
}) {
  const [text, setText] = useState("");
  const dialogRef = useRef<HTMLDivElement>(null);
  const inputRef = useRef<HTMLInputElement>(null);
  const previousActive = useRef<HTMLElement | null>(null);
  // Held in a ref so the key handler is installed once on open. The parent
  // passes a fresh closure every render; depending on it would re-run the
  // effect mid-typing and steal focus back to the input.
  const cancelRef = useRef(onCancel);
  cancelRef.current = onCancel;

  useEffect(() => {
    previousActive.current = document.activeElement as HTMLElement | null;
    inputRef.current?.focus();

    function onKey(e: KeyboardEvent) {
      if (e.key === "Escape") {
        e.preventDefault();
        cancelRef.current();
        return;
      }
      if (e.key !== "Tab") return;
      const dialog = dialogRef.current;
      if (!dialog) return;
      // Rebuilt on every Tab because the confirm button is disabled until the
      // word is typed, and a disabled control must not be a stop in the cycle.
      const stops = Array.from(
        dialog.querySelectorAll<HTMLElement>("input, button"),
      ).filter((node) => !node.hasAttribute("disabled"));
      if (stops.length === 0) return;
      const first = stops[0];
      const last = stops[stops.length - 1];
      const active = document.activeElement;
      if (!dialog.contains(active)) {
        e.preventDefault();
        first.focus();
      } else if (e.shiftKey && active === first) {
        e.preventDefault();
        last.focus();
      } else if (!e.shiftKey && active === last) {
        e.preventDefault();
        first.focus();
      }
    }

    document.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("keydown", onKey);
      previousActive.current?.focus?.();
    };
    // Runs once for the lifetime of one opening; the cancel closure is a ref.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const armed = text === "DELETE" && !deleting;

  return (
    <div
      className="confirm-backdrop"
      role="dialog"
      aria-modal="true"
      aria-labelledby="privacy-delete-title"
      aria-describedby="privacy-delete-message"
      onClick={onCancel}
    >
      <div className="confirm-dialog" ref={dialogRef} onClick={(e) => e.stopPropagation()}>
        <h2 id="privacy-delete-title" className="confirm-title">
          Delete your data in {scopeLabel}?
        </h2>
        <p id="privacy-delete-message" className="confirm-message">
          This removes the records listed under "Delete your data" in {scopeLabel}. What is
          listed under "What stays behind" is kept, including messages already posted in
          Discord. This cannot be undone.
        </p>

        <div className="eos-field">
          <label htmlFor="privacy-delete-confirm">Type DELETE to confirm</label>
          <input
            id="privacy-delete-confirm"
            ref={inputRef}
            type="text"
            value={text}
            disabled={deleting}
            autoComplete="off"
            placeholder="DELETE"
            onChange={(e) => setText(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Enter" && armed) onConfirm();
            }}
          />
        </div>

        <div className="confirm-actions">
          <button
            type="button"
            className="btn btn-secondary"
            disabled={deleting}
            onClick={onCancel}
          >
            Cancel
          </button>
          <button type="button" className="btn btn-danger" disabled={!armed} onClick={onConfirm}>
            {deleting ? "Deleting..." : "Delete my data"}
          </button>
        </div>
      </div>
    </div>
  );
}
