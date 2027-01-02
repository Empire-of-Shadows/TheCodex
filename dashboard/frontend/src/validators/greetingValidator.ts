/**
 * Greeting schema validator - port of Features/NewMembers/greeting_schema.py
 */

import {
  validateAccentColor,
  validateComponentsList,
  validateMessageSize,
  validateStringSelect,
  charCount,
  has,
  isObject,
  payloadSize,
  shown,
  type ActionValidator,
  type ValidationResult,
} from "./componentValidator";
import { checkNoDangerousContent } from "./safeContent";
import { VALID_ACTIONS } from "../api/types";

const VALID_BUTTON_STYLES = new Set(["primary", "secondary", "success", "danger", "link"]);
const ACTIONS = new Set(Object.keys(VALID_ACTIONS));
const actionNames = [...ACTIONS].sort().join(", ");
// Mirrors _MAX_GREETING_BYTES and _ALLOWED_TOP_LEVEL in greeting_schema.py.
const MAX_GREETING_BYTES = 64 * 1024;
const ALLOWED_TOP_LEVEL = new Set(["accent_color", "components"]);

// Discord caps a custom_id and a select option value at 100 characters; a button id
// also keeps room for the number the bot adds to a repeat ("~2"). Mirrors
// _MAX_BUTTON_ID / _MAX_OPTION_VALUE in greeting_schema.py.
const MAX_BUTTON_ID = 97;
const MAX_OPTION_VALUE = 100;

/** The id or option value the bot gives this action (encode_custom_id in greeting_actions.py). */
function encodeAction(comp: Record<string, unknown>): string {
  const action = (comp.action as string) ?? "";
  return action === "house" ? `gr:house:${(comp.target as string) ?? ""}` : `gr:${action}`;
}

/** Only "house" has a target: the house's role id, digits only. Returns the problem, or "". */
function targetProblem(comp: Record<string, unknown>): string {
  if (comp.action !== "house") return "";
  if (typeof comp.target !== "string" || !comp.target) return 'target is required for the "house" action.';
  if (!/^\d+$/.test(comp.target)) return 'target for the "house" action must be a Discord ID (digits only).';
  return "";
}

export function validateGreetingSchema(data: unknown): ValidationResult {
  if (!isObject(data)) {
    return { valid: false, error: "Top-level value must be a JSON object." };
  }
  const d = data;

  const size = payloadSize(d);
  if (size > MAX_GREETING_BYTES) {
    return { valid: false, error: `Greeting payload is too large (${size} bytes; max ${MAX_GREETING_BYTES}).` };
  }
  const unknown = Object.keys(d).filter((k) => has(d, k) && !ALLOWED_TOP_LEVEL.has(k));
  if (unknown.length) {
    return { valid: false, error: `Unknown top-level field(s): ${unknown.sort().join(", ")}.` };
  }

  if (has(d, "accent_color")) {
    const r = validateAccentColor(d.accent_color);
    if (!r.valid) return r;
  }

  if (!has(d, "components")) {
    return { valid: false, error: 'Missing required field: "components".' };
  }

  const r = validateComponentsList(d.components, validateGreetingButton, validateGreetingSelect);
  if (!r.valid) return r;
  const fits = validateMessageSize(d.components as Record<string, unknown>[], "The greeting");
  if (!fits.valid) return fits;

  // Content-safety scan runs last so structural errors keep their specific messages.
  return checkNoDangerousContent(data);
}

const validateGreetingButton: ActionValidator = (comp, prefix) => {
  if (!isObject(comp)) return { valid: false, error: `${prefix} - must be an object.` };
  const style = comp.style as string;
  if (!VALID_BUTTON_STYLES.has(style)) {
    return {
      valid: false,
      error: `${prefix} - style "${shown(style)}" is invalid. Valid styles: ${[...VALID_BUTTON_STYLES].sort().join(", ")}.`,
    };
  }
  if (typeof comp.label !== "string" || !comp.label) {
    return { valid: false, error: `${prefix} - label must be a non-empty string.` };
  }
  if (charCount(comp.label) > 80) {
    return { valid: false, error: `${prefix} - label exceeds 80 characters.` };
  }
  if (style === "link") {
    if (typeof comp.url !== "string" || !(comp.url as string).startsWith("https://")) {
      return { valid: false, error: `${prefix} - url is required for link buttons and must start with https://.` };
    }
    if (has(comp, "action")) return { valid: false, error: `${prefix} - link buttons must not have "action".` };
    if (has(comp, "custom_id")) return { valid: false, error: `${prefix} - link buttons must not have "custom_id".` };
  } else {
    if (has(comp, "custom_id")) {
      return { valid: false, error: `${prefix} - has "custom_id" - use "action" instead. Valid actions: ${actionNames}.` };
    }
    const action = comp.action as string;
    if (typeof action !== "string" || !action) {
      return { valid: false, error: `${prefix} - action is required for non-link buttons.` };
    }
    if (!ACTIONS.has(action)) {
      return { valid: false, error: `${prefix} - action "${action}" is not a valid action. Valid actions: ${actionNames}.` };
    }
    const problem = targetProblem(comp);
    if (problem) return { valid: false, error: `${prefix} - ${problem}` };
    if (encodeAction(comp).length > MAX_BUTTON_ID) {
      return { valid: false, error: `${prefix} - encoded custom_id exceeds ${MAX_BUTTON_ID} characters.` };
    }
    if (has(comp, "url")) return { valid: false, error: `${prefix} - non-link buttons must not have "url".` };
  }
  return { valid: true, error: "" };
};

const validateGreetingSelect: ActionValidator = (comp, prefix) => {
  const optionValidator: ActionValidator = (opt, pfx) => {
    if (!isObject(opt)) return { valid: false, error: `${pfx} - must be an object.` };
    if (typeof opt.label !== "string" || !opt.label) return { valid: false, error: `${pfx} - label must be a non-empty string.` };
    if (charCount(opt.label) > 100) return { valid: false, error: `${pfx} - label exceeds 100 characters.` };
    const action = opt.action as string;
    if (typeof action !== "string" || !action) return { valid: false, error: `${pfx} - action is required.` };
    if (!ACTIONS.has(action)) {
      return { valid: false, error: `${pfx} - action "${action}" is not a valid action. Valid actions: ${actionNames}.` };
    }
    const problem = targetProblem(opt);
    if (problem) return { valid: false, error: `${pfx} - ${problem}` };
    if (encodeAction(opt).length > MAX_OPTION_VALUE) {
      return { valid: false, error: `${pfx} - encoded option value exceeds ${MAX_OPTION_VALUE} characters.` };
    }
    if (opt.description !== undefined && opt.description !== null) {
      if (typeof opt.description !== "string") return { valid: false, error: `${pfx} - description must be a string.` };
      if (charCount(opt.description) > 100) return { valid: false, error: `${pfx} - description exceeds 100 characters.` };
    }
    if (opt.emoji !== undefined && opt.emoji !== null && typeof opt.emoji !== "string") {
      return { valid: false, error: `${pfx} - emoji must be a string.` };
    }
    return { valid: true, error: "" };
  };
  // Same value greeting_renderer._build_select gives the option (encode_custom_id).
  return validateStringSelect(comp, prefix, optionValidator, encodeAction);
};
