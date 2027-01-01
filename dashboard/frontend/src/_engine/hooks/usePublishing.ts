/* VENDORED from dashboard_engine/ - DO NOT EDIT HERE.
   Edit the master at EmpireSystems/dashboard_engine/ and run:
     python EmpireSystems/tools/sync_dashboard_engine.py
   Drift is enforced by:
     python EmpireSystems/tools/sync_dashboard_engine.py --check */
import { useCallback, useEffect, useRef, useState } from "react";
import { publishingBehind, publishingRefusal } from "../api/publishingRoutes";
import type {
  PublishingAdvice,
  PublishingAnswer,
  PublishingBehind,
  PublishingItem,
  PublishingOutcome,
  PublishingOwnView,
  PublishingRoutes,
  PublishingStepAnswer,
  PublishingStep,
} from "../api/publishingRoutes";

/** Why the latest version was not loaded over work done while it was being read. */
export const LOAD_KEPT_PAGE =
  "You changed this page while the latest version was loading, so your work was kept and the latest version was not loaded.";

export interface Publishing<C> {
  /** What is saved, as this page last read or wrote it; null until `adopt` or `load`. */
  item: PublishingItem<C> | null;
  /** The step being sent, or null. One at a time: another is refused while it runs. */
  busy: "draft" | "load" | "pick" | "step" | PublishingStep | null;
  /** Somebody else changed the item, or a write may have landed: the page says so and offers the
   *  latest version. Nothing on the page is touched, and `item` keeps its old version, so a write
   *  sent anyway is refused again. */
  behind: PublishingBehind | null;
  /** What to look at in the draft just saved. */
  advice: PublishingAdvice | null;
  /** Texts the bot had about the last step. */
  notices: string[];
  /** What became of the bot's own work in the last step, or why its check refused it; only for an
   *  item with `own`. */
  outcome: PublishingOutcome | null;
  /** Take a reading the page made itself (its first load). */
  adopt: (item: PublishingItem<C>) => void;
  /** Read the latest version; the page then shows its `content`. `mayReplace` is asked once the
   *  answer is here: when it says no (work done on the page meanwhile), nothing is taken, the page
   *  stays behind and this throws `LOAD_KEPT_PAGE`. Taking the version without showing it would
   *  let the next save replace what somebody else saved, unseen. */
  load: (mayReplace?: () => boolean) => Promise<PublishingItem<C>>;
  saveDraft: (content: C) => Promise<PublishingAnswer<C>>;
  act: (step: PublishingStep) => Promise<PublishingAnswer<C>>;
  /** Pick a channel for the steps to come (null: none). Saves nothing. */
  pick: (channelId: string | null) => Promise<void>;
  /** One of `item.own.steps`. It throws only when the step was not done at all; one that did not
   *  work is an `outcome` that is not `ok`. */
  ownStep: (key: string) => Promise<PublishingStepAnswer>;
}

/**
 * One published item as a page edits it (2026-12-31, opt-in). It holds the version the page was
 * drawn from and sends it with every write; the page keeps its own editor, and decides what to
 * show from each answer's `content`.
 *
 * A failed call always throws, so the page says it its own way. When the failure leaves the page
 * behind what is saved, `behind` says so as well (`PublishingBar` draws it). `routes` must be the
 * same object while the server and the item are the same (`useMemo`): an answer for older routes
 * is thrown away.
 */
