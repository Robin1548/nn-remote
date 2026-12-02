import { util } from '@kit.ArkTS';
import { asset } from '@kit.AssetStoreKit';
import type { BusinessError } from '@kit.BasicServicesKit';
import type { Pairing } from './Protocol';
import { parsePairing } from './Protocol';

const ALIAS = 'nn-remote/paired-host/v1';
const NOT_FOUND = 24000002;

export function utf8(value: string): Uint8Array {
  return new util.TextEncoder().encodeInto(value);
}

export function decodePairing(value: string): Pairing {
  const code = value.trim();
  if (!/^nn1:[A-Za-z0-9_-]{1,4096}$/.test(code)) throw new Error('请粘贴主机生成的 nn1: 配对码');
  try {
    const payload = code.slice(4);
    const bytes = new util.Base64Helper().decodeSync(payload.padEnd(Math.ceil(payload.length / 4) * 4, '='),
      util.Type.BASIC_URL_SAFE);
    return parsePairing(new util.TextDecoder('utf-8', { fatal: true }).decodeToString(bytes));
  } catch (_) {
    throw new Error('配对码无法读取。请从 Windows 主机重新复制完整配对码。');
  }
}

export class PairStore {
  async load(): Promise<Pairing | undefined> {
    const query: asset.AssetMap = new Map<asset.Tag, asset.Value>();
    query.set(asset.Tag.ALIAS, utf8(ALIAS));
    query.set(asset.Tag.RETURN_TYPE, asset.ReturnType.ALL);
    try {
      const assets = await asset.query(query);
      const data = assets[0]?.get(asset.Tag.SECRET);
      if (!(data instanceof Uint8Array)) return undefined;
      return parsePairing(new util.TextDecoder('utf-8', { fatal: true }).decodeToString(data));
    } catch (e) {
      if ((e as BusinessError).code === NOT_FOUND) return undefined;
      throw new Error('无法读取已保存的配对');
    }
  }

  async save(pair: Pairing): Promise<void> {
    const attrs: asset.AssetMap = new Map<asset.Tag, asset.Value>();
    attrs.set(asset.Tag.ALIAS, utf8(ALIAS));
    attrs.set(asset.Tag.SECRET, utf8(JSON.stringify(pair)));
    attrs.set(asset.Tag.ACCESSIBILITY, asset.Accessibility.DEVICE_UNLOCKED);
    attrs.set(asset.Tag.CONFLICT_RESOLUTION, asset.ConflictResolution.OVERWRITE);
    await asset.add(attrs);
  }

  async forget(): Promise<void> {
    const query: asset.AssetMap = new Map<asset.Tag, asset.Value>();
    query.set(asset.Tag.ALIAS, utf8(ALIAS));
    try {
      await asset.remove(query);
    } catch (e) {
      if ((e as BusinessError).code !== NOT_FOUND) throw new Error('无法移除已保存的配对');
    }
  }
}
