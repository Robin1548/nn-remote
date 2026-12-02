import assert from 'node:assert/strict';
import { existsSync, readFileSync } from 'node:fs';
import { registerHooks, stripTypeScriptTypes } from 'node:module';
import { test } from 'node:test';
import { fileURLToPath } from 'node:url';
import { sdk } from './mock-sdk.mjs';

const core = new URL('../entry/src/main/ets/core/', import.meta.url);
registerHooks({
  resolve(specifier, context, nextResolve) {
    if (context.parentURL?.startsWith(core.href)) {
      if (specifier.startsWith('@kit.') || specifier === 'libnn_decoder.so') {
        return { url: new URL('./mock-sdk.mjs', import.meta.url).href, shortCircuit: true };
      }
      if (specifier.startsWith('./')) {
        const ts = new URL(`${specifier}.ts`, core);
        const url = existsSync(fileURLToPath(ts)) ? ts : new URL(`${specifier}.ets`, core);
        return { url: url.href, shortCircuit: true };
      }
    }
    return nextResolve(specifier, context);
  },
  load(url, context, nextLoad) {
    if (url.startsWith(core.href)) {
      return { format: 'module', shortCircuit: true, source: stripTypeScriptTypes(readFileSync(new URL(url), 'utf8')) };
    }
    return nextLoad(url, context);
  }
});

const {
  KEY, DELTA, UNCHANGED, FrameOrder, Reassembler, controlPacket, fitVideo, helloPacket,
  matchesControlAck, matchesPong, parseFrame, parsePairing, stunAddress, stunRequest
} = await import(new URL('Protocol.ts', core));
const { candidates, localHost, mapPoint, routes } = await import(new URL('Routes.ts', core));
const { decodePairing } = await import(new URL('PairStore.ets', core));
const { Session } = await import(new URL('Session.ets', core));

const fakePair = {
  v: 1, name: '实验主机', token: 'test-only-token', lan: ['192.168.5.20'], port: 48080,
  relay: 'https://relay.example.test:34433'
};

// Equivalent to host/webrtc_stream.py _pack_nnf2 and _pack_nnf3 (network byte order).
function video(seq, flags, payload, avc = true) {
  const header = Buffer.alloc(26);
  header.write(avc ? 'NNF3' : 'NNF2');
  header.writeUInt32BE(seq, 4);
  [1920, 1080, 640, 360, 0, 0].forEach((n, i) => header.writeUInt16BE(n, 8 + 2 * i));
  header[20] = 1;
  header[21] = flags;
  header.writeUInt32BE(payload.length, 22);
  return Buffer.concat([header, payload]);
}

function parts(frame) {
  const count = Math.ceil(frame.length / 1200);
  return Array.from({ length: count }, (_, i) => {
    const header = Buffer.from('4e4e5032200000000000000000000000', 'hex');
    header[5] = frame[21];
    header.writeUInt32BE(frame.readUInt32BE(4), 8);
    header.writeUInt16BE(i, 12);
    header.writeUInt16BE(count, 14);
    return Buffer.concat([header, frame.subarray(i * 1200, (i + 1) * 1200)]);
  });
}

function parity(fragments) {
  const header = Buffer.from('4e4e503221000000000000000000000000000000', 'hex');
  header[5] = fragments[0][5];
  header.writeUInt16BE(fragments.length, 6);
  fragments[0].copy(header, 8, 8, 16);
  const data = Buffer.alloc(1200);
  let lengthXor = 0;
  for (const part of fragments) {
    lengthXor ^= part.length - 16;
    for (let i = 16; i < part.length; i++) data[i - 16] ^= part[i];
  }
  header.writeUInt16BE(lengthXor, 16);
  header.writeUInt16BE(data.length, 18);
  return Buffer.concat([header, data]);
}

const bytes = hex => Uint8Array.from(Buffer.from(hex, 'hex'));

