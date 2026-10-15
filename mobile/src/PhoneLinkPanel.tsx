import * as DocumentPicker from 'expo-document-picker';
import { LinearGradient } from 'expo-linear-gradient';
import { useState } from 'react';
import { Alert, Modal, Pressable, StyleSheet, Switch, Text, View } from 'react-native';

import NovaPhone from '../modules/nova-phone';
import type { Session } from './api';
import { nativePhoneFeatures, requestPhonePermissions, smsAndCalls, uploadFile } from './phoneLink';
import type { Prefs } from './prefs';
import { useTheme, type ThemeChoice } from './ui';

type Props = {
  visible: boolean;
  onClose: () => void;
  session: Session;
  prefs: Prefs;
  onPrefs: (p: Prefs) => void;
  /** Tell the PC(s) a file is waiting */
  onFileUploaded: (meta: { id: string; name: string; size: number }) => void;
  onSignOut: () => void;
};

const THEMES: { key: ThemeChoice; label: string }[] = [
  { key: 'system', label: 'Auto' },
  { key: 'light', label: '☀ Light' },
  { key: 'dark', label: '🌙 Dark' },
];

export function PhoneLinkPanel({ visible, onClose, session, prefs, onPrefs, onFileUploaded, onSignOut }: Props) {
  const { p } = useTheme();
  const [busy, setBusy] = useState(false);

  const toggleKeepConnected = (on: boolean) => {
    if (on) NovaPhone?.startKeepAlive();
    else NovaPhone?.stopKeepAlive();
    onPrefs({ ...prefs, keepConnected: on });
  };

  const toggleNotifications = (on: boolean) => {
    if (on && NovaPhone && !NovaPhone.isNotificationAccessGranted()) {
      Alert.alert(
        'Allow notification access',
        'Find "Nova phone link" in the list and turn it on, then come back.',
        [{ text: 'Open settings', onPress: () => NovaPhone?.openNotificationAccessSettings() }],
      );
    }
    onPrefs({ ...prefs, syncNotifications: on });
  };

  const sendFile = async () => {
    const picked = await DocumentPicker.getDocumentAsync({ copyToCacheDirectory: true });
    if (picked.canceled || !picked.assets?.length) return;
    const asset = picked.assets[0];
    setBusy(true);
    try {
      onFileUploaded(await uploadFile(session, asset.uri, asset.name));
      Alert.alert('Sent', `${asset.name} is on its way to your PC (Downloads › Nova from Phone).`);
    } catch (e) {
      Alert.alert('Upload failed', e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  };

  return (
    <Modal visible={visible} animationType="slide" transparent onRequestClose={onClose}>
      <Pressable style={styles.backdrop} onPress={onClose}>
        <Pressable style={[styles.sheet, { backgroundColor: p.glassStrong, borderColor: p.border }]} onPress={() => {}}>
          <View style={[styles.handle, { backgroundColor: p.border }]} />
          <Text style={[styles.title, { color: p.text }]}>Settings</Text>

          <Text style={[styles.section, { color: p.muted }]}>APPEARANCE</Text>
          <View style={[styles.segment, { borderColor: p.border, backgroundColor: p.input }]}>
            {THEMES.map((t) => (
              <Pressable key={t.key} onPress={() => onPrefs({ ...prefs, theme: t.key })}
                style={[styles.segmentItem, prefs.theme === t.key && { backgroundColor: p.accent }]}>
                <Text style={{ color: prefs.theme === t.key ? '#fff' : p.text, fontWeight: '600' }}>{t.label}</Text>
              </Pressable>
            ))}
          </View>

          <Text style={[styles.section, { color: p.muted }]}>VOICE</Text>
          <Row p={p} label="Speak replies" value={prefs.speak} onChange={(v) => onPrefs({ ...prefs, speak: v })} />

          <Text style={[styles.section, { color: p.muted }]}>PHONE LINK</Text>
          {nativePhoneFeatures ? (
            <>
              <Row p={p} label="Stay connected in the background" value={prefs.keepConnected} onChange={toggleKeepConnected} />
              <Row p={p} label="Show this phone's notifications on the PC" value={prefs.syncNotifications} onChange={toggleNotifications} />
              <Button p={p} text={smsAndCalls ? 'Allow SMS & calls from the PC' : 'Allow notifications'} onPress={() => requestPhonePermissions()} />
            </>
          ) : (
            <Text style={[styles.note, { color: p.muted }]}>
              {'Notification sync, SMS, calls and "find my phone" need the full Nova app build (you are in Expo Go).'}
            </Text>
          )}
          <Button p={p} text={busy ? 'Sending…' : 'Send a file to the PC'} onPress={sendFile} primary disabled={busy} />

          <View style={styles.footer}>
            <Pressable onPress={() => { onClose(); onSignOut(); }} hitSlop={10}>
              <Text style={{ color: p.danger, fontWeight: '600' }}>Sign out</Text>
            </Pressable>
            <Pressable onPress={onClose} hitSlop={10}>
              <Text style={{ color: p.accent, fontWeight: '700' }}>Done</Text>
            </Pressable>
          </View>
        </Pressable>
      </Pressable>
    </Modal>
  );
}

type P = ReturnType<typeof useTheme>['p'];

function Row({ p, label, value, onChange }: { p: P; label: string; value: boolean; onChange: (v: boolean) => void }) {
  return (
    <View style={styles.row}>
      <Text style={[styles.label, { color: p.text }]}>{label}</Text>
      <Switch value={value} onValueChange={onChange} trackColor={{ true: p.accent, false: p.border }} />
    </View>
  );
}

function Button({ p, text, onPress, primary, disabled }: {
  p: P; text: string; onPress: () => void; primary?: boolean; disabled?: boolean;
}) {
  return primary ? (
    <Pressable onPress={onPress} disabled={disabled} style={{ opacity: disabled ? 0.5 : 1, marginTop: 10 }}>
      <LinearGradient colors={['#7c5cff', '#4f8dff']} start={{ x: 0, y: 0 }} end={{ x: 1, y: 0 }} style={styles.button}>
        <Text style={styles.buttonTextLight}>{text}</Text>
      </LinearGradient>
    </Pressable>
  ) : (
    <Pressable onPress={onPress} disabled={disabled}
      style={[styles.button, { marginTop: 10, borderWidth: 1, borderColor: p.border, backgroundColor: p.glass }]}>
      <Text style={{ color: p.text, fontWeight: '600' }}>{text}</Text>
    </Pressable>
  );
}

const styles = StyleSheet.create({
  backdrop: { flex: 1, backgroundColor: '#0008', justifyContent: 'flex-end' },
  sheet: { borderTopLeftRadius: 26, borderTopRightRadius: 26, padding: 20, paddingBottom: 34, borderWidth: 1 },
  handle: { width: 44, height: 5, borderRadius: 3, alignSelf: 'center', marginBottom: 12 },
  title: { fontSize: 22, fontWeight: '700', marginBottom: 4 },
  section: { fontSize: 11, fontWeight: '700', letterSpacing: 1, marginTop: 16, marginBottom: 4 },
  segment: { flexDirection: 'row', borderWidth: 1, borderRadius: 14, padding: 4, gap: 4 },
  segmentItem: { flex: 1, alignItems: 'center', paddingVertical: 9, borderRadius: 10 },
  row: { flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between', paddingVertical: 8 },
  label: { fontSize: 15, flex: 1, paddingRight: 12 },
  note: { fontSize: 13, paddingVertical: 8 },
  button: { borderRadius: 14, paddingVertical: 13, alignItems: 'center' },
  buttonTextLight: { color: '#fff', fontWeight: '700', fontSize: 15 },
  footer: { flexDirection: 'row', justifyContent: 'space-between', marginTop: 22 },
});
