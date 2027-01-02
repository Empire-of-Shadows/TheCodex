import { useCallback, useEffect, useMemo, useRef, useState, type ChangeEvent } from "react";
import { useNavigate, useParams, useSearchParams } from "react-router-dom";
import {
  DndContext,
  DragOverlay,
  PointerSensor,
  useSensor,
  useSensors,
  type DragEndEvent,
  type DragMoveEvent,
  type DragOverEvent,
  type DragStartEvent,
} from "@dnd-kit/core";
import { arrayMove } from "@dnd-kit/sortable";
import { useAdminHref } from "../components/AdminNav";
import { api } from "../api/client";
import type {
  BuilderMode,
  Channel,
  ComponentDef,
  ComponentType,
  Guild,
  GuideData,
  GuidePage,
  Role,
  SimulationAction,
  GreetingData,
  BoardData,
  BoardResponse,
} from "../api/types";
import { VALID_ACTIONS } from "../api/types";
import { MAX_PAGE_DEPTH, countPageComponents, validateGuideSchema } from "../validators/guideValidator";
import { MAX_MESSAGE_COMPONENTS, measureComponents } from "../validators/componentValidator";
import { validateGreetingSchema } from "../validators/greetingValidator";
import { validateBoardSchema } from "../validators/boardValidator";
import { checkNoDangerousContent } from "../validators/safeContent";
import { useRefetchOnReturn } from "../_engine/hooks/useRefetchOnReturn";
import { BUILDER_NAMES, CONTENT_NAMES } from "../components/builder/builderNames";
import ComponentPalette, { paletteLabel } from "../components/builder/ComponentPalette";
import PageTreeEditor from "../components/builder/PageTreeEditor";
import ResponseListEditor, { BOARD_MAIN_ID } from "../components/builder/ResponseListEditor";
import Canvas from "../components/builder/Canvas";
import SimulationCanvas from "../components/builder/SimulationCanvas";
import { BOARD_DEFAULT_ACCENT, InheritedAccentContext } from "../components/preview/accentContext";
import PropertyPanel from "../components/builder/PropertyPanel";
import ValidationErrors from "../components/builder/ValidationErrors";
import DocsPanel from "../components/builder/DocsPanel";
import ConfirmDialog from "../components/ConfirmDialog";
import { formatError } from "../_engine/api/formatError";
import { useRefusedSave } from "../_engine/hooks/useRefusedSave";
import { usePublishing, type Publishing } from "../_engine/hooks/usePublishing";
import type { PublishingAnswer, PublishingStep } from "../_engine/api/publishingRoutes";
import { fetchMemberNames } from "../_engine/api/memberRoutes";
import { PublishingBar, PUBLISH_NEEDS_SAVE } from "../_engine/components/publishing/PublishingBar";
import { PermissionProblem } from "../_engine/components/permissions/PermissionProblem";
import { useToast, ToastStack } from "../_engine/components/ToastStack";
import { useUnsavedGuard } from "../_engine/components/overview/GuildContext";
import { ColorControl } from "../_engine/components/settings/color";
import { SUPPORT_INVITE_URL } from "../links";
import { canonicalRoleId } from "../components/builder/roleId";

// Import file-size ceilings - mirror the backend byte limits
// (guide_schema.py _MAX_GUIDE_BYTES / greeting_schema.py _MAX_GREETING_BYTES).
const MAX_GUIDE_BYTES = 256 * 1024;
const MAX_GREETING_BYTES = 64 * 1024;
const MAX_BOARD_BYTES = 128 * 1024;

/** What a saved draft is called in its message. */
const DRAFT_NOUNS: Record<BuilderMode, string> = { guide: "Guide", greeting: "Greeting", board: "Info Board" };
const SEE_BAR = "See the notice under the top bar.";

let _nextId = 1;
function uid(): string {
  return `comp-${Date.now()}-${_nextId++}`;
}

function newComponent(type: ComponentType): ComponentDef {
  const _id = uid();
  switch (type) {
    case "text":
      return { _id, type, content: "New text" } as any;
    case "separator":
      return { _id, type };
    case "section":
      return {
        _id,
        type,
        content: [{ type: "text", content: "Section text" }],
        accessory: { type: "thumbnail", media: "member_avatar" },
      } as any;
    case "action_row":
      return {
        _id,
        type,
        buttons: [{ type: "button", style: "primary", label: "Button" }],
      } as any;
    case "container":
      return {
        _id,
        type,
        components: [{ _id: uid(), type: "text", content: "Inside container" }],
      } as any;
    case "media_gallery":
      return { _id, type, items: [{ media: "" }] } as any;
    default:
      return { _id, type };
  }
}

/**
 * Where a palette item lands if it is released now: the position it takes in the
 * list, or null when it is not over the board (releasing then adds nothing).
 *
 * The line drawn on the board and the drop itself both read this, so the item
 * always lands where the line was. Over the board's own background it goes to the
 * end; over an item it goes above or below it, whichever half the dragged item's
 * middle is in (so the last item's lower half means "after it").
 */
function paletteDropIndex(
  event: DragMoveEvent | DragOverEvent | DragEndEvent,
  components: ComponentDef[],
): number | null {
  const { active, over } = event;
  if (!over || !active.data.current?.fromPalette) return null;
  if (over.id === "canvas") return components.length;
  const index = components.findIndex((c) => c._id === over.id);
  if (index === -1) return components.length;
  const dragged = active.rect.current.translated;
  if (!dragged) return index;
  const draggedMiddle = dragged.top + dragged.height / 2;
  const overMiddle = over.rect.top + over.rect.height / 2;
  return draggedMiddle > overMiddle ? index + 1 : index;
}

function addIds(components: any[]): ComponentDef[] {
  return (components || []).map((c: any) => {
    const _id = uid();
    const result = { ...c, _id };
    if (Array.isArray(c.components)) {
      result.components = addIds(c.components);
    }
    return result;
  });
}

/** A page as the editor holds it. `noContent`: it was loaded without content, which is valid (the
 *  bot then shows its name and description), so while it stays empty it is saved without it. */
type EditorPage = GuidePage & { noContent?: true };

function addIdsToPage(page: GuidePage): EditorPage {
  return {
    ...page,
    ...(page.content?.components ? {} : { noContent: true as const }),
    content: page.content ? { components: addIds(page.content.components) } : undefined,
    children: page.children?.map(addIdsToPage),
  };
}

// ── Page normalization (mirrors backend normalize_pages) ────────────────

function slugify(label: string): string {
  let slug = label.toLowerCase().trim();
  slug = slug.replace(/[^a-z0-9\s-]/g, "");
  slug = slug.replace(/[\s-]+/g, "-");
  slug = slug.replace(/^-|-$/g, "");
  return slug || "page";
}

function normalizePages(pages: GuidePage[]): GuidePage[] {
  const seenIds = new Set<string>();
  let counter = 0;

  function normalize(list: GuidePage[], orderOffset: number): GuidePage[] {
    // Shown in the order Discord shows it: by `order`, a page without one last.
    const sorted = [...list].sort((a, b) => (a.order ?? 999) - (b.order ?? 999));
    return sorted.map((page, i) => {
      const result = { ...page };

      // Auto-generate ID from label if missing
      if (!result.id) {
        let slug = slugify(result.label || "page");
        const base = slug;
        while (seenIds.has(slug)) {
          counter++;
          slug = `${base}-${counter}`;
        }
        result.id = slug;
      }
      seenIds.add(result.id);

      // Auto-generate order if missing
      if (result.order === undefined || result.order === null) {
        result.order = orderOffset + i + 1;
      }

      // Recurse into children
      if (result.children && result.children.length > 0) {
        result.children = normalize(result.children, 0);
      }

      return result;
    });
  }

  return normalize(pages, 0);
}

// ── Page tree helpers ────────────────────────────────────────────────────

function findPage(pages: GuidePage[], id: string): GuidePage | null {
  for (const p of pages) {
    if (p.id === id) return p;
    if (p.children) {
      const found = findPage(p.children, id);
      if (found) return found;
    }
  }
  return null;
}

function updatePageInTree(pages: GuidePage[], id: string, updater: (p: GuidePage) => GuidePage): GuidePage[] {
  return pages.map((p) => {
    if (p.id === id) return updater(p);
    if (p.children) return { ...p, children: updatePageInTree(p.children, id, updater) };
    return p;
  });
}

function deletePageFromTree(pages: GuidePage[], id: string): GuidePage[] {
  return pages
    .filter((p) => p.id !== id)
    .map((p) => (p.children ? { ...p, children: deletePageFromTree(p.children, id) } : p));
}

/** The bot sorts siblings by `order`, so their place in the list has to be written into it. */
function inListOrder(pages: GuidePage[]): GuidePage[] {
  return pages.map((p, i) => (p.order === i + 1 ? p : { ...p, order: i + 1 }));
}

function movePageInTree(pages: GuidePage[], id: string, dir: -1 | 1): GuidePage[] {
  const idx = pages.findIndex((p) => p.id === id);
  if (idx !== -1) {
    const newIdx = idx + dir;
    if (newIdx < 0 || newIdx >= pages.length) return pages;
    const copy = [...pages];
    [copy[idx], copy[newIdx]] = [copy[newIdx], copy[idx]];
    return inListOrder(copy);
  }
  return pages.map((p) =>
    p.children ? { ...p, children: movePageInTree(p.children, id, dir) } : p
  );
}

function clonePageWithNewIds(page: GuidePage, existingIds: Set<string>): GuidePage {
  function uniqueSlug(base: string): string {
    let slug = `${base}-copy`;
    if (!existingIds.has(slug)) {
      existingIds.add(slug);
      return slug;
    }
    let i = 2;
    while (existingIds.has(`${base}-copy-${i}`)) i++;
    const out = `${base}-copy-${i}`;
    existingIds.add(out);
    return out;
  }
  const newId = uniqueSlug(page.id);
  return {
    ...page,
    id: newId,
    order: undefined,
    content: page.content ? { components: addIds(page.content.components) } : undefined,
    children: page.children?.map((c) => clonePageWithNewIds(c, existingIds)),
  };
}

