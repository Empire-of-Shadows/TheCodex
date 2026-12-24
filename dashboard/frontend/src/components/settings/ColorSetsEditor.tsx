import { useCallback, useEffect, useRef, useState, type ReactNode } from "react";
import { api, ApiError } from "../../api/client";
import type {
  ColorSetColor,
  ColorSetRefusal,
  ColorSetsFailure,
  ColorSetsSave,
  ColorSetsState,
  ColorSetView,
  Role,
  SaveNotice,
} from "../../api/types";
import ConfirmDialog from "../../_engine/components/ConfirmDialog";
import { formatError } from "../../_engine/api/formatError";
import {
  FRow,
  MultiOptionField,
  MultiRoleField,
  TextareaField,
  TextField,
  ToggleField,
} from "../../_engine/components/settings/fields";
import {
  buildSave,
  draftDirty,
  draftFromState,
  newEntry,
  rebaseDraft,
  type ColorSetDraftEntry,
  type ColorSetsDraft,
} from "./colorSetsDraft";

/*
 * Color Sets on the dashboard (round G3b, 2026-12-23, owner ruling: a draft and one Save
 * button, with the panel's names, limits, rules and refusal wording).
 *
 * The page holds the draft through `useColorSets` (so its unsaved guard and the rail's
 * "Unsaved" badge see it); the settings renderers draw it in the panel's order: the
 * default color (`embed.default_color`), Free colors and then the sets, Create a set and
 * Save Color Sets (`embed.free_color_access`, whose renderer draws this editor after the
 * switch). Everything is judged by the server (`PUT .../settings/color-sets`, the panel's
 * rules in storage/settings/color_rules.py): colors are never read here, the limits and
 * the words come with the state, and what cannot be undone is confirmed once in the
 * server's own words before anything is written. The Embed Settings save never carries
 * these values.
 */

/** The panel's names for a set's controls (admin/views/color_views.py), which are also
 *  the names the server's refusals use. */
const REMOVE_COLORS = "Remove colors";
const ADD_COLORS = "Add colors";
const TIERS = "Tiers";
const ROLES = "Roles";
const REMOVE_MISSING = "Remove missing";
const SET_NAME = "Set Name";
const COLORS = "Colors (one per line: Name: #HEX or rgb())";
const CREATE_SET = "Create a set";
export const SAVE_COLOR_SETS = "Save Color Sets";
/** The panel's placeholders (the Default Color, Create Color Set and Add Colors forms). */
const DEFAULT_PLACEHOLDER = "A hex code like #FF0000 or #F00, or rgb(255, 0, 0)";
const NAME_PLACEHOLDER = "e.g. Premium Colors, Staff Palette";
const COLORS_PLACEHOLDER = "Crimson Red: #DC143C\nOcean Blue: rgb(0, 100, 200)\nGold: #FFD700";
const ADD_PLACEHOLDER = "Crimson Red: #DC143C\nOcean Blue: rgb(0, 100, 200)";

type Message = { kind: "success" | "danger" | "warning"; text: string; notices?: SaveNotice[] };

/** What the page and the renderers share. */
export interface ColorSetsController {
  /** The state as last loaded or saved; null while loading or when it could not be read. */
  state: ColorSetsState | null;
  /** True when the settings answer said Color Sets could not be read. */
  unreadable: boolean;
  draft: ColorSetsDraft | null;
  dirty: boolean;
  saving: boolean;
  update: (change: (draft: ColorSetsDraft) => ColorSetsDraft) => void;
  save: () => void;
  /** The server's refusal of the last save, drawn on the card of the set it names. */
  refusal: ColorSetRefusal | null;
  message: Message | null;
  /** The confirmations a 409 answered, while the dialog is open. */
  confirmations: string[] | null;
  confirm: () => void;
  cancelConfirm: () => void;
  /** Ask once for the starter palettes when the server has a default color and none yet. */
  seedOnce: () => void;
}

function detailOf(e: unknown): unknown {
  if (!(e instanceof ApiError)) return undefined;
  const body = e.body as { detail?: unknown } | undefined;
  return body?.detail;
}

function isObject(v: unknown): v is Record<string, unknown> {
  return !!v && typeof v === "object" && !Array.isArray(v);
}

function isRefusal(v: unknown): v is ColorSetRefusal {
  return isObject(v) && typeof v.title === "string" && typeof v.body === "string" && "set" in v;
}

