/*
 * What the settings page hands the engine's Grant re-send (`usePermissionSave`'s `draft`).
 *
 * The engine sends a refused save again only while every section of its patch, as JSON,
 * still equals the same section of the draft it was handed. Since round G2 (2026-12-23)
 * two entries save values of one config section (Holiday Artwork and the Suggestions
 * Admin Channel, both in `server`), each sending only its own value, so the draft must be
 * keyed by the REFUSED patch's own keys, not by entry: a union of every entry's keys would
 * never equal a patch carrying one value, and Grant permissions would never re-send.
 * Pinned by `test_settings_layout.py`, which runs these two functions.
 */

/** Which values of which sections a patch carries: `{section: keys}`, in the patch's order. */
export function refusedShapeOf(patch: object): Record<string, string[]> {
  return Object.fromEntries(
    Object.entries(patch as Record<string, Record<string, unknown> | undefined>).map(
      ([section, values]) => [section, Object.keys(values ?? {})],
    ),
  );
}

/** The draft keyed like the refused patch: each section it carried, only the keys it carried. */
export function refusedDraft(
  draft: object,
  shape: Record<string, string[]>,
): Record<string, Record<string, unknown>> {
  const sections = draft as Record<string, Record<string, unknown> | undefined>;
  return Object.fromEntries(
    Object.entries(shape).map(([section, keys]) => {
      const values = sections[section];
      const out: Record<string, unknown> = {};
      for (const k of keys) if (values && k in values) out[k] = values[k];
      return [section, out];
    }),
  );
}
