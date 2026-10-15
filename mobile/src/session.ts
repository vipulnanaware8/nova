// The signed-in session lives in the Android Keystore via expo-secure-store.
import * as SecureStore from 'expo-secure-store';

import type { Session } from './api';

const KEY = 'nova_session';

export async function loadSession(): Promise<Session | null> {
  const raw = await SecureStore.getItemAsync(KEY);
  if (!raw) return null;
  try {
    return JSON.parse(raw) as Session;
  } catch {
    return null;
  }
}

export function saveSession(s: Session): Promise<void> {
  return SecureStore.setItemAsync(KEY, JSON.stringify(s));
}

export function clearSession(): Promise<void> {
  return SecureStore.deleteItemAsync(KEY);
}
