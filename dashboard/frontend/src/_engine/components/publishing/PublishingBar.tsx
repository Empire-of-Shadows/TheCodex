/* VENDORED from dashboard_engine/ - DO NOT EDIT HERE.
   Edit the master at EmpireSystems/dashboard_engine/ and run:
     python EmpireSystems/tools/sync_dashboard_engine.py
   Drift is enforced by:
     python EmpireSystems/tools/sync_dashboard_engine.py --check */
import { useState, type ReactNode } from "react";
import { GRANT_LINK_SENTENCE, asPermissionDetail } from "../../api/permissions";
import type {
  PublishingAction,
  PublishingAdvice,
  PublishingOutcome,
  PublishingOwn,
  PublishingStep,
} from "../../api/publishingRoutes";
import type { Channel } from "../../api/types";
import type { Publishing } from "../../hooks/usePublishing";
import ConfirmDialog from "../ConfirmDialog";
import { PermissionInline, PermissionText } from "../permissions/PermissionProblem";
import type { ChannelNames } from "../permissions/PermissionProblem";
import "../styles/PublishingBar.css";

/** Why Publish is not offered while the page holds unsaved work. */
export const PUBLISH_NEEDS_SAVE =
  "You have changes that are not saved. Save the draft first: members get the saved draft, not what is only on this page.";
/** Beside the offer to load the latest version. */
export const PAGE_IS_KEPT = "What you have on this page is still here and is not saved.";
export const LOAD_LATEST = "Load the latest version";

const STYLES: Record<PublishingStep, string> = {
  publish: "btn-primary",
  recall: "btn-danger",
  restore: "btn-primary",
  clear: "btn-danger",
};
/** Asked before the latest version takes the place of what is on the page. */
const LOAD: PublishingAction = {
  action: "publish",
  label: LOAD_LATEST,
  question: "This replaces what you have on this page with the version that is saved now. Your changes on this page are lost.",
};

interface PublishingBarProps<C> {
  publishing: Publishing<C>;
  /** The page holds changes that are not saved. */
  dirty: boolean;
  /** The server it is about, named on the bar and in every question. */
  serverName: string;
  /** Do the step the admin pressed, and confirmed where it asks. */
  onAct: (step: PublishingStep) => void;
  /** Show the latest version in place of what the page holds. */
  onLoadLatest: () => void;
  /** A user id as a name, when the page knows it. */
  nameOf?: (userId: string) => string | undefined;
  /** How to keep the work on this page elsewhere, shown with the conflict. */
  keepHint?: string;
  channelNames?: ChannelNames;
  className?: string;
  /** For an item with `own`: the server's channels, and what to do with a pick and a button. */
  channels?: Channel[];
  onPick?: (channelId: string | null) => void;
  onOwnStep?: (key: string) => void;
  /** Drawn under an outcome nobody can put right from the page, such as a way to get help. */
  help?: ReactNode;
}

function Advice({ advice, channelNames }: { advice: PublishingAdvice; channelNames?: ChannelNames }) {
  const detail = asPermissionDetail(advice.detail);
  return (
    <div className="alert warning eos-publishing__advice" role="status">
      <PermissionText text={advice.message} />
      {detail
        ? [...detail.problems, ...detail.warnings].map((problem, n) => (
            <PermissionText key={n} text={problem.text} channelNames={channelNames} />
          ))
        : <PermissionText text={advice.detail.message} channelNames={channelNames} />}
      {detail?.grant_url ? (
        <>
          <PermissionText text={GRANT_LINK_SENTENCE} />
          <a className="btn btn-secondary" href={detail.grant_url} target="_blank" rel="noopener noreferrer">
            Grant permissions
          </a>
        </>
      ) : null}
    </div>
  );
}

/** What a channel pick offers: text and announcement channels. */
const PICKED_TYPES = [0, 5];
export const NO_CHANNELS = "The server's channels could not be loaded. Reload the page to pick one.";

