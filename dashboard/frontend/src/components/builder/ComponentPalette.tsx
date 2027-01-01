import { useDraggable } from "@dnd-kit/core";
import type { ComponentType } from "../../api/types";

interface PaletteItemDef {
  type: ComponentType;
  label: string;
  icon: string;
}

const ITEMS: PaletteItemDef[] = [
  { type: "text", label: "Text", icon: "T" },
  { type: "separator", label: "Separator", icon: "-" },
  { type: "section", label: "Section", icon: "☰" },
  { type: "action_row", label: "Action Row", icon: "▣" },
  { type: "container", label: "Container", icon: "☐" },
  { type: "media_gallery", label: "Media Gallery", icon: "🖼" },
];

/** The name a palette item is shown under, from its drag id (`palette-<type>`). */
export function paletteLabel(dragId: string): string {
  const type = dragId.replace(/^palette-/, "");
  return ITEMS.find((item) => item.type === type)?.label ?? type;
}

interface Props {
  /** The Add button a narrow screen has on each item, where the message is not beside the
   *  list and so cannot be dragged to. */
  onAdd: (type: ComponentType) => void;
  /** No page to add to yet. */
  addDisabled?: boolean;
}

function DraggablePaletteItem({ item, onAdd, addDisabled }: Props & { item: PaletteItemDef }) {
  const { attributes, listeners, setNodeRef, isDragging } = useDraggable({
    id: `palette-${item.type}`,
    data: { fromPalette: true, componentType: item.type },
  });

  return (
    <div
      ref={setNodeRef}
      className="palette-item"
      style={{ opacity: isDragging ? 0.5 : 1 }}
      {...listeners}
      {...attributes}
    >
      <span className="icon">{item.icon}</span>
      {item.label}
      <button
        type="button"
        className="btn btn-secondary palette-add builder-narrow-only"
        aria-label={`Add ${item.label}`}
        disabled={addDisabled}
        onClick={() => onAdd(item.type)}
        onPointerDown={(e) => e.stopPropagation()}
        onKeyDown={(e) => e.stopPropagation()}
      >
        Add
      </button>
    </div>
  );
}

export default function ComponentPalette({ onAdd, addDisabled }: Props) {
  return (
    <div className="palette-section">
      <h3>Components</h3>
      {ITEMS.map((item) => (
        <DraggablePaletteItem key={item.type} item={item} onAdd={onAdd} addDisabled={addDisabled} />
      ))}
    </div>
  );
}
