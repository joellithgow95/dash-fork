import type { TemplateResult } from "lit";

import type { IconName } from "./icons.ts";
import type { RunStatus } from "./runs.ts";
import type { Store } from "./store.ts";

export const CHAT_PANEL = "chat";
export const INBOX_PANEL = "inbox";
export const THREADS_PANEL = "threads";
export const TIMELINE_PANEL = "timeline";
export const WORKFLOWS_PANEL = "workflows";
export const MEMORIES_PANEL = "memories";
export const WIKI_PANEL = "wiki";
export const ARTIFACTS_PANEL = "artifacts";
export const SOURCES_PANEL = "sources";
export const RULES_PANEL = "rules";
export const APPS_PANEL = "apps";
export const WORKSPACE_PANEL = "workspace";
export const PET_PANEL = "pet";

export const PANEL_ORDER = [
  CHAT_PANEL,
  INBOX_PANEL,
  THREADS_PANEL,
  TIMELINE_PANEL,
  WORKFLOWS_PANEL,
  MEMORIES_PANEL,
  WIKI_PANEL,
  ARTIFACTS_PANEL,
  SOURCES_PANEL,
  RULES_PANEL,
  APPS_PANEL,
  WORKSPACE_PANEL,
  PET_PANEL,
];

export const SECTION_PANELS = {
  artifacts: ARTIFACTS_PANEL,
  memories: MEMORIES_PANEL,
  rules: RULES_PANEL,
  sources: SOURCES_PANEL,
  wiki: WIKI_PANEL,
} as const;

export type SectionView = keyof typeof SECTION_PANELS;

export function sectionPanel(view: string): string | undefined {
  return (SECTION_PANELS as Record<string, string>)[view];
}

export interface PanelDefinition {
  badge?: (store: Store) => number;
  defaultVisible: boolean;
  icon: IconName;
  id: string;
  keepAlive?: boolean;
  label: string;
  pip?: (store: Store) => RunStatus;
  render: () => TemplateResult;
  title?: (store: Store) => string;
}

const registry = new Map<string, PanelDefinition>();

export function registerPanel(definition: PanelDefinition): void {
  registry.set(definition.id, definition);
}

export function panelDefinition(id: string): PanelDefinition | undefined {
  return registry.get(id);
}

export function panelTitle(definition: PanelDefinition, store: Store): string {
  return definition.title?.(store) ?? definition.label;
}

function rank(id: string): number {
  const at = PANEL_ORDER.indexOf(id);
  return at < 0 ? PANEL_ORDER.length : at;
}

export function registeredPanels(): PanelDefinition[] {
  return [...registry.values()].sort((a, b) => rank(a.id) - rank(b.id));
}
