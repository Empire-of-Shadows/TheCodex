/**
 * Guide schema validator - port of Features/Guide/guide_schema.py
 *
 * Error messages use human-readable paths:
 *   Page "Getting Started" -> Action Row #1 -> Button "Click Here" - target is required for navigate buttons.
 */

import {
  validateAccentColor,
  validateComponentsList,
  validateStringSelect,
  truncLabel,
  charCount,
  filledLength,
  has,
  isInteger,
  isObject,
  measureComponents,
  payloadSize,
  shown,
  MAX_MESSAGE_COMPONENTS,
  MAX_MESSAGE_TEXT,
  type ActionValidator,
  type ValidationResult,
} from "./componentValidator";
import { checkNoDangerousContent, PYTHON_SPACE } from "./safeContent";

const OK: ValidationResult = { valid: true, error: "" };
const MAX_LABEL = 100;
const MAX_DESCRIPTION = 100;
/** Levels of pages, the top level included (_MAX_DEPTH in guide_schema.py). The page tree's
 *  + button, drag and duplicate stop at the same level. */
export const MAX_PAGE_DEPTH = 5;
// What one dropdown lists, and so Home plus that many top-level pages (_MAX_TOP_PAGES).
const MAX_MENU_PAGES = 25;
const MAX_TOP_PAGES = 1 + MAX_MENU_PAGES;
// The largest order either way (_MAX_ORDER in guide_schema.py).
const MAX_ORDER = Number.MAX_SAFE_INTEGER;
// The most the whole guide takes, and what it holds (_MAX_GUIDE_BYTES, _ALLOWED_TOP_LEVEL).
const MAX_GUIDE_BYTES = 256 * 1024;
const ALLOWED_TOP_LEVEL = new Set(["accent_color", "pages"]);
const VALID_BUTTON_STYLES = new Set(["primary", "secondary", "success", "danger", "link"]);
// The ones with no target; one stored beside them is ignored (NO_TARGET_ACTIONS in guide_actions.py).
const NO_TARGET_ACTIONS = new Set(["gamertags"]);
const VALID_GUIDE_ACTIONS = new Set(["navigate", "channel", "role", "house", ...NO_TARGET_ACTIONS]);
const guideActionNames = [...VALID_GUIDE_ACTIONS].sort().join(", ");

// Discord caps a custom_id and a select option value at 100 characters. A button
// id also keeps room for the number the bot adds to a repeat ("~2"); mirrors
// _MAX_BUTTON_ID / _MAX_OPTION_VALUE in guide_schema.py.
const DUPLICATE_ID_ROOM = 3;
const MAX_BUTTON_ID = 100 - DUPLICATE_ID_ROOM;
const MAX_OPTION_VALUE = 100;
const BUTTON_PREFIXES: Record<string, string> = {
  navigate: "g:nav:", channel: "g:channel:", role: "g:role:", house: "g:house:",
};

/** A channel, role or house target is a Discord id, digits only (_validate_id_target in
 *  guide_schema.py). A navigate target is a page id, checked against the pages. */
function validateIdTarget(action: unknown, target: string, prefix: string): ValidationResult {
  if (action !== "navigate" && !/^\d+$/.test(target)) {
    return { valid: false, error: `${prefix} - target for the "${action}" action must be a Discord ID (digits only).` };
  }
  return OK;
}

function pageLabel(page: unknown, idx: number): string {
  if (isObject(page)) {
    const label = page.label;
    if (typeof label === "string" && label) return `Page "${truncLabel(label)}"`;
  }
  return `Page #${idx + 1}`;
}

/** The id a page without one gets (slugify in guide_schema.py). */
function slugify(label: string): string {
  const slug = label
    .toLowerCase()
    .replace(new RegExp(`[^a-z0-9${PYTHON_SPACE}-]`, "g"), "")
    .replace(new RegExp(`[${PYTHON_SPACE}-]+`, "g"), "-")
    .replace(/^-|-$/g, "");
  return slug || "page";
}

/** The pages with the ids and orders the save adds (_auto_id_pages in guide_schema.py): one
 *  number for every repeated name in the guide, and anything that is no page left alone. */
function asSaved(pages: unknown[], seenIds = new Set<string>(), counter = { n: 0 }): unknown[] {
  return pages.map((page, i) => {
    if (!isObject(page)) return page;
    const saved = { ...page };
    if (!has(page, "id")) {
      const base = slugify(typeof page.label === "string" ? page.label : "page");
      let slug = base;
      while (seenIds.has(slug)) slug = `${base}-${++counter.n}`;
      saved.id = slug;
    }
    if (typeof saved.id === "string") seenIds.add(saved.id);
    if (!has(page, "order")) saved.order = i + 1;
    if (Array.isArray(page.children)) saved.children = asSaved(page.children, seenIds, counter);
    return saved;
  });
}