export function usePublishing<C>(routes: PublishingRoutes<C> | null): Publishing<C> {
  const [item, setItem] = useState<PublishingItem<C> | null>(null);
  const [busy, setBusy] = useState<Publishing<C>["busy"]>(null);
  const [behind, setBehind] = useState<PublishingBehind | null>(null);
  const [advice, setAdvice] = useState<PublishingAdvice | null>(null);
  const [notices, setNotices] = useState<string[]>([]);
  const [outcome, setOutcome] = useState<PublishingOutcome | null>(null);
  // Read at the press, not at the render: two steps in a row must send the newest version.
  const held = useRef<PublishingItem<C> | null>(null);
  const running = useRef(false);
  const now = useRef(routes);
  now.current = routes;

  const take = useCallback((next: PublishingItem<C> | null, said?: PublishingAnswer<C>) => {
    // Only a read carries the bot's own line, so a write keeps the one that is shown.
    const kept = next && next.page_note === undefined && held.current
      ? { ...next, page_note: held.current.page_note } : next;
    held.current = kept;
    setItem(kept);
    setBehind(null);
    setAdvice(said?.advice ?? null);
    setNotices(said?.notices ?? []);
    setOutcome(said?.outcome ?? null);
  }, []);

  /** Only the bot's own part changed: the content, the version and the notices stay. */
  const takeOwn = useCallback((view: PublishingOwnView) => {
    if (!held.current) return;
    held.current = { ...held.current, members_see: view.members_see, own: view.own };
    setItem(held.current);
  }, []);

  const adopt = useCallback((next: PublishingItem<C>) => take(next), [take]);

  // Another server or item: nothing of the old one may stay on the page or be sent.
  const shown = useRef(routes);
  useEffect(() => {
    if (shown.current === routes) return;
    shown.current = routes;
    running.current = false;
    setBusy(null);
    take(null);
  }, [routes, take]);

  const run = useCallback(
    async <A>(
      what: NonNullable<Publishing<C>["busy"]>,
      send: (routes: PublishingRoutes<C>) => Promise<A>,
      receive: (answer: A) => void,
    ): Promise<A> => {
      const target = now.current;
      if (!target || running.current) throw new Error("Another step is still running. Please wait for it.");
      running.current = true;
      setBusy(what);
      try {
        const answer = await send(target);
        if (now.current !== target) throw new Error("The page moved on to another server.");
        receive(answer);
        return answer;
      } catch (error) {
        if (now.current === target && what !== "load") {
          const stale = publishingBehind(error);
          // A pick only reads: without an answer nothing was saved, and the page is not behind.
          if (stale && (what !== "pick" || (error as { status?: unknown }).status === 409)) setBehind(stale);
          // Nor does it take away what the last step said.
          if (what !== "pick") setOutcome(publishingRefusal(error));
        }
        throw error;
      } finally {
        if (now.current === target) {
          running.current = false;
          setBusy(null);
        }
      }
    },
    [],
  );

  const version = () => {
    if (!held.current) throw new Error("This has not been loaded yet.");
    return held.current.summary.version;
  };

  /** What a write sends of the pick: nothing at all for an item without one. */
  const picked = () => (held.current?.own ? held.current.own.picker?.picked ?? null : undefined);

  const load = useCallback(
    (mayReplace?: () => boolean) => run("load", async (r) => {
      const latest = await r.read();
      if (mayReplace && !mayReplace()) throw new Error(LOAD_KEPT_PAGE);
      return latest;
    }, (answer) => take(answer)), [run, take]);
  const saveDraft = useCallback(
    (content: C) => run("draft", (r) => r.saveDraft(content, version(), picked()), (answer) => take(answer, answer)),
    [run, take]);
  const act = useCallback(
    (step: PublishingStep) => run(step, (r) => r.act(step, version(), picked()), (answer) => {
      take(answer, answer);
      if (answer.behind) setBehind(answer.behind);
    }),
    [run, take]);
  const pick = useCallback(async (channelId: string | null) => {
    await run("pick", async (r) => {
      if (!r.own) throw new Error("There is no channel to pick here.");
      return r.own(version(), channelId);
    }, (view) => { takeOwn(view); setOutcome(null); });
  }, [run, takeOwn]);
  const ownStep = useCallback(
    (key: string) => run("step", async (r) => {
      if (!r.ownStep) throw new Error("There is no such step here.");
      return r.ownStep(key, version(), picked() ?? null);
    }, (answer) => {
      if (answer.behind) setBehind(answer.behind);
      else takeOwn(answer);
      setOutcome(answer.outcome);
    }), [run, takeOwn]);

  return { item, busy, behind, advice, notices, outcome, adopt, load, saveDraft, act, pick, ownStep };
}
