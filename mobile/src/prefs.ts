// Small persisted phone-link preferences.
import * as SecureStore from 'expo-secure-store';

export type Prefs = {
  keepConnected: boolean;
  syncNotifications: boolean;
  speak: boolean;
  theme: 'system' | 'light' | 'dark';
  handsFree: boolean;  // say "Hey Nova" while the app is open
  alwaysOn: boolean;   // say "Hey Nova" with the app closed (full app build only)
  alwaysOnAsked: boolean;  // permission walkthrough shown once
  assistantName: string;
  persona: 'friendly' | 'formal' | 'funny' | 'crisp';
};

const KEY = 'nova_prefs';
export const DEFAULT_PREFS: Prefs = { keepConnected: false, syncNotifications: false, speak: true, theme: 'system', handsFree: true, alwaysOn: true, alwaysOnAsked: false, assistantName: 'Nova', persona: 'friendly' };

export async function loadPrefs(): Promise<Prefs> {
  try {
    const raw = await SecureStore.getItemAsync(KEY);
    return raw ? { ...DEFAULT_PREFS, ...JSON.parse(raw) } : DEFAULT_PREFS;
  } catch {
    return DEFAULT_PREFS;
  }
}

export function savePrefs(p: Prefs): Promise<void> {
  return SecureStore.setItemAsync(KEY, JSON.stringify(p));
}
