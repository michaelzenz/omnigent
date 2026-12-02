import { ArrowDownUpIcon } from "lucide-react";
import { Button } from "@/components/ui/button";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuLabel,
  DropdownMenuRadioGroup,
  DropdownMenuRadioItem,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import type { BoardSort } from "@/hooks/useGlobalHubTasks";
import { cn } from "@/lib/utils";

const SORT_LABELS: Record<BoardSort, string> = {
  default: "Default",
  updates_first: "Updates first",
};

/**
 * The page-header button that picks how the board orders its cards. Default is
 * board order; Updates first puts the cards with news on top, each group in
 * board order. A search keeps the best match first, so the button is off then.
 */
export function BoardSortMenu({
  value,
  searching,
  onChange,
}: {
  value: BoardSort;
  searching: boolean;
  onChange: (sort: BoardSort) => void;
}) {
  const sorted = value !== "default";
  const title = searching
    ? "A search shows the best matches first"
    : `Sort the board: ${SORT_LABELS[value]}`;
  return (
    <DropdownMenu>
      <DropdownMenuTrigger asChild disabled={searching}>
        <Button
          variant="ghost"
          size={sorted ? "sm" : "icon"}
          aria-label={title}
          title={title}
          className={cn(sorted && !searching && "h-8 gap-1.5 bg-muted px-2 text-xs")}
          data-testid="globalhub-sort-button"
        >
          <ArrowDownUpIcon className="size-4" />
          {sorted && !searching && SORT_LABELS[value]}
        </Button>
      </DropdownMenuTrigger>
      <DropdownMenuContent align="end" data-testid="globalhub-sort-menu">
        <DropdownMenuLabel>Sort the board</DropdownMenuLabel>
        <DropdownMenuRadioGroup value={value} onValueChange={(next) => onChange(next as BoardSort)}>
          {(Object.keys(SORT_LABELS) as BoardSort[]).map((sort) => (
            <DropdownMenuRadioItem
              key={sort}
              value={sort}
              data-testid={`globalhub-sort-option-${sort}`}
            >
              {SORT_LABELS[sort]}
            </DropdownMenuRadioItem>
          ))}
        </DropdownMenuRadioGroup>
      </DropdownMenuContent>
    </DropdownMenu>
  );
}