export function validateGuideSchema(data: unknown): ValidationResult {
  if (!isObject(data)) {
    return { valid: false, error: "Top-level value must be a JSON object." };
  }
  const d = Array.isArray(data.pages) ? { ...data, pages: asSaved(data.pages) } : data;

  const size = payloadSize(d);
  if (size > MAX_GUIDE_BYTES) {
    return { valid: false, error: `Guide payload is too large (${size} bytes; max ${MAX_GUIDE_BYTES}).` };
  }
  const unknown = Object.keys(d).filter((k) => has(d, k) && !ALLOWED_TOP_LEVEL.has(k));
  if (unknown.length) {
    return { valid: false, error: `Unknown top-level field(s): ${unknown.sort().join(", ")}.` };
  }

  if (has(d, "accent_color")) {
    const r = validateAccentColor(d.accent_color);
    if (!r.valid) return r;
  }

  if (!has(d, "pages")) {
    return { valid: false, error: 'Missing required field: "pages".' };
  }
  const pages = d.pages;
  if (!Array.isArray(pages) || pages.length === 0) {
    return { valid: false, error: '"pages" must be a non-empty array.' };
  }
  if (pages.length > MAX_TOP_PAGES) {
    return {
      valid: false,
      error:
        `"pages" has ${pages.length} top-level pages; max is ${MAX_TOP_PAGES} (the Home page and ` +
        `the ${MAX_MENU_PAGES} its dropdown lists). Move some inside another page.`,
    };
  }

  const allIds = new Set<string>();
  const navigateTargets: string[] = [];

  const r = validatePages(pages, "", allIds, navigateTargets, 0);
  if (!r.valid) return r;

  for (const target of navigateTargets) {
    if (!allIds.has(target)) {
      return { valid: false, error: `Navigate action targets page "${target}" which does not exist.` };
    }
  }

  // Every page, with the navigation the bot adds, must fit in one Discord message.
  const home = homeIndex(pages);
  for (let i = 0; i < pages.length; i++) {
    const size = validatePageSize(pages[i], i, "", ["Guide"], i === home, pages.length > 1);
    if (!size.valid) return size;
  }

  // Content-safety scan runs last so structural errors keep their specific messages.
  const safe = checkNoDangerousContent(d);
  if (!safe.valid) return safe;

  return OK;
}

/** Which top-level page is Home (_home_index in guide_schema.py). */
function homeIndex(pages: Record<string, unknown>[]): number {
  const orders = pages.map((p, i) => (p.order === undefined ? i + 1 : ((p.order as number | null) ?? 999)));
  return orders.indexOf(Math.min(...orders));
}

/** What the bot sends for a page, navigation included (_measure_page in guide_schema.py). */
function measurePage(
  page: Record<string, unknown>,
  trail: string[],
  isRoot: boolean,
  hasSections: boolean
): [number, number] {
  const content = page.content as Record<string, unknown> | null | undefined;
  let count: number;
  let chars: number;
  if (content && has(content, "components")) {
    [count, chars] = measureComponents(content.components as Record<string, unknown>[], filledLength);
  } else {
    count = 1;
    chars = charCount(`## ${page.label}` + (page.description ? `\n${page.description}` : ""));
  }
  if ((page.children as unknown[] | null | undefined)?.length) count += 2;
  if (isRoot && hasSections) count += 2;
  count += 1; // the breadcrumb
  chars += charCount("-# " + trail.join(" › "));
  count += isRoot ? 2 : 4;
  return [count, chars];
}

/** How many components the message of page ``pageId`` holds, the navigation included; 0 when
 *  there is no such page. The builder's live count, by the rule a save is judged by. */
export function countPageComponents(pages: unknown[], pageId: string | null): number {
  const list = pages as Record<string, unknown>[];
  const find = (from: Record<string, unknown>[]): Record<string, unknown> | undefined => {
    for (const page of from) {
      const found = page.id === pageId ? page : find((page.children as Record<string, unknown>[] | undefined) ?? []);
      if (found) return found;
    }
    return undefined;
  };
  const page = find(list);
  return page ? measurePage(page, [], page === list[homeIndex(list)], list.length > 1)[0] : 0;
}