function collectAllIds(pages: GuidePage[], out: Set<string> = new Set()): Set<string> {
  for (const p of pages) {
    out.add(p.id);
    if (p.children) collectAllIds(p.children, out);
  }
  return out;
}

function insertAfterPage(pages: GuidePage[], targetId: string, node: GuidePage): GuidePage[] {
  const out: GuidePage[] = [];
  let inserted = false;
  let here = false;
  for (const p of pages) {
    if (p.id === targetId) {
      out.push(p, node);
      inserted = here = true;
    } else if (p.children) {
      const childResult = insertAfterPage(p.children, targetId, node);
      if (childResult !== p.children) inserted = true;
      out.push({ ...p, children: childResult });
    } else {
      out.push(p);
    }
  }
  if (!inserted) return pages;
  return here ? inListOrder(out) : out;
}

function addChildPage(pages: GuidePage[], parentId: string | null, child: GuidePage): GuidePage[] {
  if (parentId === null) return inListOrder([...pages, child]);
  return pages.map((p) => {
    if (p.id === parentId) {
      return { ...p, children: inListOrder([...(p.children || []), child]) };
    }
    if (p.children) return { ...p, children: addChildPage(p.children, parentId, child) };
    return p;
  });
}

// ── DnD reparenting helpers ──────────────────────────────────────────────

export type PageDropPos = "before" | "after" | "child" | "root-end";

function removePageFromTree(
  pages: GuidePage[],
  id: string
): { pages: GuidePage[]; removed: GuidePage | null } {
  let removed: GuidePage | null = null;
  const out: GuidePage[] = [];
  for (const p of pages) {
    if (p.id === id) {
      removed = p;
      continue;
    }
    if (p.children && p.children.length) {
      const r = removePageFromTree(p.children, id);
      if (r.removed) removed = r.removed;
      out.push({ ...p, children: r.pages });
    } else {
      out.push(p);
    }
  }
  return { pages: out, removed };
}

function insertPageRelative(
  pages: GuidePage[],
  targetId: string,
  pos: "before" | "after" | "child",
  node: GuidePage
): GuidePage[] {
  const out: GuidePage[] = [];
  let here = false;
  for (const p of pages) {
    if (p.id === targetId) {
      if (pos === "before") {
        out.push(node, p);
        here = true;
      } else if (pos === "after") {
        out.push(p, node);
        here = true;
      } else {
        out.push({ ...p, children: inListOrder([...(p.children || []), node]) });
      }
    } else if (p.children && p.children.length) {
      out.push({ ...p, children: insertPageRelative(p.children, targetId, pos, node) });
    } else {
      out.push(p);
    }
  }
  return here ? inListOrder(out) : out;
}

function subtreeDepth(node: GuidePage): number {
  if (!node.children || node.children.length === 0) return 1;
  return 1 + Math.max(...node.children.map(subtreeDepth));
}

function depthOfId(pages: GuidePage[], id: string, d = 0): number | null {
  for (const p of pages) {
    if (p.id === id) return d;
    if (p.children) {
      const r = depthOfId(p.children, id, d + 1);
      if (r !== null) return r;
    }
  }
  return null;
}

function movePageInTreeTo(
  pages: GuidePage[],
  pageId: string,
  targetId: string | null,
  pos: PageDropPos
): GuidePage[] {
  if (pageId === targetId) return pages;

  // Block dropping into own subtree
  const node = findPage(pages, pageId);
  if (!node) return pages;
  if (targetId && findPage([node], targetId)) return pages;

  // Validate depth
  const nodeDepth = subtreeDepth(node);
  if (pos === "root-end" || targetId === null) {
    if (nodeDepth > MAX_PAGE_DEPTH) return pages;
  } else {
    const targetDepth = depthOfId(pages, targetId);
    if (targetDepth === null) return pages;
    const newRootDepth =
      pos === "child" ? targetDepth + 1 : targetDepth;
    if (newRootDepth + nodeDepth > MAX_PAGE_DEPTH) return pages;
  }

  const { pages: removedTree, removed } = removePageFromTree(pages, pageId);
  if (!removed) return pages;

  if (pos === "root-end" || targetId === null) {
    return inListOrder([...removedTree, removed]);
  }
  return insertPageRelative(removedTree, targetId, pos, removed);
}

// ── Local cache types ────────────────────────────────────────────────────

/** The parts a narrow screen switches between. */
type BuilderPart = "add" | "message" | "settings";

interface GuideCache {
  pages: GuidePage[];
  currentPageId: string | null;
  accentColor?: string;
}

interface GreetingCache {
  components: ComponentDef[];
  accentColor?: string;
}

/** A board response while it is being edited (components carry _ids). */
interface BoardResponseDraft {
  id: string;
  label?: string;
  accent_color?: string | number;
  components: ComponentDef[];
}

interface BoardCache {
  /** The static board message's own components. */
  main: ComponentDef[];
  responses: BoardResponseDraft[];
  /** BOARD_MAIN_ID, or the id of the response being edited. */
  currentId: string;
  accentColor?: string;
}

/** Fold the live editor components back into whichever board target is selected. */
function foldBoard(
  main: ComponentDef[],
  responses: BoardResponseDraft[],
  currentId: string,
  components: ComponentDef[],
): { main: ComponentDef[]; responses: BoardResponseDraft[] } {
  if (currentId === BOARD_MAIN_ID) {
    return { main: [...components], responses };
  }
  return {
    main,
    responses: responses.map((r) =>
      r.id === currentId ? { ...r, components: [...components] } : r,
    ),
  };
}

/** Every response id referenced by a button or select option, at any depth. */
function collectReferencedIds(components: ComponentDef[], out: Set<string> = new Set()): Set<string> {
  for (const comp of components || []) {
    const c = comp as any;
    if (c.action === "reply" && typeof c.target === "string") out.add(c.target);
    for (const btn of c.buttons || []) {
      if (btn.action === "reply" && typeof btn.target === "string") out.add(btn.target);
    }
    if (c.select) {
      for (const opt of c.select.options || []) {
        if (opt.action === "reply" && typeof opt.target === "string") out.add(opt.target);
      }
    }
    if (c.accessory?.action === "reply" && typeof c.accessory.target === "string") {
      out.add(c.accessory.target);
    }
    if (Array.isArray(c.components)) collectReferencedIds(c.components, out);
  }
  return out;
}

// ─────────────────────────────────────────────────────────────────────────

function parseMode(raw: string | null): BuilderMode {
  if (raw === "greeting" || raw === "board") return raw;
  return "guide";
}

/** A save or step refused over the bot's permissions: the builder and what it held, the step,
 *  and the version of the item it was sent for. */
interface RefusedStep {
  mode: BuilderMode;
  sig: string;
  step: "save" | PublishingStep;
  version: string;
}

