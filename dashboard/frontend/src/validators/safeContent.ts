/**
 * Content-safety scan - shared guard against payloads that pass the structural
 * schema but are "not what we intend to be uploaded".
 *
 * Mirror of utils/safe_content.py (keep the two in sync). Applied to every guide
 * and greeting payload AFTER structural validation, on both the import path and the
 * builder's save path.
 *
 * Rejects:
 *   - Prototype-pollution keys anywhere in the object tree (__proto__/constructor/prototype).
 *   - Unsafe HTML / script markup in any string (<script>, <img onerror=…>, <svg onload=…>, …).
 *     The tag list deliberately omits short names that collide with Discord mention
 *     syntax (<@id>, <#id>, <:emoji:>, <a:emoji:>, </cmd:id>, <t:ts>), and allows
 *     ordinary markdown / mentions / non-Latin scripts.
 *   - Invisible / bidirectional control characters used for spoofing (Trojan Source).
 *   - What the database cannot store, so the save would fail: half of an emoji (a lone
 *     surrogate), a whole number over 64 bits, a property name with a null character.
 */

import type { ValidationResult } from "./componentValidator";

const OK: ValidationResult = { valid: true, error: "" };

const DANGEROUS_KEYS = new Set(["__proto__", "constructor", "prototype"]);

// Invisible / bidi control chars. Deliberately EXCLUDES U+200C/U+200D (ZWNJ/ZWJ) -
// those are required by emoji sequences and scripts like Persian and Indic.
// U+00AD soft hyphen, U+200B ZWSP, U+200E/F LRM/RLM, U+202A-E bidi embeds/overrides,
// U+2060 word joiner, U+2066-9 bidi isolates, U+FEFF ZWNBSP/BOM.
const INVISIBLE_CTRL = /[\u00AD\u200B\u200E\u200F\u202A-\u202E\u2060\u2066-\u2069\uFEFF]/;

// The regexes below are Python's own (utils/safe_content.py), whose \s, \b and ignore-case
// know more characters than JavaScript's: S is Python's \s, END its \b after a letter, and
// asPythonMatches folds the letters Python's ignore-case takes for an ASCII one
// (and swaps the one accent mark, U+0345, that JavaScript's takes for a letter).
export const PYTHON_SPACE =
  "\\t-\\r\\x1c-\\x20\\x85\\xa0\\u1680\\u2000-\\u200a\\u2028\\u2029\\u202f\\u205f\\u3000";
const S = `[${PYTHON_SPACE}]*`;
const END = "(?![\\p{L}\\p{N}_])";

function asPythonMatches(value: string): string {
  return value.replace(/[\u0130\u0131]/g, "i").replace(/\u017f/g, "s").replace(/\u212a/g, "k")
    .replace(/\u0345/g, "\u0301");
}

// Unsafe HTML tags (opening or closing). Multi-character, non-colliding names only.
const UNSAFE_HTML_TAG = new RegExp(
  `<${S}/?${S}(?:script|style|iframe|object|embed|svg|img|link|meta|base|video|audio|source|math|` +
    `template|xml|noscript|frame|frameset|applet)${END}`,
  "iu",
);
// Inline event handlers: onerror=, onload=, onclick=, onmouseover=, …
const EVENT_HANDLER = new RegExp(`(?:^|[${PYTHON_SPACE}/;])on[a-z]{3,}${S}=`, "iu");
// Dangerous URL schemes.
const DANGEROUS_SCHEME = new RegExp(`(?:javascript|vbscript)${S}:|data${S}:${S}text/html`, "iu");

// Half of a two-part character (with the u flag a whole pair does not match).
const LONE_SURROGATE = /[\ud800-\udfff]/u;

/** Check a single string value for unsafe markup / control characters. */
export function checkSafeString(value: string, path: string): ValidationResult {
  if (LONE_SURROGATE.test(value)) {
    return { valid: false, error: `${path} contains a broken character (half of an emoji).` };
  }
  if (INVISIBLE_CTRL.test(value)) {
    return { valid: false, error: `${path} contains a disallowed invisible or bidirectional control character.` };
  }
  const text = asPythonMatches(value);
  if (UNSAFE_HTML_TAG.test(text) || EVENT_HANDLER.test(text) || DANGEROUS_SCHEME.test(text)) {
    return { valid: false, error: `${path} contains disallowed HTML or script markup.` };
  }
  return OK;
}

/**
 * Recursively scan a parsed JSON value. Returns the first violation found, or OK.
 * `path` builds a human-readable location (e.g. `pages[0].content.components[1].content`).
 */
export function checkNoDangerousContent(value: unknown, path = "value"): ValidationResult {
  if (typeof value === "string") {
    return checkSafeString(value, path);
  }
  // From 1e21 on JSON writes a whole number as a float, which can be stored. -(2 ** 63) itself
  // is written rounded, as -9223372036854776000, which no longer fits.
  if (Number.isInteger(value) && ((value as number) <= -(2 ** 63) || (value as number) >= 2 ** 63)
      && Math.abs(value as number) < 1e21) {
    return { valid: false, error: `${path} contains a number that is too large.` };
  }
  if (Array.isArray(value)) {
    for (let i = 0; i < value.length; i++) {
      const r = checkNoDangerousContent(value[i], `${path}[${i}]`);
      if (!r.valid) return r;
    }
    return OK;
  }
  if (value !== null && typeof value === "object") {
    for (const key of Object.keys(value as Record<string, unknown>)) {
      if (DANGEROUS_KEYS.has(key)) {
        return { valid: false, error: `${path} contains a disallowed property name "${key}".` };
      }
      if (key.includes("\0") || LONE_SURROGATE.test(key)) {
        return { valid: false, error: `${path} contains a property name with a broken character.` };
      }
      const childPath = path === "value" ? key : `${path}.${key}`;
      const r = checkNoDangerousContent((value as Record<string, unknown>)[key], childPath);
      if (!r.valid) return r;
    }
  }
  return OK;
}
