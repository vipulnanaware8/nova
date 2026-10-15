// Nova on the phone: chat + voice, answers from Gemini, actions on the phone. No PC needed.
import { File, Paths } from 'expo-file-system';
import * as ImagePicker from 'expo-image-picker';
import { LinearGradient } from 'expo-linear-gradient';
import * as Speech from 'expo-speech';
import { useCallback, useEffect, useRef, useState } from 'react';
import {
  Alert,
  FlatList,
  Image,
  KeyboardAvoidingView,
  Modal,
  PermissionsAndroid,
  Platform,
  Pressable,
  ScrollView,
  StyleSheet,
  Switch,
  Text,
  TextInput,
  View,
} from 'react-native';

import { useSafeAreaInsets } from 'react-native-safe-area-context';

import NovaPhone, { type NovaEvent } from '../modules/nova-phone';
import { googleSignInStandalone, googleSignOutStandalone } from './googleSignIn';
import { askAlwaysOnPermissions, smsAndCalls } from './phoneLink';
import type { Prefs } from './prefs';
import { FadeIn, GlassCard, Orb, PressScale, ThinkingDots, TypingText, useTheme, type ThemeChoice } from './ui';
import type { Profile } from './Welcome';

type Msg = { id: string; who: 'user' | 'nova' | 'system'; text: string; image?: string };

const CHAT_FILE = 'nova-chat.json';
const DEVANAGARI = /[ऀ-ॿ]/;
const QUICK = [
  { icon: '⏰', text: 'Set an alarm for 6 am' },
  { icon: '🌦️', text: "What's the weather today?" },
  { icon: '📧', text: 'Any important emails?' },
  { icon: '📅', text: "What's on my calendar today?" },
  { icon: '🔦', text: 'Turn on the flashlight' },
  { icon: '🎵', text: 'Play some Arijit Singh songs' },
];

let nextId = 0;
const newId = () => `${Date.now()}-${nextId++}`;

function loadChat(): Msg[] {
  try {
    const f = new File(Paths.document, CHAT_FILE);
    return f.exists ? (JSON.parse(f.textSync()) as Msg[]) : [];
  } catch {
    return [];
  }
}

function saveChat(msgs: Msg[]) {
  try {
    const f = new File(Paths.document, CHAT_FILE);
    if (!f.exists) f.create();
    f.write(JSON.stringify(msgs.slice(-100).map((m) => ({ ...m, image: undefined }))));
  } catch {
    // chat history is a convenience
  }
}