export default function BuilderPage() {
  const { guildId } = useParams<{ guildId: string }>();
  const navigate = useNavigate();
  const [searchParams] = useSearchParams();
  // Carries the from-overview marker onto Back, so settings still knows to
  // return to the overview (see AdminNav).
  const adminHref = useAdminHref();
  const initialMode: BuilderMode = parseMode(searchParams.get("mode"));

  const [mode, setMode] = useState<BuilderMode>(initialMode);
  const [components, setComponents] = useState<ComponentDef[]>([]);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [pages, setPages] = useState<GuidePage[]>([]);
  const [currentPageId, setCurrentPageId] = useState<string | null>(null);
  const [accentColor, setAccentColor] = useState<string | undefined>();
  const [errors, setErrors] = useState<string[]>([]);
  const [saving, setSaving] = useState(false);
  const { toasts, push: pushToast, dismiss: dismissToast } = useToast();
  const [boardResponses, setBoardResponses] = useState<BoardResponseDraft[]>([]);
  const [boardMain, setBoardMain] = useState<ComponentDef[]>([]);
  const [boardCurrentId, setBoardCurrentId] = useState<string>(BOARD_MAIN_ID);
  const [savedSigs, setSavedSigs] = useState<{ guide: string; greeting: string; board: string }>({
    guide: "",
    greeting: "",
    board: "",
  });
  const [loading, setLoading] = useState(true);
  /**
   * All three are drafted, published and recalled (2026-12-31): each hook holds what is saved
   * and the version this page was drawn from, and sends every step. The editors below stay the
   * page's own. None is locked while its feature is off. The board is posted as well, so its bar
   * also has a channel pick and the buttons for its message.
   */
  const guideRoutes = useMemo(() => (guildId ? api.guideItem(guildId) : null), [guildId]);
  const greetingRoutes = useMemo(() => (guildId ? api.greetingItem(guildId) : null), [guildId]);
  const boardRoutes = useMemo(() => (guildId ? api.boardItem(guildId) : null), [guildId]);
  const guidePublishing = usePublishing<GuideData>(guideRoutes);
  const greetingPublishing = usePublishing<GreetingData>(greetingRoutes);
  const boardPublishing = usePublishing<BoardData>(boardRoutes);
  const byMode = { guide: guidePublishing, greeting: greetingPublishing, board: boardPublishing };
  const { adopt: adoptGuide } = guidePublishing;
  const { adopt: adoptGreeting } = greetingPublishing;
  const { adopt: adoptBoard } = boardPublishing;
  /** The names of who did the last step, by user id. */
  const [memberNames, setMemberNames] = useState<Record<string, string>>({});
  const [activeDragId, setActiveDragId] = useState<string | null>(null);
  // Where the palette item being dragged lands if released now (see paletteDropIndex).
  const [dropIndex, setDropIndex] = useState<number | null>(null);
  const [simulating, setSimulating] = useState(false);
  const [simPageId, setSimPageId] = useState<string | null>(null);
  const [simBreadcrumbs, setSimBreadcrumbs] = useState<string[]>([]);
  const [simResponseId, setSimResponseId] = useState<string | null>(null);
  const [showDocs, setShowDocs] = useState(false);
  const [pendingNav, setPendingNav] = useState<string | null>(null);
  /** Asked before what could not be read at first is loaded over work begun since. */
  const [askLoad, setAskLoad] = useState(false);
  const [saveState, setSaveState] = useState<"idle" | "saving" | "saved" | "error">("idle");
  /**
   * A save or a publish refused because the bot could not hand out a role button's role (the
   * engine's 422 detail, 2026-12-21): shown in the side panel through PermissionProblem, with
   * what the builder held when it was refused, so its Grant permissions button can send that
   * same step again once the grant lands, and only while the builder still holds it
   * (the engine's useRefusedSave, 2026-12-22: an edit made since stops the re-sending, so
   * a later draft is never saved behind the admin's back; refused again, the NEW refusal
   * is shown, never the stale one, round D1 B9). A publish is also sent again only while the
   * item is still the version it was refused for.
   */
  const draftSigRef = useRef<{ mode: BuilderMode; sig: string } | null>(null);
  const heldVersion = (which: BuilderMode) => {
    return byMode[which].behind ? "behind" : byMode[which].item?.summary.version ?? "";
  };
  const refusals = useRefusedSave<RefusedStep, boolean>({
    unchanged: (refused) => {
      const current = draftSigRef.current;
      return !!current && current.mode === refused.mode && current.sig === refused.sig
        && heldVersion(refused.mode) === refused.version;
    },
    send: async (refused) => {
      if (refused.step === "save") await saveCurrent();
      else await actCurrent(refused.step);
      return true;
    },
    same: (a, b) => a.mode === b.mode && a.sig === b.sig && a.step === b.step && a.version === b.version,
  });
  const refusal = refusals.refusal;
  // A narrow screen shows one part of the builder at a time (the tabs above it); a wide one
  // shows all three and ignores this.
  const [part, setPart] = useState<BuilderPart>("message");
  const partsRef = useRef<HTMLDivElement>(null);
  // A refusal is drawn in the settings part, so a narrow screen is taken to it.
  useEffect(() => {
    if (!refusal) return;
    setPart("settings");
    if (partsRef.current?.offsetParent) partsRef.current.scrollIntoView();
  }, [refusal]);
  const [panelWidth, setPanelWidth] = useState(320);
  const [canvasWidth, setCanvasWidth] = useState(520);
  const [guild, setGuild] = useState<Guild | null>(null);
  const [channels, setChannels] = useState<Channel[]>([]);
  const [roles, setRoles] = useState<Role[]>([]);

  // Local caches - hold full working state (with _ids) so toggling never hits DB
  const guideCacheRef = useRef<GuideCache>({ pages: [], currentPageId: null });
  const greetingCacheRef = useRef<GreetingCache>({ components: [] });
  const boardCacheRef = useRef<BoardCache>({ main: [], responses: [], currentId: BOARD_MAIN_ID });
  const fileInputRef = useRef<HTMLInputElement>(null);
  /** Where the publishing steps are drawn: beside the Save button. */
  const [publishingTools, setPublishingTools] = useState<HTMLElement | null>(null);

  const sensors = useSensors(useSensor(PointerSensor, { activationConstraint: { distance: 5 } }));

  // ── Panel resize ──────────────────────────────────────────────────────
  const resizing = useRef(false);

  const onResizeStart = useCallback((e: React.MouseEvent) => {
    e.preventDefault();
    resizing.current = true;
    const startX = e.clientX;
    const startW = panelWidth;

    const onMove = (ev: MouseEvent) => {
      if (!resizing.current) return;
      const delta = startX - ev.clientX;
      setPanelWidth(Math.min(700, Math.max(280, startW + delta)));
    };
    const onUp = () => {
      resizing.current = false;
      document.removeEventListener("mousemove", onMove);
      document.removeEventListener("mouseup", onUp);
      document.body.style.cursor = "";
      document.body.style.userSelect = "";
    };
    document.addEventListener("mousemove", onMove);
    document.addEventListener("mouseup", onUp);
    document.body.style.cursor = "col-resize";
    document.body.style.userSelect = "none";
  }, [panelWidth]);

  // ── Canvas preview resize ──────────────────────────────────────────────
  const canvasResizing = useRef(false);

  const onCanvasResizeStart = useCallback((e: React.MouseEvent) => {
    e.preventDefault();
    canvasResizing.current = true;
    const startX = e.clientX;
    const startW = canvasWidth;

    const onMove = (ev: MouseEvent) => {
      if (!canvasResizing.current) return;
      const delta = ev.clientX - startX;
      setCanvasWidth(Math.min(800, Math.max(360, startW + delta)));
    };
    const onUp = () => {
      canvasResizing.current = false;
      document.removeEventListener("mousemove", onMove);
      document.removeEventListener("mouseup", onUp);
      document.body.style.cursor = "";
      document.body.style.userSelect = "";
    };
    document.addEventListener("mousemove", onMove);
    document.addEventListener("mouseup", onUp);
    document.body.style.cursor = "col-resize";
    document.body.style.userSelect = "none";
  }, [canvasWidth]);

  // Back on the tab (after renaming the server, or the bot joining it), the server
  // shown in the header is read again. Only that guild entry changes; the editors and
  // any unsaved work are untouched, and a failed read keeps what is shown.
  const reloadGuild = useCallback(
    () => api.guilds().then((list) => list.find((g) => g.id === guildId) ?? null),
    [guildId],
  );
  useRefetchOnReturn(reloadGuild, setGuild);

  // ── Load data (one DB call on mount) ───────────────────────────────────

  useEffect(() => {
    if (!guildId || !guideRoutes || !greetingRoutes || !boardRoutes) return;
    // An answer for a server no longer shown must never fill the editors of the next one.
    let shown = true;
    setLoading(true);
    Promise.all([guideRoutes.read(), greetingRoutes.read(), boardRoutes.read().catch(() => null), api.guilds(), api.getChannels(guildId).catch(() => []), api.getRoles(guildId).catch(() => [])])
      .then(([guideRes, greetingRes, boardRes, allGuilds, channelsRes, rolesRes]) => {
        if (!shown) return;
        setChannels(channelsRes);
        setRoles(rolesRes);
        setGuild(allGuilds.find((g) => g.id === guildId) ?? null);
        adoptGuide(guideRes);
        adoptGreeting(greetingRes);
        // A board that could not be read leaves the other two working: see `unread`.
        if (boardRes) adoptBoard(boardRes);
        // Each cache is filled anew, also with nothing: what another server had must not stay.
        guideCacheRef.current = hydrateGuide(guideRes.content);
        greetingCacheRef.current = hydrateGreeting(greetingRes.content);
        boardCacheRef.current = hydrateBoard(boardRes?.content ?? null);

        // Hydrate the guide page-tree state so the tree is ready when toggling modes
        const gc = guideCacheRef.current;
        setPages(gc.pages);
        setCurrentPageId(gc.currentPageId);
        // Hydrate the board state so its list is ready when toggling modes
        const bc = boardCacheRef.current;
        setBoardMain(bc.main);
        setBoardResponses(bc.responses);
        setBoardCurrentId(bc.currentId);
        // Load the requested mode into the active editor
        const wc = greetingCacheRef.current;
        if (initialMode === "greeting") {
          setComponents([...wc.components]);
          setAccentColor(wc.accentColor);
        } else if (initialMode === "board") {
          setComponents([...bc.main]);
          setAccentColor(bc.accentColor);
        } else {
          setAccentColor(gc.accentColor);
          const firstPage = gc.currentPageId ? findPage(gc.pages, gc.currentPageId) : null;
          setComponents(firstPage?.content?.components ? [...firstPage.content.components] : []);
        }
        // Seed saved signatures from loaded data so initial state is "clean"
        setSavedSigs({
          guide: JSON.stringify(buildGuideData(gc.pages, gc.accentColor)),
          greeting: JSON.stringify(buildGreetingData(wc.components, wc.accentColor)),
          board: JSON.stringify(buildBoardData(bc.main, bc.responses, bc.accentColor)),
        });
      })
      // The builder is a Manage-tree page, so a guild whose content will not
      // load bounces to the Manage hub - which itself sends non-admins home.
      .catch(() => shown && navigate("/settings"))
      .finally(() => shown && setLoading(false));
    return () => {
      shown = false;
    };
  }, [guildId, guideRoutes, greetingRoutes, boardRoutes, adoptGuide, adoptGreeting, adoptBoard, navigate, initialMode]);

  // Who did the last step, by name where the server still knows them.
  const lastActors = [guidePublishing, greetingPublishing, boardPublishing]
    .map((one) => one.item?.last_step?.by)
    .filter((id): id is string => !!id && !(id in memberNames))
    .join(",");
  useEffect(() => {
    if (!guildId || !lastActors) return;
    let shown = true;
    void fetchMemberNames(guildId, [...new Set(lastActors.split(","))]).then(({ members }) => {
      if (shown && members.length > 0)
        setMemberNames((prev) => ({ ...prev, ...Object.fromEntries(members.map((m) => [m.id, m.display_name])) }));
    });
    return () => {
      shown = false;
    };
  }, [guildId, lastActors]);

  // ── Snapshot current state into the active cache ───────────────────────

  const snapshotToCache = useCallback(() => {
    if (mode === "guide") {
      let p = pages;
      if (currentPageId) {
        p = updatePageInTree(p, currentPageId, (pg) => ({
          ...pg,
          content: { components: [...components] },
        }));
      }
      guideCacheRef.current = { pages: p, currentPageId, accentColor };
    } else if (mode === "board") {
      const folded = foldBoard(boardMain, boardResponses, boardCurrentId, components);
      boardCacheRef.current = { ...folded, currentId: boardCurrentId, accentColor };
    } else {
      greetingCacheRef.current = { components: [...components], accentColor };
    }
  }, [mode, pages, currentPageId, components, accentColor, boardMain, boardResponses, boardCurrentId]);

  // ── Mode switch (cache only, no DB) ────────────────────────────────────

  const switchMode = useCallback(
    (newMode: BuilderMode) => {
      if (newMode === mode) return;

      // Save current state into cache
      snapshotToCache();

      // Load target mode from cache
      if (newMode === "guide") {
        const gc = guideCacheRef.current;
        setPages(gc.pages);
        setCurrentPageId(gc.currentPageId);
        setAccentColor(gc.accentColor);
        if (gc.currentPageId) {
          const page = findPage(gc.pages, gc.currentPageId);
          setComponents(page?.content?.components ? [...page.content.components] : []);
        } else {
          setComponents([]);
        }
      } else if (newMode === "board") {
        const bc = boardCacheRef.current;
        setBoardMain(bc.main);
        setBoardResponses(bc.responses);
        setBoardCurrentId(bc.currentId);
        setAccentColor(bc.accentColor);
        if (bc.currentId === BOARD_MAIN_ID) {
          setComponents([...bc.main]);
        } else {
          const resp = bc.responses.find((r) => r.id === bc.currentId);
          setComponents(resp ? [...resp.components] : [...bc.main]);
          if (!resp) setBoardCurrentId(BOARD_MAIN_ID);
        }
      } else {
        const wc = greetingCacheRef.current;
        setComponents([...wc.components]);
        setAccentColor(wc.accentColor);
      }

      setSelectedId(null);
      setMode(newMode);
    },
    [mode, snapshotToCache]
  );

  // ── Board response actions ─────────────────────────────────────────────

  /** Switch which board target (message or response) the canvas is editing. */
  const selectBoardTarget = useCallback(
    (id: string) => {
      if (id === boardCurrentId) return;
      const folded = foldBoard(boardMain, boardResponses, boardCurrentId, components);
      setBoardMain(folded.main);
      setBoardResponses(folded.responses);

      if (id === BOARD_MAIN_ID) {
        setComponents([...folded.main]);
      } else {
        const resp = folded.responses.find((r) => r.id === id);
        setComponents(resp ? [...resp.components] : []);
      }
      setBoardCurrentId(id);
      setSelectedId(null);
    },
    [boardCurrentId, boardMain, boardResponses, components]
  );

  const addBoardResponse = useCallback(
    (id: string, label: string) => {
      const folded = foldBoard(boardMain, boardResponses, boardCurrentId, components);
      const created: BoardResponseDraft = {
        id,
        label,
        components: [{ _id: uid(), type: "text", content: `## ${label}` } as ComponentDef],
      };
      setBoardMain(folded.main);
      setBoardResponses([...folded.responses, created]);
      setBoardCurrentId(id);
      setComponents([...created.components]);
      setSelectedId(null);
    },
    [boardMain, boardResponses, boardCurrentId, components]
  );

  const deleteBoardResponse = useCallback(
    (id: string) => {
      const folded = foldBoard(boardMain, boardResponses, boardCurrentId, components);
      const remaining = folded.responses.filter((r) => r.id !== id);
      setBoardMain(folded.main);
      setBoardResponses(remaining);
      // Deleting the response being edited drops you back to the board message.
      if (boardCurrentId === id) {
        setBoardCurrentId(BOARD_MAIN_ID);
        setComponents([...folded.main]);
        setSelectedId(null);
      }
      // Any button still pointing here now fails validation, which is the point:
      // the error names the dangling reference instead of silently breaking later.
    },
    [boardMain, boardResponses, boardCurrentId, components]
  );

  const renameBoardResponse = useCallback((id: string, label: string) => {
    setBoardResponses((prev) => prev.map((r) => (r.id === id ? { ...r, label } : r)));
  }, []);

  /** Response ids something actually links to, so the list can flag orphans. */
  const boardUsedIds = useMemo(() => {
    if (mode !== "board") return new Set<string>();
    const folded = foldBoard(boardMain, boardResponses, boardCurrentId, components);
    const used = collectReferencedIds(folded.main);
    for (const resp of folded.responses) collectReferencedIds(resp.components, used);
    return used;
  }, [mode, boardMain, boardResponses, boardCurrentId, components]);

  // ── Page tree actions ──────────────────────────────────────────────────

  const selectPage = useCallback(
    (pageId: string) => {
      // Save current page components back into pages AND load target page atomically
      setPages((prev) => {
        let updated = prev;
        if (currentPageId) {
          updated = updatePageInTree(prev, currentPageId, (p) => ({
            ...p,
            content: { components: [...components] },
          }));
        }
        // Read target page from the updated tree (not stale closure)
        const targetPage = findPage(updated, pageId);
        setComponents(targetPage?.content?.components ? [...targetPage.content.components] : []);
        setCurrentPageId(pageId);
        setSelectedId(null);
        return updated;
      });
    },
    [currentPageId, components]
  );

  const addPage = useCallback(
    (parentId: string | null, label: string, icon?: string, description?: string) => {
      const id = `page-${Date.now()}`;
      const page: GuidePage = {
        id,
        label,
        ...(icon ? { icon } : {}),
        ...(description ? { description } : {}),
        content: { components: [] },
      };
      // Save current page components, add the new page, then select it
      setPages((prev) => {
        let updated = prev;
        if (currentPageId) {
          updated = updatePageInTree(prev, currentPageId, (p) => ({
            ...p,
            content: { components: [...components] },
          }));
        }
        const withNew = addChildPage(updated, parentId, page);
        setComponents(page.content!.components ? [...page.content!.components] : []);
        setCurrentPageId(id);
        setSelectedId(null);
        return withNew;
      });
    },
    [currentPageId, components]
  );

  const deletePage = useCallback(
    (pageId: string) => {
      setPages((prev) => {
        const newPages = deletePageFromTree(prev, pageId);
        if (currentPageId === pageId) {
          if (newPages.length > 0) {
            setCurrentPageId(newPages[0].id);
            setComponents(newPages[0].content?.components ? [...newPages[0].content.components] : []);
          } else {
            setCurrentPageId(null);
            setComponents([]);
          }
        }
        return newPages;
      });
    },
    [currentPageId]
  );

  const renamePage = useCallback(
    (pageId: string, label: string) => {
      setPages((prev) => updatePageInTree(prev, pageId, (p) => ({ ...p, label })));
    },
    []
  );

  const duplicatePage = useCallback(
    (pageId: string) => {
      setPages((prev) => {
        // Snapshot active page components into tree so duplicate captures latest edits
        let working = prev;
        if (currentPageId) {
          working = updatePageInTree(prev, currentPageId, (p) => ({
            ...p,
            content: { components: [...components] },
          }));
        }
        const original = findPage(working, pageId);
        if (!original) return prev;
        const subDepth = subtreeDepth(original);
        const ownDepth = depthOfId(working, pageId) ?? 0;
        if (ownDepth + subDepth > MAX_PAGE_DEPTH) {
          pushToast(`Cannot duplicate - exceeds max depth of ${MAX_PAGE_DEPTH}`, "error");
          return prev;
        }
        const existingIds = collectAllIds(working);
        const clone = clonePageWithNewIds(original, existingIds);
        clone.label = `${original.label} (copy)`;
        return insertAfterPage(working, pageId, clone);
      });
    },
    [currentPageId, components, pushToast]
  );

  const movePage = useCallback(
    (pageId: string, dir: -1 | 1) => {
      setPages((prev) => movePageInTree(prev, pageId, dir));
    },
    []
  );

  const movePageTo = useCallback(
    (pageId: string, targetId: string | null, pos: PageDropPos) => {
      setPages((prev) => movePageInTreeTo(prev, pageId, targetId, pos));
    },
    []
  );

  const updatePageMeta = useCallback(
    (pageId: string, field: "description" | "icon", value: string) => {
      setPages((prev) =>
        updatePageInTree(prev, pageId, (p) => ({ ...p, [field]: value || undefined }))
      );
    },
    []
  );

  // What the message on screen takes of Discord's limit for one message, as you build it.
  const messageSize = useMemo(() => {
    if (mode !== "guide") return measureComponents(components as unknown as Record<string, unknown>[])[0];
    const withCurrent = currentPageId
      ? updatePageInTree(pages, currentPageId, (p) => ({ ...p, content: { components: [...components] } }))
      : pages;
    return countPageComponents(buildGuideData(withCurrent).pages, currentPageId);
  }, [mode, components, pages, currentPageId]);
  const sizeHint =
    `One Discord message holds ${MAX_MESSAGE_COMPONENTS} components. Every block, text, button and ` +
    "dropdown counts as one, inside containers and sections too." +
    (mode === "guide" ? " The navigation the bot adds to a page is included." : "");

  // ── Validation (debounced) ─────────────────────────────────────────────

  useEffect(() => {
    const timer = setTimeout(() => {
      if (mode === "guide") {
        let pagesWithCurrent = pages;
        if (currentPageId) {
          pagesWithCurrent = updatePageInTree(pages, currentPageId, (p) => ({
            ...p,
            content: { components: [...components] },
          }));
        }
        const data = buildGuideData(pagesWithCurrent, accentColor);
        const r = validateGuideSchema(data);
        setErrors(r.valid ? [] : [r.error]);
      } else if (mode === "board") {
        // Validate the whole board, not just the target on screen, so a dangling
        // reply target shows up even while editing a different response.
        const folded = foldBoard(boardMain, boardResponses, boardCurrentId, components);
        const data = buildBoardData(folded.main, folded.responses, accentColor);
        const r = validateBoardSchema(data);
        setErrors(r.valid ? [] : [r.error]);
      } else {
        const data: GreetingData = { components: stripIds(components) as any };
        if (accentColor) data.accent_color = accentColor;
        const r = validateGreetingSchema(data);
        setErrors(r.valid ? [] : [r.error]);
      }
    }, 300);
    return () => clearTimeout(timer);
  }, [components, mode, pages, currentPageId, accentColor, boardMain, boardResponses, boardCurrentId]);

  // ── DnD handlers ───────────────────────────────────────────────────────

  const onDragStart = (event: DragStartEvent) => {
    setActiveDragId(event.active.id as string);
  };

  // Keeps the landing line on the board in step with the drag. Runs on every move,
  // not only when the item under the pointer changes, because the line flips
  // between above and below within one item. Setting the same number again does
  // not redraw.
  const onDragTrack = (event: DragMoveEvent | DragOverEvent) => {
    // Guide mode with no page selected takes no drops, so it shows no line.
    if (mode === "guide" && !currentPageId) {
      setDropIndex(null);
      return;
    }
    setDropIndex(paletteDropIndex(event, components));
  };

  const onDragCancel = () => {
    setActiveDragId(null);
    setDropIndex(null);
  };

  const insertComponent = (type: ComponentType, landAt: number) => {
    const comp = newComponent(type);
    setComponents((prev) => {
      const copy = [...prev];
      copy.splice(Math.min(landAt, copy.length), 0, comp);
      return copy;
    });
    setSelectedId(comp._id);
  };

  // The Add button of a narrow screen: after the picked component, else at the end.
  const addFromList = (type: ComponentType) => {
    if (mode === "guide" && !currentPageId) return;
    const picked = components.findIndex((c) => c._id === selectedId);
    insertComponent(type, picked === -1 ? components.length : picked + 1);
    setPart("message");
    requestAnimationFrame(() =>
      document.querySelector(".component-wrapper.selected")?.scrollIntoView?.({ block: "center" }));
  };

  const onDragEnd = (event: DragEndEvent) => {
    setActiveDragId(null);
    setDropIndex(null);
    const { active, over } = event;
    if (!over) return;

    // Block drops when guide mode has no page selected
    if (mode === "guide" && !currentPageId) return;

    const activeData = active.data.current;

    if (activeData?.fromPalette) {
      const type = activeData.componentType as ComponentType;
      // The same position the landing line showed.
      insertComponent(type, paletteDropIndex(event, components) ?? components.length);
      return;
    }

    if (active.id !== over.id) {
      setComponents((prev) => {
        const oldIndex = prev.findIndex((c) => c._id === active.id);
        const newIndex = prev.findIndex((c) => c._id === over.id);
        if (oldIndex === -1 || newIndex === -1) return prev;
        return arrayMove(prev, oldIndex, newIndex);
      });
    }
  };

  // ── Component updates ──────────────────────────────────────────────────

  const updateComponent = useCallback(
    (updated: ComponentDef) => {
      setComponents((prev) => prev.map((c) => (c._id === updated._id ? updated : c)));
    },
    []
  );

  const deleteComponent = useCallback((id: string) => {
    setComponents((prev) => prev.filter((c) => c._id !== id));
    setSelectedId((prev) => (prev === id ? null : prev));
  }, []);

  const duplicateComponent = useCallback((id: string) => {
    setComponents((prev) => {
      const idx = prev.findIndex((c) => c._id === id);
      if (idx === -1) return prev;
      const clone = addIds([prev[idx]])[0];
      const copy = [...prev];
      copy.splice(idx + 1, 0, clone);
      setSelectedId(clone._id);
      return copy;
    });
  }, []);

  const selectedComponent = useMemo(
    () => components.find((c) => c._id === selectedId) || null,
    [components, selectedId]
  );

  // ── Simulation ────────────────────────────────────────────────────────

  const latestPages = useMemo(() => {
    if (mode !== "guide") return pages;
    if (!currentPageId) return pages;
    return updatePageInTree(pages, currentPageId, (p) => ({
      ...p,
      content: { components: [...components] },
    }));
  }, [mode, pages, currentPageId, components]);

  /** Board state with the live edits folded in, for the preview. */
  const latestBoard = useMemo(() => {
    if (mode !== "board") return { main: boardMain, responses: boardResponses };
    return foldBoard(boardMain, boardResponses, boardCurrentId, components);
  }, [mode, boardMain, boardResponses, boardCurrentId, components]);

  // The colour a container without its own takes in the editor preview,
  // mirroring the bot: a board falls back to its default and a response to the
  // board's colour; a greeting with no colour set draws none; the guide is
  // unchanged.
  const editorAccent = useMemo(() => {
    if (mode === "board") {
      const editing = boardCurrentId === BOARD_MAIN_ID
        ? undefined
        : boardResponses.find((r) => r.id === boardCurrentId);
      return editing?.accent_color || (accentColor ?? BOARD_DEFAULT_ACCENT);
    }
    if (mode === "greeting") return accentColor;
    return undefined;
  }, [mode, boardCurrentId, boardResponses, accentColor]);

  const toggleSimulation = useCallback(() => {
    if (!simulating) {
      snapshotToCache();
      setSimPageId(null);
      setSimBreadcrumbs([]);
      setSimResponseId(null);
    }
    setSimulating((prev) => !prev);
  }, [simulating, snapshotToCache]);

  const handleSimInteraction = useCallback(
    (action: SimulationAction) => {
      switch (action.type) {
        case "navigate":
          setSimBreadcrumbs((prev) => simPageId ? [...prev, simPageId] : prev);
          setSimPageId(action.target!);
          break;
        case "back": {
          const copy = [...simBreadcrumbs];
          setSimPageId(copy.pop() ?? null);
          setSimBreadcrumbs(copy);
          break;
        }
        case "home":
          setSimPageId(null);
          setSimBreadcrumbs([]);
          break;
        case "search":
          pushToast("Search requires the bot backend", "info");
          break;
        case "greeting_action": {
          const desc = VALID_ACTIONS[action.action!]?.description || action.action;
          pushToast(`Action: ${desc}`, "info");
          break;
        }
        case "channel": {
          const ch = channels.find((c) => c.id === action.target);
          pushToast(`Would link to channel #${ch?.name || action.target}`, "info");
          break;
        }
        case "role": {
          const r = roles.find((rl) => rl.id === canonicalRoleId(action.target));
          pushToast(`Would give/remove role @${r?.name || action.target}`, "info");
          break;
        }
        case "house": {
          const r = roles.find((rl) => rl.id === canonicalRoleId(action.target));
          pushToast(`Would ask TheHost to put the member in @${r?.name || action.target}`, "info");
          break;
        }
        case "gamertags":
          pushToast("Would open the member's own gamertags, only they see it", "info");
          break;
        case "board_reply":
          // Show the response the way a member sees it: a private reply below.
          setSimResponseId(action.target ?? null);
          break;
      }
    },
    [simPageId, simBreadcrumbs, channels, roles, pushToast]
  );

  // ── Import JSON ────────────────────────────────────────────────────────

  // Import and Save name the server they act on. A board once went to the wrong
  // server because the picker was on another one and nothing on the way said so
  // (2026-11-21); the header badge alone was not enough.
  const serverName = guild?.name ?? "this server";
  const notSavedYet = `Not saved yet - press Save draft to keep it in ${serverName}.`;

  const handleImport = useCallback(
    (e: ChangeEvent<HTMLInputElement>) => {
      const file = e.target.files?.[0];
      const resetInput = () => {
        if (fileInputRef.current) fileInputRef.current.value = "";
      };
      if (!file) return;

      // The <input accept=".json"> filter only narrows the OS picker - a renamed
      // or drag-and-dropped file bypasses it. Gate on the extension so non-JSON
      // uploads (.exe/.svg/.html/.gz/…) are rejected up front.
      if (!/\.json$/i.test(file.name)) {
        pushToast("Only .json files can be imported.", "error");
        resetInput();
        return;
      }

      // Reject oversized files before reading them into memory - mirrors the
      // backend byte ceilings (guide 256 KB, board 128 KB, greeting 64 KB). This
      // is the primary guard against huge/deeply-nested "bomb" payloads.
      const maxBytes =
        mode === "guide" ? MAX_GUIDE_BYTES : mode === "board" ? MAX_BOARD_BYTES : MAX_GREETING_BYTES;
      if (file.size > maxBytes) {
        pushToast(`File is too large (max ${Math.floor(maxBytes / 1024)} KB for ${mode}).`, "error");
        resetInput();
        return;
      }

      const reader = new FileReader();
      reader.onload = () => {
        try {
          const data = JSON.parse(reader.result as string);

          // Reject prototype-pollution keys, unsafe HTML/script markup, and
          // invisible/bidi control characters on the raw payload before any
          // processing. The schema validators repeat this for the save path.
          const safe = checkNoDangerousContent(data);
          if (!safe.valid) {
            pushToast(`Import rejected - ${safe.error}`, "error");
            return;
          }

          if (mode === "guide") {
            if (!data.pages || !Array.isArray(data.pages)) {
              pushToast("Invalid guide JSON - expected { pages: [...] }", "error");
              return;
            }
            // Normalize (assign ids/order) then validate BEFORE touching editor
            // state - mirrors the backend order and reuses the shared validator.
            // The validator caps nesting depth, so a deep tree is rejected safely.
            const normalized = normalizePages(data.pages as GuidePage[]);
            const candidate: GuideData = { pages: normalized };
            if (data.accent_color !== undefined) candidate.accent_color = data.accent_color;
            const r = validateGuideSchema(candidate);
            if (!r.valid) {
              pushToast(`Import rejected - ${r.error}`, "error");
              return;
            }
            const imported = normalized.map((p: GuidePage) => addIdsToPage(p));
            setPages(imported);
            if (data.accent_color) setAccentColor(data.accent_color as string);
            if (imported.length > 0) {
              setCurrentPageId(imported[0].id);
              setComponents(imported[0].content?.components ? [...imported[0].content.components] : []);
            } else {
              setCurrentPageId(null);
              setComponents([]);
            }
            setSelectedId(null);
            pushToast(`Imported ${imported.length} pages for ${serverName}. ${notSavedYet}`, "success");
          } else if (mode === "board") {
            if (!data.components || !Array.isArray(data.components)) {
              pushToast("Invalid board JSON - expected { components: [...] }", "error");
              return;
            }
            const candidate: BoardData = {
              components: data.components,
              responses: data.responses,
            };
            if (data.accent_color !== undefined) candidate.accent_color = data.accent_color;
            const r = validateBoardSchema(candidate);
            if (!r.valid) {
              pushToast(`Import rejected - ${r.error}`, "error");
              return;
            }
            const importedMain = addIds(data.components);
            const importedResponses: BoardResponseDraft[] = (
              (data.responses as BoardResponse[]) || []
            ).map((resp) => ({ ...resp, components: addIds(resp.components || []) }));
            setBoardMain(importedMain);
            setBoardResponses(importedResponses);
            setBoardCurrentId(BOARD_MAIN_ID);
            setComponents(importedMain);
            if (data.accent_color) setAccentColor(data.accent_color as string);
            setSelectedId(null);
            pushToast(
              `Imported the board and ${importedResponses.length} response(s) for ${serverName}. ${notSavedYet}`,
              "success",
            );
          } else {
            if (!data.components || !Array.isArray(data.components)) {
              pushToast("Invalid greeting JSON - expected { components: [...] }", "error");
              return;
            }
            const candidate: GreetingData = { components: data.components };
            if (data.accent_color !== undefined) candidate.accent_color = data.accent_color;
            const r = validateGreetingSchema(candidate);
            if (!r.valid) {
              pushToast(`Import rejected - ${r.error}`, "error");
              return;
            }
            setComponents(addIds(data.components));
            if (data.accent_color) setAccentColor(data.accent_color as string);
            setSelectedId(null);
            pushToast(`Imported ${data.components.length} components for ${serverName}. ${notSavedYet}`, "success");
          }
        } catch {
          pushToast("Failed to parse JSON file", "error");
        } finally {
          resetInput();
        }
      };
      reader.readAsText(file);
    },
    [mode, pushToast, serverName, notSavedYet]
  );

  // ── Export JSON ────────────────────────────────────────────────────────

  const handleExport = useCallback(() => {
    let data: GuideData | GreetingData | BoardData;
    if (mode === "guide") {
      // Fold the currently-edited page's live components back into the tree
      // (same as save()) so unsaved edits to the active page are included.
      let pagesWithCurrent = pages;
      if (currentPageId) {
        pagesWithCurrent = updatePageInTree(pages, currentPageId, (p) => ({
          ...p,
          content: { components: [...components] },
        }));
      }
      data = buildGuideData(pagesWithCurrent, accentColor);
    } else if (mode === "board") {
      const folded = foldBoard(boardMain, boardResponses, boardCurrentId, components);
      data = buildBoardData(folded.main, folded.responses, accentColor);
    } else {
      data = buildGreetingData(components, accentColor);
    }

    const json = JSON.stringify(data, null, 2);
    const blob = new Blob([json], { type: "application/json" });
    const url = URL.createObjectURL(blob);
    const stamp = new Date().toISOString().slice(0, 10).replace(/-/g, "");
    // Filename uses fixed values only (no guild name / labels) to avoid injection.
    const filename = `codex-${mode}-${guildId ?? "guild"}-${stamp}.json`;
    const a = document.createElement("a");
    a.href = url;
    a.download = filename;
    document.body.appendChild(a);
    a.click();
    document.body.removeChild(a);
    URL.revokeObjectURL(url);
    pushToast(`Exported ${mode} JSON`, "success");
  }, [mode, pages, currentPageId, components, accentColor, guildId, pushToast, boardMain, boardResponses, boardCurrentId]);

  // ── Dirty tracking ─────────────────────────────────────────────────────

  const currentGuideSig = useMemo(() => {
    if (loading) return savedSigs.guide;
    if (mode === "guide") {
      let p = pages;
      if (currentPageId) {
        p = updatePageInTree(pages, currentPageId, (pg) => ({
          ...pg,
          content: { components: [...components] },
        }));
      }
      return JSON.stringify(buildGuideData(p, accentColor));
    }
    const gc = guideCacheRef.current;
    return JSON.stringify(buildGuideData(gc.pages, gc.accentColor));
  }, [loading, mode, pages, currentPageId, components, accentColor, savedSigs.guide]);

  const currentGreetingSig = useMemo(() => {
    if (loading) return savedSigs.greeting;
    if (mode === "greeting") {
      return JSON.stringify(buildGreetingData(components, accentColor));
    }
    const wc = greetingCacheRef.current;
    return JSON.stringify(buildGreetingData(wc.components, wc.accentColor));
  }, [loading, mode, components, accentColor, savedSigs.greeting]);

  const currentBoardSig = useMemo(() => {
    if (loading) return savedSigs.board;
    if (mode === "board") {
      const folded = foldBoard(boardMain, boardResponses, boardCurrentId, components);
      return JSON.stringify(buildBoardData(folded.main, folded.responses, accentColor));
    }
    const bc = boardCacheRef.current;
    return JSON.stringify(buildBoardData(bc.main, bc.responses, bc.accentColor));
  }, [loading, mode, components, accentColor, boardMain, boardResponses, boardCurrentId, savedSigs.board]);

  const currentSigs = { guide: currentGuideSig, greeting: currentGreetingSig, board: currentBoardSig };
  draftSigRef.current = { mode, sig: currentSigs[mode] };
  // As last drawn: a step answers later, and an edit or a switch of builder made meanwhile counts.
  const live = useRef({ mode, currentPageId, boardCurrentId, sigs: currentSigs, saved: savedSigs });
  live.current = { mode, currentPageId, boardCurrentId, sigs: currentSigs, saved: savedSigs };

  const dirty =
    !loading &&
    (currentGuideSig !== savedSigs.guide ||
      currentGreetingSig !== savedSigs.greeting ||
      currentBoardSig !== savedSigs.board);

  /** The open builder's own publishing state. */
  const publishing = byMode[mode];
  /** What is saved could not be read: nothing may be saved over it before it has been. */
  const unread = !publishing.item;
  /** Unsaved work in the builder on screen: Publish waits for its save. */
  const modeDirty = !loading && currentSigs[mode] !== savedSigs[mode];

  // An untouched starter guide is no unsaved work, so leaving asks nothing, but Save draft is
  // offered so the admin can keep it as a draft as it is.
  const canSave = !unread && (modeDirty || !!publishing.item?.starter);

  // The server picker asks before a switch would drop these edits.
  useUnsavedGuard(dirty);

  useEffect(() => {
    if (!dirty) return;
    const handler = (e: BeforeUnloadEvent) => {
      e.preventDefault();
      e.returnValue = "";
    };
    window.addEventListener("beforeunload", handler);
    return () => window.removeEventListener("beforeunload", handler);
  }, [dirty]);

  const navigateAway = useCallback(
    (path: string) => {
      if (dirty) {
        setPendingNav(path);
        return;
      }
      navigate(path);
    },
    [dirty, navigate]
  );

  // ── Save (DB write + update cache) ─────────────────────────────────────

  /**
   * Take what is saved now for `which` as the state its editor is compared with. The editor
   * itself shows it only while it still holds `seen`: work done since is never replaced.
   */
  const takeContent = (which: BuilderMode, content: GuideData | GreetingData | BoardData | null, seen: string) => {
    const now = live.current;
    const keepScreen = now.sigs[which] !== seen;
    let sig: string;
    if (which === "guide") {
      const cache = hydrateGuide(content as GuideData | null, now.currentPageId);
      sig = JSON.stringify(buildGuideData(cache.pages, cache.accentColor));
      if (!keepScreen && sig !== seen) {
        guideCacheRef.current = cache;
        if (now.mode === "guide") {
          const page = cache.currentPageId ? findPage(cache.pages, cache.currentPageId) : null;
          setPages(cache.pages);
          setCurrentPageId(cache.currentPageId);
          setComponents(page?.content?.components ? [...page.content.components] : []);
          setAccentColor(cache.accentColor);
          setSelectedId(null);
        }
      }
    } else if (which === "board") {
      const cache = hydrateBoard(content as BoardData | null, now.boardCurrentId);
      sig = JSON.stringify(buildBoardData(cache.main, cache.responses, cache.accentColor));
      if (!keepScreen && sig !== seen) {
        boardCacheRef.current = cache;
        if (now.mode === "board") {
          const open = cache.responses.find((r) => r.id === cache.currentId);
          setBoardMain(cache.main);
          setBoardResponses(cache.responses);
          setBoardCurrentId(cache.currentId);
          setComponents([...(open ? open.components : cache.main)]);
          setAccentColor(cache.accentColor);
          setSelectedId(null);
        }
      }
    } else {
      const cache = hydrateGreeting(content as GreetingData | null);
      sig = JSON.stringify(buildGreetingData(cache.components, cache.accentColor));
      if (!keepScreen && sig !== seen) {
        greetingCacheRef.current = cache;
        if (now.mode === "greeting") {
          setComponents([...cache.components]);
          setAccentColor(cache.accentColor);
          setSelectedId(null);
        }
      }
    }
    setSavedSigs((prev) => ({ ...prev, [which]: sig }));
  };

  /** Save the draft of the open builder. Members see nothing of it. */
  const saveDraft = async (which: BuilderMode) => {
    const seen = currentSigs[which];
    let answer: PublishingAnswer<GuideData> | PublishingAnswer<GreetingData> | PublishingAnswer<BoardData>;
    if (which === "guide") {
      let pagesWithCurrent = pages;
      if (currentPageId) {
        pagesWithCurrent = updatePageInTree(pages, currentPageId, (p) => ({
          ...p,
          content: { components: [...components] },
        }));
      }
      answer = await guidePublishing.saveDraft(buildGuideData(pagesWithCurrent, accentColor));
    } else if (which === "board") {
      const folded = foldBoard(boardMain, boardResponses, boardCurrentId, components);
      answer = await boardPublishing.saveDraft(buildBoardData(folded.main, folded.responses, accentColor));
    } else {
      answer = await greetingPublishing.saveDraft(buildGreetingData(components, accentColor));
    }
    // The answer holds what the server stored (auto-generated page ids etc.).
    takeContent(which, answer.content, seen);
    const noun = DRAFT_NOUNS[which];
    if (answer.note) pushToast(`${noun} on ${serverName}: ${answer.note}`, "info");
    else
      pushToast(
        `${noun} draft saved to ${serverName}! Members do not see it until you publish it.`,
        "success",
      );
  };

  /** Publish, recall, restore or clear what is SAVED for the open builder. */
  const actCurrent = async (step: PublishingStep) => {
    const which = mode;
    const now = live.current;
    // The button waits for the save too; this holds for an edit made while it asked.
    if (step === "publish" && now.sigs[which] !== now.saved[which]) throw new Error(PUBLISH_NEEDS_SAVE);
    const answer = await byMode[which].act(step);
    // An untouched editor follows (a cleared guide shows the starter again); unsaved work stays.
    takeContent(which, answer.content, now.saved[which]);
    // Saved, but what follows it did not work: the bar says what, with its button to try again.
    if (answer.outcome && !answer.outcome.ok)
      pushToast(
        `${CONTENT_NAMES[which]} on ${serverName}: ${answer.done.toLowerCase()}, but not everything worked. ${SEE_BAR}`,
        "error",
      );
    else pushToast(`${CONTENT_NAMES[which]} on ${serverName}: ${answer.done.toLowerCase()}.`, "success");
  };

  /** A channel for the board's message. Nothing is saved or sent yet. */
  const pickChannel = async (channelId: string | null) => {
    try {
      await boardPublishing.pick(channelId);
    } catch (err: unknown) {
      pushToast(formatError(err, "The channel could not be picked"), "error");
    }
  };

  /** Update, post, move or remove the board's message. What is published does not change. */
  const runOwnStep = async (key: string) => {
    try {
      const { outcome } = await boardPublishing.ownStep(key);
      const said = `${CONTENT_NAMES.board} on ${serverName}: ${outcome.title}.`;
      pushToast(outcome.ok ? said : `${said} ${SEE_BAR}`, outcome.ok ? "success" : "error");
    } catch (err: unknown) {
      pushToast(formatError(err, "That did not work"), "error");
    }
  };

  const runStep = async (step: PublishingStep) => {
    const held = draftSigRef.current;
    const version = heldVersion(mode);
    try {
      await actCurrent(step);
      refusals.clear();
    } catch (err: unknown) {
      if (!(held && refusals.refuse(err, { ...held, step, version }))) refusals.clear();
      pushToast(formatError(err, "That did not work"), "error");
    }
  };

  /** Show what is saved now in place of what the editor holds (asked first over unsaved work). */
  const loadLatest = async () => {
    const which = mode;
    const seen = live.current.sigs[which];
    // Work done while it loads stays, and the page stays behind: see `Publishing.load`.
    const untouched = () => live.current.sigs[which] === seen;
    try {
      const item = await byMode[which].load(untouched);
      takeContent(which, item.content, seen);
      refusals.clear();
    } catch (err: unknown) {
      pushToast(formatError(err, "The latest version could not be loaded"), "error");
    }
  };

  /** Write what the builder holds (the save itself, also sent again by a Grant press). */
  const saveCurrent = async () => {
    if (!guildId) return;
    await saveDraft(mode);
  };

  const save = async () => {
    if (!guildId) return;
    const held = draftSigRef.current;
    const version = heldVersion(mode);
    setSaving(true);
    setSaveState("saving");
    try {
      await saveCurrent();
      refusals.clear();
      setSaveState("saved");
      setTimeout(() => setSaveState((s) => (s === "saved" ? "idle" : s)), 1500);
    } catch (err: unknown) {
      console.error("Save failed", err);
      // A permission refusal (the engine's 422 detail) is shown in full in the side panel;
      // any other failure keeps the plain toast only.
      if (!(held && refusals.refuse(err, { ...held, step: "save", version }))) refusals.clear();
      pushToast(formatError(err, "Save failed"), "error");
      setSaveState("error");
      setTimeout(() => setSaveState((s) => (s === "error" ? "idle" : s)), 3000);
    } finally {
      setSaving(false);
    }
  };

  const channelNames = useMemo(
    () => Object.fromEntries(channels.map((c) => [c.id, c.name])), [channels]);

  // ── Keyboard shortcuts ─────────────────────────────────────────────────

  // The newest save: the shortcut must send what is on screen, not what was when it was bound.
  const saveRef = useRef(save);
  saveRef.current = save;
  const mayWrite = !saving && !publishing.busy;

  useEffect(() => {
    const isEditableTarget = (el: EventTarget | null): boolean => {
      if (!(el instanceof HTMLElement)) return false;
      const tag = el.tagName;
      return tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT" || el.isContentEditable;
    };

    const onKey = (e: KeyboardEvent) => {
      const mod = e.ctrlKey || e.metaKey;
      // Ctrl/Cmd+S - save (always intercept)
      if (mod && (e.key === "s" || e.key === "S")) {
        e.preventDefault();
        if (mayWrite && errors.length === 0 && canSave) void saveRef.current();
        return;
      }
      // Skip remaining shortcuts when typing in form fields
      if (isEditableTarget(e.target)) return;
      if (simulating) return;

      if (mod && (e.key === "d" || e.key === "D")) {
        if (selectedId) {
          e.preventDefault();
          duplicateComponent(selectedId);
        }
        return;
      }
      if (e.key === "Delete" || e.key === "Backspace") {
        if (selectedId) {
          e.preventDefault();
          deleteComponent(selectedId);
        }
        return;
      }
      if (e.key === "Escape") {
        if (selectedId) {
          e.preventDefault();
          setSelectedId(null);
        }
      }
    };

    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [mayWrite, errors.length, canSave, selectedId, simulating, duplicateComponent, deleteComponent]);

  // ── Render ─────────────────────────────────────────────────────────────

  if (loading) return <div className="loading">Loading builder...</div>;

  return (
    <div className="app-layout app-layout--builder">
      <header className="app-header">
        <div style={{ display: "flex", alignItems: "center", gap: 16 }}>
          {/* The builder lives under Manage beside Settings and Change history,
              so Back returns to this server's settings rather than the member
              home. This page draws its own chrome rather than the shared
              header, so it carries its own way out. */}
          <button
            className="btn btn-secondary"
            onClick={() => navigateAway(adminHref(`/settings/guilds/${guildId}/settings`))}
            style={{ fontSize: 12 }}
          >
            ← Back
          </button>
          {guild && (
            <div className="builder-guild-badge">
              <div className="guild-icon" style={{ width: 28, height: 28, fontSize: 13 }}>
                {guild.icon ? (
                  <img src={`https://cdn.discordapp.com/icons/${guild.id}/${guild.icon}.png?size=64`} alt="" />
                ) : (
                  guild.name[0]
                )}
              </div>
              <span>{guild.name}</span>
            </div>
          )}
          <h1>{BUILDER_NAMES[mode]}</h1>
        </div>
        <div style={{ display: "flex", alignItems: "center", gap: 12 }}>
          <div className="mode-toggle">
            <button className={mode === "guide" ? "active" : ""} onClick={() => switchMode("guide")}>
              {BUILDER_NAMES.guide}
            </button>
            <button className={mode === "greeting" ? "active" : ""} onClick={() => switchMode("greeting")}>
              {BUILDER_NAMES.greeting}
            </button>
            <button className={mode === "board" ? "active" : ""} onClick={() => switchMode("board")}>
              {BUILDER_NAMES.board}
            </button>
          </div>
          <label style={{ display: "flex", alignItems: "center", gap: 6, fontSize: 12, color: "var(--dc-text-muted)" }}>
            Accent
            <ColorControl
              hex
              value={accentColor || (mode === "greeting" ? "#5865f2" : BOARD_DEFAULT_ACCENT)}
              onChange={(v) => setAccentColor(v)}
              style={{ width: 28, height: 28, border: "none", background: "none", cursor: "pointer" }}
            />
          </label>
          <input
            ref={fileInputRef}
            type="file"
            accept=".json"
            style={{ display: "none" }}
            onChange={handleImport}
          />
          <button
            className="btn btn-secondary"
            onClick={() => fileInputRef.current?.click()}
            style={{ fontSize: 12 }}
          >
            Import JSON
          </button>
          <button className="btn btn-secondary" onClick={handleExport} style={{ fontSize: 12 }}>
            Export JSON
          </button>
          {dirty && (
            <span className="dirty-badge" role="status" aria-live="polite">
              Unsaved changes
            </span>
          )}
          <span className="save-tip">
            <button
              className={`btn btn-success save-btn save-btn--${saveState}`}
              onClick={save}
              disabled={!mayWrite || errors.length > 0 || !canSave}
              aria-describedby="save-tip"
            >
              {saveState === "saving"
                ? "Saving…"
                : saveState === "saved"
                  ? "Saved ✓"
                  : saveState === "error"
                    ? "Retry"
                    : canSave
                      ? "Save draft"
                      : unread ? "Not loaded" : "Saved"}
            </button>
            <span id="save-tip" role="tooltip" className="save-tip__text">
              Saves the draft to <strong>{serverName}</strong> (Ctrl+S). Members do not see it until you publish it.
            </span>
          </span>
          <span ref={setPublishingTools} className="builder-publishing" />
        </div>
      </header>

      {unread ? (
        <div className="alert danger" role="alert">
          <p>{`${CONTENT_NAMES[mode]} on ${serverName} could not be loaded, so nothing can be saved here yet.`}</p>
          <button className="btn btn-primary" disabled={!mayWrite} onClick={() => (modeDirty ? setAskLoad(true) : void loadLatest())}>
            Try again
          </button>
        </div>
      ) : (
        <PublishingBar<GuideData | GreetingData | BoardData>
          key={mode}
          toolbar={publishingTools}
          publishing={publishing as Publishing<GuideData | GreetingData | BoardData>}
          dirty={modeDirty}
          serverName={serverName}
          onAct={(step) => void runStep(step)}
          onLoadLatest={() => void loadLatest()}
          nameOf={(id) => memberNames[id]}
          keepHint="Export JSON keeps a copy of it."
          channels={channels}
          channelNames={channelNames}
          onPick={(id) => void pickChannel(id)}
          onOwnStep={(key) => void runOwnStep(key)}
          help={<p><a href={SUPPORT_INVITE_URL} target="_blank" rel="noopener noreferrer">Get help on the support server</a></p>}
        />
      )}

      <DndContext
        sensors={sensors}
        onDragStart={onDragStart}
        onDragMove={onDragTrack}
        onDragOver={onDragTrack}
        onDragEnd={onDragEnd}
        onDragCancel={onDragCancel}
      >
        {!simulating && (
          <div ref={partsRef} className="builder-parts" role="group" aria-label="Part of the builder">
            {([
              ["add", mode === "guide" ? "Add and pages" : mode === "board" ? "Add and responses" : "Add"],
              ["message", "Message"],
              ["settings", showDocs ? "Docs" : "Edit"],
            ] as [BuilderPart, string][]).map(([key, label]) => (
              <button
                key={key}
                type="button"
                data-part={key}
                className={part === key ? "active" : ""}
                aria-pressed={part === key}
                onClick={() => setPart(key)}
              >
                {label}
                {key === "settings" && errors.length > 0 && (
                  <span className="builder-parts__problem">needs a fix</span>
                )}
              </button>
            ))}
          </div>
        )}
        <div
          className={`builder-layout${simulating ? " simulating" : ""}`}
          data-part={part}
          style={{ "--panel-width": `${panelWidth}px` } as React.CSSProperties}
        >
          {/* Left sidebar */}
          {!simulating && (
            <div className="builder-sidebar">
              <ComponentPalette onAdd={addFromList} addDisabled={mode === "guide" && !currentPageId} />
              {mode === "guide" && (
                <PageTreeEditor
                  pages={pages}
                  currentPageId={currentPageId}
                  storageKey={guildId ? `pageTree:collapsed:${guildId}` : undefined}
                  onSelectPage={selectPage}
                  onAddPage={addPage}
                  onDeletePage={deletePage}
                  onDuplicatePage={duplicatePage}
                  onRenamePage={renamePage}
                  onMovePage={movePage}
                  onMovePageTo={movePageTo}
                  onUpdatePageMeta={updatePageMeta}
                />
              )}
              {mode === "board" && (
                <ResponseListEditor
                  responses={boardResponses}
                  currentId={boardCurrentId}
                  usedIds={boardUsedIds}
                  onSelect={selectBoardTarget}
                  onAdd={addBoardResponse}
                  onDelete={deleteBoardResponse}
                  onRename={renameBoardResponse}
                />
              )}
            </div>
          )}

          {/* Center canvas */}
          <div className="builder-canvas-area">
            <div className="builder-toolbar">
              <span style={{ fontSize: 13, color: "var(--dc-text-muted)" }}>
                {simulating
                  ? <>Preview Mode {<span className="sim-badge">LIVE</span>}</>
                  : mode === "guide"
                    ? `Page: ${findPage(pages, currentPageId || "")?.label || "None"}`
                    : mode === "board"
                      ? boardCurrentId === BOARD_MAIN_ID
                        ? "Board message"
                        : `Response: ${boardResponses.find((r) => r.id === boardCurrentId)?.label || boardCurrentId}`
                      : "Greeting Message"}
              </span>
              <button
                className={`btn ${simulating ? "btn-secondary" : "btn-primary"}`}
                onClick={toggleSimulation}
                style={{ fontSize: 12, marginLeft: "auto" }}
              >
                {simulating ? "✏️ Edit" : "▶ Preview"}
              </button>
              {!simulating && (
                <button
                  className={`btn ${showDocs ? "btn-primary" : "btn-secondary"}`}
                  onClick={() => {
                    setShowDocs((v) => !v);
                    if (!showDocs) setPart("settings");
                  }}
                  style={{ fontSize: 12 }}
                >
                  Docs
                </button>
              )}
              {!simulating && (
                <span style={{ fontSize: 12, color: "var(--dc-text-muted)" }}>
                  {components.length}/10 blocks,{" "}
                  <span
                    className={messageSize > MAX_MESSAGE_COMPONENTS ? "builder-count-over" : undefined}
                    title={sizeHint}
                  >
                    {messageSize}/{MAX_MESSAGE_COMPONENTS} components in total
                  </span>
                </span>
              )}
            </div>
            <div
              className="builder-canvas"
              style={{ "--canvas-preview-width": `${canvasWidth}px` } as React.CSSProperties}
            >
              <div className="canvas-preview-container">
                <InheritedAccentContext.Provider value={editorAccent}>
                {simulating ? (
                  <SimulationCanvas
                    mode={mode}
                    pages={latestPages}
                    simulationPageId={simPageId}
                    accentColor={accentColor || "#5865f2"}
                    components={components}
                    onInteract={handleSimInteraction}
                    boardMain={latestBoard.main}
                    boardResponses={latestBoard.responses}
                    openResponseId={simResponseId}
                    onCloseResponse={() => setSimResponseId(null)}
                    boardAccent={accentColor}
                  />
                ) : (
                  <Canvas
                    components={components}
                    selectedId={selectedId}
                    onSelect={setSelectedId}
                    onDelete={deleteComponent}
                    emptyMessage={mode === "guide" && pages.length === 0 ? (
                      <>
                        <span className="builder-wide-only">Create a page first using the left sidebar</span>
                        <span className="builder-narrow-only">Create a page first, under Add and pages</span>
                      </>
                    ) : undefined}
                    dragLabel={
                      activeDragId?.startsWith("palette-") && !(mode === "guide" && !currentPageId)
                        ? paletteLabel(activeDragId)
                        : null
                    }
                    dropIndex={dropIndex}
                  />
                )}
                </InheritedAccentContext.Provider>
                <div className="canvas-resize-handle" onMouseDown={onCanvasResizeStart} />
              </div>
            </div>
          </div>

          {/* Resize handle */}
          <div className="builder-resize-handle" onMouseDown={onResizeStart} />

          {/* Right panel */}
          <div className="builder-panel">
            {refusal && guildId && refusal.mode === mode ? (
              <PermissionProblem<boolean>
                key={`${refusal.step}:${refusal.sig}`}
                detail={refusal.detail}
                guildId={guildId}
                load={refusals.retry(refusal)}
                done={() => true}
                onValue={() => {
                  refusals.clear();
                  if (refusal.step !== "save") return;
                  setSaveState("saved");
                  setTimeout(() => setSaveState((s) => (s === "saved" ? "idle" : s)), 1500);
                }}
              />
            ) : null}
            {simulating ? (
              <div style={{ padding: 16, color: "var(--dc-text-muted)", fontSize: 13, lineHeight: 1.5 }}>
                <h3 style={{ fontSize: 12, textTransform: "uppercase", fontWeight: 700, letterSpacing: "0.02em", marginBottom: 8, color: "var(--dc-text-muted)" }}>
                  Preview Mode
                </h3>
                <p>Interact with the preview to test navigation. Click buttons and select options to simulate the Discord experience.</p>
                <p style={{ marginTop: 8 }}>Click <strong>Edit</strong> to return to the builder.</p>
              </div>
            ) : showDocs ? (
              <DocsPanel mode={mode} />
            ) : (
              <>
                <PropertyPanel
                  component={selectedComponent}
                  mode={mode}
                  pages={pages}
                  channels={channels}
                  roles={roles}
                  boardResponses={boardResponses}
                  onChange={updateComponent}
                />
                <ValidationErrors errors={errors} />
              </>
            )}
          </div>
        </div>

        <DragOverlay>
          {activeDragId && activeDragId.startsWith("palette-") ? (
            <div className="palette-item" style={{ opacity: 0.8 }}>
              {paletteLabel(activeDragId)}
            </div>
          ) : null}
        </DragOverlay>
      </DndContext>

      <ToastStack toasts={toasts} onDismiss={dismissToast} />

      <ConfirmDialog
        open={askLoad}
        title="Load what is saved?"
        message="The unsaved changes on this page are lost."
        confirmLabel="Load it"
        destructive
        onConfirm={() => {
          setAskLoad(false);
          void loadLatest();
        }}
        onCancel={() => setAskLoad(false)}
      />

      <ConfirmDialog
        open={pendingNav !== null}
        title="Unsaved changes"
        message="You have unsaved changes. Leave this page anyway?"
        confirmLabel="Leave"
        cancelLabel="Stay"
        destructive
        onConfirm={() => {
          const path = pendingNav;
          setPendingNav(null);
          if (path) navigate(path);
        }}
        onCancel={() => setPendingNav(null)}
      />
    </div>
  );
}

// ── Helpers ──────────────────────────────────────────────────────────────

/** Stored guide content as the editor holds it, on `keepPage` while the guide still has it. */
function hydrateGuide(content: GuideData | null, keepPage?: string | null): GuideCache {
  const pages = normalizePages(content?.pages ?? []).map(addIdsToPage);
  return {
    pages,
    currentPageId: keepPage && findPage(pages, keepPage) ? keepPage : (pages[0]?.id ?? null),
    accentColor: content?.accent_color as string | undefined,
  };
}

/** Stored board content as the editor holds it, on `keepId` while the board still has it. */
function hydrateBoard(content: BoardData | null, keepId = BOARD_MAIN_ID): BoardCache {
  const responses = (content?.responses || []).map((r) => ({ ...r, components: addIds(r.components || []) }));
  return {
    main: addIds(content?.components || []),
    responses,
    currentId: responses.some((r) => r.id === keepId) ? keepId : BOARD_MAIN_ID,
    accentColor: content?.accent_color as string | undefined,
  };
}

function hydrateGreeting(content: GreetingData | null): GreetingCache {
  return {
    components: addIds(content?.components || []),
    accentColor: content?.accent_color as string | undefined,
  };
}

function buildGuideData(pages: GuidePage[], accentColor?: string): GuideData {
  function cleanPage(page: EditorPage): any {
    const { content, children, noContent, ...rest } = page;
    const result: any = { ...rest };
    if (content?.components && !(noContent && content.components.length === 0)) {
      result.content = { components: stripIds(content.components) };
    }
    if (children && children.length > 0) {
      result.children = children.map(cleanPage);
    }
    return result;
  }
  const result: GuideData = { pages: pages.map(cleanPage) };
  if (accentColor) result.accent_color = accentColor;
  return result;
}

function buildBoardData(
  main: ComponentDef[],
  responses: BoardResponseDraft[],
  accentColor?: string,
): BoardData {
  const data: BoardData = { components: stripIds(main) as any };
  if (accentColor) data.accent_color = accentColor;
  if (responses.length > 0) {
    data.responses = responses.map((r) => {
      const out: BoardResponse = { id: r.id, components: stripIds(r.components) as any };
      if (r.label) out.label = r.label;
      if (r.accent_color !== undefined) out.accent_color = r.accent_color;
      return out;
    });
  }
  return data;
}

function buildGreetingData(components: ComponentDef[], accentColor?: string): GreetingData {
  const data: GreetingData = { components: stripIds(components) as any };
  if (accentColor) data.accent_color = accentColor;
  return data;
}

function stripIds(components: ComponentDef[]): any[] {
  return components.map((c) => {
    const { _id, ...rest } = c;
    if ("components" in rest && Array.isArray((rest as any).components)) {
      (rest as any).components = stripIds((rest as any).components);
    }
    return rest;
  });
}