function isFailure(v: unknown): v is ColorSetsFailure {
  return isObject(v) && typeof v.message === "string" && Array.isArray(v.applied);
}

function confirmationsOf(v: unknown): string[] | null {
  if (!isObject(v) || !Array.isArray(v.confirmations)) return null;
  const texts = v.confirmations.filter((t): t is string => typeof t === "string");
  return texts.length ? texts : null;
}

/** The page's Color Sets state: the loaded state, the draft, and the save. */
export function useColorSets(guildId: string, loaded: ColorSetsState | null | undefined): ColorSetsController {
  const [state, setState] = useState<ColorSetsState | null>(null);
  const [draft, setDraft] = useState<ColorSetsDraft | null>(null);
  const [saving, setSaving] = useState(false);
  const [refusal, setRefusal] = useState<ColorSetRefusal | null>(null);
  const [message, setMessage] = useState<Message | null>(null);
  const [confirmations, setConfirmations] = useState<string[] | null>(null);
  const [pending, setPending] = useState<ColorSetsSave | null>(null);
  // The starter palettes are asked for at most once per server per page load.
  const seedTried = useRef<string | null>(null);

  useEffect(() => {
    setState(loaded ?? null);
    setDraft(loaded ? draftFromState(loaded) : null);
    setRefusal(null);
    setMessage(null);
    setConfirmations(null);
    setPending(null);
  }, [guildId, loaded]);

  const update = useCallback((change: (d: ColorSetsDraft) => ColorSetsDraft) => {
    setDraft((prev) => (prev ? change(prev) : prev));
  }, []);

  const send = async (body: ColorSetsSave) => {
    if (!state) return;
    const before = state;
    setSaving(true);
    setRefusal(null);
    setMessage(null);
    try {
      const result = await api.saveColorSets(guildId, body);
      setState(result.color_sets);
      setDraft(draftFromState(result.color_sets));
      setMessage({ kind: "success", text: "Saved Color Sets.", notices: result.notices });
    } catch (e) {
      const detail = detailOf(e);
      const status = e instanceof ApiError ? e.status : 0;
      const confirm = status === 409 ? confirmationsOf(detail) : null;
      if (confirm) {
        // Nothing was written: ask once, in the server's words, then send it again.
        setPending(body);
        setConfirmations(confirm);
        return;
      }
      if (status === 400 && isRefusal(detail)) {
        const fresh = detail.color_sets;
        if (fresh) {
          setState(fresh);
          setDraft((prev) => (prev ? rebaseDraft(before, prev, fresh, detail.applied ?? []) : prev));
        }
        setRefusal(detail);
        return;
      }
      if (status === 503 && isFailure(detail)) {
        const fresh = detail.color_sets;
        if (fresh) {
          setState(fresh);
          setDraft((prev) => (prev ? rebaseDraft(before, prev, fresh, detail.applied) : prev));
        }
        setMessage({ kind: "danger", text: detail.message });
        return;
      }
      setMessage({ kind: "danger", text: formatError(e, "Color Sets could not be saved.") });
    } finally {
      setSaving(false);
    }
  };

  const save = () => {
    if (!state || !draft) return;
    void send(buildSave(state, draft));
  };

  const confirm = () => {
    const body = pending;
    setConfirmations(null);
    setPending(null);
    if (body) void send({ ...body, confirmed: true });
  };

  const cancelConfirm = () => {
    setConfirmations(null);
    setPending(null);
  };

  const seedOnce = () => {
    if (!state || state.default_color === null || state.seeded || seedTried.current === guildId) return;
    seedTried.current = guildId;
    const before = state;
    api
      .seedColorSets(guildId)
      .then(({ color_sets: fresh }) => {
        setState(fresh);
        // The palettes join the draft; nothing the admin typed is lost.
        setDraft((prev) => (prev ? rebaseDraft(before, prev, fresh, []) : prev));
      })
      .catch((e) => {
        const detail = detailOf(e);
        if (isObject(detail) && isObject(detail.color_sets)) {
          const fresh = detail.color_sets as unknown as ColorSetsState;
          setState(fresh);
          setDraft((prev) => (prev ? rebaseDraft(before, prev, fresh, []) : prev));
        }
        setMessage({ kind: "warning", text: formatError(e, "The starter palettes could not be added just now.") });
      });
  };

  return {
    state,
    unreadable: loaded === null,
    draft,
    dirty: !!state && !!draft && draftDirty(state, draft),
    saving,
    update,
    save,
    refusal,
    message,
    confirmations,
    confirm,
    cancelConfirm,
    seedOnce,
  };
}

