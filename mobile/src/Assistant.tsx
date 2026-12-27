// Nova on the phone: chat + voice, answers from Gemini, actions on the phone. No PC needed.
import * as DocumentPicker from 'expo-document-picker';
import * as ImagePicker from 'expo-image-picker';
import { LinearGradient } from 'expo-linear-gradient';
import * as Speech from 'expo-speech';
import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  Alert,
  FlatList,
  Image,
  KeyboardAvoidingView,
  Linking,
  Modal,
  PermissionsAndroid,
  Platform,
  Pressable,
  ScrollView,
  Share,
  StyleSheet,
  Switch,
  Text,
  TextInput,
  View,
} from 'react-native';

import { useSafeAreaInsets } from 'react-native-safe-area-context';

import NovaPhone, { type NovaEvent } from '../modules/nova-phone';
import { deleteFirebaseAccount, firebaseLogout, friendlyError } from './firebaseAuth';
import { googleSignInStandalone, googleSignOutStandalone } from './googleSignIn';
import { DELETE_ACCOUNT_URL, PRIVACY_URL, isPlayBuild, reportUrl } from './support';
import { askAlwaysOnPermissions, smsAndCalls } from './phoneLink';
import type { Prefs } from './prefs';
import { loadChats, newChat, saveChats, titleFor, upsert, type Chat, type Msg } from './chats';
import { Markdown } from './markdown';
import { FadeIn, GlassCard, Orb, PressScale, ThinkingDots, useTheme, type ThemeChoice } from './ui';
import type { Profile } from './Welcome';

type FileInfo = { uri: string; name: string; mime: string; size: number };


const fileIcon = (name: string) => /\.(png|jpe?g|webp|gif|heic)$/i.test(name) ? '🖼️' : /\.pdf$/i.test(name) ? '📕'
  : /\.(docx?|odt|txt|md|rtf)$/i.test(name) ? '📝' : /\.(xlsx?|csv|ods)$/i.test(name) ? '📊'
  : /\.(pptx?|odp)$/i.test(name) ? '📽️' : /\.(mp3|wav|m4a|aac|ogg|opus|flac)$/i.test(name) ? '🎵'
  : /\.(mp4|mov|mkv|webm|3gp|avi)$/i.test(name) ? '🎬' : '📄';


const DEVANAGARI = /[ऀ-ॿ]/;
const QUICK = [
  { icon: '⏰', text: 'Set an alarm for 6 am' },
  { icon: '🌦️', text: "What's the weather today?" },
  isPlayBuild ? { icon: '📰', text: "Today's top news" } : { icon: '📧', text: 'Any important emails?' },
  { icon: '📅', text: "What's on my calendar today?" },
  { icon: '🔦', text: 'Turn on the flashlight' },
  { icon: '🎵', text: 'Play some Arijit Singh songs' },
];

let nextId = 0;
const newId = () => `${Date.now()}-${nextId++}`;


