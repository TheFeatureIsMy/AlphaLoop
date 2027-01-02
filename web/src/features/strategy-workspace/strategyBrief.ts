export interface StrategyBriefSection {
  key: string;
  label: string;
  shortLabel: string;
  tone: "origin" | "alpha" | "role" | "default";
  body: string;
}

const KNOWN_TAG_META: Record<
  string,
  { shortLabel: string; tone: StrategyBriefSection["tone"] }
> = {
  由来: { shortLabel: "由来", tone: "origin" },
  背景: { shortLabel: "由来", tone: "origin" },
  怎么赚钱: { shortLabel: "怎么赚", tone: "alpha" },
  盈利逻辑: { shortLabel: "怎么赚", tone: "alpha" },
  核心逻辑: { shortLabel: "怎么赚", tone: "alpha" },
  目的与定位: { shortLabel: "定位", tone: "role" },
  定位: { shortLabel: "定位", tone: "role" },
  目的: { shortLabel: "定位", tone: "role" },
  适用场景: { shortLabel: "定位", tone: "role" },
};

/**
 * Parse structured plain-language strategy descriptions such as:
 *   【由来】...
 *   【怎么赚钱】...
 *   【目的与定位】...
 * Falls back cleanly to a single section for freeform descriptions.
 */
export function parseStrategyBrief(raw?: string | null): StrategyBriefSection[] {
  const text = String(raw ?? "").trim();
  if (!text) return [];

  const regex = /【([^【】]{1,16})】\s*([\s\S]*?)(?=【[^【】]{1,16}】|$)/g;
  const sections: StrategyBriefSection[] = [];
  let match: RegExpExecArray | null;

  while ((match = regex.exec(text)) !== null) {
    const label = match[1].trim();
    const body = match[2].replace(/\s*\n+\s*/g, " ").trim();
    if (!body) continue;
    const meta = KNOWN_TAG_META[label];
    sections.push({
      key: `${label}-${sections.length}`,
      label,
      shortLabel: meta?.shortLabel ?? (label.length > 4 ? label.slice(0, 4) : label),
      tone: meta?.tone ?? "default",
      body,
    });
  }

  if (sections.length > 0) return sections;

  return [
    {
      key: "plain-0",
      label: "简介",
      shortLabel: "简介",
      tone: "default",
      body: text.replace(/\s*\n+\s*/g, " "),
    },
  ];
}

/** Pick the single sharpest plain-language summary line for compact cards (prefers how-it-makes-money). */
export function getPrimaryBriefSummary(sections: StrategyBriefSection[]): string {
  if (sections.length === 0) return "";
  const alpha = sections.find((s) => s.tone === "alpha");
  return (alpha ?? sections[0])?.body ?? "";
}

export function briefToneClasses(tone: StrategyBriefSection["tone"]): string {
  switch (tone) {
    case "origin":
      return "border-info/25 bg-info/10 text-info";
    case "alpha":
      return "border-bull/25 bg-bull-soft text-bull";
    case "role":
      return "border-accent/30 bg-accent-soft text-accent-text";
    default:
      return "border-border bg-surface text-text-2";
  }
}