// ---------------------------------------------------------------------------
// Drawing
// ---------------------------------------------------------------------------

/** `#RRGGBB` of a stored color (shown only; colors are never read here). */
function hexOf(value: number): string {
  return `#${value.toString(16).padStart(6, "0").toUpperCase()}`;
}

/** The panel's `color_label`: `Name (#HEX)`, or the hex alone for a color with no name. */
function colorLabel(color: ColorSetColor): string {
  const hex = hexOf(color.value);
  return color.name ? `${color.name} (${hex})` : hex;
}

function Swatches({ colors }: { colors: ColorSetColor[] }) {
  if (colors.length === 0) return null;
  return (
    <ul
      aria-label="Colors in this set"
      style={{ listStyle: "none", margin: "0 0 10px", padding: 0, display: "flex", flexWrap: "wrap", gap: 6 }}
    >
      {colors.map((c, i) => (
        <li key={`${i}:${c.value}`} style={{ display: "flex", alignItems: "center", gap: 6, fontSize: 13 }}>
          <span
            aria-hidden="true"
            style={{
              width: 14,
              height: 14,
              borderRadius: 3,
              background: hexOf(c.value),
              border: "1px solid rgba(255, 255, 255, .25)",
              display: "inline-block",
            }}
          />
          {colorLabel(c)}
        </li>
      ))}
    </ul>
  );
}

function RefusalBox({ refusal }: { refusal: ColorSetRefusal }) {
  return (
    <div className="alert danger" role="alert" style={{ margin: "0 0 10px" }}>
      <strong>{refusal.title}</strong> {refusal.body}
    </div>
  );
}

function Card({ title, children }: { title: string; children: ReactNode }) {
  return (
    <div
      style={{
        border: "1px solid rgba(255, 255, 255, .13)",
        borderRadius: 8,
        padding: 12,
        marginBottom: 12,
      }}
    >
      <h3 style={{ margin: "0 0 8px", fontSize: 15 }}>{title}</h3>
      {children}
    </div>
  );
}

/** The panel's setup text, shown while no default color is stored. */
export function ColorSetupNotice({ state }: { state: ColorSetsState }) {
  return (
    <div role="note">
      <p style={{ margin: "0 0 6px" }}>
        <strong>{state.words.setup_title}</strong>
      </p>
      {state.words.setup_body.map((text, i) => (
        <p key={i} className="muted" style={{ margin: "0 0 6px" }}>
          {text}
        </p>
      ))}
    </div>
  );
}

/** Said in place of the section when it could not be read. */
export function ColorSetsUnavailable() {
  return (
    <p className="alert danger" role="alert" style={{ margin: 0 }}>
      Color Sets could not be read just now. Reload the page to try again.
    </p>
  );
}

/** The default color box, with the layout's label. */
export function ColorDefaultField({ c, label }: { c: ColorSetsController; label: string }) {
  if (!c.state || !c.draft) return null;
  const top = c.refusal && c.refusal.set === null && c.refusal.code === "invalid_color" ? c.refusal : null;
  return (
    <TextField
      label={label}
      value={c.draft.defaultText}
      maxLength={c.state.limits.default_color_text_max}
      placeholder={DEFAULT_PLACEHOLDER}
      onChange={(v) => c.update((d) => ({ ...d, defaultText: v }))}
      // Once set, the panel's own words for what the default color is (the setup text's
      // second paragraph); while unset, the whole setup text is drawn above the box.
      description={c.state.default_color !== null ? c.state.words.setup_body[1] : undefined}
      error={top ? `${top.title}: ${top.body}` : null}
    />
  );
}

/** The Free colors switch, with the layout's label and the panel's status line. */
export function ColorFreeField({ c, label }: { c: ColorSetsController; label: string }) {
  if (!c.state || !c.draft) return null;
  return (
    <ToggleField
      label={label}
      value={c.draft.free}
      onChange={(v) => c.update((d) => ({ ...d, free: v }))}
      description={c.draft.free ? c.state.words.free_on : c.state.words.free_off}
    />
  );
}

