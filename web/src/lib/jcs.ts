const encoder = new TextEncoder();

function assertWellFormed(value: string): void {
  for (let i = 0; i < value.length; i += 1) {
    const unit = value.charCodeAt(i);
    if (unit >= 0xd800 && unit <= 0xdbff) {
      const next = value.charCodeAt(i + 1);
      if (!(next >= 0xdc00 && next <= 0xdfff)) throw new Error('Lone UTF-16 surrogate is not permitted in JCS input');
      i += 1;
    } else if (unit >= 0xdc00 && unit <= 0xdfff) throw new Error('Lone UTF-16 surrogate is not permitted in JCS input');
  }
}

function compareUtf16(a: string, b: string): number {
  for (let i = 0; i < Math.min(a.length, b.length); i += 1) {
    const delta = a.charCodeAt(i) - b.charCodeAt(i);
    if (delta) return delta;
  }
  return a.length - b.length;
}

export function canonicalizeJcs(value: unknown): string {
  if (value === null) return 'null';
  if (typeof value === 'boolean') return value ? 'true' : 'false';
  if (typeof value === 'number') {
    if (!Number.isFinite(value)) throw new Error(`Non-finite number ${String(value)} is not permitted in RFC 8785 JCS`);
    if (Number.isInteger(value) && Math.abs(value) > Number.MAX_SAFE_INTEGER && Math.abs(value) < 1e21) throw new Error(`Integer ${String(value)} exceeds IEEE 754 safe integer range`);
    return Object.is(value, -0) ? '0' : JSON.stringify(value);
  }
  if (typeof value === 'string') { assertWellFormed(value); return JSON.stringify(value); }
  if (Array.isArray(value)) return `[${value.map((item) => {
    if (item === undefined) throw new Error('Array elements cannot be undefined in RFC 8785 JCS');
    return canonicalizeJcs(item);
  }).join(',')}]`;
  if (typeof value === 'object') {
    const record = value as Record<string, unknown>;
    return `{${Object.keys(record).sort(compareUtf16).flatMap((key) => {
      assertWellFormed(key);
      const item = record[key];
      return item === undefined ? [] : [`${JSON.stringify(key)}:${canonicalizeJcs(item)}`];
    }).join(',')}}`;
  }
  throw new Error(`Unsupported value type "${typeof value}" for RFC 8785 JCS`);
}

export function canonicalizeJcsBytes(value: unknown): Uint8Array { return encoder.encode(canonicalizeJcs(value)); }

/** Strict JSON parser for signed documents: duplicate names, lone surrogates, unsafe integer tokens rejected. */
export function parseStrictJson(text: string): unknown {
  let at = 0;
  const fail = (message: string): never => { throw new Error(`Strict JSON parse error at ${at}: ${message}`); };
  const ws = () => { while (at < text.length && /[\t\n\r ]/.test(text[at]!)) at += 1; };
  const string = (): string => {
    if (text[at] !== '"') return fail('expected string');
    const start = at++;
    while (at < text.length) {
      const c = text[at++]!;
      if (c === '"') {
        let parsed: string;
        try { parsed = JSON.parse(text.slice(start, at)) as string; } catch { return fail('invalid string escape'); }
        assertWellFormed(parsed); return parsed;
      }
      if (c === '\\') { if (at >= text.length) return fail('truncated escape'); at += 1; }
      else if (c.charCodeAt(0) < 0x20) return fail('unescaped control character');
    }
    return fail('unterminated string');
  };
  const value = (): unknown => {
    ws(); const c = text[at];
    if (c === '"') return string();
    if (c === '{') {
      at += 1; ws(); const result: Record<string, unknown> = Object.create(null) as Record<string, unknown>;
      if (text[at] === '}') { at += 1; return result; }
      while (at < text.length) {
        ws(); const key = string(); if (Object.hasOwn(result, key)) return fail(`duplicate object key ${JSON.stringify(key)}`);
        ws(); if (text[at++] !== ':') return fail('expected colon'); result[key] = value(); ws();
        const sep = text[at++]; if (sep === '}') return result; if (sep !== ',') return fail('expected comma or closing brace');
      }
      return fail('unterminated object');
    }
    if (c === '[') {
      at += 1; ws(); const items: unknown[] = []; if (text[at] === ']') { at += 1; return items; }
      while (at < text.length) { items.push(value()); ws(); const sep = text[at++]; if (sep === ']') return items; if (sep !== ',') return fail('expected comma or closing bracket'); }
      return fail('unterminated array');
    }
    for (const [word, parsed] of [['true', true], ['false', false], ['null', null]] as const) if (text.startsWith(word, at)) { at += word.length; return parsed; }
    const match = /^-?(?:0|[1-9]\d*)(?:\.\d+)?(?:[eE][+-]?\d+)?/.exec(text.slice(at));
    if (match) {
      at += match[0].length;
      if (/^-?(?:0|[1-9]\d*)$/.test(match[0])) { const n = BigInt(match[0]); if (n > BigInt(Number.MAX_SAFE_INTEGER) || n < BigInt(Number.MIN_SAFE_INTEGER)) return fail(`integer ${match[0]} exceeds IEEE 754 safe integer range`); }
      const number = Number(match[0]);
      if (!Number.isFinite(number)) return fail('non-finite numeric value');
      if (Number.isInteger(number) && Math.abs(number) > Number.MAX_SAFE_INTEGER && Math.abs(number) < 1e21) return fail(`integer-valued number ${match[0]} exceeds IEEE 754 safe integer range`);
      return number;
    }
    return fail('expected JSON value');
  };
  const parsed = value(); ws(); if (at !== text.length) return fail('trailing data'); return parsed;
}
