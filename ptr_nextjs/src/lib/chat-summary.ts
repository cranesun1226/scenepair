import type { Inquiry, NextAction, Offer, ThreadSummary } from "./matching-api";
import { dDay, type ChatSectionKey, type StageTone } from "./thread-format";

export type RoomItem = {
  sessionId?: string | null;
  contextCount?: number;
  taskCount?: number;
  archived?: boolean;
  image?: string | null;
  company?: boolean;
  id: string;
  section: ChatSectionKey;
  title: string;
  subtitle: string;
  status: string;
  stage: string;
  stageTone: StageTone;
  result: string;
  mine: boolean;
  dDayLabel: string | null;
  dDayUrgent: boolean;
  lastText: string;
  lastAt: string | null;
  unread: number;
  action: NextAction;
  pinned: boolean;
  offer?: Offer;
  inquiry?: Inquiry;
};
export function summaryItem(row: ThreadSummary): RoomItem {
  const due = row.section === "history" ? null : dDay(row.due_at);
  return {
    id: row.id,
    sessionId: row.session_id,
    contextCount: row.context_count,
    taskCount: row.task_count,
    archived: row.archived,
    image: row.image,
    company: row.company,
    section: row.section,
    title: row.title,
    subtitle: row.subtitle,
    status: row.status,
    stage: row.stage,
    stageTone: row.stage_tone,
    result: row.result,
    mine: row.mine,
    dDayLabel: due?.label || null,
    dDayUrgent: due?.urgent || false,
    lastText: row.last_text,
    lastAt: row.last_at,
    unread: row.unread,
    action: row.next_action,
    pinned: row.pinned,
  };
}

export function conversationRecentFirst(a: RoomItem, b: RoomItem) {
  return (
    new Date(b.lastAt || 0).getTime() - new Date(a.lastAt || 0).getTime() ||
    b.id.localeCompare(a.id)
  );
}

export function recentFirst(a: RoomItem, b: RoomItem) {
  return (
    Number(b.pinned) - Number(a.pinned) ||
    new Date(b.lastAt || 0).getTime() - new Date(a.lastAt || 0).getTime() ||
    b.id.localeCompare(a.id)
  );
}