function Own({ own, busy, serverName, channels = [], channelNames, onPick, onOwnStep }: {
  own: PublishingOwn;
  busy: boolean;
  serverName: string;
} & Pick<PublishingBarProps<unknown>, "channels" | "channelNames" | "onPick" | "onOwnStep">) {
  const offered = channels.filter((c) => PICKED_TYPES.includes(c.type));
  const picked = own.picker?.picked ?? null;
  return (
    <div className="eos-publishing__own">
      {own.text ? <PermissionText text={own.text} channelNames={channelNames} links /> : null}
      {own.picker || own.steps.length > 0 ? (
        <div className="eos-publishing__actions">
          {own.picker ? (
            <select
              aria-label={own.picker.placeholder}
              value={picked ?? ""}
              disabled={busy || offered.length === 0}
              onChange={(e) => onPick?.(e.target.value || null)}
            >
              <option value="">{own.picker.placeholder}</option>
              {picked && !offered.some((c) => c.id === picked) ? (
                <option value={picked}>{`Channel with ID ${picked}`}</option>
              ) : null}
              {offered.map((c) => <option key={c.id} value={c.id}>#{c.name}</option>)}
            </select>
          ) : null}
          {own.steps.map((step) => (
            <button
              key={step.key}
              type="button"
              className={`btn ${step.danger ? "btn-danger" : "btn-secondary"}`}
              data-step={step.key}
              disabled={busy}
              title={`${step.label} on ${serverName}`}
              onClick={() => onOwnStep?.(step.key)}
            >
              {step.label}
            </button>
          ))}
        </div>
      ) : null}
      {own.picker && offered.length === 0 ? <p className="eos-publishing__note">{NO_CHANNELS}</p> : null}
    </div>
  );
}

function Said({ outcome, channelNames, help }: {
  outcome: PublishingOutcome;
  channelNames?: ChannelNames;
  help?: ReactNode;
}) {
  const tone = outcome.ok ? "success" : outcome.unexpected ? "danger" : "warning";
  return (
    <div className={`alert ${tone} eos-publishing__outcome`} role={outcome.ok ? "status" : "alert"}>
      <p><strong>{outcome.title}</strong></p>
      <PermissionText text={outcome.text} channelNames={channelNames} links />
      {outcome.unexpected ? help : null}
    </div>
  );
}

/**
 * What members see now, who did the last step, and the steps possible (2026-12-31, opt-in; the
 * dashboard twin of the admin panel's publishing screen). All words but the page's own come from
 * the server. Publish is held back while the page has unsaved work, so what goes live is always
 * what the admin is looking at.
 */
export function PublishingBar<C>({
  publishing, dirty, serverName, onAct, onLoadLatest, nameOf, keepHint, channelNames, className,
  channels, onPick, onOwnStep, help,
}: PublishingBarProps<C>) {
  const { item, busy, behind, advice, notices, outcome } = publishing;
  /** The question on screen and the version it was asked about: a yes never lands on another. */
  const [asking, setAsking] = useState<{ step: PublishingAction; version: string } | null>(null);
  if (!item) return null;

  const { summary, last_step: last } = item;
  const who = last?.by ? (nameOf?.(last.by) ?? `the member with ID ${last.by}`) : null;
  const when = last?.at ? new Date(last.at * 1000).toLocaleString() : null;
  const open = asking && asking.version === summary.version ? asking.step : null;
  const loading = open === LOAD;

  const press = (step: PublishingAction) => {
    if (step.question === null) onAct(step.action);
    else setAsking({ step, version: summary.version });
  };

  return (
    <>
      <section className={className ? `eos-publishing ${className}` : "eos-publishing"} aria-label="Publishing"
               data-state={summary.state}>
        <div className="eos-publishing__row">
          <div className="eos-publishing__state">
            <p className="eos-publishing__status" role="status">
              <strong>{serverName}: {summary.label}.</strong>{" "}
              {item.own ? <PermissionInline text={item.members_see} channelNames={channelNames} /> : item.members_see}
            </p>
            {last ? (
              <p className="eos-publishing__last">
                Last step: {last.words}{who ? ` by ${who}` : ""}{when ? `, ${when}` : ""}
              </p>
            ) : null}
          </div>
          <div className="eos-publishing__actions">
            {item.actions.map((step) => (
              <button
                key={step.action}
                type="button"
                className={`btn ${STYLES[step.action]}`}
                data-step={step.action}
                disabled={busy !== null || behind !== null || (step.action === "publish" && dirty)}
                title={`${step.label} on ${serverName}`}
                onClick={() => press(step)}
              >
                {step.label}
              </button>
            ))}
          </div>
        </div>
        {item.own ? (
          <Own own={item.own} busy={busy !== null || behind !== null} serverName={serverName}
               channels={channels} channelNames={channelNames} onPick={onPick} onOwnStep={onOwnStep} />
        ) : null}
        {item.page_note ? <p className="eos-publishing__note" role="note">{item.page_note}</p> : null}
        {dirty && item.actions.some((step) => step.action === "publish") ? (
          <p className="eos-publishing__note" role="note">{PUBLISH_NEEDS_SAVE}</p>
        ) : null}
        {behind ? (
          <div className="alert danger eos-publishing__behind" role="alert">
            <p>
              {behind.message}
              {behind.summary ? ` It is saved as: ${behind.summary.label}.` : ""}
            </p>
            {dirty ? <p>{PAGE_IS_KEPT}{keepHint ? ` ${keepHint}` : ""}</p> : null}
            <button
              type="button"
              className="btn btn-primary"
              data-step="load"
              disabled={busy !== null}
              onClick={() => (dirty ? press(LOAD) : onLoadLatest())}
            >
              {LOAD_LATEST}
            </button>
          </div>
        ) : null}
        {outcome ? <Said outcome={outcome} channelNames={channelNames} help={help} /> : null}
        {notices.map((text, n) => (
          <div key={n} className="alert warning" role="status"><PermissionText text={text} /></div>
        ))}
        {advice ? <Advice advice={advice} channelNames={channelNames} /> : null}
      </section>
      <ConfirmDialog
        open={open !== null}
        title={open ? (loading ? open.label : `${open.label} on ${serverName}?`) : ""}
        message={open?.question ?? ""}
        confirmLabel={open?.label}
        destructive={loading || open?.action === "recall" || open?.action === "clear"}
        onConfirm={() => {
          setAsking(null);
          if (loading) onLoadLatest();
          else if (open) onAct(open.action);
        }}
        onCancel={() => setAsking(null)}
      />
    </>
  );
}