export function Assistant({ profile, prefs, onPrefs, onProfile, onOpenPc }: {
  profile: Profile;
  prefs: Prefs;
  onPrefs: (p: Prefs) => void;
  onProfile: (p: Profile | null) => void;
  onOpenPc: () => void;
}) {
  const { p } = useTheme();
  const insets = useSafeAreaInsets();  // keep clear of the status bar and Android's navigation buttons
  const [msgs, setMsgs] = useState<Msg[]>(loadChat);
  const [input, setInput] = useState('');
  const [status, setStatus] = useState('');
  const [phase, setPhase] = useState<'idle' | 'listening' | 'thinking'>('idle');
  const [settings, setSettings] = useState(false);
  const [level, setLevel] = useState(0);
  const [typingId, setTypingId] = useState<string | null>(null);  // newest Nova reply types itself out
  const list = useRef<FlatList<Msg>>(null);
  const name = 'email' in profile ? profile.name.split(' ')[0] : '';

  const add = useCallback((m: Omit<Msg, 'id'>) => {
    const id = newId();
    if (m.who === 'nova') setTypingId(id);
    setMsgs((prev) => {
      const next = [...prev, { ...m, id }];
      saveChat(next);
      return next;
    });
  }, []);

  // Permissions + voice engine on first open
  useEffect(() => {
    (async () => {
      if (!NovaPhone || Platform.OS !== 'android') return;
      const P = PermissionsAndroid.PERMISSIONS;
      const wanted = [P.RECORD_AUDIO, P.POST_NOTIFICATIONS, P.READ_CONTACTS,
        ...(smsAndCalls ? [P.CALL_PHONE, P.SEND_SMS] : [])];
      const res = await PermissionsAndroid.requestMultiple(wanted);
      if (res[P.RECORD_AUDIO] === 'granted') NovaPhone.startVoice();
      NovaPhone.setAlwaysListening(prefs.alwaysOn);
      if (prefs.alwaysOn && !prefs.alwaysOnAsked) {
        onPrefs({ ...prefs, alwaysOnAsked: true });
        askAlwaysOnPermissions();
      }
    })();
    // once per open
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // Voice requests (mic button / "Hey Nova" while the app is open) report here
  useEffect(() => {
    if (!NovaPhone) return;
    const sub = NovaPhone.addListener('onNova', (e: NovaEvent) => {
      switch (e.type) {
        case 'listening':
          setPhase('listening');
          setStatus(e.text || 'Listening…');
          break;
        case 'thinking':
          setPhase('thinking');
          setStatus('Thinking…');
          break;
        case 'heard':
          add({ who: 'user', text: e.text });
          setPhase('thinking');
          setStatus('Thinking…');
          break;
        case 'tool':
          setStatus(e.text);
          break;
        case 'reply':
          if (e.text !== 'Yes?') add({ who: 'nova', text: e.text });
          setStatus('');
          break;
        case 'confirm':
          Alert.alert('Nova', e.text, [
            { text: 'Deny', style: 'cancel', onPress: () => NovaPhone?.answerConfirm(e.id, false) },
            { text: 'Allow', onPress: () => NovaPhone?.answerConfirm(e.id, true) },
          ], { cancelable: false });
          break;
        case 'level':
          setLevel(Number(e.text) || 0);
          break;
        case 'idle':
          setPhase('idle');
          setStatus('');
          setLevel(0);
          break;
      }
    });
    return () => sub.remove();
  }, [add]);

  useEffect(() => {
    setTimeout(() => list.current?.scrollToEnd({ animated: true }), 80);
  }, [msgs.length]);

  const ask = async (text: string, image?: { base64: string; mime: string; uri: string }) => {
    if (!NovaPhone) return;
    add({ who: 'user', text: text || '📷', image: image?.uri });
    setPhase('thinking');
    setStatus('Thinking…');
    try {
      const reply = await NovaPhone.ask(text, image?.base64 ?? null, image?.mime ?? null);
      add({ who: 'nova', text: reply });
      if (prefs.speak) Speech.speak(reply, { language: DEVANAGARI.test(reply) ? 'hi-IN' : 'en-IN' });
    } catch (e) {
      add({ who: 'system', text: e instanceof Error ? e.message : String(e) });
    } finally {
      setPhase('idle');
      setStatus('');
    }
  };

  const send = (text?: string) => {
    const t = (text ?? input).trim();
    if (!t || phase === 'thinking') return;
    setInput('');
    ask(t);
  };

  const mic = () => {
    if (!NovaPhone) return;
    Speech.stop();
    if (phase !== 'idle') {
      NovaPhone.cancel();
      setPhase('idle');
      setStatus('');
      return;
    }
    if (!NovaPhone.listenNow()) setStatus('Starting the microphone… tap again');
  };

  const camera = async (fromGallery: boolean) => {
    const opts: ImagePicker.ImagePickerOptions = { base64: true, quality: 0.5, mediaTypes: ['images'] };
    let res: ImagePicker.ImagePickerResult;
    if (fromGallery) {
      res = await ImagePicker.launchImageLibraryAsync(opts);
    } else {
      const perm = await ImagePicker.requestCameraPermissionsAsync();
      if (!perm.granted) return;
      res = await ImagePicker.launchCameraAsync(opts);
    }
    const a = res.canceled ? null : res.assets[0];
    if (!a?.base64) return;
    const question = input.trim() || 'What is this? Explain briefly.';
    setInput('');
    ask(question, { base64: a.base64, mime: a.mimeType ?? 'image/jpeg', uri: a.uri });
  };

  const hour = new Date().getHours();
  const greeting = hour < 12 ? 'Good morning' : hour < 17 ? 'Good afternoon' : 'Good evening';

  return (
    <KeyboardAvoidingView style={styles.flex} behavior={Platform.OS === 'ios' ? 'padding' : 'height'}>
      <GlassCard style={[styles.header, { borderColor: p.border, paddingTop: insets.top + 10 }]} radius={0}>
        <View style={styles.headerRow}>
          <Orb size={30} mode={phase} level={level} />
          <View style={{ flex: 1 }}>
            <Text style={[styles.title, { color: p.text }]}>{prefs.assistantName}</Text>
            <Text style={[styles.status, { color: phase === 'idle' ? p.muted : p.accent2 }]} numberOfLines={1}>
              {status || (prefs.alwaysOn ? 'Say “Hey Nova” anytime' : 'Tap 🎤 or type')}
            </Text>
          </View>
          <PressScale onPress={() => setSettings(true)} hitSlop={10} style={[styles.pill, { backgroundColor: p.input }]}>
            <Text style={{ color: p.text, fontSize: 16 }}>⚙︎</Text>
          </PressScale>
        </View>
      </GlassCard>

      <FlatList
        ref={list}
        data={msgs}
        keyExtractor={(m) => m.id}
        contentContainerStyle={{ padding: 14, gap: 10, flexGrow: 1 }}
        ListEmptyComponent={
          <FadeIn style={{ alignItems: 'center', marginTop: 30 }}>
            <Orb size={130} mode={phase} level={level} />
            <Text style={[styles.hello, { color: p.text }]}>{greeting}{name ? `, ${name}` : ''}</Text>
            <Text style={{ color: p.muted, marginBottom: 18 }}>How can I help?</Text>
            <View style={styles.quickWrap}>
              {QUICK.map((q, i) => (
                <FadeIn key={q.text} delay={80 + i * 50}>
                  <PressScale onPress={() => send(q.text)}>
                    <GlassCard style={styles.quick} radius={20}>
                      <Text style={{ fontSize: 22 }}>{q.icon}</Text>
                      <Text style={{ color: p.text, fontSize: 12.5, marginTop: 6, fontWeight: '500' }}>{q.text}</Text>
                    </GlassCard>
                  </PressScale>
                </FadeIn>
              ))}
            </View>
          </FadeIn>
        }
        ListFooterComponent={phase === 'thinking' ? (
          <FadeIn style={{ alignSelf: 'flex-start' }}>
            <View style={[styles.bubble, styles.novaBubble, { backgroundColor: p.bubbleNova, shadowColor: p.shadow }]}>
              <ThinkingDots />
            </View>
          </FadeIn>
        ) : null}
        renderItem={({ item }) =>
          item.who === 'system' ? (
            <Text style={[styles.systemText, { color: p.muted }]}>{item.text}</Text>
          ) : item.who === 'user' ? (
            <FadeIn style={{ alignSelf: 'flex-end', maxWidth: '85%' }}>
              {item.image ? <Image source={{ uri: item.image }} style={styles.photo} /> : null}
              <View style={[styles.bubble, { backgroundColor: p.bubbleUser, borderBottomRightRadius: 6 }]}>
                <Text style={styles.userText}>{item.text}</Text>
              </View>
            </FadeIn>
          ) : (
            <FadeIn style={{ alignSelf: 'flex-start', maxWidth: '85%' }}>
              <View style={[styles.bubble, styles.novaBubble, { backgroundColor: p.bubbleNova, shadowColor: p.shadow }]}>
                <TypingText text={item.text} animate={item.id === typingId}
                  style={{ color: p.text, fontSize: 15.5, lineHeight: 22 }} />
              </View>
            </FadeIn>
          )
        }
      />

      <GlassCard style={[styles.inputBar, { marginBottom: insets.bottom + 10 }]} radius={28} strong>
        <PressScale onPress={() => camera(false)} onLongPress={() => camera(true)} hitSlop={6}
          style={[styles.round, { backgroundColor: p.input }]}>
          <Text style={{ fontSize: 18 }}>📷</Text>
        </PressScale>
        <TextInput
          style={[styles.input, { color: p.text }]}
          value={input}
          onChangeText={setInput}
          placeholder="Ask Nova…"
          placeholderTextColor={p.muted}
          onSubmitEditing={() => send()}
          returnKeyType="send"
        />
        {input.trim() ? (
          <PressScale onPress={() => send()} style={[styles.round, { backgroundColor: p.accent }]}>
            <Text style={{ color: '#fff', fontSize: 18 }}>↑</Text>
          </PressScale>
        ) : (
          <PressScale onPress={mic}>
            <LinearGradient colors={phase === 'idle' ? [p.accent, '#bf5af2'] : [p.danger, '#ff9f0a']} style={styles.round}>
              <Text style={{ color: '#fff', fontSize: 18 }}>{phase === 'idle' ? '🎤' : '■'}</Text>
            </LinearGradient>
          </PressScale>
        )}
      </GlassCard>

      <SettingsSheet visible={settings} onClose={() => setSettings(false)} profile={profile} prefs={prefs}
        onPrefs={onPrefs} onProfile={onProfile} onOpenPc={onOpenPc}
        onClearChat={() => { setMsgs([]); saveChat([]); NovaPhone?.resetChat(); }} />
    </KeyboardAvoidingView>
  );
}

const PERSONAS: { key: Prefs['persona']; label: string }[] = [
  { key: 'friendly', label: 'Friendly' },
  { key: 'formal', label: 'Formal' },
  { key: 'funny', label: 'Funny' },
  { key: 'crisp', label: 'Crisp' },
];

const THEMES: { key: ThemeChoice; label: string }[] = [
  { key: 'system', label: 'Auto' },
  { key: 'light', label: '☀ Light' },
  { key: 'dark', label: '🌙 Dark' },
];

function SettingsSheet({ visible, onClose, profile, prefs, onPrefs, onProfile, onOpenPc, onClearChat }: {
  visible: boolean;
  onClose: () => void;
  profile: Profile;
  prefs: Prefs;
  onPrefs: (p: Prefs) => void;
  onProfile: (p: Profile | null) => void;
  onOpenPc: () => void;
  onClearChat: () => void;
}) {
  const { p } = useTheme();
  const [key, setKey] = useState('');
  const [name, setName] = useState(prefs.assistantName);

  const setPersonality = (assistantName: string, persona: Prefs['persona']) => {
    onPrefs({ ...prefs, assistantName, persona });
    NovaPhone?.setPersonality(assistantName, persona);
  };

  const toggleAlways = (on: boolean) => {
    onPrefs({ ...prefs, alwaysOn: on });
    NovaPhone?.setAlwaysListening(on);
    if (on) askAlwaysOnPermissions();
  };

  const google = async () => {
    try {
      const g = await googleSignInStandalone();
      if (g) {
        NovaPhone?.setGoogleAccount(g.email, g.name);
        onProfile(g);
      }
    } catch (e) {
      Alert.alert('Google sign-in', e instanceof Error ? e.message : String(e));
    }
  };

  const signOut = async () => {
    await googleSignOutStandalone();
    NovaPhone?.setGoogleAccount('', '');
    onClose();
    onProfile(null);
  };

  return (
    <Modal visible={visible} animationType="slide" transparent onRequestClose={onClose}>
      <Pressable style={styles.backdrop} onPress={onClose}>
        <Pressable style={[styles.sheet, { backgroundColor: p.glassStrong, borderColor: p.border }]} onPress={() => {}}>
          <ScrollView>
            <Text style={[styles.sheetTitle, { color: p.text }]}>Settings</Text>

            <Text style={[styles.section, { color: p.muted }]}>ACCOUNT</Text>
            {'email' in profile ? (
              <Text style={{ color: p.text, marginBottom: 6 }}>Signed in as {profile.email}</Text>
            ) : (
              <Pressable onPress={google} style={[styles.rowButton, { borderColor: p.border }]}>
                <Text style={{ color: p.text, fontWeight: '600' }}>G  Continue with Google (Gmail & Calendar)</Text>
              </Pressable>
            )}

            <Text style={[styles.section, { color: p.muted }]}>VOICE</Text>
            <Row p={p} label={'Always listening: "Hey Nova" even when Nova is closed'} value={prefs.alwaysOn} onChange={toggleAlways} />
            <Row p={p} label="Speak replies to typed questions" value={prefs.speak} onChange={(v) => onPrefs({ ...prefs, speak: v })} />

            <Text style={[styles.section, { color: p.muted }]}>PERSONALITY</Text>
            <View style={[styles.segment, { borderColor: p.border, backgroundColor: p.input }]}>
              {PERSONAS.map((t) => (
                <Pressable key={t.key} onPress={() => setPersonality(prefs.assistantName, t.key)}
                  style={[styles.segmentItem, prefs.persona === t.key && { backgroundColor: p.accent }]}>
                  <Text style={{ color: prefs.persona === t.key ? '#fff' : p.text, fontWeight: '600' }}>{t.label}</Text>
                </Pressable>
              ))}
            </View>
            <View style={{ flexDirection: 'row', gap: 8, marginTop: 8 }}>
              <TextInput style={[styles.keyInput, { color: p.text, borderColor: p.border, backgroundColor: p.input, minHeight: 44 }]}
                value={name} onChangeText={setName} placeholder="Assistant name" placeholderTextColor={p.muted} />
              <Pressable onPress={() => setPersonality(name.trim() || 'Nova', prefs.persona)}
                style={[styles.rowButton, { borderColor: p.border, marginTop: 0 }]}>
                <Text style={{ color: p.accent, fontWeight: '700' }}>Rename</Text>
              </Pressable>
            </View>
            <Text style={{ color: p.muted, fontSize: 12, marginTop: 4 }}>The wake word on the phone stays “Hey Nova”.</Text>

            <Text style={[styles.section, { color: p.muted }]}>APPEARANCE</Text>
            <View style={[styles.segment, { borderColor: p.border, backgroundColor: p.input }]}>
              {THEMES.map((t) => (
                <Pressable key={t.key} onPress={() => onPrefs({ ...prefs, theme: t.key })}
                  style={[styles.segmentItem, prefs.theme === t.key && { backgroundColor: p.accent }]}>
                  <Text style={{ color: prefs.theme === t.key ? '#fff' : p.text, fontWeight: '600' }}>{t.label}</Text>
                </Pressable>
              ))}
            </View>

            <Text style={[styles.section, { color: p.muted }]}>GEMINI KEY</Text>
            <View style={{ flexDirection: 'row', gap: 8 }}>
              <TextInput style={[styles.keyInput, { color: p.text, borderColor: p.border, backgroundColor: p.input }]}
                value={key} onChangeText={setKey} placeholder="Paste a new key to replace" placeholderTextColor={p.muted}
                autoCapitalize="none" autoCorrect={false} secureTextEntry />
              <Pressable onPress={() => { if (key.trim().length >= 20) { NovaPhone?.setGeminiKey(key.trim()); setKey(''); Alert.alert('Saved'); } }}
                style={[styles.rowButton, { borderColor: p.border, marginTop: 0 }]}>
                <Text style={{ color: p.accent, fontWeight: '700' }}>Save</Text>
              </Pressable>
            </View>

            <Text style={[styles.section, { color: p.muted }]}>OPTIONAL</Text>
            <Pressable onPress={() => { onClose(); onOpenPc(); }} style={[styles.rowButton, { borderColor: p.border }]}>
              <Text style={{ color: p.text }}>🖥️  Control my PC (needs Nova running on the PC)</Text>
            </Pressable>
            <Pressable onPress={() => { onClearChat(); onClose(); }} style={[styles.rowButton, { borderColor: p.border }]}>
              <Text style={{ color: p.text }}>🧹  Clear chat</Text>
            </Pressable>

            <View style={styles.footer}>
              {'email' in profile ? (
                <Pressable onPress={signOut} hitSlop={10}>
                  <Text style={{ color: p.danger, fontWeight: '600' }}>Sign out</Text>
                </Pressable>
              ) : <View />}
              <Pressable onPress={onClose} hitSlop={10}>
                <Text style={{ color: p.accent, fontWeight: '700' }}>Done</Text>
              </Pressable>
            </View>
          </ScrollView>
        </Pressable>
      </Pressable>
    </Modal>
  );
}

type P = ReturnType<typeof useTheme>['p'];

function Row({ p, label, value, onChange }: { p: P; label: string; value: boolean; onChange: (v: boolean) => void }) {
  return (
    <View style={styles.row}>
      <Text style={{ color: p.text, flex: 1, paddingRight: 10 }}>{label}</Text>
      <Switch value={value} onValueChange={onChange} trackColor={{ true: p.accent, false: p.border }} />
    </View>
  );
}

const styles = StyleSheet.create({
  flex: { flex: 1 },
  header: { paddingTop: 48, paddingHorizontal: 16, paddingBottom: 10, borderWidth: 0, borderRadius: 0, elevation: 0, shadowOpacity: 0 },
  headerRow: { flexDirection: 'row', alignItems: 'center', gap: 12 },
  title: { fontSize: 22, fontWeight: '700', letterSpacing: 0.2 },
  status: { fontSize: 12, marginTop: 1 },
  pill: { borderRadius: 18, width: 36, height: 36, alignItems: 'center', justifyContent: 'center' },
  hello: { fontSize: 30, fontWeight: '700', marginTop: 10, letterSpacing: 0.3 },
  quickWrap: { flexDirection: 'row', flexWrap: 'wrap', justifyContent: 'center', gap: 10 },
  quick: { width: 108, minHeight: 92, paddingVertical: 14, paddingHorizontal: 12 },
  bubble: { borderRadius: 20, paddingHorizontal: 15, paddingVertical: 10 },
  novaBubble: { borderBottomLeftRadius: 6, shadowOpacity: 0.07, shadowRadius: 10, shadowOffset: { width: 0, height: 3 }, elevation: 1 },
  userText: { color: '#fff', fontSize: 15, lineHeight: 21 },
  photo: { width: 200, height: 200, borderRadius: 14, marginBottom: 6, alignSelf: 'flex-end' },
  systemText: { fontSize: 12, textAlign: 'center', marginVertical: 4 },
  inputBar: { flexDirection: 'row', alignItems: 'center', margin: 12, padding: 6, gap: 6 },
  input: { flex: 1, paddingHorizontal: 10, fontSize: 15, minHeight: 44 },
  round: { width: 44, height: 44, borderRadius: 22, alignItems: 'center', justifyContent: 'center' },
  backdrop: { flex: 1, justifyContent: 'flex-end', backgroundColor: 'rgba(0,0,0,0.35)' },
  sheet: { borderTopLeftRadius: 26, borderTopRightRadius: 26, borderWidth: 1, padding: 20, paddingBottom: 34, maxHeight: '88%' },
  sheetTitle: { fontSize: 22, fontWeight: '800', marginBottom: 4 },
  section: { fontSize: 12, fontWeight: '700', marginTop: 18, marginBottom: 8, letterSpacing: 0.6 },
  row: { flexDirection: 'row', alignItems: 'center', paddingVertical: 8 },
  rowButton: { borderWidth: 1, borderRadius: 14, paddingVertical: 12, paddingHorizontal: 14, marginTop: 6 },
  segment: { flexDirection: 'row', borderWidth: 1, borderRadius: 14, padding: 4 },
  segmentItem: { flex: 1, alignItems: 'center', paddingVertical: 8, borderRadius: 10 },
  keyInput: { flex: 1, borderWidth: 1, borderRadius: 14, paddingHorizontal: 12, fontSize: 14 },
  footer: { flexDirection: 'row', justifyContent: 'space-between', marginTop: 24 },
});