test('pairing accepts the host’s unpadded nn1 code and rejects unsafe relay URLs', () => {
  const code = 'nn1:' + Buffer.from(JSON.stringify(fakePair)).toString('base64url');
  assert.deepEqual(decodePairing(code), fakePair);
  assert.throws(() => decodePairing(code.replace('nn1:', 'nn2:')));
  for (const relay of ['http://relay.example.test', 'https://user@relay.example.test',
    'https://relay.example.test/nn/', 'https://relay.example.test:70000']) {
    assert.throws(() => parsePairing(JSON.stringify({ ...fakePair, relay })));
  }
});

test('local routes require a matching subnet; candidate and input coordinates are checked', () => {
  const links = [{ ip: '192.168.5.10', prefix: 24 }];
  const lan = localHost({ ...fakePair, lan: ['192.168.5.20', '192.168.6.20'] }, links);
  assert.deepEqual(lan, ['192.168.5.20']);
  assert.deepEqual(routes(fakePair, lan).map(route => route.kind), ['udp', 'lan', 'relay']);
  assert.deepEqual(routes(fakePair, []).map(route => route.kind), ['udp', 'relay']);
  assert.deepEqual(routes({ ...fakePair, relay: '' }, []), []);
  const reply = JSON.stringify({ t: 'p2p_answer', sid: '1234', cands: [
    { ip: '192.168.6.20', port: 48082 }, { ip: '203.0.113.40', port: 25000 },
    { ip: '192.168.5.20', port: 48082 }, { ip: '192.168.5.20', port: 48082 }, { ip: '224.0.0.1', port: 20000 }
  ] });
  assert.deepEqual(candidates(reply, '1234', links).map(candidate => candidate.ip), ['192.168.5.20', '203.0.113.40']);
  assert.deepEqual(candidates(reply, '4321', links), []);
  const rect = fitVideo(800, 600, 1920, 1080);
  assert.deepEqual(rect, { x: 0, y: 75, width: 800, height: 450 });
  assert.deepEqual(mapPoint(rect, 400, 300, false), { x: 0.5, y: 0.5 });
  assert.equal(mapPoint(rect, 400, 10, false), undefined);
  assert.deepEqual(mapPoint(rect, 810, 10, true), { x: 1, y: 0 });
});

test('handshake, STUN and reliable input match the Python wire layout', () => {
  const tag = bytes('a1a2a3a4a5a6a7a8');
  const sid = bytes('1011121314151617');
  const nonce = bytes('0102030405060708');
  // struct.pack('!4sBBH8sQ8sHHHH', b'NNP2', 1, 3, 0, tag, int.from_bytes(nonce, 'big'), sid, 18, 32, 3, 7)
  assert.deepEqual(helloPacket(tag, sid, nonce, true, true, 18, 32, 3, 7),
    bytes('4e4e503201030000a1a2a3a4a5a6a7a8010203040506070810111213141516170012002000030007'));
  const pong = bytes('4e4e50320201000001020304050607081011121314151617');
  assert.equal(matchesPong(pong, nonce, sid), true);
  assert.equal(matchesPong(pong, sid, sid), false);
  assert.equal(matchesPong(pong.subarray(0, 23), nonce, sid), false);
  assert.deepEqual(controlPacket(tag, sid, 0x00010203, true, bytes('7b7d')),
    bytes('4e4e503210010000a1a2a3a4a5a6a7a80001020310111213141516177b7d'));
  const ack = bytes('4e4e5032110000000001020310111213141516177b7d');
  assert.equal(matchesControlAck(ack, 0x00010203, sid), true);
  assert.equal(matchesControlAck(ack, 0x00010204, sid), false);
  const tx = bytes('0102030405060708090a0b0c');
  assert.deepEqual(stunRequest(tx), bytes('000100002112a4420102030405060708090a0b0c'));
  const stun = bytes('0101000c2112a4420102030405060708090a0b0c002000080001f552e112a66a');
  assert.deepEqual(stunAddress(stun, tx), { ip: '192.0.2.40', port: 54336, kind: 'wan' });
  assert.equal(stunAddress(stun, new Uint8Array(12)), undefined);
  assert.equal(stunAddress(stun.subarray(0, -1), tx), undefined);
});

