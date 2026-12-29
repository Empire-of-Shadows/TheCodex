/*
 * How the page saves Ping Rules, Never Ping, Ping Channels and Embed Channels (2026-12-29).
 *
 * The Embed Settings save sends every value its entry draws. For these, which decide who can
 * be pinged and where, a page left open must never put back an older value: one that was not
 * changed here is left out, and a changed one goes with the value the page was opened with
 * (`was`), so the server refuses it once somebody else changed it
 * (`storage/settings/embed_rules.py`).
 *
 * Every save answers with the server's whole settings, another admin's changes included, so
 * `saved` below is NOT that answer: it is what the draft was started from (`takeAnswer`).
 */

type Sections = Record<string, Record<string, unknown>>;

const same = (a: unknown, b: unknown) => JSON.stringify(a) === JSON.stringify(b);

/** The draft and what it was started from, after `sent` was saved in `section`: a value the
 *  admin has not touched, and each one just saved, follows the server's answer; an unsaved
 *  edit stays, also one made while the save was running, and so does the value it was started
 *  from (the answer, for an edit on top of what was just saved). */
export function takeAnswer(
  draft: Sections,
  started: Sections,
  answer: Sections,
  section: string,
  sent: Record<string, unknown>,
): { draft: Sections; started: Sections } {
  const next = { draft: { ...draft }, started: { ...started } };
  for (const [name, values] of Object.entries(answer)) {
    if (values === null || typeof values !== "object" || Array.isArray(values)) continue;
    next.draft[name] = { ...values };
    next.started[name] = { ...values };
    for (const key of new Set([...Object.keys(values), ...Object.keys(draft[name] ?? {})])) {
      const mine = draft[name]?.[key];
      const from = started[name]?.[key];
      const saved = name === section && key in sent;
      if (same(mine, saved ? sent[key] : from)) continue;
      next.draft[name][key] = mine;
      if (!saved || same(sent[key], from)) next.started[name][key] = from;
    }
  }
  return next;
}

const PING_KEYS = ["ping_rules", "never_ping", "ping_channels", "channels"];

export function embedPatch(
  values: Record<string, unknown>,
  saved: Record<string, unknown>,
): Record<string, unknown> {
  const out = { ...values };
  for (const key of PING_KEYS) {
    if (!(key in out)) continue;
    if (same(out[key], saved[key])) delete out[key];
    else if (key === "ping_rules") out[key] = { rules: out[key], was: saved[key] ?? [] };
    else out[key] = { ...(out[key] as object), was: saved[key] };
  }
  return out;
}
