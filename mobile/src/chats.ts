// Separate conversations, like ChatGPT's chat list. Kept in one JSON file in the app's own folder
// (expo-secure-store is only meant for small secrets, and chats grow).
import { Directory, File, Paths } from 'expo-file-system';

export type Msg = {
  id: string;
  who: 'user' | 'nova' | 'system';
  text: string;
  files?: string[];
  image?: string;
  streamed?: boolean;  // arrived piece by piece, so it must not be re-typed on screen
};

export type Chat = {
  id: string;
  title: string;
  at: number;       // last activity, for ordering
  messages: Msg[];
};

const FILE = 'nova-chats.json';
const MAX_CHATS = 60;
const MAX_MESSAGES = 200;  // per chat

function store(): File {
  return new File(Paths.document, FILE);
}

export function newChat(): Chat {
  return { id: `c${Date.now()}`, title: '', at: Date.now(), messages: [] };
}

/** First thing the user said, trimmed — ChatGPT names chats the same way. */
export function titleFor(chat: Chat): string {
  if (chat.title) return chat.title;
  const first = chat.messages.find((m) => m.who === 'user' && m.text.trim());
  if (!first) return 'New chat';
  const text = first.text.trim().replace(/\s+/g, ' ');
  return text.length > 38 ? `${text.slice(0, 38)}…` : text;
}

export async function loadChats(): Promise<Chat[]> {
  try {
    const file = store();
    if (!file.exists) return [];
    const data = JSON.parse(file.textSync()) as Chat[];
    if (!Array.isArray(data)) return [];
    return data.filter((c) => c && Array.isArray(c.messages)).sort((a, b) => b.at - a.at);
  } catch {
    return [];  // unreadable or half-written file: start fresh rather than crash on launch
  }
}

export async function saveChats(chats: Chat[]): Promise<void> {
  try {
    const keep = chats
      .filter((c) => c.messages.length)
      .sort((a, b) => b.at - a.at)
      .slice(0, MAX_CHATS)
      .map((c) => ({ ...c, messages: c.messages.slice(-MAX_MESSAGES) }));
    const dir = new Directory(Paths.document);
    if (!dir.exists) dir.create({ intermediates: true });
    const file = store();
    if (!file.exists) file.create({ overwrite: true });
    file.write(JSON.stringify(keep));
  } catch {
    // out of space or no permission: the chat still works for this session
  }
}

export function upsert(chats: Chat[], chat: Chat): Chat[] {
  const rest = chats.filter((c) => c.id !== chat.id);
  return [{ ...chat, at: Date.now() }, ...rest];
}
