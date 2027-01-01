import { Fragment, type ReactNode } from "react";
import { useDroppable } from "@dnd-kit/core";
import { SortableContext, verticalListSortingStrategy } from "@dnd-kit/sortable";
import type { ComponentDef } from "../../api/types";
import ComponentWrapper from "./ComponentWrapper";
import MessageChrome from "../preview/MessageChrome";

interface Props {
  components: ComponentDef[];
  selectedId: string | null;
  onSelect: (id: string | null) => void;
  onDelete: (id: string) => void;
  emptyMessage?: ReactNode;
  /** Name of the palette item being dragged, while one is; it marks the board as a target. */
  dragLabel?: string | null;
  /** Where that item lands if released now: the position it takes in the list. Null when
   *  it is not over the board (releasing then adds nothing). */
  dropIndex?: number | null;
}

/** The line that shows where a dragged palette item will land. It takes no room in the
 *  layout (see .drop-indicator), so showing it never moves the items around it. */
function DropIndicator({ label }: { label: string }) {
  return (
    <div className="drop-indicator" aria-hidden="true">
      <span className="drop-indicator-label">{label} goes here</span>
    </div>
  );
}

export default function Canvas({
  components,
  selectedId,
  onSelect,
  onDelete,
  emptyMessage,
  dragLabel = null,
  dropIndex = null,
}: Props) {
  const { setNodeRef } = useDroppable({ id: "canvas" });
  const landing = dragLabel !== null && dropIndex !== null;
  const zoneClass =
    "canvas-drop-zone" +
    (dragLabel !== null ? " canvas-drop-zone--armed" : "") +
    (landing ? " canvas-drop-zone--over" : "");

  return (
    <MessageChrome>
      <div className="discord-preview" onClick={() => onSelect(null)}>
        <div ref={setNodeRef} className={zoneClass}>
          {components.length === 0 ? (
            <div className={`canvas-empty${landing ? " canvas-empty--over" : ""}`}>
              {landing ? `Release to add ${dragLabel} here` : emptyMessage || (
                <>
                  <span className="builder-wide-only">Drop components here</span>
                  <span className="builder-narrow-only">Nothing here yet. Add a component under Add.</span>
                </>
              )}
            </div>
          ) : (
            <SortableContext items={components.map((c) => c._id)} strategy={verticalListSortingStrategy}>
              {components.map((comp, index) => (
                <Fragment key={comp._id}>
                  {landing && dropIndex === index && <DropIndicator label={dragLabel!} />}
                  <ComponentWrapper
                    component={comp}
                    isSelected={selectedId === comp._id}
                    onSelect={() => onSelect(comp._id)}
                    onDelete={() => onDelete(comp._id)}
                  />
                </Fragment>
              ))}
              {landing && dropIndex! >= components.length && <DropIndicator label={dragLabel!} />}
            </SortableContext>
          )}
        </div>
      </div>
    </MessageChrome>
  );
}
