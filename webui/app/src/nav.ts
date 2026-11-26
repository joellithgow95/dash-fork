import type { IconName } from "./icons.ts";
import type { View } from "./store.ts";

export interface NavEntry {
  icon: IconName;
  label: string;
  view: View;
}

export interface NavGroup {
  entries: NavEntry[];
  title: string;
}

export const NAV_GROUPS: NavGroup[] = [
  {
    title: "Knowledge",
    entries: [
      { icon: "feed", label: "Sources", view: "sources" },
      { icon: "brain", label: "Memories", view: "memories" },
      { icon: "book", label: "Wiki", view: "wiki" },
      { icon: "doc", label: "Artifacts", view: "artifacts" },
      { icon: "folder", label: "Files", view: "files" },
    ],
  },
  {
    title: "Settings",
    entries: [
      { icon: "apps", label: "Apps", view: "apps" },
      { icon: "shield", label: "Approval rules", view: "rules" },
    ],
  },
];
