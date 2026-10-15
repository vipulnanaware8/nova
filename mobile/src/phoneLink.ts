// Phone-side handlers for requests from the PC (ring, SMS, calls, files, status).
import { Directory, File, Paths } from 'expo-file-system';
import { fetch as expoFetch } from 'expo/fetch';
import { Alert, PermissionsAndroid, Platform } from 'react-native';
import * as Sharing from 'expo-sharing';

import Constants from 'expo-constants';

import NovaPhone from '../modules/nova-phone';
import type { Session } from './api';

/** False inside Expo Go: SMS, calls, ringing and notification sync need the Nova build. */
export const nativePhoneFeatures = NovaPhone != null;

/** The Google Play build ships without SMS and call permissions (Play policy). */
export const smsAndCalls = nativePhoneFeatures && Constants.expoConfig?.extra?.flavor !== 'play';
const NOT_IN_PLAY = "SMS and calls aren't available in the Play Store version of Nova. Install the full APK for them.";

export type ActionReply = { ok: boolean; result?: string; error?: string };

const NEEDS_BUILD = 'This needs the full Nova phone app (not Expo Go). See docs/SETUP.md.';

async function ensurePermission(permission: (typeof PermissionsAndroid.PERMISSIONS)[keyof typeof PermissionsAndroid.PERMISSIONS], label: string) {
  if (Platform.OS !== 'android') return;
  if (await PermissionsAndroid.check(permission)) return;
  const res = await PermissionsAndroid.request(permission);
  if (res !== PermissionsAndroid.RESULTS.GRANTED) throw new Error(`${label} permission was denied on the phone.`);
}

export async function requestPhonePermissions(): Promise<void> {
  if (Platform.OS !== 'android') return;
  const P = PermissionsAndroid.PERMISSIONS;
  const wanted = smsAndCalls ? [P.SEND_SMS, P.READ_SMS, P.CALL_PHONE, P.POST_NOTIFICATIONS] : [P.POST_NOTIFICATIONS];
  await PermissionsAndroid.requestMultiple(wanted);
}

/** Walk the owner through what always-on "Hey Nova" needs: notifications, sphere over other apps, no battery limits. */
export async function askAlwaysOnPermissions(): Promise<void> {
  if (!NovaPhone) return;
  await requestPhonePermissions();  // Android 13+: the "listening" notification needs this
  const steps: { title: string; text: string; open: () => void }[] = [];
  if (!NovaPhone.canDrawOverlays()) {
    steps.push({
      title: 'Show the sphere over other apps',
      text: 'Turn on "Allow display over other apps" for Nova so the sphere can appear anywhere and wake the lock screen.',
      open: () => NovaPhone?.openOverlaySettings(),
    });
  }
  if (!NovaPhone.isIgnoringBatteryOptimizations()) {
    steps.push({
      title: 'Keep listening in the background',
      text: 'Allow Nova to run without battery restrictions, otherwise the phone may stop it. ' +
        'On OPPO/Realme also allow "Auto launch" and "Background activity" for Nova in Settings › Apps.',
      open: () => NovaPhone?.requestIgnoreBatteryOptimizations(),
    });
  }
  const next = (i: number) => {
    if (i >= steps.length) return;
    Alert.alert(steps[i].title, steps[i].text, [
      { text: 'Later', style: 'cancel', onPress: () => next(i + 1) },
      { text: 'Open settings', onPress: () => { steps[i].open(); next(i + 1); } },
    ]);
  };
  next(0);
}

export async function handlePhoneAction(session: Session, action: string, params: Record<string, unknown>): Promise<ActionReply> {
  try {
    switch (action) {
      case 'status': {
        if (!NovaPhone) return { ok: true, result: 'Phone app is connected (battery info needs the full Nova app).' };
        const b = NovaPhone.batteryStatus();
        return { ok: true, result: `Phone battery ${b.percent}%${b.charging ? ', charging' : ''}.` };
      }
      case 'ring': {
        if (!NovaPhone) return { ok: false, error: NEEDS_BUILD };
        NovaPhone.ring(Number(params.seconds ?? 30));
        return { ok: true, result: 'Your phone is ringing.' };
      }
      case 'send_sms': {
        if (!NovaPhone) return { ok: false, error: NEEDS_BUILD };
        if (!smsAndCalls) return { ok: false, error: NOT_IN_PLAY };
        await ensurePermission(PermissionsAndroid.PERMISSIONS.SEND_SMS, 'SMS');
        return { ok: true, result: await NovaPhone.sendSms(String(params.number), String(params.message)) };
      }
      case 'read_sms': {
        if (!NovaPhone) return { ok: false, error: NEEDS_BUILD };
        if (!smsAndCalls) return { ok: false, error: NOT_IN_PLAY };
        await ensurePermission(PermissionsAndroid.PERMISSIONS.READ_SMS, 'SMS');
        const list = await NovaPhone.readSms(String(params.from ?? ''), Number(params.limit ?? 10));
        if (!list.length) return { ok: true, result: 'No matching SMS.' };
        return {
          ok: true,
          result: list.map((m) => `${new Date(m.date).toLocaleString()} ${m.from}: ${m.body}`).join('\n'),
        };
      }
      case 'call': {
        if (!NovaPhone) return { ok: false, error: NEEDS_BUILD };
        if (!smsAndCalls) return { ok: false, error: NOT_IN_PLAY };
        await ensurePermission(PermissionsAndroid.PERMISSIONS.CALL_PHONE, 'Phone call');
        return { ok: true, result: await NovaPhone.placeCall(String(params.number)) };
      }
      case 'receive_file': {
        const file = await downloadFile(session, String(params.file_id));
        Alert.alert('File from your PC', `${file.name} was saved on your phone.`, [
          { text: 'OK' },
          { text: 'Open / Share', onPress: () => Sharing.shareAsync(file.uri) },
        ]);
        return { ok: true, result: `Sent ${file.name} to the phone.` };
      }
      default:
        return { ok: false, error: `The phone app doesn't know how to '${action}'.` };
    }
  } catch (e) {
    return { ok: false, error: e instanceof Error ? e.message : String(e) };
  }
}

export async function downloadFile(session: Session, fileId: string): Promise<File> {
  const dir = new Directory(Paths.document, 'Nova');
  if (!dir.exists) dir.create({ intermediates: true });
  return File.downloadFileAsync(`${session.server}/files/${fileId}`, dir, {
    headers: { Authorization: `Bearer ${session.token}` },
  });
}

/** Upload a picked file to the sync server; returns the server's file id. */
export async function uploadFile(session: Session, uri: string, name: string): Promise<{ id: string; name: string; size: number }> {
  const res = await expoFetch(`${session.server}/files?name=${encodeURIComponent(name)}`, {
    method: 'POST',
    headers: { Authorization: `Bearer ${session.token}`, 'Content-Type': 'application/octet-stream' },
    body: new File(uri),
  });
  if (!res.ok) throw new Error(`Upload failed (${res.status})`);
  return res.json();
}
