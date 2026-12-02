import { connection, http, socket, webSocket } from '@kit.NetworkKit';
import { systemDateTime } from '@kit.BasicServicesKit';
import { cryptoFramework } from '@kit.CryptoArchitectureKit';
import {
  BYE, FEC, FRAGMENT, PLI, PONG, PUNCH, Reassembler, bytesEqual, controlPacket,
  helloPacket, hex, isIPv4, matchesControlAck, matchesPong, nackPacket, packetType, parseFrame, relayAuthority, sameSubnet,
  sessionPacket, stunAddress, stunRequest, validPort
} from './Protocol';
import type { Endpoint, Pairing, VideoFrame } from './Protocol';
import { candidates } from './Routes';
import type { Link, Route } from './Routes';
import { utf8 } from './PairStore';

export function clock(): number {
  return systemDateTime.getUptime(systemDateTime.TimeType.STARTUP, false);
}

export interface TransportEvents {
  frame: (frame: VideoFrame) => void;
  failed: () => void;
}

export interface Transport {
  start(): Promise<void>;
  tick(now: number): void;
  send(message: string, reliable: boolean, release?: boolean): boolean;
  keyframe(): void;
  close(): Promise<void>;
  ready(): boolean;
  label(): string;
}

export async function linksOnDefaultNetwork(): Promise<Link[]> {
  try {
    const net = await connection.getDefaultNet();
    const props = await connection.getConnectionProperties(net);
    return props.linkAddresses.filter(link => isIPv4(link.address.address)).map((link): Link => {
      return { ip: link.address.address, prefix: link.prefixLength };
    });
  } catch (_) {
    return [];
  }
}

export class WebSocketTransport implements Transport {
  private control: webSocket.WebSocket = webSocket.createWebSocket();
  private video: webSocket.WebSocket = webSocket.createWebSocket();
  private route: Route;
  private pair: Pairing;
  private events: TransportEvents;
  private alive: boolean = true;
  private controlOpen: boolean = false;
  private videoOpen: boolean = false;
  private lastKeyRequest: number = -Infinity;
  private commandTail: Promise<void> = Promise.resolve();
  private unsent: number = 0;
  private move: string = '';

  constructor(route: Route, pair: Pairing, events: TransportEvents) {
    this.route = route;
    this.pair = pair;
    this.events = events;
  }

  async start(): Promise<void> {
    const relay = this.route.kind === 'relay';
    const base = this.route.url.replace(/^http/, 'ws');
    const options: webSocket.WebSocketRequestOptions = { proxy: 'no-proxy', header: { 'X-NN-Token': this.pair.token } };
    const onFail = (): void => { if (this.alive) this.events.failed(); };
    this.control.on('open', error => { if (error) onFail(); else this.controlOpen = true; });
    this.video.on('open', error => { if (error) onFail(); else this.videoOpen = true; });
    this.control.on('error', onFail);
    this.control.on('close', onFail);
    this.video.on('error', onFail);
    this.video.on('close', onFail);
    this.video.on('message', (error, data) => {
      if (!this.alive || error || typeof data === 'string') return;
      const frame = parseFrame(new Uint8Array(data), clock());
      if (frame && !frame.avc) this.events.frame(frame);
    });
    const ctrlPath = relay ? '/nn/ws-control' : '/ws/control';
    const streamPath = relay ? '/nn/ws-stream' : '/ws/stream';
    const ok = await Promise.all([
      this.control.connect(`${base}${ctrlPath}?display_index=0`, options),
      this.video.connect(`${base}${streamPath}?display_index=0&max_width=1600&quality=70&fps=30`, options)
    ]);
    if (!this.alive) {
      await this.closeSockets();
      return;
    }
    if (!ok[0] || !ok[1]) throw new Error('WebSocket handshake failed');
  }

  tick(_now: number): void {
    if (this.move && this.unsent === 0) {
      const message = this.move;
      this.move = '';
      this.enqueue(message);
    }
  }

