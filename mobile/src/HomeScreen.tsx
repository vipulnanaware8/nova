import {
  AudioModule,
  RecordingPresets,
  setAudioModeAsync,
  useAudioRecorder,
  useAudioRecorderState,
} from 'expo-audio';
import { File } from 'expo-file-system';
import { LinearGradient } from 'expo-linear-gradient';
import * as Speech from 'expo-speech';
import { useCallback, useEffect, useRef, useState } from 'react';
import {
  Alert,
  AppState,
  FlatList,
  KeyboardAvoidingView,
  Platform,
  Pressable,
  ScrollView,
  StyleSheet,
  Text,
  TextInput,
  View,
} from 'react-native';

import { useSafeAreaInsets } from 'react-native-safe-area-context';

import NovaPhone from '../modules/nova-phone';
import { listDevices, type Device, type Session } from './api';
import { PhoneLinkPanel } from './PhoneLinkPanel';
import { handlePhoneAction } from './phoneLink';
import type { Prefs } from './prefs';
import { FadeIn, GlassCard, Orb, useTheme, Waveform } from './ui';
import { startRecording, useHandsFree } from './useHandsFree';
import { useNovaSocket, type ServerMessage } from './useNovaSocket';

type Bubble = { id: string; who: 'user' | 'nova' | 'system'; text: string; pending?: boolean };

const newId = () => Date.now().toString(36) + Math.random().toString(36).slice(2, 8);
const DEVANAGARI = /[ऀ-ॿ]/;

const QUICK = [
  { icon: '📅', label: 'My day', text: "What's on my calendar today and do I have any reminders?" },
  { icon: '📝', label: 'What did I do?', text: 'What did I do today?' },
  { icon: '🎵', label: 'Music', text: 'Play some relaxing music on YouTube' },
  { icon: '⏯', label: 'Pause/Play', text: 'pause' },
  { icon: '🔒', label: 'Lock PC', text: 'lock my pc' },
  { icon: '🔉', label: 'Volume 30', text: 'set volume to 30' },
  { icon: '📸', label: 'Screenshot', text: 'take a screenshot' },
];

function greeting(name: string) {
  const h = new Date().getHours();
  return `Good ${h < 12 ? 'morning' : h < 17 ? 'afternoon' : 'evening'}, ${name.split(' ')[0]}`;
}

/** expo-audio metering is reported in dBFS (about -60 quiet .. 0 loud); map to 0..1 for the waveform. */
const meterToLevel = (db?: number) => (db === undefined ? 0 : Math.max(0, Math.min(1, (db + 55) / 45)));

