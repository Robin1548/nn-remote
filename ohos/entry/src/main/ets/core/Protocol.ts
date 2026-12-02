// Wire formats shared with host/udp_p2p.py and host/webrtc_stream.py.
export interface Pairing {
  v: number;
  name: string;
  token: string;
  lan: string[];
  port: number;
  relay: string;
}

export interface Endpoint {
  ip: string;
  port: number;
  kind: string;
}

export function isIPv4(ip: string): boolean {
  const parts = ip.split('.');
  return parts.length === 4 && parts.every(part => /^(0|[1-9][0-9]{0,2})$/.test(part) && Number(part) <= 255);
}

export function isPrivateIPv4(ip: string): boolean {
  if (!isIPv4(ip)) return false;
  const bytes = ip.split('.').map(Number);
  return bytes[0] === 10 || (bytes[0] === 172 && bytes[1] >= 16 && bytes[1] <= 31) ||
    (bytes[0] === 192 && bytes[1] === 168) || (bytes[0] === 169 && bytes[1] === 254);
}

export function sameSubnet(a: string, b: string, prefix: number): boolean {
  if (!isIPv4(a) || !isIPv4(b) || !Number.isInteger(prefix) || prefix < 1 || prefix > 32) return false;
  const encode = (ip: string): number => ip.split('.').reduce((value: number, octet: string) =>
    (value << 8) | Number(octet), 0);
  return (encode(a) >>> (32 - prefix)) === (encode(b) >>> (32 - prefix));
}

export function validPort(port: number): boolean {
  return Number.isInteger(port) && port > 0 && port <= 65535;
}

export function relayAuthority(relay: string): string {
  const match = /^https:\/\/(\[[a-fA-F0-9:]+\]|[a-zA-Z0-9][a-zA-Z0-9.-]{0,252})(?::([0-9]{1,5}))?\/?$/.exec(relay);
  if (!match || (match[2] && !validPort(Number(match[2])))) return '';
  return `${match[1]}${match[2] ? ':' + match[2] : ''}`;
}

// Accept only a server authority, never a URL with credentials, an arbitrary path or a redirect target.
export function parsePairing(json: string): Pairing {
  const input = JSON.parse(json) as Pairing;
  if (!input || input.v !== 1 || typeof input.token !== 'string' ||
    !/^[\x21-\x7E]{1,256}$/.test(input.token) || !validPort(input.port) || !Array.isArray(input.lan) ||
    typeof input.relay !== 'string' || (input.relay !== '' && !relayAuthority(input.relay))) {
    throw new Error('配对码格式不正确');
  }
  const lan = [...new Set(input.lan.filter(ip => typeof ip === 'string' && isPrivateIPv4(ip)))].slice(0, 8);
  if (lan.length === 0 && input.relay === '') throw new Error('配对码没有可用的主机地址');
  return {
    v: 1,
    name: typeof input.name === 'string' ? input.name.replace(/[\x00-\x1F\x7F]/g, '').slice(0, 48) : '',
    token: input.token,
    lan,
    port: input.port,
    relay: input.relay ? `https://${relayAuthority(input.relay)}` : ''
  };
}

export const UNCHANGED = 1;
export const KEY = 2;
export const DELTA = 4;
export const FRAME_HEADER = 26;
export const FRAME_AGE_MS = 150;
const FRAGMENT_BYTES = 1200;
const MAX_PARTS = 2048;
const MAX_IN_FLIGHT_FRAMES = 6;
const MAX_STREAM_BYTES = 16 * 1024 * 1024;
const STUN_COOKIE = 0x2112A442;
export const HELLO = 0x01;
export const PONG = 0x02;
export const PUNCH = 0x03;
export const PLI = 0x12;
export const NACK = 0x14;
export const BYE = 0x1F;
export const FRAGMENT = 0x20;
export const FEC = 0x21;

export interface VideoFrame {
  bytes: Uint8Array;
  avc: boolean;
  seq: number;
  width: number;
  height: number;
  x: number;
  y: number;
  cursor: number;
  flags: number;
  receivedAt: number;
}

function view(bytes: Uint8Array): DataView {
  return new DataView(bytes.buffer, bytes.byteOffset, bytes.byteLength);
}

function validFrameFlag(flags: number): boolean {
  return flags === UNCHANGED || flags === KEY || flags === DELTA;
}

