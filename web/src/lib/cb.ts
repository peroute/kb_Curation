import type { Change } from "./api";
import type { SnState, WordSeg } from "./sn";

/** Types for the Chatbot section: the chatbot's own knowledge base and its links to KB Curation. */
export type CbKind = "update" | "new" | "remove";
export type CbArticle = { id: number; number: string | null; title: string; status: SnState; internal: boolean; category: string | null };
export type CbEntry = {
  id: number; status: "live" | "proposed" | "removed" | "declined"; title: string; excerpt: string; category_id: number | null; category: string | null;
  kind: CbKind | null; reason: string | null; edited: boolean; detected_at: string | null; match: "exact" | "close" | "person" | "new" | null;
  article: CbArticle | null; revision: number; reviewer: string | null; reviewed_at: string | null; updated_at: string;
};
export type CbEntryDetail = CbEntry & {
  content: string | null; proposed: { title: string | null; content: string | null } | null; word_diff: WordSeg[] | null; article_diff: WordSeg[] | null;
  in_step: boolean; next_id: number | null;
  history: { id: number; action: string; actor: string; detail: { note?: string; match?: string; kept_wording?: boolean }; created_at: string }[];
};
export type CbCategory = {
  id: number; name: string; origin: "curation" | "document"; linked_by: string; entries: number; waiting: number;
  links: { id: number; path: string }[]; not_in_chatbot: number;
};
export type CbCategories = { categories: CbCategory[]; curation_categories: { id: number; path: string }[] };
export type CbOverview = {
  entries: number; follows_article: number; waiting: number; categories: number; is_admin: boolean; unpublished: number;
  imported: { at: string; by: string; entries?: number; matched?: number } | null;
  published: { number: number; created_at: string; created_by: string } | null;
};
export type CbDraft = { base_version: number | null; next_version: number; changes: Change[]; counts: { added: number; modified: number; removed: number }; total: number; waiting_review: number };
export type CbVersion = { id: number; number: number; note: string; created_by: string; created_at: string; stats: { added?: number; modified?: number; removed?: number; total?: number } };

export const CB_KIND: Record<CbKind, { label: string; tone: "amber" | "violet" | "orange" }> = {
  update: { label: "Update", tone: "amber" },
  new: { label: "New entry", tone: "violet" },
  remove: { label: "Removal", tone: "orange" },
};
export const CB_HISTORY: Record<string, string> = {
  imported: "Loaded from the chatbot document", proposed_update: "Update proposed from KB Curation", proposed_new: "Proposed as a new entry",
  proposed_remove: "Removal proposed (article retired)", approved_update: "Update approved", approved_new: "Added to the chatbot KB",
  approved_remove: "Removed from the chatbot KB", rejected_update: "Update turned down", rejected_new: "Not added", kept: "Kept; no longer follows the article",
  edited: "Proposed text edited", moved: "Moved to another category", relinked: "Linked article changed", withdrawn: "Proposal withdrawn (article retired)",
  removal_withdrawn: "Removal withdrawn (article published again)",
};
