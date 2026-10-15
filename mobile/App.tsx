import * as SecureStore from 'expo-secure-store';
import { StatusBar } from 'expo-status-bar';
import { useCallback, useEffect, useState } from 'react';
import { ActivityIndicator, Pressable, Text, View } from 'react-native';
import { SafeAreaProvider } from 'react-native-safe-area-context';

import NovaPhone from './modules/nova-phone';
import { signOut, type Session } from './src/api';
import { Assistant } from './src/Assistant';
import { ErrorBoundary } from './src/ErrorBoundary';
import { HomeScreen } from './src/HomeScreen';
import { DEFAULT_PREFS, loadPrefs, savePrefs, type Prefs } from './src/prefs';
import { clearSession, loadSession, saveSession } from './src/session';
import { SetupScreen } from './src/SetupScreen';
import { GlassBackground, ThemeProvider, useTheme, type ThemeChoice } from './src/ui';
import { KeyScreen, WelcomeScreen, type Profile } from './src/Welcome';

const PROFILE_KEY = 'nova_profile';

export default function App() {
  const [prefs, setPrefs] = useState<Prefs>(DEFAULT_PREFS);
  const [profile, setProfile] = useState<Profile | null | undefined>(undefined);
  const [hasKey, setHasKey] = useState(() => NovaPhone?.hasGeminiKey() ?? false);
  const [pcMode, setPcMode] = useState(!NovaPhone);  // Expo Go has no on-phone brain: PC link only
  const [session, setSession] = useState<Session | null | undefined>(undefined);

  useEffect(() => {
    loadPrefs().then((p) => {
      setPrefs(p);
      NovaPhone?.setPersonality(p.assistantName, p.persona);
      if (p.keepConnected) NovaPhone?.startKeepAlive();  // restart the background PC link if it was on
    });
    SecureStore.getItemAsync(PROFILE_KEY).then((raw) => {
      const p = raw ? (JSON.parse(raw) as Profile) : null;
      setProfile(p);
    });
    loadSession().then(setSession);
  }, []);

  const changePrefs = useCallback((p: Prefs) => {
    setPrefs(p);
    savePrefs(p);
  }, []);
  const setTheme = useCallback((theme: ThemeChoice) => changePrefs({ ...prefs, theme }), [prefs, changePrefs]);

  const changeProfile = useCallback((p: Profile | null) => {
    setProfile(p);
    if (p) SecureStore.setItemAsync(PROFILE_KEY, JSON.stringify(p));
    else SecureStore.deleteItemAsync(PROFILE_KEY);
    if (p && 'email' in p) NovaPhone?.setGoogleAccount(p.email, p.name);
  }, []);

  // ---------------------------------------------------------- optional PC link

  const onPcSignedIn = async (s: Session) => {
    await saveSession(s);
    setSession(s);
  };

  const onPcSignOut = async () => {
    if (session) await signOut(session);
    await clearSession();
    setSession(null);
  };

  let screen: React.ReactNode;
  if (profile === undefined || (pcMode && session === undefined)) {
    screen = <ActivityIndicator style={{ marginTop: 120 }} />;
  } else if (pcMode) {
    screen = (
      <View style={{ flex: 1 }}>
        {session ? (
          <HomeScreen session={session} onSignOut={onPcSignOut} prefs={prefs} onPrefs={changePrefs} />
        ) : (
          <SetupScreen onSignedIn={onPcSignedIn} />
        )}
        {NovaPhone ? <BackToNova onPress={() => setPcMode(false)} /> : null}
      </View>
    );
  } else if (profile === null) {
    screen = <WelcomeScreen onDone={changeProfile} />;
  } else if (!hasKey) {
    screen = <KeyScreen onDone={() => setHasKey(true)} />;
  } else {
    screen = <Assistant profile={profile} prefs={prefs} onPrefs={changePrefs} onProfile={changeProfile} onOpenPc={() => setPcMode(true)} />;
  }

  return (
    <SafeAreaProvider>
      <ThemeProvider choice={prefs.theme} onChange={setTheme}>
        <Shell><ErrorBoundary>{screen}</ErrorBoundary></Shell>
      </ThemeProvider>
    </SafeAreaProvider>
  );
}

function BackToNova({ onPress }: { onPress: () => void }) {
  const { p } = useTheme();
  return (
    <Pressable onPress={onPress} hitSlop={10}
      style={{ position: 'absolute', right: 14, bottom: 84, backgroundColor: p.glassStrong, borderColor: p.border,
        borderWidth: 1, borderRadius: 18, paddingHorizontal: 14, paddingVertical: 8 }}>
      <Text style={{ color: p.accent, fontWeight: '700' }}>← Back to Nova</Text>
    </Pressable>
  );
}

function Shell({ children }: { children: React.ReactNode }) {
  const { p } = useTheme();
  return (
    <GlassBackground>
      <StatusBar style={p.mode === 'dark' ? 'light' : 'dark'} />
      {children}
    </GlassBackground>
  );
}
