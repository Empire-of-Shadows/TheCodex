/**
 * Client-side component validators - port of utils/component_validators.py
 *
 * Error messages use human-readable paths, in plain ASCII so they read the same
 * everywhere and match the Python original character for character:
 *   - "->" separates path segments: "Container #1 -> Text #2"
 *   - " - " separates the path from the error: "Button #1 - label must be a non-empty string."
 */

export interface ValidationResult {
  valid: boolean;
  error: string;
}

const OK: ValidationResult = { valid: true, error: "" };

const VALID_BUTTON_STYLES = new Set(["primary", "secondary", "success", "danger", "link"]);
const VALID_TOP_LEVEL_TYPES = new Set(["separator", "text", "section", "action_row", "container", "media_gallery"]);
const ACCENT_COLOR_RE = /^#[0-9A-Fa-f]{6}$/;

// What Discord takes in ONE Components v2 message; mirrors MAX_MESSAGE_COMPONENTS and
// MAX_MESSAGE_TEXT in component_validators.py.
export const MAX_MESSAGE_COMPONENTS = 40;
export const MAX_MESSAGE_TEXT = 4000;

// The most characters each placeholder can become; mirrors PLACEHOLDER_LENGTHS in
// component_validators.py.
export const PLACEHOLDER_LENGTHS: Record<string, number> = {
  "{member}": 23,
  "{member_name}": 32,
  "{member_count}": 8,
  "{guild_name}": 100,
  "{voice_active}": 3,
  "{random_greeting}": 93,
};

export type ActionValidator = (comp: Record<string, unknown>, prefix: string) => ValidationResult;

const TYPE_LABELS: Record<string, string> = {
  text: "Text",
  section: "Section",
  action_row: "Action Row",
  container: "Container",
  media_gallery: "Gallery",
  separator: "Separator",
};

// The checks below read a value as the bot reads the saved JSON. A key set to undefined is
// never sent, so it counts as absent.