export function parseFrame(bytes: Uint8Array, receivedAt: number): VideoFrame | undefined {
  if (bytes.length < FRAME_HEADER || bytes.length > MAX_STREAM_BYTES) return undefined;
  const v = view(bytes);
  const magic = v.getUint32(0);
  const avc = magic === 0x4E4E4633;
  if (!avc && magic !== 0x4E4E4632) return undefined;
  const width = v.getUint16(12);
  const height = v.getUint16(14);
  const x = v.getUint16(16);
  const y = v.getUint16(18);
  const flags = v.getUint8(21);
  const payload = v.getUint32(22);
  if (!validFrameFlag(flags) || bytes.length !== FRAME_HEADER + payload || (payload === 0) !== (flags === UNCHANGED) ||
    width === 0 || height === 0 || width > 4096 || height > 4096 || x >= width || y >= height ||
    ((avc || flags === KEY) && (x !== 0 || y !== 0))) return undefined;
  return { bytes, avc, seq: v.getUint32(4), width, height, x, y, cursor: v.getUint8(20), flags, receivedAt };
}

export function bytesEqual(a: Uint8Array, b: Uint8Array): boolean {
  if (a.length !== b.length) return false;
  let diff = 0;
  for (let i = 0; i < a.length; ++i) diff |= a[i] ^ b[i];
  return diff === 0;
}

export function hex(bytes: Uint8Array): string {
  let result = '';
  for (const byte of bytes) result += byte.toString(16).padStart(2, '0');
  return result;
}

export function packetType(bytes: Uint8Array): number {
  return bytes.length >= 8 && view(bytes).getUint32(0) === 0x4E4E5032 ? bytes[4] : 0;
}

function packet(size: number, type: number, flags: number): Uint8Array {
  const bytes = new Uint8Array(size);
  view(bytes).setUint32(0, 0x4E4E5032);
  bytes[4] = type;
  bytes[5] = flags;
  return bytes;
}

export function helloPacket(tag: Uint8Array, sid: Uint8Array, nonce: Uint8Array, active: boolean,
  avc: boolean, minRtt: number, rtt: number, loss: number, recovered: number): Uint8Array {
  const bytes = packet(40, HELLO, active ? (avc ? 3 : 1) : 0);
  bytes.set(tag, 8);
  bytes.set(nonce, 16);
  bytes.set(sid, 24);
  const v = view(bytes);
  v.setUint16(32, Math.min(65535, minRtt));
  v.setUint16(34, Math.min(65535, rtt));
  v.setUint16(36, Math.min(1000, loss));
  v.setUint16(38, recovered & 0xFFFF);
  return bytes;
}

export function sessionPacket(type: number, tag: Uint8Array, sid: Uint8Array): Uint8Array {
  const bytes = packet(24, type, 0);
  bytes.set(tag, 8);
  bytes.set(sid, 16);
  return bytes;
}

export interface Retransmit {
  seq: number;
  missing: number[];
}

export function nackPacket(tag: Uint8Array, sid: Uint8Array, request: Retransmit): Uint8Array {
  const bytes = packet(28 + request.missing.length * 2, NACK, request.missing.length);
  bytes.set(tag, 8);
  bytes.set(sid, 16);
  const v = view(bytes);
  v.setUint32(24, request.seq);
  request.missing.forEach((index, i) => v.setUint16(28 + i * 2, index));
  return bytes;
}

export function stunRequest(transaction: Uint8Array): Uint8Array {
  const bytes = new Uint8Array(20);
  const v = view(bytes);
  v.setUint16(0, 1);
  v.setUint32(4, STUN_COOKIE);
  bytes.set(transaction, 8);
  return bytes;
}

export function stunAddress(bytes: Uint8Array, transaction: Uint8Array): Endpoint | undefined {
  if (bytes.length < 20) return undefined;
  const v = view(bytes);
  const end = 20 + v.getUint16(2);
  if (v.getUint16(0) !== 0x0101 || v.getUint32(4) !== STUN_COOKIE || end !== bytes.length ||
    !bytesEqual(bytes.subarray(8, 20), transaction)) return undefined;
  for (let at = 20; at + 4 <= end;) {
    const type = v.getUint16(at);
    const len = v.getUint16(at + 2);
    if (at + 4 + len > end) return undefined;
    if ((type === 0x0020 || type === 0x0001) && len === 8 && bytes[at + 5] === 1) {
      const port = v.getUint16(at + 6) ^ (type === 0x0020 ? STUN_COOKIE >>> 16 : 0);
      const ip = v.getUint32(at + 8) ^ (type === 0x0020 ? STUN_COOKIE : 0);
      if (validPort(port)) {
        return { ip: [ip >>> 24, (ip >>> 16) & 255, (ip >>> 8) & 255, ip & 255].join('.'), port, kind: 'wan' };
      }
    }
    at += 4 + ((len + 3) & ~3);
  }
  return undefined;
}

