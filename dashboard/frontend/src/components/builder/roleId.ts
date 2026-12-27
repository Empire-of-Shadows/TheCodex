// A role id in Discord's own form: no spaces around it and no zeros in front.
// The same rule as `canonical_role_id` in `storage/settings/role_buttons.py`, which
// the bot and the saves use, so a role written "0060" or " 60 " in a stored guide
// or board is found here as role 60 too. Anything that is not a plain number comes
// back as written.
export function canonicalRoleId(value: unknown): string {
  const text = typeof value === "string" ? value.trim() : value == null ? "" : String(value);
  return /^[0-9]+$/.test(text) ? text.replace(/^0+(?=[0-9])/, "") : text;
}