/** A JSON object: an array is not one. */
export function isObject(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

/** The key is in the saved JSON, a null included (Python's `key in data`). */
export function has(obj: Record<string, unknown>, key: string): boolean {
  return obj[key] !== undefined;
}

/** A whole number that is sent as one: JSON writes 1e21 and up as a float. */
export function isInteger(value: unknown): value is number {
  return Number.isInteger(value) && Math.abs(value as number) < 1e21;
}

/** A value inside a message, written as the bot's messages write it. */
export function shown(value: unknown): string {
  if (value === undefined || value === null) return "None";
  if (typeof value === "boolean") return value ? "True" : "False";
  return typeof value === "object" ? JSON.stringify(value) : String(value);
}

/** The size the bot measures a payload at: Python's json.dumps, with ", " and ": " between
 *  items and every character outside printable ASCII written as \uXXXX. */
export function payloadSize(value: unknown): number {
  if (value === undefined || value === null) return 4;
  if (typeof value === "boolean") return value ? 4 : 5;
  if (typeof value === "string") {
    let size = 2;
    for (let i = 0; i < value.length; i++) {
      const code = value.charCodeAt(i);
      if (code === 34 || code === 92 || (code >= 8 && code <= 13 && code !== 11)) size += 2;
      else size += code >= 32 && code < 127 ? 1 : 6;
    }
    return size;
  }
  if (Array.isArray(value)) {
    return 2 + 2 * Math.max(0, value.length - 1) + value.reduce((sum: number, item) => sum + payloadSize(item), 0);
  }
  if (typeof value === "object") {
    const items = Object.entries(value).filter(([, item]) => item !== undefined);
    return 2 + 2 * Math.max(0, items.length - 1)
      + items.reduce((sum, [key, item]) => sum + payloadSize(key) + 2 + payloadSize(item), 0);
  }
  return String(value).length;
}

export function truncLabel(label: string, maxLen = 30): string {
  const chars = [...label];
  if (chars.length <= maxLen) return label;
  return chars.slice(0, maxLen - 3).join("") + "...";
}

const listed = (names: Set<string>) => [...names].sort().join(", ");

function componentLabel(comp: unknown, idx: number): string {
  if (!isObject(comp)) return `Component #${idx + 1}`;
  const compType = typeof comp.type === "string" ? comp.type : "";
  const typeName = Object.keys(TYPE_LABELS).includes(compType)
    ? TYPE_LABELS[compType]
    : compType.toLowerCase().replace(/[a-z]+/g, (word) => word[0].toUpperCase() + word.slice(1)) || "Component";
  return `${typeName} #${idx + 1}`;
}

function buttonLabel(btn: unknown, idx: number): string {
  if (isObject(btn)) {
    const label = btn.label;
    if (typeof label === "string" && label) return `Button "${truncLabel(label)}"`;
  }
  return `Button #${idx + 1}`;
}

function optionLabel(opt: unknown, idx: number): string {
  if (isObject(opt)) {
    const label = opt.label;
    if (typeof label === "string" && label) return `Option "${truncLabel(label)}"`;
  }
  return `Option #${idx + 1}`;
}

/** Characters as Python counts them (an emoji outside the basic plane is one). */
export function charCount(text: string): number {
  return [...text].length;
}

/**
 * Mirrors measure_components in component_validators.py: how much of a message an already
 * validated components list takes, as [components, characters of text]. The builder's live count
 * asks it about unfinished parts too, so a list that is missing counts as empty.
 */
export function measureComponents(
  components: Record<string, unknown>[],
  textLength: (text: string) => number = charCount
): [number, number] {
  let count = 0;
  let chars = 0;
  for (const comp of components) {
    count += 1;
    let inner: Record<string, unknown>[] = [];
    if (comp.type === "text") {
      chars += textLength((comp.content as string | undefined) ?? "");
    } else if (comp.type === "section") {
      count += 1; // the accessory
      inner = (comp.content as Record<string, unknown>[] | undefined) ?? [];
    } else if (comp.type === "action_row") {
      count += has(comp, "select") ? 1 : ((comp.buttons as unknown[] | undefined) ?? []).length;
    } else if (comp.type === "container") {
      inner = (comp.components as Record<string, unknown>[] | undefined) ?? [];
    }
    const [innerCount, innerChars] = measureComponents(inner, textLength);
    count += innerCount;
    chars += innerChars;
  }
  return [count, chars];
}

/** The most characters a text can have once its placeholders are filled in. */
export function filledLength(text: string, placeholders: Record<string, number> = PLACEHOLDER_LENGTHS): number {
  let length = charCount(text);
  for (const [token, longest] of Object.entries(placeholders)) {
    length += (text.split(token).length - 1) * Math.max(0, longest - token.length);
  }
  return length;
}

/** Mirrors validate_message_size in component_validators.py: refuses an already validated
 *  components list that Discord would not take as ONE message. */
export function validateMessageSize(
  components: Record<string, unknown>[],
  name: string,
  placeholders: Record<string, number> = PLACEHOLDER_LENGTHS
): ValidationResult {
  const [count, chars] = measureComponents(components, (text) => filledLength(text, placeholders));
  if (count > MAX_MESSAGE_COMPONENTS) {
    return {
      valid: false,
      error:
        `${name} - makes a message of ${count} components; max is ${MAX_MESSAGE_COMPONENTS}. ` +
        `Remove at least ${count - MAX_MESSAGE_COMPONENTS}: every block, text, button and ` +
        "dropdown counts as one.",
    };
  }
  if (chars > MAX_MESSAGE_TEXT) {
    return {
      valid: false,
      error:
        `${name} - makes a message of up to ${chars} characters with placeholders filled in; ` +
        `max is ${MAX_MESSAGE_TEXT}. Shorten its text.`,
    };
  }
  return OK;
}

export function validateAccentColor(value: unknown): ValidationResult {
  if (isInteger(value)) {
    if (value >= 0 && value <= 16777215) return OK;
    return { valid: false, error: `accent_color integer ${value} is out of range (0-16777215).` };
  }
  if (typeof value === "string") {
    if (ACCENT_COLOR_RE.test(value)) return OK;
    return { valid: false, error: `accent_color string "${value}" must be in #RRGGBB format.` };
  }
  return { valid: false, error: "accent_color must be a hex string (#RRGGBB) or an integer." };
}

export function validateText(comp: Record<string, unknown>, prefix: string): ValidationResult {
  const content = comp.content;
  if (typeof content !== "string" || !content) {
    return { valid: false, error: `${prefix} - content must be a non-empty string.` };
  }
  if (charCount(content) > 4000) {
    return { valid: false, error: `${prefix} - content exceeds 4000 characters.` };
  }
  return OK;
}

export function validateThumbnail(comp: Record<string, unknown>, prefix: string): ValidationResult {
  const media = comp.media;
  if (typeof media !== "string" || !media) {
    return { valid: false, error: `${prefix} - media must be a non-empty string.` };
  }
  if (media !== "member_avatar") {
    return {
      valid: false,
      error:
        `${prefix} - media must be "member_avatar". Thumbnails do not support external URLs - ` +
        `use a single-item media_gallery instead.`,
    };
  }
  return OK;
}

function validateButtonStructure(comp: Record<string, unknown>, prefix: string): ValidationResult {
  if (!isObject(comp)) return { valid: false, error: `${prefix} - must be an object.` };
  const style = comp.style as string;
  if (!VALID_BUTTON_STYLES.has(style)) {
    return { valid: false, error: `${prefix} - style "${shown(style)}" is invalid. Valid styles: ${listed(VALID_BUTTON_STYLES)}.` };
  }
  const label = comp.label;
  if (typeof label !== "string" || !label) {
    return { valid: false, error: `${prefix} - label must be a non-empty string.` };
  }
  if (charCount(label) > 80) {
    return { valid: false, error: `${prefix} - label exceeds 80 characters.` };
  }
  if (style === "link") {
    const url = comp.url;
    if (typeof url !== "string" || !url.startsWith("https://")) {
      return { valid: false, error: `${prefix} - url is required for link buttons and must start with https://.` };
    }
  }
  return OK;
}

function validateSelectOptionStructure(opt: unknown, prefix: string): ValidationResult {
  if (!isObject(opt)) {
    return { valid: false, error: `${prefix} - must be an object.` };
  }
  const o = opt;
  const label = o.label;
  if (typeof label !== "string" || !label) {
    return { valid: false, error: `${prefix} - label must be a non-empty string.` };
  }
  if (charCount(label) > 100) {
    return { valid: false, error: `${prefix} - label exceeds 100 characters.` };
  }
  if (o.description !== undefined && o.description !== null) {
    if (typeof o.description !== "string") return { valid: false, error: `${prefix} - description must be a string.` };
    if (charCount(o.description) > 100) return { valid: false, error: `${prefix} - description exceeds 100 characters.` };
  }
  if (o.emoji !== undefined && o.emoji !== null && typeof o.emoji !== "string") {
    return { valid: false, error: `${prefix} - emoji must be a string.` };
  }
  return OK;
}

/**
 * Mirrors validate_string_select in component_validators.py. `optionValue` returns the
 * value the bot's renderer gives an option; when passed, two options that would render
 * the same value are refused, because Discord rejects the whole message for it.
 */
export function validateStringSelect(
  comp: unknown,
  prefix: string,
  optionValidator?: ActionValidator,
  optionValue?: (opt: Record<string, unknown>) => string
): ValidationResult {
  if (!isObject(comp)) {
    return { valid: false, error: `${prefix} - must be an object.` };
  }
  const c = comp;
  if (c.placeholder !== undefined && c.placeholder !== null) {
    if (typeof c.placeholder !== "string") return { valid: false, error: `${prefix} - placeholder must be a string.` };
    if (charCount(c.placeholder) > 150) return { valid: false, error: `${prefix} - placeholder exceeds 150 characters.` };
  }
  const options = c.options;
  if (!Array.isArray(options) || options.length === 0) {
    return { valid: false, error: `${prefix} - options must be a non-empty array.` };
  }
  if (options.length > 25) {
    return { valid: false, error: `${prefix} - options has ${options.length} items; max is 25.` };
  }
  for (let i = 0; i < options.length; i++) {
    const optPfx = `${prefix} -> ${optionLabel(options[i], i)}`;
    const r = optionValidator
      ? optionValidator(options[i] as Record<string, unknown>, optPfx)
      : validateSelectOptionStructure(options[i], optPfx);
    if (!r.valid) return r;
  }
  if (optionValue) {
    const firstIndex = new Map<string, number>();
    for (let i = 0; i < options.length; i++) {
      const value = optionValue(options[i] as Record<string, unknown>);
      const j = firstIndex.get(value);
      if (j !== undefined) {
        return {
          valid: false,
          error:
            `${prefix} -> ${optionLabel(options[i], i)} - does the same thing as ` +
            `${optionLabel(options[j], j)}. Each option in a dropdown must do something different.`,
        };
      }
      firstIndex.set(value, i);
    }
  }
  for (const field of ["min_values", "max_values"] as const) {
    const val = c[field];
    if (val !== undefined && val !== null) {
      if (!isInteger(val) || val < 1 || val > 25) {
        return { valid: false, error: `${prefix} - ${field} must be an integer between 1 and 25.` };
      }
    }
  }
  // Discord refuses a dropdown that asks for more picks than it has options, or a
  // minimum above its maximum. An unset max is 1, which is what the renderers send.
  const maxV = c.max_values as number | undefined | null;
  if (maxV !== undefined && maxV !== null && maxV > options.length) {
    return { valid: false, error: `${prefix} - max_values (${maxV}) is more than the number of options (${options.length}).` };
  }
  const minV = c.min_values as number | undefined | null;
  const effectiveMax = maxV !== undefined && maxV !== null ? maxV : 1;
  if (minV !== undefined && minV !== null && minV > effectiveMax) {
    return { valid: false, error: `${prefix} - min_values (${minV}) is more than max_values (${effectiveMax}).` };
  }
  return OK;
}

export function validateSection(
  comp: Record<string, unknown>,
  prefix: string,
  actionValidator?: ActionValidator
): ValidationResult {
  const content = comp.content;
  if (!Array.isArray(content) || content.length === 0) {
    return { valid: false, error: `${prefix} - content must be a non-empty array.` };
  }
  if (content.length > 3) {
    return { valid: false, error: `${prefix} - content has ${content.length} items; max is 3.` };
  }
  for (let i = 0; i < content.length; i++) {
    const item = content[i] as unknown;
    const itemPrefix = `${prefix} -> Text #${i + 1}`;
    if (!isObject(item) || item.type !== "text") {
      return { valid: false, error: `${itemPrefix} - must be a text component ({"type": "text", ...}).` };
    }
    const r = validateText(item, itemPrefix);
    if (!r.valid) return r;
  }
  const accessory = comp.accessory;
  if (accessory === undefined || accessory === null) {
    return { valid: false, error: `${prefix} - accessory is required.` };
  }
  if (!isObject(accessory)) {
    return { valid: false, error: `${prefix} -> Accessory - must be an object.` };
  }
  const acc = accessory;
  const accPrefix = `${prefix} -> Accessory`;
  if (acc.type === "thumbnail") return validateThumbnail(acc, accPrefix);
  if (acc.type === "button") {
    return actionValidator
      ? actionValidator(acc, accPrefix)
      : validateButtonStructure(acc, accPrefix);
  }
  return { valid: false, error: `${accPrefix} - type "${shown(acc.type)}" is invalid; must be "thumbnail" or "button".` };
}

export function validateActionRow(
  comp: Record<string, unknown>,
  prefix: string,
  actionValidator?: ActionValidator,
  selectValidator?: ActionValidator
): ValidationResult {
  const hasButtons = has(comp, "buttons");
  const hasSelect = has(comp, "select");
  if (hasButtons && hasSelect) {
    return {
      valid: false,
      error: `${prefix} - cannot have both "buttons" and "select"; they are mutually exclusive.`,
    };
  }
  if (!hasButtons && !hasSelect) {
    return { valid: false, error: `${prefix} - must have either "buttons" or "select".` };
  }
  if (hasSelect) {
    const selectPrefix = `${prefix} -> Select menu`;
    return selectValidator
      ? selectValidator(comp.select as Record<string, unknown>, selectPrefix)
      : validateStringSelect(comp.select, selectPrefix);
  }
  const buttons = comp.buttons;
  if (!Array.isArray(buttons) || buttons.length === 0) {
    return { valid: false, error: `${prefix} - buttons must be a non-empty array.` };
  }
  if (buttons.length > 5) {
    return { valid: false, error: `${prefix} - buttons has ${buttons.length} items; max is 5.` };
  }
  for (let i = 0; i < buttons.length; i++) {
    const btnPfx = `${prefix} -> ${buttonLabel(buttons[i], i)}`;
    const r = actionValidator
      ? actionValidator(buttons[i] as Record<string, unknown>, btnPfx)
      : validateButtonStructure(buttons[i] as Record<string, unknown>, btnPfx);
    if (!r.valid) return r;
  }
  return OK;
}

export function validateMediaGallery(comp: Record<string, unknown>, prefix: string): ValidationResult {
  const items = comp.items;
  if (!Array.isArray(items) || items.length === 0) {
    return { valid: false, error: `${prefix} - items must be a non-empty array.` };
  }
  if (items.length > 10) {
    return { valid: false, error: `${prefix} - items has ${items.length} items; max is 10.` };
  }
  for (let i = 0; i < items.length; i++) {
    const item = items[i] as unknown;
    const itemPrefix = `${prefix} -> Image #${i + 1}`;
    if (!isObject(item)) {
      return { valid: false, error: `${itemPrefix} - must be an object.` };
    }
    if (typeof item.media !== "string" || !(item.media as string).startsWith("https://")) {
      return { valid: false, error: `${itemPrefix} - media must be an https:// URL.` };
    }
    if (item.description !== undefined && item.description !== null) {
      if (typeof item.description !== "string") return { valid: false, error: `${itemPrefix} - description must be a string.` };
      if (charCount(item.description) > 256) return { valid: false, error: `${itemPrefix} - description exceeds 256 characters.` };
    }
    if (has(item, "spoiler") && typeof item.spoiler !== "boolean") {
      return { valid: false, error: `${itemPrefix} - spoiler must be a boolean.` };
    }
  }
  return OK;
}

export function validateContainer(
  comp: Record<string, unknown>,
  prefix: string,
  actionValidator?: ActionValidator,
  selectValidator?: ActionValidator
): ValidationResult {
  if (has(comp, "accent_color")) {
    const r = validateAccentColor(comp.accent_color);
    if (!r.valid) return { valid: false, error: `${prefix} - ${r.error}` };
  }
  if (has(comp, "spoiler") && typeof comp.spoiler !== "boolean") {
    return { valid: false, error: `${prefix} - spoiler must be a boolean.` };
  }
  const components = comp.components;
  if (!Array.isArray(components) || components.length === 0) {
    return { valid: false, error: `${prefix} - components must be a non-empty array.` };
  }
  if (components.length > 10) {
    return { valid: false, error: `${prefix} - components has ${components.length} items; max is 10.` };
  }
  const allowed = new Set(["separator", "text", "section", "action_row", "media_gallery"]);
  for (let i = 0; i < components.length; i++) {
    const child = components[i] as unknown;
    const childPrefix = `${prefix} -> ${componentLabel(child, i)}`;
    if (!isObject(child)) {
      return { valid: false, error: `${childPrefix} - must be an object.` };
    }
    if (!allowed.has(child.type as string)) {
      return {
        valid: false,
        error: `${childPrefix} - type "${shown(child.type)}" is invalid inside a container. Allowed: ${listed(allowed)}.`,
      };
    }
    if (child.type === "separator") continue;
    const r = validateChildComponent(child, child.type as string, childPrefix, actionValidator, selectValidator);
    if (!r.valid) return r;
  }
  return OK;
}

function validateChildComponent(
  comp: Record<string, unknown>,
  compType: string,
  prefix: string,
  actionValidator?: ActionValidator,
  selectValidator?: ActionValidator
): ValidationResult {
  switch (compType) {
    case "text": return validateText(comp, prefix);
    case "section": return validateSection(comp, prefix, actionValidator);
    case "action_row": return validateActionRow(comp, prefix, actionValidator, selectValidator);
    case "container": return validateContainer(comp, prefix, actionValidator, selectValidator);
    case "media_gallery": return validateMediaGallery(comp, prefix);
    default: return OK;
  }
}

export function validateTopLevelComponent(
  comp: unknown,
  idx: number,
  actionValidator?: ActionValidator,
  selectValidator?: ActionValidator
): ValidationResult {
  const prefix = componentLabel(comp, idx);
  if (!isObject(comp)) {
    return { valid: false, error: `${prefix} - must be an object.` };
  }
  const c = comp;
  if (!VALID_TOP_LEVEL_TYPES.has(c.type as string)) {
    return {
      valid: false,
      error: `${prefix} - type "${shown(c.type)}" is invalid. Top-level types: ${listed(VALID_TOP_LEVEL_TYPES)}.`,
    };
  }
  if (c.type === "separator") return OK;
  return validateChildComponent(c, c.type as string, prefix, actionValidator, selectValidator);
}

export function validateComponentsList(
  components: unknown,
  actionValidator?: ActionValidator,
  selectValidator?: ActionValidator,
  maxItems = 10
): ValidationResult {
  if (!Array.isArray(components) || components.length === 0) {
    return { valid: false, error: "components must be a non-empty array." };
  }
  if (components.length > maxItems) {
    return { valid: false, error: `components has ${components.length} items; max is ${maxItems}.` };
  }
  for (let i = 0; i < components.length; i++) {
    const r = validateTopLevelComponent(components[i], i, actionValidator, selectValidator);
    if (!r.valid) return r;
  }
  return OK;
}