  send(message: string, reliable: boolean, release: boolean = false): boolean {
    if (!this.ready()) return false;
    if (!reliable) {
      // Keep only the newest mouse position while the socket is busy.
      this.move = message;
      return true;
    }
    this.move = '';
    if (this.unsent >= (release ? 56 : 40)) return false;
    this.enqueue(message);
    return true;
  }

  private enqueue(message: string): void {
    ++this.unsent;
    this.commandTail = this.commandTail.then(async () => {
      // Continue draining already accepted key/button events during a graceful close.
      if (this.controlOpen && !await this.control.send(message)) throw new Error('WebSocket send failed');
    }).catch(() => {
      if (this.alive) this.events.failed();
    }).finally(() => { --this.unsent; });
  }

  keyframe(): void {
    const now = clock();
    if (this.alive && this.videoOpen && now - this.lastKeyRequest >= 250) {
      this.lastKeyRequest = now;
      this.video.send('{"t":"keyframe"}').catch(() => {});
    }
  }

  ready(): boolean { return this.alive && this.controlOpen && this.videoOpen; }
  label(): string { return this.route.kind === 'relay' ? 'HTTPS 中继' : '局域网直连'; }

  async close(): Promise<void> {
    if (!this.alive) return;
    this.alive = false;
    await Promise.race([this.commandTail, delay(240)]);
    this.controlOpen = false;
    this.videoOpen = false;
    await this.closeSockets();
  }

  private async closeSockets(): Promise<void> {
    await Promise.race([
      Promise.allSettled([Promise.resolve().then(() => this.control.close()), Promise.resolve().then(() => this.video.close())]),
      delay(300)
    ]);
  }
}

interface StunServer {
  host: string;
  port: number;
}

interface IceUrl { urls: string | string[]; }
interface IceReply { ice_servers: IceUrl[]; }
interface Offer { t: string; sid: string; cands: Endpoint[]; }
interface RequestHeaders { 'Content-Type': string; 'X-NN-Token': string; }
interface Probe { nonce: Uint8Array; sentAt: number; }

class Command {
  bytes: Uint8Array;
  sequence: number;
  attempts: number = 0;
  sentAt: number = -Infinity;

  constructor(bytes: Uint8Array, sequence: number) {
    this.bytes = bytes;
    this.sequence = sequence;
  }
}

function delay(ms: number): Promise<void> {
  return new Promise<void>(resolve => { setTimeout(() => resolve(), ms); });
}

export class UdpTransport implements Transport {
  private udp: socket.UDPSocket = socket.constructUDPSocketInstance();
  private events: TransportEvents;
  private pair: Pairing;
  private link: Link[];
  private lan: string[];
  private alive: boolean = true;
  private bound: boolean = false;
  private closing: boolean = false;
  private tag: Uint8Array = new Uint8Array(0);
  private sid: Uint8Array = cryptoFramework.createRandom().generateRandomSync(8).data;
  private requests: Set<http.HttpRequest> = new Set();
  private transaction: Uint8Array = new Uint8Array(0);
  private stunServers: Endpoint[] = [];
  private stunResult: Endpoint | undefined;
  private probes: Probe[] = [];
  private remote: Endpoint[] = [];
  private incomingPunch: Endpoint[] = [];
  private peer: Endpoint | undefined;
  private lastHello: number = -Infinity;
  private lastPong: number = -Infinity;
  private gotVideo: boolean = false;
  private lastKeyRequest: number = -Infinity;
  private rtt: number = 35;
  private minRtt: number = 0;
  private loss: number = 0;
  private lastQos: number = 0;
  private lost: number = 0;
  private parts: number = 0;
  private frames: Reassembler = new Reassembler();
  private sequence: number = 0;
  private commands: Command[] = [];
  private move: string = '';

  constructor(pair: Pairing, links: Link[], lan: string[], events: TransportEvents) {
    this.pair = pair;
    this.lan = lan;
    this.link = links;
    this.events = events;
  }

