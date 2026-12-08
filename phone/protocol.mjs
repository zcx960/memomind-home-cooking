export const RECIPE_CHANNEL = 0x4b52;
export const REPLY_CHANNEL = 0x4b53;
const encoder = new TextEncoder();

export function encodeRecipe(name, steps, nonce, nod) {
  if (!Number.isInteger(nonce) || nonce < 1 || nonce > 0xffffffff ||
      !Array.isArray(steps) || steps.length < 1 || steps.length > 16) {
    throw new RangeError('菜谱格式有误');
  }
  const header = new Uint8Array(8);
  header.set([1, 1]);
  new DataView(header.buffer).setUint32(2, nonce, true);
  header.set([nod ? 1 : 0, steps.length], 6);
  const fields = [header];

  function addText(text, limit) {
    const bytes = encoder.encode(text);
    if (!bytes.length || bytes.length > limit || bytes.some((byte) => byte < 32)) {
      throw new RangeError('菜谱文字超出眼镜可显示范围');
    }
    fields.push(Uint8Array.of(bytes.length), bytes);
  }

  addText(name, 96);
  for (const { seconds, title, body } of steps) {
    if (!Number.isInteger(seconds) || seconds < 0 || seconds > 7200) {
      throw new RangeError('菜谱计时参数有误');
    }
    fields.push(Uint8Array.of(seconds & 255, seconds >>> 8));
    addText(title, 80);
    addText(body, 240);
  }
  const packet = new Uint8Array(fields.reduce((total, field) => total + field.length, 0));
  let offset = 0;
  for (const field of fields) {
    packet.set(field, offset);
    offset += field.length;
  }
  return packet;
}

export function parseAck(data) {
  if (!(data instanceof Uint8Array) || data.length !== 8 || data[0] !== 1 || data[1] !== 2)
    return null;
  const view = new DataView(data.buffer, data.byteOffset, data.byteLength);
  return { nonce: view.getUint32(2, true), status: data[6], nod: data[7] === 1 };
}

export async function syncRecipe(gm, packet, nonce) {
  let off;
  let timeout;
  try {
    return await new Promise((resolve, reject) => {
      off = gm.plugin.onMessage(({ channel, data }) => {
        if (channel !== REPLY_CHANNEL) return;
        const ack = parseAck(data);
        if (ack?.nonce !== nonce) return;
        if (ack.status === 0) resolve(ack);
        else reject(Object.assign(new Error('眼镜拒绝了这份菜谱'), { code: 'RECIPE_REJECTED' }));
      });
      timeout = setTimeout(() => reject(Object.assign(new Error('眼镜未确认'), { code: 'ACK_TIMEOUT' })), 9500);
      Promise.resolve().then(() => gm.plugin.sendMessage(RECIPE_CHANNEL, packet)).catch(reject);
    });
  } finally {
    off?.();
    clearTimeout(timeout);
  }
}