interface Parity {
  start: number;
  count: number;
  lengthXor: number;
  data: Uint8Array;
}

class Assembly {
  readonly parts: (Uint8Array | undefined)[];
  readonly parity: Map<number, Parity> = new Map();
  readonly flags: number;
  readonly firstAt: number;
  got: number = 0;
  lastAt: number;
  lastNack: number = -Infinity;
  nacks: number = 0;

  constructor(count: number, flags: number, now: number) {
    this.parts = new Array<Uint8Array | undefined>(count);
    this.flags = flags;
    this.firstAt = now;
    this.lastAt = now;
  }
}

export function newer(seq: number, old: number): boolean {
  const delta = (seq - old) >>> 0;
  return delta > 0 && delta < 0x80000000;
}

// Retains a small number of frames, copies each fragment only when assembling its final NNF message.
export class Reassembler {
  private slots: Map<number, Assembly> = new Map();
  private completed: Set<number> = new Set();
  recovered: number = 0;
  receivedParts: number = 0;
  lostParts: number = 0;

  reset(): void {
    this.slots.clear();
    this.completed.clear();
    this.recovered = 0;
    this.receivedParts = 0;
    this.lostParts = 0;
  }

  accept(datagram: Uint8Array, now: number): VideoFrame | undefined {
    const type = packetType(datagram);
    if (type !== FRAGMENT && type !== FEC) return undefined;
    const header = type === FRAGMENT ? 16 : 20;
    const size = datagram.length - header;
    if (size < 1 || size > FRAGMENT_BYTES) return undefined;
    const v = view(datagram);
    const seq = v.getUint32(8);
    const part = v.getUint16(12);
    const total = v.getUint16(14);
    const flags = datagram[5] & 0x07;
    const group = type === FEC ? v.getUint16(6) : 0;
    if (total === 0 || total > MAX_PARTS || part >= total || !validFrameFlag(flags) ||
      this.completed.has(seq)) return undefined;
    if (type === FEC && (part % 4 !== 0 || group < 2 || group !== Math.min(4, total - part) ||
      v.getUint16(18) !== size)) return undefined;
    if (type === FRAGMENT && part + 1 !== total && size !== FRAGMENT_BYTES) return undefined;
    this.expire(now);
    let slot = this.slots.get(seq);
    if (!slot) {
      if (this.slots.size >= MAX_IN_FLIGHT_FRAMES) {
        const first = this.slots.keys().next();
        if (!first.done) this.drop(first.value);
      }
      slot = new Assembly(total, flags, now);
      this.slots.set(seq, slot);
    }
    if (slot.parts.length !== total || slot.flags !== flags) return undefined;
    if (type === FRAGMENT && !slot.parts[part]) {
      slot.parts[part] = datagram.subarray(header);
      ++slot.got;
      ++this.receivedParts;
      slot.lastAt = now;
    }
    if (type === FEC && !slot.parity.has(part)) {
      slot.parity.set(part, { start: part, count: group, lengthXor: v.getUint16(16), data: datagram.subarray(header) });
    }
    const parity = slot.parity.get(part - part % 4);
    if (parity) this.recover(slot, parity);
    if (slot.got !== total) return undefined;
    this.slots.delete(seq);
    let length = 0;
    for (const chunk of slot.parts) length += chunk?.length ?? 0;
    const joined = total === 1 ? slot.parts[0] : new Uint8Array(length);
    if (!joined) return undefined;
    if (total > 1) {
      let offset = 0;
      for (const chunk of slot.parts) {
        if (!chunk) return undefined;
        joined.set(chunk, offset);
        offset += chunk.length;
      }
    }
    const frame = parseFrame(joined, slot.firstAt);
    if (!frame || frame.flags !== flags || frame.seq !== seq) return undefined;
    this.completed.add(seq);
    if (this.completed.size > 32) {
      const first = this.completed.values().next();
      if (!first.done) this.completed.delete(first.value);
    }
    return frame;
  }

  requests(now: number, rtt: number): Retransmit[] {
    this.expire(now);
    const result: Retransmit[] = [];
    for (const [seq, slot] of this.slots) {
      if (slot.got === 0 || now - slot.lastAt < 12 || now - slot.firstAt + rtt >= FRAME_AGE_MS ||
        now - slot.lastNack < Math.max(20, rtt) || slot.nacks >= 2) continue;
      const missing: number[] = [];
      for (let i = 0; i < slot.parts.length && missing.length < 32; ++i) {
        if (!slot.parts[i]) missing.push(i);
      }
      if (missing.length) {
        result.push({ seq, missing });
        slot.lastNack = now;
        ++slot.nacks;
      }
      if (result.length === 2) break;
    }
    return result;
  }

