/* VENDORED from dashboard_engine/ - DO NOT EDIT HERE.
   Edit the master at EmpireSystems/dashboard_engine/ and run:
     python EmpireSystems/tools/sync_dashboard_engine.py
   Drift is enforced by:
     python EmpireSystems/tools/sync_dashboard_engine.py --check */
import { apiFetch } from "./http";

/**
 * The routes behind content that is drafted, published and recalled (2026-12-31, opt-in: a bot
 * whose backend calls the engine's `add_publishing_routes`, `backend/publishing_routes.py`).
 */

export type PublishingState = "empty" | "draft" | "published" | "published_changes" | "recalled";
export type PublishingStep = "publish" | "recall" | "restore" | "clear";

/** Everything but the content. `version` is opaque: a page hands it back with every write. */
export interface PublishingSummary {
  state: PublishingState;
  label: string;
  version: string;
  has_draft: boolean;
}

export interface PublishingAction {
  action: PublishingStep;
  /** The button's text. */
  label: string;
  /** What to ask before sending it; null sends it at once. */
  question: string | null;
}

/** A button of the bot's own: work that changes no state and can be repeated. */
export interface PublishingOwnStep {
  key: string;
  label: string;
  danger: boolean;
}

/** What the bot adds for content that is also put somewhere, such as a posted message. */
export interface PublishingOwn {
  text: string;
  /** One channel can be picked; `picked` is the pick these texts were written for. */
  picker: { placeholder: string; picked: string | null } | null;
  steps: PublishingOwnStep[];
  /** It must be seen without opening anything: the message is out of date, no channel is picked. */
  attention?: boolean;
}

/** What became of that work. `ok` false after a step that went through: the state is saved, the
 *  rest failed. `unexpected`: nobody can put it right from the page. */
export interface PublishingOutcome {
  title: string;
  text: string;
  ok: boolean;
  unexpected: boolean;
}

export interface PublishingItem<C> {
  summary: PublishingSummary;
  /** What an editor opens: the draft, else the published copy, else the recalled one, else the
   *  starter version; null when there is none. */
  content: C | null;
  /** `content` is the starter version, which is not saved. */
  starter: boolean;
  actions: PublishingAction[];
  /** What members see now, in plain words. */
  members_see: string;
  /** The last step, who did it (a user id) and when (Unix seconds). */
  last_step: { words: string; by: string | null; at: number | null } | null;
  /** The bot's own line about this content; only a read carries it. */
  page_note?: string | null;
  /** Only for an item whose bot hands in `own_items`. */
  own?: PublishingOwn;
}

/** The part of an item that a pick or an own step can change. */
export type PublishingOwnView = Pick<PublishingItem<unknown>, "members_see" | "own">;

/** The answer of an own step. `behind`: somebody else changed the item meanwhile. */
export type PublishingStepAnswer = { outcome: PublishingOutcome } & (
  | { behind: PublishingBehind }
  | ({ behind: null } & PublishingOwnView)
);

/** What to look at before publishing a draft that was saved. `detail` is what the go-live check
 *  answered: a `message`, and for a permission problem the engine's permission detail. */
export interface PublishingAdvice {
  message: string;
  detail: { message: string } & Record<string, unknown>;
}

/** The answer of a write that went through. */
export interface PublishingAnswer<C> extends PublishingItem<C> {
  /** What happened, for example "Published" or "Draft saved". */
  done: string;
  /** False when a draft was the same as what is saved, so nothing was written. */
  changed: boolean;
  note: string | null;
  notices: string[];
  advice: PublishingAdvice | null;
  /** What became of the work that follows the step; only for an item with `own`. */
  outcome?: PublishingOutcome | null;
  /** Somebody else changed the item while that work ran; only for an item with `own`. */
  behind?: PublishingBehind | null;
}

export interface PublishingRoutes<C> {
  read: () => Promise<PublishingItem<C>>;
  /** `pick` is only sent for an item with a channel pick. */
  saveDraft: (content: C, version: string, pick?: string | null) => Promise<PublishingAnswer<C>>;
  act: (step: PublishingStep, version: string, pick?: string | null) => Promise<PublishingAnswer<C>>;
  /** The texts and buttons for another pick. Saves nothing. */
  own?: (version: string, pick: string | null) => Promise<PublishingOwnView>;
  ownStep?: (key: string, version: string, pick: string | null) => Promise<PublishingStepAnswer>;
}

/** Long enough for several calls to Discord. */
const STEP_TIMEOUT_MS = 60_000;

/** The routes of one item of one server; `path` is the item's address segment. */
export function publishingRoutes<C>(guildId: string, path: string): PublishingRoutes<C> {
  const base = `/api/guilds/${encodeURIComponent(guildId)}/${encodeURIComponent(path)}`;
  const write = <A>(method: string, address: string, body: Record<string, unknown>, pick?: string | null) =>
    apiFetch<A>(`${base}/${address}`, pick === undefined
      ? { method, body: JSON.stringify(body) }
      : { method, body: JSON.stringify({ ...body, pick }), timeoutMs: STEP_TIMEOUT_MS });
  return {
    read: () => apiFetch<PublishingItem<C>>(base),
    saveDraft: (content, version, pick) => write("PUT", "draft", { content, version }, pick),
    act: (step, version, pick) => write("POST", step, { version }, pick),
    own: (version, pick) =>
      apiFetch<PublishingOwnView>(`${base}/own?${new URLSearchParams({ version, ...(pick ? { pick } : {}) })}`,
        { timeoutMs: STEP_TIMEOUT_MS }),
    ownStep: (key, version, pick) => write("POST", `step/${encodeURIComponent(key)}`, { version }, pick),
  };
}

/** A write after which the page may be behind what is saved, with what the server said. */
export interface PublishingBehind {
  message: string;
  /** What is saved now, when the server could say. */
  summary: PublishingSummary | null;
}

const NO_ANSWER =
  "The server did not answer, so this may or may not have been saved. Load the latest version to see.";
/** Somebody else's change, a write that may have landed, a starter saved but not published. */
const BEHIND_CODES = new Set(["conflict", "unclear", "starter_saved"]);

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

/**
 * Whether a failed write leaves the page behind what is saved, and what to say. Null: nothing was
 * changed, and the page may try again as it is (a refusal, content that is not valid, a session
 * that ended).
 */
export function publishingBehind(error: unknown): PublishingBehind | null {
  if (!(error instanceof Error) || error.name === "UnauthorizedError") return null;
  const status = (error as { status?: unknown }).status;
  // No status: a timeout or a broken connection, after which the write may have landed.
  if (typeof status !== "number") return { message: NO_ANSWER, summary: null };
  const body = (error as { body?: unknown }).body;
  const detail = isRecord(body) && isRecord(body.detail) ? body.detail : null;
  if (detail === null || typeof detail.code !== "string") {
    return status >= 500 ? { message: NO_ANSWER, summary: null } : null;
  }
  if (!BEHIND_CODES.has(detail.code)) return null;
  return {
    message: typeof detail.message === "string" ? detail.message : NO_ANSWER,
    summary: isRecord(detail.summary) ? (detail.summary as unknown as PublishingSummary) : null,
  };
}

/** What the bot's own check refused, under the title the admin panel gives it; null for any other
 *  failure. Nothing was changed. */
export function publishingRefusal(error: unknown): PublishingOutcome | null {
  const body = (error as { body?: unknown } | null)?.body;
  const detail = isRecord(body) && isRecord(body.detail) ? body.detail : null;
  return detail && typeof detail.title === "string" && typeof detail.message === "string"
    ? { title: detail.title, text: detail.message, ok: false, unexpected: false } : null;
}