test('invalid frames are rejected and NNP2 recovers one lost fragment after reordering', () => {
  const data = Buffer.alloc(3031);
  for (let i = 0; i < data.length; i++) data[i] = (i * 7) % 251;
  const frame = video(15, KEY, data);
  assert.equal(parseFrame(frame.subarray(0, frame.length - 1), 0), undefined);
  const invalid = Buffer.from(frame);
  invalid[21] = KEY | DELTA;
  assert.equal(parseFrame(invalid, 0), undefined);
  const block = parts(frame);
  const reassembler = new Reassembler();
  assert.equal(reassembler.accept(block[2], 10), undefined);
  assert.equal(reassembler.accept(block[0], 11), undefined);
  assert.deepEqual(reassembler.requests(24, 25), [{ seq: 15, missing: [1] }]);
  assert.equal(reassembler.requests(26, 25).length, 0);
  const recovered = reassembler.accept(parity(block), 29);
  assert.deepEqual(Buffer.from(recovered.bytes), frame);
  assert.equal(reassembler.recovered, 1);
  assert.equal(reassembler.accept(block[1], 38), undefined);
  assert.equal(reassembler.requests(128, 25).length, 0);
});

test('sequence wrap and gaps require a fresh reference after the reorder deadline', () => {
  const order = new FrameOrder();
  const frame = (seq, flags, now) => parseFrame(video(seq, flags,
    flags === UNCHANGED ? Buffer.alloc(0) : Buffer.from([1])), now);
  assert.deepEqual(order.accept(frame(0xfffffffe, DELTA, 1), 1), []);
  assert.deepEqual(order.accept(frame(0xffffffff, KEY, 2), 2).map(value => value.seq), [0xffffffff]);
  assert.deepEqual(order.accept(frame(1, DELTA, 3), 3), []);
  assert.deepEqual(order.accept(frame(0, UNCHANGED, 4), 4).map(value => value.seq), [0, 1]);
  assert.deepEqual(order.accept(frame(3, DELTA, 5), 5), []);
  assert.equal(order.expire(155), true);
  assert.equal(order.waiting, true);
  assert.deepEqual(order.accept(frame(0xffffffff, KEY, 156), 156), []);
  assert.deepEqual(order.accept(frame(4, DELTA, 157), 157), []);
  assert.deepEqual(order.accept(frame(5, KEY, 158), 158).map(value => value.seq), [5]);
});

const settled = () => new Promise(resolve => setImmediate(resolve));

function localPong(udp, from = '192.168.5.20') {
  const helloPacket = udp.sent.find(item => Buffer.from(item.data)[4] === 1);
  assert.ok(helloPacket, JSON.stringify({ requests: sdk.http.map(req => req.url), sent: udp.sent }));
  const hello = Buffer.from(helloPacket.data);
  const pong = Buffer.concat([Buffer.from('4e4e503202010000', 'hex'), hello.subarray(16, 32)]);
  udp.receive(pong, from, 48082);
}

test('P2P handshake alone is not live; video timeout falls back to LAN, then the HTTPS relay', async t => {
  t.mock.timers.enable({ apis: ['Date', 'setTimeout', 'setInterval'], now: 1000 });
  let state;
  const session = new Session(value => { state = value; }, { jpeg: () => true, clear() {} });
  t.after(() => session.disconnect());
  await session.connect(fakePair);
  await settled();
  const udp = sdk.udp.at(-1);
  localPong(udp, '192.168.5.30');
  assert.equal(udp.sent.filter(item => Buffer.from(item.data)[5] === 3).length, 0);
  localPong(udp);
  assert.equal(udp.sent.filter(item => Buffer.from(item.data)[5] === 3).length, 1);
  assert.equal(state.phase, 'opening');
  assert.equal(session.key(0x41, true), false);
  t.mock.timers.tick(5100);
  await settled();
  assert.equal(udp.closed, true);
  assert.equal(state.path, '局域网直连');
  assert.match(sdk.ws.at(-1).url, /^ws:\/\/192\.168\.5\.20:48080\/ws\/stream\?/);
  sdk.ws.at(-1).emit('error', {});
  await settled();
  const [control, stream] = sdk.ws.slice(-2);
  assert.match(stream.url, /^wss:\/\/relay\.example\.test:34433\/nn\/ws-stream\?/);
  assert.equal(stream.options.header['X-NN-Token'], fakePair.token);
  assert.ok(!stream.url.includes(fakePair.token));
  assert.equal(state.phase, 'opening');
  stream.receive(video(1, KEY, Buffer.from([0xff, 0xd8, 0xff, 0xd9]), false));
  await settled();
  assert.equal(state.phase, 'live');
  session.resize(800, 600);
  stream.receive(video(2, KEY, Buffer.from([0xff, 0xd8, 0xff, 0xd9]), false));
  await settled();
  assert.equal(session.mouse(400, 10, 'down_abs', 'left'), false);
  assert.equal(session.mouse(400, 300, 'down_abs', 'left'), true);
  assert.equal(session.key(0x41, true), true);
  session.disconnect();
  await settled();
  assert.deepEqual(control.messages, [
    { t: 'mouse_abs', ev: 'down_abs', nx: 0.5, ny: 0.5, btn: 'left', display_index: 0 },
    { t: 'key', k: 0x41, ev: 'down' }, { t: 'key', k: 0x41, ev: 'up' }, { t: 'mouse_btn', ev: 'up', btn: 'left' }
  ]);
});

