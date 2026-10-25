// Markdown for Nova's answers: headings, bold/italic, lists, tables, quotes, links and code blocks with a
// Copy button — the way ChatGPT and Gemini show theirs. Written by hand so the app needs no extra package
// (every dependency is another thing to break on a slow build machine).
import { useMemo } from 'react';
import { Linking, StyleSheet, Text, View } from 'react-native';

import { PressScale, useTheme } from './ui';

type Block =
  | { kind: 'p'; text: string }
  | { kind: 'h'; level: number; text: string }
  | { kind: 'li'; text: string; bullet: string; indent: number }
  | { kind: 'quote'; text: string }
  | { kind: 'rule' }
  | { kind: 'code'; text: string; lang: string }
  | { kind: 'table'; rows: string[][] };

const FENCE = /^\s*```(\w*)\s*$/;
const HEADING = /^(#{1,6})\s+(.*)$/;
const BULLET = /^(\s*)[-*•]\s+(.*)$/;
const NUMBER = /^(\s*)(\d+)[.)]\s+(.*)$/;
const QUOTE = /^\s*>\s?(.*)$/;
const RULE = /^\s*([-*_])\1{2,}\s*$/;
const TABLE_ROW = /^\s*\|(.+)\|\s*$/;
const TABLE_DIVIDER = /^[\s|:-]+$/;

/** Split a markdown answer into blocks. Exported for the tests. */
export function parseBlocks(source: string): Block[] {
  const lines = source.replace(/\r\n/g, '\n').split('\n');
  const blocks: Block[] = [];
  let paragraph: string[] = [];

  const flush = () => {
    if (paragraph.length) blocks.push({ kind: 'p', text: paragraph.join(' ').trim() });
    paragraph = [];
  };

  for (let i = 0; i < lines.length; i += 1) {
    const line = lines[i];
    const fence = line.match(FENCE);
    if (fence) {
      flush();
      const body: string[] = [];
      i += 1;
      while (i < lines.length && !FENCE.test(lines[i])) {
        body.push(lines[i]);
        i += 1;
      }
      blocks.push({ kind: 'code', text: body.join('\n'), lang: fence[1] || '' });
      continue;
    }
    if (TABLE_ROW.test(line) && i + 1 < lines.length && TABLE_DIVIDER.test(lines[i + 1]) &&
        lines[i + 1].includes('-')) {
      flush();
      const rows: string[][] = [];
      const cells = (row: string) => row.replace(/^\s*\|/, '').replace(/\|\s*$/, '').split('|').map((c) => c.trim());
      rows.push(cells(line));
      i += 2;  // skip the |---|---| divider
      while (i < lines.length && TABLE_ROW.test(lines[i])) {
        rows.push(cells(lines[i]));
        i += 1;
      }
      i -= 1;
      blocks.push({ kind: 'table', rows });
      continue;
    }
    if (!line.trim()) {
      flush();
      continue;
    }
    if (RULE.test(line)) {
      flush();
      blocks.push({ kind: 'rule' });
      continue;
    }
    const heading = line.match(HEADING);
    if (heading) {
      flush();
      blocks.push({ kind: 'h', level: heading[1].length, text: heading[2].trim() });
      continue;
    }
    const quote = line.match(QUOTE);
    if (quote) {
      flush();
      blocks.push({ kind: 'quote', text: quote[1].trim() });
      continue;
    }
    const numbered = line.match(NUMBER);
    if (numbered) {
      flush();
      blocks.push({ kind: 'li', text: numbered[3].trim(), bullet: `${numbered[2]}.`, indent: numbered[1].length });
      continue;
    }
    const bullet = line.match(BULLET);
    if (bullet) {
      flush();
      blocks.push({ kind: 'li', text: bullet[2].trim(), bullet: '•', indent: bullet[1].length });
      continue;
    }
    paragraph.push(line.trim());
  }
  flush();
  return blocks;
}

type Span = { text: string; bold?: boolean; italic?: boolean; code?: boolean; href?: string };

/** Bold / italic / `code` / [links](url) inside one line. Exported for the tests. */
export function parseSpans(text: string): Span[] {
  const out: Span[] = [];
  const pattern = /(\*\*|__)(.+?)\1|(\*|_)(?!\s)(.+?)(?<!\s)\3|`([^`]+)`|\[([^\]]+)\]\(([^)\s]+)\)/g;
  let at = 0;
  let m: RegExpExecArray | null;
  while ((m = pattern.exec(text))) {
    if (m.index > at) out.push({ text: text.slice(at, m.index) });
    if (m[2] !== undefined) out.push({ text: m[2], bold: true });
    else if (m[4] !== undefined) out.push({ text: m[4], italic: true });
    else if (m[5] !== undefined) out.push({ text: m[5], code: true });
    else if (m[6] !== undefined) out.push({ text: m[6], href: m[7] });
    at = m.index + m[0].length;
  }
  if (at < text.length) out.push({ text: text.slice(at) });
  return out.length ? out : [{ text }];
}