  async start(): Promise<void> {
    const md = cryptoFramework.createMd('SHA256');
    await md.update({ data: utf8('nnp2:' + this.pair.token) });
    this.tag = (await md.digest()).data.slice(0, 8);
    if (!this.alive) return;
    this.udp.on('message', value => this.receive(new Uint8Array(value.message), value.remoteInfo));
    this.udp.on('error', () => {}); // A single unreachable candidate must not tear down the others.
    await this.udp.bind({ address: '0.0.0.0', family: 1, port: 0 });
    if (!this.alive) {
      await this.udp.close().catch(() => {});
      return;
    }
    this.bound = true;
    await this.udp.setExtraOptions({ receiveBufferSize: 1024 * 1024 }).catch(() => {});
    const port = (await this.udp.getLocalAddress()).port;
    if (port === undefined || !validPort(port) || !this.alive) return;
    const relayApi = this.pair.relay ? this.pair.relay + '/nn/api' : '';
    const local = this.link.filter(link => this.lan.some(ip => ip !== link.ip &&
      sameSubnet(link.ip, ip, link.prefix))).slice(0, 4).map((link): Endpoint => {
      return { ip: link.ip, port, kind: 'lan' };
    });
    if (this.lan.length > 0) {
      // Start the local offer without depending on public DNS, TLS or STUN.
      const offered = await Promise.all(this.lan.map(ip => this.offer(`http://${ip}:${this.pair.port}/api`, local)));
      if (offered.some(ok => ok)) await delay(240);
      if (!this.alive || this.peer) return;
    }
    if (relayApi) {
      const stun = await this.probeStun(relayApi);
      if (!this.alive || this.peer) return;
      if (stun) await this.offer(relayApi, local.concat([stun]));
    }
    if (this.alive && this.remote.length === 0) throw new Error('No IPv4 P2P candidates');
  }

  private async offer(base: string, local: Endpoint[]): Promise<boolean> {
    try {
      const offer: Offer = { t: 'p2p_offer', sid: hex(this.sid), cands: local };
      const reply = await this.request(base + '/p2p/offer', JSON.stringify(offer));
      if (!this.alive || this.peer) return false;
      for (const answer of candidates(reply, offer.sid, this.link)) {
        if (this.remote.length >= 16) break;
        if (!this.remote.some(ep => ep.ip === answer.ip && ep.port === answer.port)) this.remote.push(answer);
      }
      if (this.remote.length > 0) this.ping(clock());
      return this.remote.length > 0;
    } catch (_) {
      return false;
    }
  }

  private async request(url: string, body: string = ''): Promise<string> {
    const request = http.createHttp();
    this.requests.add(request);
    const header: RequestHeaders = { 'Content-Type': 'application/json', 'X-NN-Token': this.pair.token };
    try {
      const options: http.HttpRequestOptions = {
        header, method: body ? http.RequestMethod.POST : http.RequestMethod.GET,
        expectDataType: http.HttpDataType.STRING, connectTimeout: 700, readTimeout: 1050,
        maxLimit: 64 * 1024, maxRedirects: 0, usingProxy: false
      };
      if (body) options.extraData = body;
      const result = await request.request(url, options);
      if (result.responseCode !== 200 || typeof result.result !== 'string') throw new Error('Signal request failed');
      return result.result;
    } finally {
      if (this.requests.delete(request)) request.destroy();
    }
  }