  private expire(now: number): void {
    for (const [seq, slot] of this.slots) if (now - slot.firstAt >= FRAME_AGE_MS) this.drop(seq);
  }

  private drop(seq: number): void {
    const slot = this.slots.get(seq);
    if (slot && slot.got > 0) this.lostParts += slot.parts.length - slot.got;
    this.slots.delete(seq);
  }

  private recover(slot: Assembly, parity: Parity): void {
    let missing = -1;
    let length = parity.lengthXor;
    const end = parity.start + parity.count;
    for (let i = parity.start; i < end; ++i) {
      const part = slot.parts[i];
      if (part) {
        length ^= part.length;
      } else if (missing === -1) {
        missing = i;
      } else {
        return;
      }
    }
    if (missing < 0 || length < 1 || length > parity.data.length ||
      (missing + 1 < slot.parts.length && length !== FRAGMENT_BYTES)) return;
    const restored = parity.data.slice(0, length);
    for (let i = parity.start; i < end; ++i) {
      const part = slot.parts[i];
      if (part) for (let j = 0; j < Math.min(length, part.length); ++j) restored[j] ^= part[j];
    }
    slot.parts[missing] = restored;
    ++slot.got;
    ++this.recovered;
    ++this.lostParts;
  }
}

// Both JPEG patches and Annex B deltas depend on an intact preceding frame chain.
export class FrameOrder {
  private last: number | undefined;
  private pending: Map<number, VideoFrame> = new Map();
  waiting: boolean = true;

  reset(): void {
    this.invalidate();
    this.last = undefined;
  }

  invalidate(): void {
    this.pending.clear();
    this.waiting = true;
  }

  accept(frame: VideoFrame, now: number): VideoFrame[] {
    if (this.last !== undefined && !newer(frame.seq, this.last)) return [];
    if (now - frame.receivedAt >= FRAME_AGE_MS) {
      this.invalidate();
      return [];
    }
    if (frame.flags === KEY) {
      this.pending.clear();
      this.waiting = false;
      this.last = frame.seq;
      return [frame];
    }
    if (this.waiting || this.last === undefined) return [];
    if (!this.pending.has(frame.seq)) this.pending.set(frame.seq, frame);
    if (this.expire(now) || this.pending.size > MAX_IN_FLIGHT_FRAMES) {
      this.invalidate();
      return [];
    }
    const ready: VideoFrame[] = [];
    let next = (this.last + 1) >>> 0;
    let queued = this.pending.get(next);
    while (queued) {
      this.pending.delete(next);
      this.last = next;
      ready.push(queued);
      next = (next + 1) >>> 0;
      queued = this.pending.get(next);
    }
    return ready;
  }

  expire(now: number): boolean {
    for (const frame of this.pending.values()) {
      if (now - frame.receivedAt >= FRAME_AGE_MS) {
        this.invalidate();
        return true;
      }
    }
    return false;
  }
}

export interface Rect {
  x: number;
  y: number;
  width: number;
  height: number;
}

export function fitVideo(width: number, height: number, contentWidth: number, contentHeight: number): Rect {
  if (width <= 0 || height <= 0 || contentWidth <= 0 || contentHeight <= 0) {
    return { x: 0, y: 0, width: 0, height: 0 };
  }
  const scale = Math.min(width / contentWidth, height / contentHeight);
  const w = contentWidth * scale;
  const h = contentHeight * scale;
  return { x: (width - w) / 2, y: (height - h) / 2, width: w, height: h };
}

export const CTRL = 0x10;
export const CTRL_ACK = 0x11;

export function matchesPong(data: Uint8Array, nonce: Uint8Array, sid: Uint8Array): boolean {
  return data.length === 24 && packetType(data) === PONG &&
    bytesEqual(data.subarray(8, 16), nonce) && bytesEqual(data.subarray(16, 24), sid);
}

export function controlPacket(tag: Uint8Array, sid: Uint8Array, sequence: number, ack: boolean,
  body: Uint8Array): Uint8Array {
  const result = packet(28 + body.length, CTRL, ack ? 1 : 0);
  result.set(tag, 8);
  view(result).setUint32(16, sequence);
  result.set(sid, 20);
  result.set(body, 28);
  return result;
}

export function matchesControlAck(data: Uint8Array, sequence: number, sid: Uint8Array): boolean {
  return data.length >= 20 && packetType(data) === CTRL_ACK && view(data).getUint32(8) === sequence &&
    bytesEqual(data.subarray(12, 20), sid);
}