function Inline({ text, color, size }: { text: string; color: string; size: number }) {
  const { p } = useTheme();
  return (
    <>
      {parseSpans(text).map((span, i) => (
        <Text
          key={i}
          onPress={span.href ? () => Linking.openURL(span.href!).catch(() => {}) : undefined}
          style={[
            { color, fontSize: size },
            span.bold && { fontWeight: '700' },
            span.italic && { fontStyle: 'italic' },
            span.code && { fontFamily: 'monospace', fontSize: size - 1, color: p.accent2 },
            span.href && { color: p.accent, textDecorationLine: 'underline' },
          ]}
        >
          {span.text}
        </Text>
      ))}
    </>
  );
}

function CodeBlock({ text, lang }: { text: string; lang: string }) {
  const { p } = useTheme();
  const copy = () => {
    try {
      // eslint-disable-next-line @typescript-eslint/no-require-imports
      require('../modules/nova-phone').copyText(text);
    } catch {
      // the native module isn't there in Expo Go; the code is still selectable
    }
  };
  return (
    <View style={[styles.code, { backgroundColor: p.codeBg, borderColor: p.border }]}>
      <View style={styles.codeBar}>
        <Text style={{ color: p.muted, fontSize: 11 }}>{lang || 'code'}</Text>
        <PressScale onPress={copy}>
          <Text style={{ color: p.accent, fontSize: 11, fontWeight: '600' }}>Copy</Text>
        </PressScale>
      </View>
      <Text selectable style={{ color: p.text, fontFamily: 'monospace', fontSize: 12.5, lineHeight: 18 }}>
        {text}
      </Text>
    </View>
  );
}

export function Markdown({ text, color, size = 15.5 }: { text: string; color?: string; size?: number }) {
  const { p } = useTheme();
  const blocks = useMemo(() => parseBlocks(text), [text]);
  const ink = color ?? p.text;
  return (
    <View>
      {blocks.map((block, i) => {
        if (block.kind === 'code') return <CodeBlock key={i} text={block.text} lang={block.lang} />;
        if (block.kind === 'rule') return <View key={i} style={[styles.rule, { backgroundColor: p.border }]} />;
        if (block.kind === 'h') {
          return (
            <Text key={i} style={{ marginTop: i ? 10 : 0, marginBottom: 4 }}>
              <Inline text={block.text} color={ink} size={size + (block.level <= 2 ? 3 : 1)} />
            </Text>
          );
        }
        if (block.kind === 'quote') {
          return (
            <View key={i} style={[styles.quote, { borderLeftColor: p.accent }]}>
              <Inline text={block.text} color={p.muted} size={size} />
            </View>
          );
        }
        if (block.kind === 'li') {
          return (
            <View key={i} style={[styles.li, { paddingLeft: 2 + Math.min(block.indent, 8) * 2 }]}>
              <Text style={{ color: p.muted, fontSize: size, marginRight: 6 }}>{block.bullet}</Text>
              <Text style={{ flex: 1 }}>
                <Inline text={block.text} color={ink} size={size} />
              </Text>
            </View>
          );
        }
        if (block.kind === 'table') {
          return (
            <View key={i} style={[styles.table, { borderColor: p.border }]}>
              {block.rows.map((row, r) => (
                <View key={r} style={[styles.tr, r > 0 && { borderTopWidth: 1, borderTopColor: p.border }]}>
                  {row.map((cell, c) => (
                    <View key={c} style={styles.td}>
                      <Inline text={cell} color={r === 0 ? ink : p.muted} size={size - 2} />
                    </View>
                  ))}
                </View>
              ))}
            </View>
          );
        }
        return (
          <Text key={i} style={{ marginBottom: 6, lineHeight: size * 1.45 }}>
            <Inline text={block.text} color={ink} size={size} />
          </Text>
        );
      })}
    </View>
  );
}

const styles = StyleSheet.create({
  code: { borderRadius: 12, borderWidth: 1, padding: 10, marginVertical: 6 },
  codeBar: { flexDirection: 'row', justifyContent: 'space-between', alignItems: 'center', marginBottom: 6 },
  rule: { height: 1, marginVertical: 10 },
  quote: { borderLeftWidth: 3, paddingLeft: 10, marginVertical: 6 },
  li: { flexDirection: 'row', marginBottom: 4 },
  table: { borderWidth: 1, borderRadius: 10, overflow: 'hidden', marginVertical: 6 },
  tr: { flexDirection: 'row' },
  td: { flex: 1, padding: 7 },
});
