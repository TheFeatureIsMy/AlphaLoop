import { useState } from "react";
import { SpringPillTabs } from "@/components/clarity/MotionPrimitives";
import { DepthLadder } from "@/components/desk/DepthLadder";
import { TradeTape } from "@/components/desk/TradeTape";

type SidePanelTab = "book" | "tape";

const TABS: ReadonlyArray<{ id: SidePanelTab; label: string }> = [
  { id: "book", label: "盘口" },
  { id: "tape", label: "成交" },
];

/**
 * The market column beside the chart: resting liquidity and recent prints, one at a time. The
 * column is narrow enough that showing both at once would cost the chart its width, so the two
 * panels share it the way an exchange's compact book/trades column does.
 *
 * Only the visible panel is mounted, so the hidden one never polls its venue.
 */
export function MarketSidePanel({
  symbol,
  lastPrice,
  change24h,
  onPickPrice,
}: {
  symbol: string;
  lastPrice: number | null;
  change24h: number | null;
  onPickPrice?: (symbol: string, price: number) => void;
}) {
  const [tab, setTab] = useState<SidePanelTab>("book");

  return (
    <div className="flex h-full min-h-0 flex-col border-t border-border xl:border-l xl:border-t-0">
      <div className="border-b border-border px-2 py-1.5">
        <SpringPillTabs size="sm" value={tab} onChange={setTab} items={TABS} />
      </div>
      <div className="flex min-h-0 flex-1 flex-col">
        {tab === "book" ? (
          <DepthLadder
            symbol={symbol}
            lastPrice={lastPrice}
            change24h={change24h}
            onPickPrice={onPickPrice}
          />
        ) : (
          <TradeTape symbol={symbol} onPickPrice={onPickPrice} />
        )}
      </div>
    </div>
  );
}
