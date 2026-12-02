import type { Endpoint, Pairing, Rect } from './Protocol';
import { isIPv4, isPrivateIPv4, sameSubnet, validPort } from './Protocol';

export interface Link {
  ip: string;
  prefix: number;
}

export interface Route {
  kind: string;
  url: string;
}

export function localHost(pair: Pairing, links: Link[]): string[] {
  return pair.lan.filter(ip => links.some(link => link.ip !== ip && sameSubnet(link.ip, ip, link.prefix)));
}

export function routes(pair: Pairing, lan: string[]): Route[] {
  const result: Route[] = [];
  if (lan.length > 0 || pair.relay !== '') result.push({ kind: 'udp', url: '' });
  lan.forEach(ip => result.push({ kind: 'lan', url: `http://${ip}:${pair.port}` }));
  if (pair.relay !== '') result.push({ kind: 'relay', url: pair.relay });
  return result;
}

interface Answer {
  t: string;
  sid: string;
  cands: Endpoint[];
}

function availableIp(ip: string): boolean {
  if (!isIPv4(ip)) return false;
  const first = Number(ip.split('.')[0]);
  return first > 0 && first < 224 && first !== 127;
}

export function candidates(json: string, sid: string, links: Link[]): Endpoint[] {
  const answer = JSON.parse(json) as Answer;
  if (answer.t !== 'p2p_answer' || answer.sid !== sid || !Array.isArray(answer.cands)) return [];
  const result: Endpoint[] = [];
  for (const remote of answer.cands.slice(0, 24)) {
    if (typeof remote?.ip !== 'string' || !availableIp(remote.ip) || !validPort(remote.port)) continue;
    const lan = isPrivateIPv4(remote.ip);
    if (lan && !links.some(link => link.ip !== remote.ip && sameSubnet(link.ip, remote.ip, link.prefix))) continue;
    if (result.some(item => item.ip === remote.ip && item.port === remote.port)) continue;
    result.push({ ip: remote.ip, port: remote.port, kind: lan ? 'lan' : 'wan' });
    if (result.length >= 12) break;
  }
  return result.sort((a, b) => Number(b.kind === 'lan') - Number(a.kind === 'lan'));
}

export interface Point {
  x: number;
  y: number;
}

export function mapPoint(rect: Rect, x: number, y: number, clamp: boolean): Point | undefined {
  if (rect.width <= 0 || rect.height <= 0 || !Number.isFinite(x) || !Number.isFinite(y)) return undefined;
  const nx = (x - rect.x) / rect.width;
  const ny = (y - rect.y) / rect.height;
  if (!clamp && (nx < 0 || nx > 1 || ny < 0 || ny > 1)) return undefined;
  return { x: Math.min(1, Math.max(0, nx)), y: Math.min(1, Math.max(0, ny)) };
}