function setEntry(c: ColorSetsController, key: string, change: Partial<ColorSetDraftEntry>) {
  c.update((d) => ({ ...d, sets: d.sets.map((e) => (e.key === key ? { ...e, ...change } : e)) }));
}

function SavedSetCard({
  c,
  entry,
  set,
  tiers,
  roles,
}: {
  c: ColorSetsController;
  entry: ColorSetDraftEntry;
  set: ColorSetView;
  tiers: [string, string][];
  roles: Role[];
}) {
  const state = c.state as ColorSetsState;
  const name = set.name || state.words.unnamed_set;
  const count = set.colors.length;
  const refusal = c.refusal && c.refusal.set === entry.key ? c.refusal : null;
  return (
    <Card title={`${name} - ${count} color${count === 1 ? "" : "s"}`}>
      {refusal && <RefusalBox refusal={refusal} />}
      <Swatches colors={set.colors} />
      {entry.deleted ? (
        <div style={{ display: "flex", alignItems: "center", gap: 12, flexWrap: "wrap" }}>
          <p className="muted" style={{ margin: 0 }} role="status">
            {name} will be deleted with all its assignments when you press {SAVE_COLOR_SETS}.
          </p>
          <button type="button" className="btn btn-secondary" onClick={() => setEntry(c, entry.key, { deleted: false })}>
            Keep {name}
          </button>
        </div>
      ) : (
        <>
          <FRow>
            {count > 0 && (
              <MultiOptionField<string>
                label={REMOVE_COLORS}
                value={entry.removed.map(String)}
                options={set.colors.map((color, i): [string, string] => [String(i), colorLabel(color)])}
                onChange={(picked) => setEntry(c, entry.key, { removed: picked.map(Number) })}
                description={`A set keeps at least ${state.limits.min_colors_per_set} color${state.limits.min_colors_per_set === 1 ? "" : "s"}.`}
              />
            )}
            <TextareaField
              label={ADD_COLORS}
              value={entry.addText}
              maxLength={state.limits.colors_text_max}
              placeholder={ADD_PLACEHOLDER}
              onChange={(v) => setEntry(c, entry.key, { addText: v })}
              description={`${state.words.colors_hint} A set holds at most ${state.limits.max_colors_per_set} colors.`}
            />
          </FRow>
          <FRow>
            <MultiOptionField<string>
              label={TIERS}
              value={entry.tiers}
              options={tiers}
              onChange={(picked) => setEntry(c, entry.key, { tiers: picked })}
            />
            <MultiRoleField
              label={ROLES}
              value={entry.roles}
              roles={roles}
              max={Math.max(state.limits.set_role_pick_max, set.roles.length)}
              allowCreate={false}
              onChange={(ids) => setEntry(c, entry.key, { roles: ids })}
            />
          </FRow>
          {set.missing.length > 0 && (
            <ToggleField
              label={REMOVE_MISSING}
              value={entry.removeMissing}
              onChange={(v) => setEntry(c, entry.key, { removeMissing: v })}
              description={`No longer gives anyone this set: ${set.missing.map((m) => m.label).join(", ")}.`}
            />
          )}
          <div style={{ marginTop: 8 }}>
            <button type="button" className="btn btn-danger" onClick={() => setEntry(c, entry.key, { deleted: true })}>
              Delete {name}
            </button>
          </div>
        </>
      )}
    </Card>
  );
}

function NewSetCard({
  c,
  entry,
  tiers,
  roles,
}: {
  c: ColorSetsController;
  entry: ColorSetDraftEntry;
  tiers: [string, string][];
  roles: Role[];
}) {
  const state = c.state as ColorSetsState;
  const refusal = c.refusal && c.refusal.set === entry.key ? c.refusal : null;
  const title = entry.name.trim() ? `New set: ${entry.name.trim()}` : "New set";
  return (
    <Card title={title}>
      {refusal && <RefusalBox refusal={refusal} />}
      <FRow>
        <TextField
          label={SET_NAME}
          value={entry.name}
          maxLength={state.limits.set_name_max}
          placeholder={NAME_PLACEHOLDER}
          onChange={(v) => setEntry(c, entry.key, { name: v })}
          description={`At least ${state.limits.set_name_min} characters.`}
        />
        <TextareaField
          label={COLORS}
          value={entry.colorsText}
          maxLength={state.limits.colors_text_max}
          placeholder={COLORS_PLACEHOLDER}
          onChange={(v) => setEntry(c, entry.key, { colorsText: v })}
          description={`${state.words.colors_hint} A set holds at most ${state.limits.max_colors_per_set} colors.`}
        />
      </FRow>
      <FRow>
        <MultiOptionField<string>
          label={TIERS}
          value={entry.tiers}
          options={tiers}
          onChange={(picked) => setEntry(c, entry.key, { tiers: picked })}
        />
        <MultiRoleField
          label={ROLES}
          value={entry.roles}
          roles={roles}
          max={state.limits.set_role_pick_max}
          allowCreate={false}
          onChange={(ids) => setEntry(c, entry.key, { roles: ids })}
        />
      </FRow>
      <button
        type="button"
        className="btn btn-secondary"
        onClick={() => c.update((d) => ({ ...d, sets: d.sets.filter((e) => e.key !== entry.key) }))}
      >
        Discard this set
      </button>
    </Card>
  );
}

