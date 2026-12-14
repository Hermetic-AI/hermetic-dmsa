// 画布视口变换：平移、以光标为中心的缩放、夹紧与屏幕 / 世界坐标互转。
// 契约：
// - 屏幕坐标 = 画布中心 + 平移 + 世界坐标 × scale；reset() 回到「世界原点在画布中心、1x」。
// - scale 永远夹紧在 [minScale, maxScale]；zoomAt / zoomBy 保证锚点下的世界点原地不动。
// - 只改状态、不碰 DOM、不抛错；调用方负责在每次变更后重绘。

export const MIN_SCALE = 0.4;
export const MAX_SCALE = 4;

function finite(value, fallback = 0) {
  const n = Number(value);
  return Number.isFinite(n) ? n : fallback;
}

/**
 * 创建视口。
 * @param {{minScale?: number, maxScale?: number}} [options]
 * @returns {{state: {scale: number, panX: number, panY: number, width: number, height: number},
 *            scale: number, setSize: (width: number, height: number) => any,
 *            toScreen: (wx: number, wy: number) => [number, number],
 *            toWorld: (px: number, py: number) => [number, number],
 *            pan: (dx: number, dy: number) => any, zoomAt: (px: number, py: number, factor: number) => any,
 *            zoomBy: (factor: number) => any, centerOn: (wx: number, wy: number, scale?: number) => any,
 *            reset: () => any}}
 */
export function createViewport({ minScale = MIN_SCALE, maxScale = MAX_SCALE } = {}) {
  const state = { scale: 1, panX: 0, panY: 0, width: 1, height: 1 };
  const clamp = (value) => Math.min(maxScale, Math.max(minScale, value));

  function setSize(width, height) {
    state.width = Math.max(1, finite(width, 1));
    state.height = Math.max(1, finite(height, 1));
    return state;
  }

  function toScreen(wx, wy) {
    return [
      state.width / 2 + state.panX + finite(wx) * state.scale,
      state.height / 2 + state.panY + finite(wy) * state.scale,
    ];
  }

  function toWorld(px, py) {
    const s = state.scale || 1;
    return [(finite(px) - state.width / 2 - state.panX) / s, (finite(py) - state.height / 2 - state.panY) / s];
  }

  function pan(dx, dy) {
    state.panX += finite(dx);
    state.panY += finite(dy);
    return state;
  }

  function zoomAt(px, py, factor) {
    const raw = finite(factor, 1);
    const next = clamp(state.scale * (raw > 0 ? raw : 1));
    const [wx, wy] = toWorld(px, py);
    state.scale = next;
    state.panX = finite(px) - state.width / 2 - wx * next;
    state.panY = finite(py) - state.height / 2 - wy * next;
    return state;
  }

  function zoomBy(factor) {
    return zoomAt(state.width / 2, state.height / 2, factor);
  }

  function centerOn(wx, wy, scale) {
    const next = scale === undefined || scale === null ? state.scale : clamp(finite(scale, state.scale));
    state.scale = next;
    state.panX = -finite(wx) * next;
    state.panY = -finite(wy) * next;
    return state;
  }

  function reset() {
    state.scale = 1;
    state.panX = 0;
    state.panY = 0;
    return state;
  }

  setSize(1, 1);
  return {
    state,
    get scale() {
      return state.scale;
    },
    setSize,
    toScreen,
    toWorld,
    pan,
    zoomAt,
    zoomBy,
    centerOn,
    reset,
  };
}
