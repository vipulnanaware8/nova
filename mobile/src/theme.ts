// Soft iOS-style palettes (light + dark), matching the desktop app and the web page.
export type Palette = {
  mode: 'light' | 'dark';
  bg: [string, string, string];   // background gradient
  blobs: [string, string, string]; // slow-moving pastel blobs behind the cards
  glass: string;                  // card fill
  glassStrong: string;            // sheets, input bar
  border: string;
  text: string;
  muted: string;
  accent: string;
  accent2: string;
  danger: string;
  ok: string;
  bubbleUser: string;
  bubbleNova: string;
  input: string;
  codeBg: string;               // code blocks in Nova's answers
  shadow: string;
  blurTint: 'light' | 'dark';
};

export const palettes: Record<'light' | 'dark', Palette> = {
  light: {
    mode: 'light',
    bg: ['#f2f2f7', '#f5f3ff', '#eef7ff'],
    blobs: ['#d9d3ff', '#c9ecff', '#ffdfe9'],
    glass: 'rgba(255,255,255,0.92)',
    glassStrong: 'rgba(255,255,255,0.97)',
    border: 'rgba(60,60,67,0.10)',
    text: '#1c1c1e',
    muted: '#8e8e93',
    accent: '#5e5ce6',
    accent2: '#64d2ff',
    danger: '#ff3b30',
    ok: '#34c759',
    bubbleUser: '#5e5ce6',
    bubbleNova: '#ffffff',
    input: 'rgba(118,118,128,0.10)',
    codeBg: 'rgba(118,118,128,0.09)',
    shadow: '#5e5ce6',
    blurTint: 'light',
  },
  dark: {
    mode: 'dark',
    bg: ['#000000', '#0c0b1a', '#05101a'],
    blobs: ['#3b3680', '#0f4c66', '#5a2440'],
    glass: 'rgba(28,28,30,0.92)',
    glassStrong: 'rgba(28,28,30,0.97)',
    border: 'rgba(255,255,255,0.08)',
    text: '#f2f2f7',
    muted: '#8e8e93',
    accent: '#7d7aff',
    accent2: '#64d2ff',
    danger: '#ff453a',
    ok: '#30d158',
    bubbleUser: '#5e5ce6',
    bubbleNova: '#2c2c2e',
    input: 'rgba(118,118,128,0.24)',
    codeBg: 'rgba(255,255,255,0.06)',
    shadow: '#000000',
    blurTint: 'dark',
  },
};

// Older screens import `colors`; keep it pointing at the dark palette's values.
export const colors = {
  bg: '#000000',
  panel: '#1c1c1e',
  border: palettes.dark.border,
  text: palettes.dark.text,
  muted: palettes.dark.muted,
  accent: palettes.dark.accent,
  accent2: palettes.dark.accent2,
  danger: palettes.dark.danger,
  ok: palettes.dark.ok,
};
