import type {
  ColorSetSaveEntry,
  ColorSetsSave,
  ColorSetsState,
  ColorSetView,
} from "../../api/types";

/*
 * Color Sets' draft on the dashboard (round G3b, 2026-12-23, owner ruling: a draft and one
 * Save button, with the panel's names, limits, rules and refusal wording).
 *
 * Nothing here judges anything: every rule is the server's (`plan_color_save` in
 * storage/settings/color_rules.py), and colors are never read in the browser. This file
 * only keeps what the admin typed and picked, turns it into the save's request, and, when
 * a save stopped part way or another admin's change got there first, carries what was not
 * applied over the state the server answered. No React here, so a test can run it.
 */

/** One set as the admin is editing it. A saved set is keyed by its id, a new one by
 *  `new-<n>`. */
export interface ColorSetDraftEntry {
  key: string;
  /** The saved set's id; null for a set this draft creates. */
  id: string | null;
  /** A new set's name (a saved set keeps its name: the panel has no rename). */
  name: string;
  /** A new set's colors, as typed. */
  colorsText: string;
  /** A saved set's colors to remove, by their place in the colors as loaded. */
  removed: number[];
  /** A saved set's colors to add, as typed. */
  addText: string;
  tiers: string[];
  roles: string[];
  removeMissing: boolean;
  deleted: boolean;
}

export interface ColorSetsDraft {
  defaultText: string;
  free: boolean;
  sets: ColorSetDraftEntry[];
}

/** The two Color Sets values of the settings layout. They are saved by Color Sets' own
 *  Save, never by the Embed Settings save (`entrySaves` leaves them out). */
export const COLOR_SET_PATHS: readonly string[] = ["embed.default_color", "embed.free_color_access"];

function savedEntry(set: ColorSetView): ColorSetDraftEntry {
  return {
    key: set.id,
    id: set.id,
    name: "",
    colorsText: "",
    removed: [],
    addText: "",
    tiers: [...set.tiers],
    roles: [...set.roles],
    removeMissing: false,
    deleted: false,
  };
}

/** The draft of a state as loaded: nothing changed yet. */
export function draftFromState(state: ColorSetsState): ColorSetsDraft {
  return {
    defaultText: state.default_color ?? "",
    free: state.free_color_access,
    sets: state.sets.map(savedEntry),
  };
}

/** Whether the draft holds anything the loaded state does not. */
export function draftDirty(state: ColorSetsState, draft: ColorSetsDraft): boolean {
  return JSON.stringify(draft) !== JSON.stringify(draftFromState(state));
}

/** A new, empty set for the draft, keyed after the ones it already holds. */
export function newEntry(draft: ColorSetsDraft): ColorSetDraftEntry {
  let n = 1;
  const keys = new Set(draft.sets.map((s) => s.key));
  while (keys.has(`new-${n}`)) n++;
  return {
    key: `new-${n}`,
    id: null,
    name: "",
    colorsText: "",
    removed: [],
    addText: "",
    tiers: [],
    roles: [],
    removeMissing: false,
    deleted: false,
  };
}

function sameMembers(a: string[], b: string[]): boolean {
  return a.length === b.length && a.every((x) => b.includes(x));
}

/**
 * The save's request: only what the draft changes. The default color is sent as typed
 * (the server reads it, as the panel's form does) and only when it differs from what is
 * stored; a saved set sends its tiers or roles only when they changed, with what the page
 * showed, so the server removes only what the admin unticked and never what another admin
 * added meanwhile.
 */