function validatePageSize(
  page: Record<string, unknown>,
  idx: number,
  parentPrefix: string,
  parentTrail: string[],
  isRoot: boolean,
  hasSections: boolean
): ValidationResult {
  const pageName = pageLabel(page, idx);
  const prefix = parentPrefix ? `${parentPrefix} -> ${pageName}` : pageName;
  const trail = [...parentTrail, page.label as string];
  const [count, chars] = measurePage(page, trail, isRoot, hasSections);
  if (count > MAX_MESSAGE_COMPONENTS) {
    return {
      valid: false,
      error:
        `${prefix} - makes a message of ${count} components with the guide's navigation; max is ` +
        `${MAX_MESSAGE_COMPONENTS}. Move some of it to another page.`,
    };
  }
  if (chars > MAX_MESSAGE_TEXT) {
    return {
      valid: false,
      error:
        `${prefix} - makes a message of up to ${chars} characters with the breadcrumb trail and ` +
        `placeholders filled in; max is ${MAX_MESSAGE_TEXT}. Move some of its text to another page.`,
    };
  }
  const children = (page.children as Record<string, unknown>[] | null | undefined) ?? [];
  for (let i = 0; i < children.length; i++) {
    const r = validatePageSize(children[i], i, prefix, trail, false, false);
    if (!r.valid) return r;
  }
  return OK;
}

function validatePages(
  pages: unknown[],
  prefix: string,
  allIds: Set<string>,
  navigateTargets: string[],
  depth: number
): ValidationResult {
  if (pages.length && depth >= MAX_PAGE_DEPTH) {
    const ctx = prefix || "Pages";
    return { valid: false, error: `${ctx} - page nesting exceeds maximum depth of ${MAX_PAGE_DEPTH}.` };
  }
  for (let i = 0; i < pages.length; i++) {
    const pageName = pageLabel(pages[i], i);
    const pagePrefix = prefix ? `${prefix} -> ${pageName}` : pageName;
    const r = validatePage(pages[i], pagePrefix, allIds, navigateTargets, depth);
    if (!r.valid) return r;
  }
  return OK;
}

function validatePage(
  page: unknown,
  prefix: string,
  allIds: Set<string>,
  navigateTargets: string[],
  depth: number
): ValidationResult {
  if (!isObject(page)) {
    return { valid: false, error: `${prefix} - must be an object.` };
  }
  const p = page;

  // label
  if (typeof p.label !== "string" || !p.label) {
    return { valid: false, error: `${prefix} - label must be a non-empty string.` };
  }
  if (charCount(p.label) > MAX_LABEL) {
    return { valid: false, error: `${prefix} - label exceeds ${MAX_LABEL} characters.` };
  }

  // id
  if (p.id !== undefined && p.id !== null) {
    if (typeof p.id !== "string" || !p.id) {
      return { valid: false, error: `${prefix} - id must be a non-empty string.` };
    }
    if (charCount(p.id) > 100) {
      return { valid: false, error: `${prefix} - id exceeds 100 characters.` };
    }
    if (allIds.has(p.id)) {
      return { valid: false, error: `${prefix} - id "${p.id}" is duplicated. Page IDs must be unique.` };
    }
    allIds.add(p.id);
  } else {
    // Only a null gets here (asSaved names a page with no id).
    const base = slugify(p.label);
    let generated = base;
    for (let n = 1; allIds.has(generated); n++) generated = `${base}-${n}`;
    allIds.add(generated);
  }

  // description
  if (p.description !== undefined && p.description !== null) {
    if (typeof p.description !== "string") {
      return { valid: false, error: `${prefix} - description must be a string.` };
    }
    if (charCount(p.description) > MAX_DESCRIPTION) {
      return { valid: false, error: `${prefix} - description exceeds ${MAX_DESCRIPTION} characters.` };
    }
  }

  // icon
  if (p.icon !== undefined && p.icon !== null && typeof p.icon !== "string") {
    return { valid: false, error: `${prefix} - icon must be a string.` };
  }

  // order
  if (p.order !== undefined && p.order !== null) {
    if (!isInteger(p.order)) {
      return { valid: false, error: `${prefix} - order must be an integer.` };
    }
    if (Math.abs(p.order) > MAX_ORDER) {
      return { valid: false, error: `${prefix} - order must be between -${MAX_ORDER} and ${MAX_ORDER}.` };
    }
  }

  // content
  if (p.content !== undefined && p.content !== null) {
    if (!isObject(p.content)) {
      return { valid: false, error: `${prefix} - content must be an object.` };
    }
    const content = p.content;
    if (has(content, "components")) {
      const actionVal: ActionValidator = (comp, pfx) => validateGuideButton(comp, pfx, navigateTargets);
      const selectVal: ActionValidator = (comp, pfx) => validateGuideSelect(comp, pfx, navigateTargets);
      const r = validateComponentsList(content.components, actionVal, selectVal);
      if (!r.valid) return { valid: false, error: `${prefix} -> ${r.error}` };
    }
  }

  // children
  if (p.children !== undefined && p.children !== null) {
    if (!Array.isArray(p.children)) {
      return { valid: false, error: `${prefix} - children must be an array.` };
    }
    if (p.children.length > MAX_MENU_PAGES) {
      return { valid: false, error: `${prefix} - children has ${p.children.length} items; max is ${MAX_MENU_PAGES}.` };
    }
    const r = validatePages(p.children, prefix, allIds, navigateTargets, depth + 1);
    if (!r.valid) return r;
  }

  // Must have content or children (a null is neither, as in guide_schema.py)
  if ((p.content ?? null) === null && (p.children ?? null) === null) {
    return { valid: false, error: `${prefix} - must have "content", "children", or both.` };
  }

  return OK;
}