export function Assistant({ profile, prefs, onPrefs, onProfile, onOpenPc }: {
  profile: Profile;
  prefs: Prefs;
  onPrefs: (p: Prefs) => void;
  onProfile: (p: Profile | null) => void;
  onOpenPc: () => void;
}) {
  const { p } = useTheme();
  const insets = useSafeAreaInsets();  // keep clear of the status bar and Android's navigation buttons
  const [msgs, setMsgs] = useState<Msg[]>([]);
  const [chats, setChats] = useState<Chat[]>([]);   // every past conversation, newest first
  const [chat, setChat] = useState<Chat>(newChat);  // the one on screen
  const [drawer, setDrawer] = useState(false);
  const [input, setInput] = useState('');
  const [status, setStatus] = useState('');
  const [phase, setPhase] = useState<'idle' | 'listening' | 'thinking'>('idle');
  const [settings, setSettings] = useState(false);
  const [level, setLevel] = useState(0);
  const streaming = useRef<string | null>(null);  // id of the answer currently arriving piece by piece
  const [pending, setPending] = useState<FileInfo[]>([]);  // files attached to the next message
  const list = useRef<FlatList<Msg>>(null);
  const name = 'email' in profile ? profile.name.split(' ')[0] : '';

  const add = useCallback((m: Omit<Msg, 'id'>) => {
    const id = newId();
    setMsgs((prev) => [...prev, { ...m, id }]);
    return id;
  }, []);

  /** Text arriving piece by piece: start the answer on the first chunk, then grow it. */
  const addChunk = useCallback((piece: string) => {
    setMsgs((prev) => {
      const id = streaming.current;
      if (id && prev.some((m) => m.id === id)) {
        return prev.map((m) => (m.id === id ? { ...m, text: m.text + piece } : m));
      }
      const fresh = newId();
      streaming.current = fresh;
      return [...prev, { id: fresh, who: 'nova' as const, text: piece, streamed: true }];
    });
  }, []);

  /** The whole answer is in: settle the streamed message, or add it if nothing streamed. */
  const finish = useCallback((text: string): boolean => {
    const id = streaming.current;
    streaming.current = null;
    if (!id) return false;
    setMsgs((prev) => prev.map((m) => (m.id === id ? { ...m, text } : m)));
    return true;
  }, []);

  // load the saved conversations once, and open the most recent one
  useEffect(() => {
    loadChats().then((saved) => {
      setChats(saved);
      if (saved.length) {
        setChat(saved[0]);
        setMsgs(saved[0].messages);
      }
    });
  }, []);

  // the conversation on screen, folded into the saved list (worked out, not stored twice)
  const allChats = useMemo(
    () => (msgs.length ? upsert(chats, { ...chat, messages: msgs }) : chats),
    [chats, chat, msgs],
  );

  // write to the file a moment after the last change - an effect's job is exactly this sort of outside work
  useEffect(() => {
    if (!msgs.length) return undefined;
    const timer = setTimeout(() => saveChats(allChats), 400);
    return () => clearTimeout(timer);
  }, [allChats, msgs.length]);

  const openChat = useCallback((c: Chat) => {
    streaming.current = null;
    setChat(c);
    setMsgs(c.messages);
    setDrawer(false);
    NovaPhone?.resetChat();  // the brain starts this conversation fresh
  }, []);

  const startChat = useCallback(() => {
    openChat(newChat());
  }, [openChat]);

  const deleteChat = useCallback((id: string) => {
    setChats((prev) => {
      const next = prev.filter((c) => c.id !== id);
      saveChats(next);
      return next;
    });
    if (chat.id === id) {
      setChat(newChat());
      setMsgs([]);
      NovaPhone?.resetChat();
    }
  }, [chat.id]);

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
        case 'chunk':  // the answer as the model writes it
          setStatus('');
          addChunk(e.text);
          break;
        case 'reply':
          if (!finish(e.text) && e.text !== 'Yes?') add({ who: 'nova', text: e.text });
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
        case 'image':  // a picture Nova made (saved in the gallery)
          add({ who: 'nova', text: 'Saved to your gallery › Pictures › Nova', image: e.text });
          break;
        case 'idle':
          setPhase('idle');
          setStatus('');
          setLevel(0);
          break;
      }
    });
    return () => sub.remove();
  }, [add, addChunk, finish]);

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
      if (!finish(reply)) add({ who: 'nova', text: reply });
      if (prefs.speak) Speech.speak(reply, { language: DEVANAGARI.test(reply) ? 'hi-IN' : 'en-IN' });
    } catch (e) {
      streaming.current = null;
      add({ who: 'system', text: e instanceof Error ? e.message : String(e) });
    } finally {
      setPhase('idle');
      setStatus('');
    }
  };

  // ------------------------------------------------- what you can do with a message
  const copy = (text: string) => {
    NovaPhone?.copyText(text);
    setStatus('Copied');
    setTimeout(() => setStatus((s) => (s === 'Copied' ? '' : s)), 1200);
  };

  const shareText = (text: string) => {
    Share.share({ message: text }).catch(() => {});
  };

  /** Ask the same question again: drop this answer and everything after it. */
  const retry = (id: string) => {
    const at = msgs.findIndex((m) => m.id === id);
    if (at < 1 || phase === 'thinking') return;
    const question = [...msgs.slice(0, at)].reverse().find((m) => m.who === 'user');
    if (!question) return;
    setMsgs(msgs.slice(0, at));
    ask(question.text);
  };

  /** Put an earlier question back in the box to change it; the rest of the chat goes. */
  const edit = (id: string) => {
    const at = msgs.findIndex((m) => m.id === id);
    if (at < 0 || phase === 'thinking') return;
    setInput(msgs[at].text);
    setMsgs(msgs.slice(0, at));
  };

  const stop = () => {
    NovaPhone?.cancel();
    streaming.current = null;
    setPhase('idle');
    setStatus('');
  };

  const send = (text?: string) => {
    const t = (text ?? input).trim();
    if ((!t && !pending.length) || phase === 'thinking') return;
    setInput('');
    if (pending.length) {
      const files = pending;
      setPending([]);
      askFiles(t, files);
    } else ask(t);
  };

  const askFiles = async (text: string, files: FileInfo[]) => {
    if (!NovaPhone) return;
    add({ who: 'user', text, files: files.map((f) => f.name) });
    setPhase('thinking');
    setStatus(`Reading ${files.length} file${files.length > 1 ? 's' : ''}…`);
    try {
      const reply = await NovaPhone.askFiles(text, JSON.stringify(files));
      if (!finish(reply)) add({ who: 'nova', text: reply });
      if (prefs.speak) Speech.speak(reply, { language: DEVANAGARI.test(reply) ? 'hi-IN' : 'en-IN' });
    } catch (e) {
      add({ who: 'system', text: e instanceof Error ? e.message : String(e) });
    } finally {
      setPhase('idle');
      setStatus('');
    }
  };

  const attach = async () => {
    const res = await DocumentPicker.getDocumentAsync({ type: '*/*', multiple: true, copyToCacheDirectory: true });
    if (res.canceled) return;
    setPending((prev) => [...prev, ...res.assets.map((a) => ({
      uri: a.uri, name: a.name, mime: a.mimeType ?? 'application/octet-stream', size: a.size ?? -1,
    }))]);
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
          <PressScale onPress={() => setDrawer(true)} hitSlop={10} style={[styles.pill, { backgroundColor: p.input }]}
            accessibilityLabel="Your chats">
            <Text style={{ color: p.text, fontSize: 15 }}>☰</Text>
          </PressScale>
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
        ) : undefined}
        renderItem={({ item }) =>
          item.who === 'system' ? (
            <Text style={[styles.systemText, { color: p.muted }]}>{item.text}</Text>
          ) : item.who === 'user' ? (
            <FadeIn style={{ alignSelf: 'flex-end', maxWidth: '85%' }}>
              {item.image ? <Image source={{ uri: item.image }} style={styles.photo} /> : null}
              <Pressable onLongPress={() => edit(item.id)} delayLongPress={350}>
                <View style={[styles.bubble, { backgroundColor: p.bubbleUser, borderBottomRightRadius: 6 }]}>
                  {item.files?.map((f) => <Text key={f} style={styles.fileLine} numberOfLines={1}>{fileIcon(f)} {f}</Text>)}
                  {item.text ? <Text style={styles.userText}>{item.text}</Text> : null}
                </View>
              </Pressable>
            </FadeIn>
          ) : (
            <FadeIn style={{ alignSelf: 'flex-start', maxWidth: '85%' }}>
              <View style={[styles.bubble, styles.novaBubble, { backgroundColor: p.bubbleNova, shadowColor: p.shadow }]}>
                {item.image ? <Image source={{ uri: item.image }} style={styles.picture} resizeMode="cover" /> : null}
                <Markdown text={item.text} />
              </View>
              {item.text ? (
                <View style={styles.actions}>
                  <Pressable hitSlop={8} onPress={() => copy(item.text)} accessibilityLabel="Copy answer">
                    <Text style={[styles.action, { color: p.muted }]}>⧉ Copy</Text>
                  </Pressable>
                  <Pressable hitSlop={8} onPress={() => retry(item.id)} accessibilityLabel="Ask again">
                    <Text style={[styles.action, { color: p.muted }]}>↻ Retry</Text>
                  </Pressable>
                  <Pressable hitSlop={8} onPress={() => shareText(item.text)} accessibilityLabel="Share answer">
                    <Text style={[styles.action, { color: p.muted }]}>↗ Share</Text>
                  </Pressable>
                  <Pressable hitSlop={8} onPress={() => Linking.openURL(reportUrl(item.text))}
                    accessibilityLabel="Report this answer">
                    <Text style={[styles.action, { color: p.muted }]}>⚑ Report</Text>
                  </Pressable>
                </View>
              ) : null}
            </FadeIn>
          )
        }
      />

      {pending.length ? (
        <ScrollView horizontal style={styles.chips} contentContainerStyle={{ gap: 6, paddingHorizontal: 14 }}
          showsHorizontalScrollIndicator={false}>
          {pending.map((f, i) => (
            <Pressable key={f.uri} onPress={() => setPending((prev) => prev.filter((_, j) => j !== i))}
              style={[styles.chip, { backgroundColor: p.input, borderColor: p.border }]}>
              <Text style={{ color: p.text, fontSize: 13 }} numberOfLines={1}>{fileIcon(f.name)} {f.name}  ✕</Text>
            </Pressable>
          ))}
        </ScrollView>
      ) : null}
      <GlassCard style={[styles.inputBar, { marginBottom: insets.bottom + 10 }]} radius={28} strong>
        <PressScale onPress={attach} hitSlop={6} style={[styles.round, { backgroundColor: p.input }]}>
          <Text style={{ fontSize: 18 }}>📎</Text>
        </PressScale>
        <PressScale onPress={() => camera(false)} onLongPress={() => camera(true)} hitSlop={6}
          style={[styles.round, { backgroundColor: p.input }]}>
          <Text style={{ fontSize: 18 }}>📷</Text>
        </PressScale>
        <TextInput
          style={[styles.input, { color: p.text }]}
          value={input}
          onChangeText={setInput}
          placeholder={pending.length ? 'Ask about the files…' : 'Ask Nova, or “draw a…”'}
          placeholderTextColor={p.muted}
          onSubmitEditing={() => send()}
          returnKeyType="send"
        />
        {phase === 'thinking' ? (
          <PressScale onPress={stop} style={[styles.round, { backgroundColor: p.danger }]}
            accessibilityLabel="Stop">
            <Text style={{ color: '#fff', fontSize: 15 }}>■</Text>
          </PressScale>
        ) : input.trim() || pending.length ? (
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

      <Modal visible={drawer} animationType="slide" transparent onRequestClose={() => setDrawer(false)}>
        <Pressable style={styles.drawerBack} onPress={() => setDrawer(false)}>
          <Pressable style={[styles.drawer, { backgroundColor: p.glassStrong, paddingTop: insets.top + 14 }]}
            onPress={(e) => e.stopPropagation()}>
            <View style={styles.headerRow}>
              <Text style={[styles.title, { color: p.text, flex: 1 }]}>Your chats</Text>
              <PressScale onPress={startChat} style={[styles.pill, { backgroundColor: p.accent }]}>
                <Text style={{ color: '#fff', fontSize: 13, fontWeight: '600' }}>+ New</Text>
              </PressScale>
            </View>
            <ScrollView style={{ marginTop: 6 }}>
              {allChats.length === 0 ? (
                <Text style={{ color: p.muted, paddingVertical: 14 }}>Nothing saved yet.</Text>
              ) : allChats.map((c) => (
                <View key={c.id} style={[styles.drawerRow, { borderBottomWidth: 1, borderBottomColor: p.border }]}>
                  <Pressable style={{ flex: 1 }} onPress={() => openChat(c)}>
                    <Text numberOfLines={1}
                      style={{ color: c.id === chat.id ? p.accent : p.text, fontSize: 14.5, fontWeight: c.id === chat.id ? '600' : '400' }}>
                      {titleFor(c)}
                    </Text>
                    <Text style={{ color: p.muted, fontSize: 11, marginTop: 2 }}>
                      {new Date(c.at).toLocaleDateString()} · {c.messages.length} messages
                    </Text>
                  </Pressable>
                  <Pressable hitSlop={10} onPress={() => deleteChat(c.id)} accessibilityLabel="Delete chat">
                    <Text style={{ color: p.muted, fontSize: 15 }}>🗑</Text>
                  </Pressable>
                </View>
              ))}
            </ScrollView>
          </Pressable>
        </Pressable>
      </Modal>

      <SettingsSheet visible={settings} onClose={() => setSettings(false)} profile={profile} prefs={prefs}
        onPrefs={onPrefs} onProfile={onProfile} onOpenPc={onOpenPc}
        onClearChat={startChat} />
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
  const [usePc, setUsePc] = useState(() => NovaPhone?.pcBrainEnabled() ?? true);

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
    await firebaseLogout();
    NovaPhone?.setGoogleAccount('', '');
    onClose();
    onProfile(null);
  };

  // Google Play: users must be able to delete their account and data from inside the app
  const deleteAccount = () => {
    Alert.alert('Delete account and data?',
      'This deletes your Nova account, your saved memories and chat history on this phone, and signs you out. It cannot be undone.',
      [{ text: 'Cancel', style: 'cancel' }, {
        text: 'Delete', style: 'destructive', onPress: async () => {
          try {
            await deleteFirebaseAccount();
          } catch (e) {
            if ((e as { code?: string })?.code === 'auth/requires-recent-login') {
              Alert.alert('Please sign in again', 'For your safety, sign out, sign in again and then delete the account.');
              return;
            }
            Alert.alert('Delete account', friendlyError(e));
            return;
          }
          NovaPhone?.wipeData();
          onClearChat();
          await googleSignOutStandalone();
          await firebaseLogout();
          onClose();
          onProfile(null);
          Alert.alert('Deleted', 'Your account and data are gone.');
        },
      }]);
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

            <Text style={[styles.section, { color: p.muted }]}>ONE BRAIN</Text>
            <Row p={p} label="Use Nova on my PC when it's on (same memory, skills and PC control; sign in with the same account on the PC)"
              value={usePc} onChange={(v) => { setUsePc(v); NovaPhone?.setUsePc(v); }} />

            <Text style={[styles.section, { color: p.muted }]}>OPTIONAL</Text>
            <Pressable onPress={() => { onClose(); onOpenPc(); }} style={[styles.rowButton, { borderColor: p.border }]}>
              <Text style={{ color: p.text }}>🖥️  Control my PC (needs Nova running on the PC)</Text>
            </Pressable>
            <Pressable onPress={() => { onClearChat(); onClose(); }} style={[styles.rowButton, { borderColor: p.border }]}>
              <Text style={{ color: p.text }}>🧹  Clear chat</Text>
            </Pressable>

            <Text style={[styles.section, { color: p.muted }]}>PRIVACY</Text>
            <Pressable onPress={() => Linking.openURL(PRIVACY_URL)} style={[styles.rowButton, { borderColor: p.border }]}>
              <Text style={{ color: p.text }}>🔒  Privacy policy</Text>
            </Pressable>
            <Pressable onPress={deleteAccount} style={[styles.rowButton, { borderColor: p.border }]}>
              <Text style={{ color: p.danger, fontWeight: '600' }}>🗑️  Delete my account and data</Text>
            </Pressable>
            <Pressable onPress={() => Linking.openURL(DELETE_ACCOUNT_URL)} hitSlop={6}>
              <Text style={{ color: p.muted, fontSize: 12, marginTop: 4 }}>How account deletion works</Text>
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
  actions: { flexDirection: 'row', gap: 14, marginLeft: 14, marginTop: 4, flexWrap: 'wrap' },
  action: { fontSize: 11.5 },
  drawerBack: { flex: 1, flexDirection: 'row', backgroundColor: 'rgba(0,0,0,0.35)' },
  drawer: { flex: 1, marginRight: 70, paddingHorizontal: 16, paddingBottom: 20 },
  drawerRow: { flexDirection: 'row', alignItems: 'center', paddingVertical: 12, paddingHorizontal: 4, gap: 10 },
  report: { alignSelf: 'flex-start', paddingHorizontal: 8, paddingTop: 3 },
  novaBubble: { borderBottomLeftRadius: 6, shadowOpacity: 0.07, shadowRadius: 10, shadowOffset: { width: 0, height: 3 }, elevation: 1 },
  userText: { color: '#fff', fontSize: 15, lineHeight: 21 },
  photo: { width: 200, height: 200, borderRadius: 14, marginBottom: 6, alignSelf: 'flex-end' },
  picture: { width: 260, height: 260, borderRadius: 14, marginBottom: 8 },
  fileLine: { color: '#fff', fontSize: 13.5, opacity: 0.95, marginBottom: 3 },
  chips: { flexGrow: 0, marginBottom: -4 },
  chip: { borderWidth: 1, borderRadius: 14, paddingHorizontal: 10, paddingVertical: 6, maxWidth: 220 },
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