export function buildSave(state: ColorSetsState, draft: ColorSetsDraft): ColorSetsSave {
  const body: ColorSetsSave = {};
  if (draft.defaultText.trim() !== (state.default_color ?? "")) {
    body.default_color_text = draft.defaultText;
  }
  if (draft.free !== state.free_color_access) body.free_color_access = draft.free;
  const sets: ColorSetSaveEntry[] = [];
  const loaded = new Map(state.sets.map((s) => [s.id, s]));
  for (const entry of draft.sets) {
    if (entry.id === null) {
      if (entry.deleted) continue;
      sets.push({
        key: entry.key,
        id: null,
        name: entry.name,
        colors_text: entry.colorsText,
        tiers: entry.tiers,
        roles: entry.roles,
      });
      continue;
    }
    const shown = loaded.get(entry.id);
    if (!shown) continue;
    if (entry.deleted) {
      sets.push({ key: entry.key, id: entry.id, deleted: true });
      continue;
    }
    const out: ColorSetSaveEntry = { key: entry.key, id: entry.id };
    let changed = false;
    const removed = entry.removed
      .filter((i) => i >= 0 && i < shown.colors.length)
      .sort((a, b) => a - b);
    if (removed.length) {
      out.removed = removed.map((i): [number, number] => [i, shown.colors[i].value]);
      changed = true;
    }
    if (entry.addText.trim()) {
      out.add_text = entry.addText;
      changed = true;
    }
    if (!sameMembers(entry.tiers, shown.tiers)) {
      out.tiers = entry.tiers;
      out.shown_tiers = shown.tiers;
      changed = true;
    }
    if (!sameMembers(entry.roles, shown.roles)) {
      out.roles = entry.roles;
      out.shown_roles = shown.roles;
      changed = true;
    }
    if (entry.removeMissing && shown.missing.length) {
      out.remove_missing = true;
      changed = true;
    }
    if (changed) sets.push(out);
  }
  if (sets.length) body.sets = sets;
  return body;
}

/** `fresh` order first, then what the draft adds that `fresh` lacks, minus what it drops. */
function carry(was: string[], wanted: string[], fresh: string[]): string[] {
  const added = wanted.filter((x) => !was.includes(x));
  const dropped = was.filter((x) => !wanted.includes(x));
  const out = fresh.filter((x) => !dropped.includes(x));
  for (const x of added) if (!out.includes(x)) out.push(x);
  return out;
}

/**
 * The draft carried over the state a save answered when it did not finish (a write that
 * failed part way, or a change another admin made first). `applied` lists "config" and the
 * set keys whose writes landed (a delete, a new set, a color change): those parts are in
 * `fresh` now and leave the draft. Tier and role picks are carried as what the admin added
 * and removed, over the tiers and roles each set holds now. Anything else stays as typed,
 * so pressing Save again sends only what is still missing.
 */
export function rebaseDraft(
  loaded: ColorSetsState,
  draft: ColorSetsDraft,
  fresh: ColorSetsState,
  applied: string[],
): ColorSetsDraft {
  const done = new Set(applied);
  const was = new Map(loaded.sets.map((s) => [s.id, s]));
  const now = new Map(fresh.sets.map((s) => [s.id, s]));
  const byId = new Map(draft.sets.filter((e) => e.id !== null).map((e) => [e.id as string, e]));
  const sets: ColorSetDraftEntry[] = [];
  for (const set of fresh.sets) {
    const entry = byId.get(set.id);
    const before = was.get(set.id);
    if (!entry || !before) {
      sets.push(savedEntry(set));
      continue;
    }
    const colorsDone = done.has(entry.key);
    // A color to remove is picked by its place and value, as the panel's Colors Changed
    // rule reads it: a pick whose place no longer holds that color is dropped (picked
    // again), the others are kept.
    const stillThere = (i: number) =>
      before.colors[i] !== undefined && set.colors[i] !== undefined &&
      before.colors[i].value === set.colors[i].value;
    sets.push({
      ...entry,
      removed: colorsDone ? [] : entry.removed.filter(stillThere),
      addText: colorsDone ? "" : entry.addText,
      tiers: carry(before.tiers, entry.tiers, set.tiers),
      roles: carry(before.roles, entry.roles, set.roles),
      removeMissing: entry.removeMissing && set.missing.length > 0,
      deleted: entry.deleted && !done.has(entry.key),
    });
  }
  for (const entry of draft.sets) {
    if (entry.id === null && !done.has(entry.key)) sets.push(entry);
  }
  // The default color and Free colors: what landed, or was left as loaded, is taken from
  // `fresh`; a change that did not land stays in the draft.
  const defaultKept = done.has("config") || draft.defaultText.trim() === (loaded.default_color ?? "");
  const freeKept = done.has("config") || draft.free === loaded.free_color_access;
  return {
    defaultText: defaultKept ? fresh.default_color ?? "" : draft.defaultText,
    free: freeKept ? fresh.free_color_access : draft.free,
    sets: sets.filter((e) => e.id === null || now.has(e.id)),
  };
}