/**
 * The sets, Create a set and Save Color Sets, drawn after the Free colors switch. While no
 * default color is stored only the Save is drawn (the panel shows nothing else until
 * then), so the default color can be saved.
 */
export function ColorSetsEditor({
  c,
  tiers,
  roles,
}: {
  c: ColorSetsController;
  tiers: [string, string][];
  roles: Role[];
}) {
  const { state, draft } = c;
  const { seedOnce } = c;
  // The starter palettes, once, when this block is shown for a server that has a default
  // color and none handed out yet (never inside the settings GET).
  useEffect(() => {
    if (state && state.default_color !== null && !state.seeded) seedOnce();
  }, [state, seedOnce]);

  if (!state || !draft) return null;
  const setup = state.default_color === null;
  const byId = new Map(state.sets.map((s) => [s.id, s]));
  const pageRefusal =
    c.refusal && (c.refusal.set === null || !draft.sets.some((e) => e.key === c.refusal?.set)) &&
    !(c.refusal.set === null && c.refusal.code === "invalid_color")
      ? c.refusal
      : null;
  return (
    <div>
      {!setup && (
        <>
          {draft.sets.map((entry) => {
            if (entry.id === null) {
              return <NewSetCard key={entry.key} c={c} entry={entry} tiers={tiers} roles={roles} />;
            }
            const set = byId.get(entry.id);
            return set ? (
              <SavedSetCard key={entry.key} c={c} entry={entry} set={set} tiers={tiers} roles={roles} />
            ) : null;
          })}
          {draft.sets.length === 0 && (
            <p className="muted" style={{ margin: "0 0 10px" }}>
              No color sets yet.
            </p>
          )}
          <button
            type="button"
            className="btn btn-secondary"
            style={{ marginBottom: 12 }}
            onClick={() => c.update((d) => ({ ...d, sets: [...d.sets, newEntry(d)] }))}
          >
            {CREATE_SET}
          </button>
        </>
      )}

      {pageRefusal && <RefusalBox refusal={pageRefusal} />}
      {c.message && (
        <div
          className={`alert ${c.message.kind}`}
          role={c.message.kind === "danger" ? "alert" : "status"}
          style={{ margin: "0 0 8px" }}
        >
          {c.message.text}
        </div>
      )}
      {c.message?.notices?.map((notice, i) => (
        <div key={i} className={`alert ${notice.tone}`} role="status" style={{ margin: "0 0 8px" }}>
          {notice.text}
        </div>
      ))}
      <div style={{ display: "flex", alignItems: "center", gap: 12, flexWrap: "wrap" }}>
        <button
          type="button"
          className="btn btn-primary"
          disabled={!c.dirty || c.saving}
          onClick={c.save}
        >
          {c.saving ? "Saving..." : SAVE_COLOR_SETS}
        </button>
        <span className="muted" style={{ fontSize: 13 }}>
          {c.dirty ? "Unsaved Color Sets changes" : "Color Sets are saved"}
        </span>
      </div>

      <ConfirmDialog
        open={c.confirmations !== null}
        title="Save Color Sets?"
        message={(c.confirmations ?? []).map((text, i) => (
          <span key={i} style={{ display: "block", marginTop: i ? 8 : 0 }}>
            {text}
          </span>
        ))}
        confirmLabel={SAVE_COLOR_SETS}
        cancelLabel="Go back"
        destructive
        busy={c.saving}
        onConfirm={c.confirm}
        onCancel={c.cancelConfirm}
      />
    </div>
  );
}
