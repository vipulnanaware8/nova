import { NativeModule, requireOptionalNativeModule } from 'expo';

import type { BatteryStatus, NovaPhoneModuleEvents, SmsMessage } from './NovaPhone.types';

declare class NovaPhoneModule extends NativeModule<NovaPhoneModuleEvents> {
  isNotificationAccessGranted(): boolean;
  openNotificationAccessSettings(): void;
  startKeepAlive(): void;
  stopKeepAlive(): void;
  ring(seconds: number): void;
  stopRinging(): void;
  batteryStatus(): BatteryStatus;
  sendSms(number: string, message: string): Promise<string>;
  readSms(fromContains: string, limit: number): Promise<SmsMessage[]>;
  placeCall(number: string): Promise<string>;
  // Nova on the phone (Gemini brain + phone tools + voice engine)
  setGeminiKey(key: string): void;
  hasGeminiKey(): boolean;
  setGoogleAccount(email: string, name: string): void;
  startVoice(): void;
  setAlwaysListening(on: boolean): void;
  isAlwaysListening(): boolean;
  /** Mic button: listen for one request. False if the voice engine was still starting. */
  listenNow(): boolean;
  cancel(): void;
  ask(text: string, imageBase64: string | null, imageMime: string | null): Promise<string>;
  answerConfirm(id: string, ok: boolean): void;
  resetChat(): void;
  setPersonality(assistantName: string, persona: string): void;
  memories(): string[];
  canDrawOverlays(): boolean;
  openOverlaySettings(): void;
  isIgnoringBatteryOptimizations(): boolean;
  requestIgnoreBatteryOptimizations(): void;
}

// null inside Expo Go (which doesn't include custom native code): phone features are hidden there
export default requireOptionalNativeModule<NovaPhoneModule>('NovaPhone');
