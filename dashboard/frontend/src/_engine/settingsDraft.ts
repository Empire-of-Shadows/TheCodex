/* VENDORED from dashboard_engine/ - DO NOT EDIT HERE.
   Edit the master at EmpireSystems/dashboard_engine/ and run:
     python EmpireSystems/tools/sync_dashboard_engine.py
   Drift is enforced by:
     python EmpireSystems/tools/sync_dashboard_engine.py --check */
/*
 * A settings page that two admins have open must not undo what the other one saved.
 *
 * `changedValues` is what a save sends: only what was changed on this page, never a value that
 * was merely loaded, which somebody else may have changed since. `followAnswer` is the draft
 * after a save answered with the server's whole settings: what nobody is editing here follows
 * the server, and an unsaved edit stays. The page then keeps the whole answer as its saved copy.
 */

type Values = Record<string, unknown>;

const isGroup = (value: unknown): value is Values =>
  value !== null && typeof value === "object" && !Array.isArray(value);

const same = (a: unknown, b: unknown) => JSON.stringify(a) === JSON.stringify(b);

/** Groups with the same keys are compared key by key. Any other value, a list or a map that
 *  gained or lost an entry included, counts as one. */
const comparable = (a: unknown, b: unknown): a is Values =>
  isGroup(a) && isGroup(b) && same(Object.keys(a).sort(), Object.keys(b).sort());

/** What differs from `saved`, in the shape of `now`; `{}` when nothing does. */
export function changedValues(now: object, saved: object): Values {
  const out: Values = {};
  for (const [key, value] of Object.entries(now)) {
    const before = (saved as Values)[key];
    if (same(value, before)) continue;
    out[key] = comparable(value, before) ? changedValues(value, before as Values) : value;
  }
  return out;
}

/** The draft after a save: `saved` is the copy it was compared with until now, `answer` the
 *  server's whole settings and `sent` what was saved. An edit made while the save was running
 *  is kept. */
export function followAnswer<T extends object>(
  draft: T, saved: object, answer: T, sent: object = {},
): T {
  const out = { ...answer } as Values;
  for (const [key, mine] of Object.entries(draft)) {
    const from = (saved as Values)[key];
    const now = (answer as Values)[key];
    const put = (sent as Values)[key];
    if (same(mine, from) || (key in sent && same(mine, put))) continue;
    out[key] = comparable(mine, from) && comparable(mine, now)
      ? followAnswer(mine, from as Values, now as Values, isGroup(put) ? put : {})
      : mine;
  }
  return out as T;
}