  private async probeStun(relayApi: string): Promise<Endpoint | undefined> {
    const authority = relayAuthority(this.pair.relay);
    const host = authority.startsWith('[') ? '' : authority.split(':')[0];
    const target: StunServer = { host, port: 3478 };
    try {
      const json = await this.request(relayApi + '/ice');
      const reply = JSON.parse(json) as IceReply;
      if (Array.isArray(reply.ice_servers)) {
        for (const server of reply.ice_servers.slice(0, 8)) {
          if (typeof server?.urls !== 'string') continue;
          const match = /^stun:([A-Za-z0-9.-]{1,253})(?::([0-9]{1,5}))?$/.exec(server.urls);
          if (match && (!match[2] || validPort(Number(match[2])))) {
            target.host = match[1];
            target.port = match[2] ? Number(match[2]) : 3478;
            break;
          }
        }
      }
    } catch (_) { /* Use the repository's default STUN endpoint on the paired relay. */ }
    if (!target.host || !this.alive) return undefined;
    try {
      const addresses = await Promise.race([connection.getAddressesByName(target.host),
        new Promise<connection.NetAddress[]>(resolve => { setTimeout(() => resolve([]), 600); })]);
      if (!this.alive) return undefined;
      this.stunServers = addresses.filter(address => isIPv4(address.address)).slice(0, 3).map((address): Endpoint => {
        return { ip: address.address, port: target.port, kind: 'stun' };
      });
      if (this.stunServers.length === 0) return undefined;
      this.transaction = cryptoFramework.createRandom().generateRandomSync(12).data;
      const pkt = stunRequest(this.transaction);
      this.stunServers.forEach(ep => this.sendTo(pkt, ep));
      for (let i = 0; i < 8 && this.alive && !this.stunResult; ++i) {
        await delay(55);
        if (i === 2 && !this.stunResult) this.stunServers.forEach(ep => this.sendTo(pkt, ep));
      }
      return this.stunResult;
    } catch (_) {
      return undefined;
    } finally {
      this.stunServers = [];
    }
  }

  private receive(data: Uint8Array, from: socket.SocketRemoteInfo): void {
    if (!this.alive || !validPort(from.port)) return;
    const now = clock();
    const type = packetType(data);
    if (type === 0 && this.stunServers.some(ep => ep.ip === from.address && ep.port === from.port)) {
      this.stunResult = stunAddress(data, this.transaction) ?? this.stunResult;
      return;
    }
    const samePeer = this.peer?.ip === from.address && this.peer.port === from.port;
    if (!this.closing && !this.peer && type === PUNCH && data.length === 16 &&
      bytesEqual(data.subarray(8), this.sid) && isIPv4(from.address) && this.incomingPunch.length < 20 &&
      !this.incomingPunch.some(ep => ep.ip === from.address && ep.port === from.port)) {
      // Accept a different NAT-mapped port only for the IP advertised by the authenticated offer response.
      this.incomingPunch.push({ ip: from.address, port: from.port, kind: 'wan' });
    } else if (!this.closing && type === PONG) {
      const probed = this.probes.find(probe => matchesPong(data, probe.nonce, this.sid));
      const exact = this.remote.find(ep => ep.ip === from.address && ep.port === from.port);
      const learned = this.incomingPunch.find(ep => ep.ip === from.address && ep.port === from.port &&
        this.remote.some(remote => remote.ip === ep.ip && remote.kind === 'wan'));
      if (probed && (samePeer || (!this.peer && (exact || learned)))) {
        this.lastPong = now;
        const sample = Math.max(1, now - probed.sentAt);
        this.rtt = Math.round(this.rtt * 0.70 + sample * 0.30);
        this.minRtt = this.minRtt ? Math.min(this.minRtt, sample) : sample;
        if (!this.peer) {
          this.peer = exact ?? learned;
          this.ping(now);
        }
      }
    } else if (samePeer && (type === FRAGMENT || type === FEC) && !this.closing) {
      const frame = this.frames.accept(data, now);
      if (frame?.avc) {
        this.gotVideo = true;
        this.events.frame(frame);
      }
    } else if (samePeer && this.commands.length > 0 && matchesControlAck(data, this.commands[0].sequence, this.sid)) {
      this.commands.shift();
      this.pumpCommands(now);
    }
  }