export function HomeScreen({ session, onSignOut, prefs, onPrefs }: {
  session: Session; onSignOut: () => void; prefs: Prefs; onPrefs: (p: Prefs) => void;
}) {
  const { p } = useTheme();
  const insets = useSafeAreaInsets();
  const [pcs, setPcs] = useState<Device[]>([]);
  const [target, setTarget] = useState<string | null>(null);
  const [messages, setMessages] = useState<Bubble[]>([]);
  const [input, setInput] = useState('');
  const [panelOpen, setPanelOpen] = useState(false);
  const [waiting, setWaiting] = useState(false);
  const [speaking, setSpeaking] = useState(false);
  const [manual, setManual] = useState(false);
  const [, setMicReady] = useState(false);
  const [appActive, setAppActive] = useState(AppState.currentState === 'active');
  const handsFreeIds = useRef(new Set<string>());
  const speak = prefs.speak;
  const pcsRef = useRef<Device[]>([]);
  const listRef = useRef<FlatList<Bubble>>(null);

  const recorder = useAudioRecorder({ ...RecordingPresets.HIGH_QUALITY, isMeteringEnabled: true });
  const recState = useAudioRecorderState(recorder, 100);

  const add = useCallback((b: Bubble) => setMessages((m) => [...m, b]), []);
  const update = useCallback(
    (id: string, patch: Partial<Bubble>) => setMessages((m) => m.map((b) => (b.id === id ? { ...b, ...patch } : b))),
    [],
  );

  const say = useCallback((text: string) => {
    setSpeaking(true);
    const done = () => setSpeaking(false);
    Speech.speak(text, { language: DEVANAGARI.test(text) ? 'hi-IN' : 'en-IN', onDone: done, onStopped: done, onError: done });
  }, []);

  const refreshDevices = useCallback(() => {
    listDevices(session)
      .then((all) => {
        const windows = all.filter((d) => d.platform !== 'android' && d.id !== session.deviceId);
        setPcs(windows);
        pcsRef.current = windows;
        setTarget((t) => t ?? windows.find((d) => d.online)?.id ?? windows[0]?.id ?? null);
      })
      .catch(() => {
        // keep the last known list
      });
  }, [session]);

  // hands-free controls (set below, once the hook exists) and send() from the socket hook
  const handsRef = useRef({ resume: () => {}, expectCommand: () => {} } as { resume: () => void; expectCommand: () => void });
  // send() comes from the socket hook below; keep a ref so handlers can use it
  const sendRef = useRef<(payload: object) => boolean>(() => false);

  const onMessage = useCallback(
    (m: ServerMessage) => {
      if (m.type === 'result' && m.text) {
        setWaiting(false);
        handsRef.current.resume();
        add({ id: newId(), who: 'nova', text: m.text });
        if (speak) say(m.text);
      } else if (m.type === 'ack' && m.queued) {
        setWaiting(false);
        add({ id: newId(), who: 'system', text: 'Your PC is offline. Nova will run this when it comes back.' });
      } else if (m.type === 'event' && m.subtype === 'transcript' && m.id) {
        const id = m.id;
        if (handsFreeIds.current.delete(id)) {
          // hands-free: the PC confirmed it was for Nova - show what was heard
          setWaiting(true);
          add({ id, who: 'user', text: `🎤 ${m.text}` });
        } else {
          update(id, { text: `🎤 ${m.text}`, pending: false });
        }
      } else if (m.type === 'event' && m.subtype === 'wake_ignored' && m.id) {
        handsFreeIds.current.delete(m.id);
        handsRef.current.resume();
      } else if (m.type === 'event' && m.subtype === 'wake_heard' && m.id) {
        handsFreeIds.current.delete(m.id);
        handsRef.current.expectCommand();
        handsRef.current.resume();
        say('Yes?');
      } else if (m.type === 'event' && m.subtype === 'confirm' && m.id && m.from) {
        const answer = (approved: boolean) =>
          sendRef.current({ type: 'event', subtype: 'confirm_answer', to: m.from, id: m.id, approved });
        Alert.alert('Nova needs your permission', m.question ?? 'Allow this action?', [
          { text: 'Deny', style: 'cancel', onPress: () => answer(false) },
          { text: 'Allow', onPress: () => answer(true) },
        ]);
      } else if (m.type === 'event' && m.subtype === 'phone_action' && m.id && m.from) {
        const from = m.from;
        const id = m.id;
        handlePhoneAction(session, m.action ?? '', m.params ?? {}).then((reply) =>
          sendRef.current({ type: 'event', subtype: 'phone_action_result', to: from, id, ...reply }),
        );
      } else if (m.type === 'presence') {
        refreshDevices();
      } else if (m.type === 'error' && m.error) {
        setWaiting(false);
        add({ id: newId(), who: 'system', text: m.error });
      }
    },
    [speak, refreshDevices, add, update, session, say],
  );

  const { connected, send } = useNovaSocket(session, onMessage);
  useEffect(() => {
    sendRef.current = send;
  }, [send]);

  const sendHandsFree = useCallback(async (uri: string, wake: boolean) => {
    const id = newId();
    try {
      const audio = await new File(uri).base64();
      if (!target || !sendRef.current({ type: 'command', to: target, id, audio_b64: audio,
        audio_ext: uri.split('.').pop() ?? 'm4a', wake })) {
        handsRef.current.resume();
        return;
      }
      if (wake) {
        handsFreeIds.current.add(id);  // shown only if the PC hears "Hey Nova"
      } else {
        setWaiting(true);
        add({ id, who: 'user', text: '🎤 …', pending: true });
      }
    } catch {
      handsRef.current.resume();
    }
  }, [target, add]);

  const hands = useHandsFree({
    enabled: false,
    blocked: manual || speaking || waiting,
    recorder,
    state: recState,
    onUtterance: sendHandsFree,
  });
  useEffect(() => {
    handsRef.current = hands;
  }, [hands]);

  useEffect(() => {
    const sub = AppState.addEventListener('change', (s) => setAppActive(s === 'active'));
    return () => sub.remove();
  }, []);

  useEffect(() => {
    (async () => {
      const perm = await AudioModule.requestRecordingPermissionsAsync();
      if (perm.granted) {
        await setAudioModeAsync({ playsInSilentMode: true, allowsRecording: true });
        setMicReady(true);
      }
    })();
  }, []);

  // Forward this phone's notifications to every linked PC
  useEffect(() => {
    if (!NovaPhone || !prefs.syncNotifications) return;
    const sub = NovaPhone.addListener('onNotification', (n) => {
      for (const pc of pcsRef.current) {
        sendRef.current({ type: 'event', subtype: 'notification', to: pc.id, app: n.app, title: n.title, text: n.text });
      }
    });
    return () => sub.remove();
  }, [prefs.syncNotifications]);

  const notifyPcsOfFile = (meta: { id: string; name: string; size: number }) => {
    for (const pc of pcsRef.current) {
      send({ type: 'event', subtype: 'file', to: pc.id, file_id: meta.id, name: meta.name, size: meta.size });
    }
  };

  // Load the PC list on start and whenever the connection comes back
  useEffect(() => {
    if (connected) refreshDevices();
  }, [connected, refreshDevices]);

  const needPc = () => {
    if (target) return false;
    Alert.alert('No PC linked', 'Sign in to Nova on your PC with the same account first.');
    return true;
  };

  const sendCommand = (text: string) => {
    if (!text.trim() || needPc()) return;
    const id = newId();
    if (!send({ type: 'command', to: target, id, text })) {
      add({ id: newId(), who: 'system', text: 'Not connected to the server yet. Try again in a moment.' });
      return;
    }
    Speech.stop();
    setWaiting(true);
    add({ id, who: 'user', text });
  };

  const sendText = () => {
    const text = input.trim();
    if (!text) return;
    setInput('');
    sendCommand(text);
  };

  const toggleMic = async () => {
    if (needPc()) return;
    if (manual && recState.isRecording) {
      await recorder.stop();
      setManual(false);
      const uri = recorder.uri;
      if (!uri) return;
      const id = newId();
      const audio = await new File(uri).base64();
      const ext = uri.split('.').pop() ?? 'm4a';
      if (send({ type: 'command', to: target, id, audio_b64: audio, audio_ext: ext })) {
        setWaiting(true);
        add({ id, who: 'user', text: '🎤 …', pending: true });
      } else {
        add({ id: newId(), who: 'system', text: 'Not connected to the server yet.' });
      }
      return;
    }
    const perm = await AudioModule.requestRecordingPermissionsAsync();
    if (!perm.granted) {
      Alert.alert('Microphone needed', 'Allow microphone access to talk to Nova.');
      return;
    }
    Speech.stop();
    setManual(true);
    await hands.stopNow();
    await startRecording(recorder);
  };

  const targetPc = pcs.find((d) => d.id === target);
  // leaving the app: always free the mic so the background "Hey Nova" listener can use it
  useEffect(() => {
    if (!appActive && recState.isRecording) {
      recorder.stop().catch(() => {}).finally(() => setManual(false));
    }
  }, [appActive, recState.isRecording, recorder]);

  const recording = manual && recState.isRecording;

  return (
    <KeyboardAvoidingView style={styles.flex} behavior={Platform.OS === 'ios' ? 'padding' : 'height'}>
      <GlassCard style={[styles.header, { paddingTop: insets.top + 10 }]} radius={0}>
        <View style={styles.headerRow}>
          <Orb size={34} busy={waiting || recording} />
          <View style={{ flex: 1 }}>
            <Text style={[styles.title, { color: p.text }]}>Nova</Text>
            <Text style={[styles.status, { color: p.muted }]}>
              <Text style={{ color: connected ? p.ok : p.danger }}>● </Text>
              {connected ? 'Connected' : 'Connecting…'}
              {targetPc ? ` · ${targetPc.name}${targetPc.online ? '' : ' (offline)'}` : ' · no PC yet'}
            </Text>
            {hands.listening ? (
              <View style={styles.hfRow}>
                <Text style={{ color: p.accent2, fontSize: 12, fontWeight: '600' }}>👂 Say “Hey Nova”</Text>
                {hands.phase === 'speech' ? (
                  <Waveform level={Math.max(0, Math.min(1, ((recState.metering ?? -60) + 55) / 45))} active bars={14} height={14} />
                ) : null}
              </View>
            ) : null}
          </View>
          <Pressable onPress={() => setPanelOpen(true)} hitSlop={10}
            style={[styles.pill, { borderColor: p.border, backgroundColor: p.glass }]}>
            <Text style={{ color: p.text, fontSize: 13 }}>⚙</Text>
          </Pressable>
        </View>
      </GlassCard>

      <PhoneLinkPanel
        visible={panelOpen}
        onClose={() => setPanelOpen(false)}
        session={session}
        prefs={prefs}
        onPrefs={onPrefs}
        onFileUploaded={notifyPcsOfFile}
        onSignOut={onSignOut}
      />

      {pcs.length > 1 ? (
        <View style={styles.chipsRow}>
          {pcs.map((d) => (
            <Pressable key={d.id} onPress={() => setTarget(d.id)}
              style={[styles.chip, { borderColor: d.id === target ? p.accent : p.border, backgroundColor: p.glass }]}>
              <Text style={{ color: p.text }}>{d.online ? '🟢' : '⚪'} {d.name}</Text>
            </Pressable>
          ))}
        </View>
      ) : null}

      <FlatList
        ref={listRef}
        style={styles.flex}
        contentContainerStyle={{ padding: 14, gap: 10, flexGrow: 1 }}
        data={messages}
        keyExtractor={(b) => b.id}
        onContentSizeChange={() => listRef.current?.scrollToEnd({ animated: true })}
        ListHeaderComponent={
          <FadeIn style={{ marginBottom: 6 }}>
            <Text style={[styles.hello, { color: p.text }]}>{greeting(session.name)}</Text>
            <Text style={{ color: p.muted, marginBottom: 14 }}>Tap an action, type, or hold a conversation with your PC.</Text>
            <ScrollView horizontal showsHorizontalScrollIndicator={false} contentContainerStyle={{ gap: 8 }}>
              {QUICK.map((q) => (
                <Pressable key={q.label} onPress={() => sendCommand(q.text)}>
                  <GlassCard style={styles.quick} radius={16}>
                    <Text style={{ fontSize: 20 }}>{q.icon}</Text>
                    <Text style={{ color: p.text, fontSize: 13, marginTop: 4 }}>{q.label}</Text>
                  </GlassCard>
                </Pressable>
              ))}
            </ScrollView>
          </FadeIn>
        }
        renderItem={({ item }) =>
          item.who === 'system' ? (
            <FadeIn><Text style={[styles.systemText, { color: p.muted }]}>{item.text}</Text></FadeIn>
          ) : item.who === 'user' ? (
            <FadeIn style={{ alignSelf: 'flex-end', maxWidth: '85%' }}>
              <LinearGradient colors={['#7c5cff', '#4f8dff']} start={{ x: 0, y: 0 }} end={{ x: 1, y: 1 }}
                style={[styles.bubble, { borderBottomRightRadius: 6 }]}>
                <Text style={styles.userText}>{item.text}</Text>
              </LinearGradient>
            </FadeIn>
          ) : (
            <FadeIn style={{ alignSelf: 'flex-start', maxWidth: '85%' }}>
              <View style={[styles.bubble, { backgroundColor: p.bubbleNova, borderColor: p.border, borderWidth: 1,
                borderBottomLeftRadius: 6 }]}>
                <Text style={{ color: p.text, fontSize: 15, lineHeight: 21 }}>{item.text}</Text>
              </View>
            </FadeIn>
          )
        }
        ListFooterComponent={waiting ? (
          <FadeIn><Text style={[styles.systemText, { color: p.muted }]}>Nova is working on it…</Text></FadeIn>
        ) : undefined}
      />

      <GlassCard style={[styles.inputBar, { marginBottom: insets.bottom + 10 }]} radius={28} strong>
        {recording ? (
          <View style={styles.recordingRow}>
            <Waveform level={meterToLevel(recState.metering)} active />
            <Text style={{ color: p.muted, marginLeft: 10 }}>{Math.round(recState.durationMillis / 1000)}s · tap ■ to send</Text>
          </View>
        ) : (
          <TextInput
            style={[styles.input, { color: p.text }]}
            value={input}
            onChangeText={setInput}
            placeholder="Message Nova…"
            placeholderTextColor={p.muted}
            onSubmitEditing={sendText}
            returnKeyType="send"
          />
        )}
        <Pressable onPress={toggleMic}
          style={[styles.round, { backgroundColor: recording ? p.danger : p.glass, borderColor: recording ? p.danger : p.border }]}>
          <Text style={{ fontSize: 18, color: recording ? '#fff' : p.text }}>{recording ? '■' : '🎤'}</Text>
        </Pressable>
        {!recording ? (
          <Pressable onPress={sendText}>
            <LinearGradient colors={['#7c5cff', '#22d3ee']} style={styles.round}>
              <Text style={{ color: '#fff', fontSize: 18 }}>➤</Text>
            </LinearGradient>
          </Pressable>
        ) : null}
      </GlassCard>
    </KeyboardAvoidingView>
  );
}