test('P2P is reported live only after the decoder renders its first H.264 frame', async t => {
  t.mock.timers.enable({ apis: ['Date', 'setTimeout', 'setInterval'], now: 3000 });
  let state;
  const session = new Session(value => { state = value; }, { jpeg: () => false, clear() {} });
  t.after(() => session.disconnect());
  await session.connect({ ...fakePair, relay: '' });
  session.setSurface('1');
  await settled();
  const udp = sdk.udp.at(-1);
  localPong(udp);
  udp.receive(parts(video(1, KEY, Buffer.from([0, 0, 0, 1, 0x65])))[0], '192.168.5.20', 48082);
  assert.equal(sdk.avc.submitted, 1);
  assert.equal(state.phase, 'opening');
  sdk.avc.output = 1;
  t.mock.timers.tick(20);
  assert.equal(state.phase, 'live');
  assert.equal(state.path, 'UDP P2P · 局域网');
});


test('cross-network offer advertises the STUN mapping before attempting public UDP', async t => {
  t.mock.timers.enable({ apis: ['Date', 'setTimeout', 'setInterval'], now: 7000 });
  const saved = { lan: sdk.lan, remote: sdk.remote, ice: sdk.ice };
  sdk.lan = [{ address: { address: '10.0.1.9' }, prefixLength: 24 }];
  sdk.remote = { ip: '203.0.113.40', port: 50082, kind: 'wan' };
  sdk.ice = [{ urls: 'stun:stun.example.test:3479' }];
  const session = new Session(() => {}, { jpeg: () => false, clear() {} });
  t.after(() => { session.disconnect(); Object.assign(sdk, saved); });
  const callsBefore = sdk.http.length;
  const linksBefore = sdk.ws.length;
  await session.connect(fakePair);
  await settled();
  const udp = sdk.udp.at(-1);
  const probe = udp.sent.find(item => item.address.port === 3479);
  assert.equal(probe.address.address, '203.0.113.8');
  const stun = Buffer.from('0101000c2112a442000000000000000000000000002000080001f552e112a66a', 'hex');
  Buffer.from(probe.data).copy(stun, 8, 8, 20);
  udp.receive(stun, '203.0.113.9', 3479); // A response from the wrong peer is ignored.
  t.mock.timers.tick(55);
  await settled();
  assert.ok(!sdk.http.slice(callsBefore).some(call => call.url.endsWith('/p2p/offer')));
  udp.receive(stun, '203.0.113.8', 3479);
  t.mock.timers.tick(55);
  await settled();
  const [ice, offer] = sdk.http.slice(callsBefore);
  assert.equal(ice.url, `${fakePair.relay}/nn/api/ice`);
  assert.equal(offer.url, `${fakePair.relay}/nn/api/p2p/offer`);
  assert.deepEqual(JSON.parse(offer.options.extraData).cands, [{ ip: '192.0.2.40', port: 54336, kind: 'wan' }]);
  assert.ok(udp.sent.some(item => item.address.address === sdk.remote.ip && item.address.port === sdk.remote.port));
  assert.equal(sdk.ws.length, linksBefore);
});
