import { useId } from "react";
import { Switch } from "@/components/ui/switch";
import { cn } from "@/lib/utils";

/**
 * The switch, labeled "Hide resolved", that hides the board's agent-resolved
 * tasks and keeps the active and idle ones, also in a search.
 */
export function HideResolvedToggle({
  checked,
  onCheckedChange,
}: {
  checked: boolean;
  onCheckedChange: (checked: boolean) => void;
}) {
  const id = useId();
  return (
    <div className="flex shrink-0 items-center gap-1.5 pl-1" data-testid="globalhub-hide-resolved">
      <Switch
        id={id}
        size="sm"
        checked={checked}
        onCheckedChange={onCheckedChange}
        componentId="globalhub_board.hide_resolved"
        data-testid="globalhub-hide-resolved-switch"
      />
      <label
        htmlFor={id}
        className={cn(
          "cursor-pointer text-xs font-medium whitespace-nowrap",
          checked ? "text-foreground" : "text-muted-foreground",
        )}
      >
        Hide resolved
      </label>
    </div>
  );
}