function validateGuideButton(
  comp: Record<string, unknown>,
  prefix: string,
  navigateTargets: string[]
): ValidationResult {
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
  } else {
    if (typeof comp.action !== "string" || !comp.action) {
      return { valid: false, error: `${prefix} - action is required for non-link buttons.` };
    }
    if (!VALID_GUIDE_ACTIONS.has(comp.action as string)) {
      return { valid: false, error: `${prefix} - action "${comp.action}" is not valid. Guide buttons support: ${guideActionNames}.` };
    }
    if (NO_TARGET_ACTIONS.has(comp.action)) return OK;
    if (typeof comp.target !== "string" || !comp.target) {
      return { valid: false, error: `${prefix} - target is required for ${comp.action} buttons.` };
    }
    const idTarget = validateIdTarget(comp.action, comp.target as string, prefix);
    if (!idTarget.valid) return idTarget;
    const encoded = BUTTON_PREFIXES[comp.action as string] + (comp.target as string);
    if (charCount(encoded) > MAX_BUTTON_ID) {
      return {
        valid: false,
        error:
          `${prefix} - target "${truncLabel(comp.target as string)}" is too long: it makes a button id of ` +
          `${charCount(encoded)} characters; max is ${MAX_BUTTON_ID}. Use a shorter page id.`,
      };
    }
    if (comp.action === "navigate") {
      navigateTargets.push(comp.target as string);
    }
  }
  return OK;
}

function validateGuideSelect(
  comp: Record<string, unknown>,
  prefix: string,
  navigateTargets: string[]
): ValidationResult {
  const optionValidator: ActionValidator = (opt, pfx) => {
    if (!isObject(opt)) return { valid: false, error: `${pfx} - must be an object.` };
    if (typeof opt.label !== "string" || !opt.label) return { valid: false, error: `${pfx} - label must be a non-empty string.` };
    if (charCount(opt.label) > 100) return { valid: false, error: `${pfx} - label exceeds 100 characters.` };
    if (typeof opt.action !== "string" || !opt.action || !VALID_GUIDE_ACTIONS.has(opt.action as string)) {
      return { valid: false, error: `${pfx} - action "${shown(opt.action)}" is not valid. Guide select options support: ${guideActionNames}.` };
    }
    if (!NO_TARGET_ACTIONS.has(opt.action)) {
      if (typeof opt.target !== "string" || !opt.target) return { valid: false, error: `${pfx} - target is required for ${opt.action} options.` };
      const idTarget = validateIdTarget(opt.action, opt.target as string, pfx);
      if (!idTarget.valid) return idTarget;
      const value = `${opt.action}:${opt.target}`;
      if (charCount(value) > MAX_OPTION_VALUE) {
        return {
          valid: false,
          error:
            `${pfx} - target "${truncLabel(opt.target as string)}" is too long: it makes an option value of ` +
            `${charCount(value)} characters; max is ${MAX_OPTION_VALUE}. Use a shorter page id.`,
        };
      }
    }
    if (opt.action === "navigate") {
      navigateTargets.push(opt.target as string);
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
  // Same value guide_renderer._build_guide_select gives the option (encode_select_value).
  const optionValue = (opt: Record<string, unknown>) =>
    NO_TARGET_ACTIONS.has(opt.action as string)
      ? `${opt.action}:`
      : `${(opt.action as string) ?? "navigate"}:${(opt.target as string) ?? ""}`;
  return validateStringSelect(comp, prefix, optionValidator, optionValue);
}