const styles = StyleSheet.create({
  flex: { flex: 1 },
  header: { paddingTop: 48, paddingHorizontal: 16, paddingBottom: 12, borderWidth: 0, borderBottomWidth: 1 },
  headerRow: { flexDirection: 'row', alignItems: 'center', gap: 12 },
  title: { fontSize: 20, fontWeight: '700' },
  status: { fontSize: 12, marginTop: 1 },
  hfRow: { flexDirection: 'row', alignItems: 'center', gap: 8, marginTop: 3 },
  pill: { borderWidth: 1, borderRadius: 16, paddingHorizontal: 12, paddingVertical: 7 },
  chipsRow: { flexDirection: 'row', flexWrap: 'wrap', gap: 8, paddingHorizontal: 14, paddingTop: 10 },
  chip: { borderWidth: 1, borderRadius: 16, paddingHorizontal: 12, paddingVertical: 6 },
  hello: { fontSize: 26, fontWeight: '700', marginTop: 6 },
  quick: { width: 96, paddingVertical: 12, paddingHorizontal: 10 },
  bubble: { borderRadius: 18, paddingHorizontal: 14, paddingVertical: 10 },
  userText: { color: '#fff', fontSize: 15, lineHeight: 21 },
  systemText: { fontSize: 12, textAlign: 'center', marginVertical: 4 },
  inputBar: { flexDirection: 'row', alignItems: 'center', margin: 12, padding: 6, gap: 6 },
  input: { flex: 1, paddingHorizontal: 14, fontSize: 15, minHeight: 44 },
  recordingRow: { flex: 1, flexDirection: 'row', alignItems: 'center', paddingHorizontal: 12, minHeight: 44 },
  round: { width: 44, height: 44, borderRadius: 22, alignItems: 'center', justifyContent: 'center', borderWidth: 1, borderColor: 'transparent' },
});
