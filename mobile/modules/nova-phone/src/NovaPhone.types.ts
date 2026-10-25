export type PhoneNotification = {
  app: string;
  package: string;
  title: string;
  text: string;
  postedAt: number;
};

export type NovaEvent = {
  type: 'listening' | 'thinking' | 'heard' | 'tool' | 'chunk' | 'reply' | 'confirm' | 'idle' | 'level' | 'image';
  text: string;
  id: string;
};

export type NovaPhoneModuleEvents = {
  onNotification: (n: PhoneNotification) => void;
  onNova: (e: NovaEvent) => void;
};

export type SmsMessage = { from: string; body: string; date: number };

export type BatteryStatus = { percent: number; charging: boolean };