  private ping(now: number): void {
    const targets: Endpoint[] = this.peer ? [this.peer] : this.remote.concat(this.incomingPunch.filter(ep =>
      this.remote.some(remote => remote.ip === ep.ip && remote.kind === 'wan')));
    if (targets.length === 0) return;
    let nonce: Uint8Array;
    try {
      nonce = cryptoFramework.createRandom().generateRandomSync(8).data;
    } catch (_) {
      this.events.failed();
      return;
    }
    this.probes.push({ nonce, sentAt: now });
    this.probes = this.probes.filter(probe => now - probe.sentAt < 2000).slice(-12);
    const pkt = helloPacket(this.tag, this.sid, nonce, this.peer !== undefined, true, this.minRtt, this.rtt,
      this.loss, this.frames.recovered);
    targets.forEach(ep => this.sendTo(pkt, ep));
    this.lastHello = now;
  }

  tick(now: number): void {
    if (!this.alive || this.closing) return;
    if (now - this.lastHello >= (this.peer && this.gotVideo ? 900 : 135)) this.ping(now);
    if (!this.peer) return;
    if (now - this.lastPong >= 3600) {
      this.events.failed();
      return;
    }
    for (const request of this.frames.requests(now, this.rtt)) {
      this.sendTo(nackPacket(this.tag, this.sid, request), this.peer);
    }
    if (now - this.lastQos >= 1000) {
      const lost = this.frames.lostParts - this.lost;
      const delivered = this.frames.receivedParts - this.parts;
      this.loss = lost + delivered > 0 ? Math.round(1000 * lost / (lost + delivered)) : 0;
      this.lost = this.frames.lostParts;
      this.parts = this.frames.receivedParts;
      this.lastQos = now;
    }
    this.pumpCommands(now);
    if (this.move && this.commands.length === 0) {
      const message = this.move;
      this.move = '';
      this.sendTo(controlPacket(this.tag, this.sid, this.nextSequence(), false, utf8(message)), this.peer);
    }
  }

  private nextSequence(): number {
    this.sequence = (this.sequence + 1) >>> 0;
    return this.sequence;
  }

  send(message: string, reliable: boolean, release: boolean = false): boolean {
    if (!this.ready()) return false;
    if (!reliable) {
      this.move = message;
      return true;
    }
    this.move = '';
    const payload = utf8(message);
    if (this.commands.length >= (release ? 56 : 40) || payload.length > 1150) return false;
    const seq = this.nextSequence();
    this.commands.push(new Command(controlPacket(this.tag, this.sid, seq, true, payload), seq));
    this.pumpCommands(clock());
    return true;
  }

  private pumpCommands(now: number): void {
    const command = this.commands[0];
    if (!command || !this.peer || now - command.sentAt < Math.max(35, this.rtt * 1.5)) return;
    if (command.attempts >= 4) {
      if (!this.closing) this.events.failed();
      return;
    }
    ++command.attempts;
    command.sentAt = now;
    this.sendTo(command.bytes, this.peer);
  }

  keyframe(): void {
    const now = clock();
    if (this.peer && now - this.lastKeyRequest >= 250) {
      this.lastKeyRequest = now;
      this.sendTo(sessionPacket(PLI, this.tag, this.sid), this.peer);
    }
  }

  ready(): boolean { return this.alive && !this.closing && this.peer !== undefined; }
  label(): string { return this.peer?.kind === 'lan' ? 'UDP P2P · 局域网' : 'UDP P2P · 跨网'; }

  async close(): Promise<void> {
    if (!this.alive || this.closing) return;
    this.closing = true;
    for (const request of this.requests) request.destroy();
    this.requests.clear();
    const peer = this.peer;
    if (peer) {
      const until = clock() + 350;
      while (this.commands.length > 0 && clock() < until) {
        this.pumpCommands(clock());
        await delay(16);
      }
      await this.sendTo(sessionPacket(BYE, this.tag, this.sid), peer);
    }
    this.alive = false;
    this.frames.reset();
    if (this.bound) await this.udp.close().catch(() => {});
  }

  private async sendTo(bytes: Uint8Array, ep: Endpoint): Promise<void> {
    if (!this.alive || !this.bound) return;
    try {
      await this.udp.send({ data: bytes.buffer, address: { address: ep.ip, family: 1, port: ep.port } });
    } catch (_) { /* A dropped datagram is handled by the probe or control retry deadline. */ }
  }
}
