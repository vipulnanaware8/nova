// Nova HUD palettes (dark + daylight), the same colours as the desktop app (nova/ui/theme.py) and the website.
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
    bg: ['#f0f5fb', '#eef4ff', '#e9f3fb'],
    blobs: ['#9ed8f5', '#b9b0ff', '#d6ecf8'],
    glass: 'rgba(255,255,255,0.92)',
    glassStrong: 'rgba(255,255,255,0.97)',
    border: 'rgba(10,110,170,0.18)',
    text: '#0c1a2b',
    muted: '#5a7184',
    accent: '#0a84d8',
    accent2: '#6b4bff',
    danger: '#ff3b30',
    ok: '#34c759',
    bubbleUser: '#0a84d8',
    bubbleNova: '#ffffff',
    input: 'rgba(10,110,170,0.07)',
    codeBg: 'rgba(10,110,170,0.07)',
    shadow: '#0a84d8',
    blurTint: 'light',
  },
  dark: {
    mode: 'dark',
    bg: ['#04070f', '#070d1a', '#040a14'],
    blobs: ['#5ad2ff', '#8b7cff', '#1f6f9c'],  // the two lights behind the grid
    glass: 'rgba(13,21,36,0.78)',
    glassStrong: 'rgba(8,14,26,0.95)',
    border: 'rgba(90,210,255,0.16)',
    text: '#e9f4ff',
    muted: '#8099b4',
    accent: '#5ad2ff',
    accent2: '#8b7cff',
    danger: '#ff453a',
    ok: '#30d158',
    bubbleUser: '#1b3a63',
    bubbleNova: 'rgba(16,26,43,0.92)',
    input: 'rgba(90,210,255,0.08)',
    codeBg: 'rgba(90,210,255,0.07)',
    shadow: '#5ad2ff',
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
