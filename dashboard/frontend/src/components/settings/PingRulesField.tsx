import { useState, type ReactNode } from "react";
import type { PingRule, Role } from "../../api/types";
import { RolesAndMembersField } from "../../_engine/components/settings/RolesAndMembersField";

/*
 * Ping Rules (2026-12-29): who may ping whom in a Components message. Each rule is one line
 * that opens to its two sides. Nothing is saved until the entry's Save.
 */

/** The names of the two sides, the panel's (`PING_RULE_FROM` / `PING_RULE_TO` in
 *  `storage/settings/layout.py`). */
const WHO_MAY_PING = "Who may ping";
const WHO_MAY_BE_PINGED = "Who may be pinged";

/** The most rules, and the most roles and members on one side (`embed_rules.PING_RULES_MAX`,
 *  `PING_PICKS_MAX`). */
export const PING_RULES_MAX = 10;
export const PING_PICKS_MAX = 25;

/** What a rule the bot cannot read says (`embed_rules.PING_RULE_DAMAGED`). */
const PING_RULE_DAMAGED = "This rule is damaged and allows nothing. Remove it.";

type Side = PingRule["from"];

/** One side in few words: the roles by name, the members by how many. */
function sideText(side: Side, roles: Role[], guildId: string): string {
  const names = side.roles.map((id) =>
    id === guildId ? "@everyone" : `@${roles.find((r) => r.id === id)?.name ?? `unknown role (${id})`}`,
  );
  const shown = names.slice(0, 3);
  const more = names.length - shown.length;
  if (more > 0) shown.push(`${more} more ${more === 1 ? "role" : "roles"}`);
  const people = side.members.length;
  if (people > 0) shown.push(`${people} ${people === 1 ? "member" : "members"}`);
  return shown.join(", ") || "nobody yet";
}

export function PingRulesField({
  label,
  description,
  guildId,
  value,
  roles,
  onChange,
}: {
  label: string;
  description?: ReactNode;
  guildId: string;
  value: PingRule[];
  /** Every role of the server, managed ones included. */
  roles: Role[];
  onChange: (rules: PingRule[]) => void;
}) {
  const [open, setOpen] = useState<number | null>(null);
  const change = (index: number, side: "from" | "to", picked: Side) =>
    onChange(value.map((rule, i) => (i === index ? { ...rule, [side]: picked } : rule)));
  const remove = (index: number) => {
    setOpen(null);
    onChange(value.filter((_, i) => i !== index));
  };
  const add = () => {
    setOpen(value.length);
    onChange([
      ...value,
      { id: "", from: { roles: [], members: [] }, to: { roles: [], members: [] } },
    ]);
  };

  return (
    <div role="group" aria-label={label}>
      <strong>{label}</strong>
      {description && <div className="muted">{description}</div>}
      {value.length === 0 && <p className="muted">No rules yet.</p>}
      {value.map((rule, index) => {
        const name = `Rule ${index + 1}`;
        const half = (side: Side) => side.roles.length + side.members.length === 0;
        return (
          <div key={index} style={{ borderTop: "1px solid var(--border, #2a2a2a)", padding: "8px 0" }}>
            <div style={{ display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
              <span style={{ flex: 1, minWidth: 0, overflowWrap: "anywhere" }}>
                <strong>{name}:</strong>{" "}
                {rule.damaged
                  ? PING_RULE_DAMAGED
                  : `${sideText(rule.from, roles, guildId)} may ping ${sideText(rule.to, roles, guildId)}`}
              </span>
              {!rule.damaged && (
                <button
                  type="button"
                  className="btn btn-secondary"
                  aria-expanded={open === index}
                  aria-label={`${open === index ? "Close" : "Edit"} ${name}`}
                  onClick={() => setOpen(open === index ? null : index)}
                >
                  {open === index ? "Close" : "Edit"}
                </button>
              )}
              <button
                type="button"
                className="btn btn-secondary"
                aria-label={`Remove ${name}`}
                onClick={() => remove(index)}
              >
                Remove
              </button>
            </div>
            {!rule.damaged && (half(rule.from) || half(rule.to)) && (
              <p className="muted">Pick at least one role or member on each side.</p>
            )}
            {open === index && !rule.damaged && (
              <>
                <RolesAndMembersField
                  label={WHO_MAY_PING}
                  guildId={guildId}
                  value={rule.from}
                  roles={roles}
                  max={PING_PICKS_MAX}
                  onChange={(v) => change(index, "from", v)}
                  includeEveryone
                />
                <RolesAndMembersField
                  label={WHO_MAY_BE_PINGED}
                  guildId={guildId}
                  value={rule.to}
                  roles={roles}
                  max={PING_PICKS_MAX}
                  onChange={(v) => change(index, "to", v)}
                />
              </>
            )}
          </div>
        );
      })}
      <button type="button" className="btn btn-secondary" disabled={value.length >= PING_RULES_MAX} onClick={add}>
        Add rule
      </button>
    </div>
  );
}
