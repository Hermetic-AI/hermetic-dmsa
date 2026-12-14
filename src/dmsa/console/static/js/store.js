// 极简订阅式状态：视图之间共享能力开关、主题与当前路由。

function createStore(initial) {
  let state = initial;
  const subscribers = new Set();

  return {
    get() {
      return state;
    },
    set(patch) {
      const next = typeof patch === "function" ? patch(state) : patch;
      state = { ...state, ...next };
      subscribers.forEach((fn) => fn(state));
      return state;
    },
    subscribe(fn) {
      subscribers.add(fn);
      return () => subscribers.delete(fn);
    },
  };
}

export const store = createStore({
  theme: "dark",
  capabilities: { writes: false, jobs: false, models: false, token_required: false },
  health: null,
  route: null,
  params: {},
  query: {},
  refreshing: 0,
});

/** 读取单个键。 */
export const select = (key) => store.get()[key];

/** 是否允许写操作。 */
export const canWrite = () => Boolean(store.get().capabilities?.writes);

/** 是否允许启动任务。 */
export const canJob = () => Boolean(store.get().capabilities?.jobs);

/** 是否允许模型辅助。 */
export const canModel = () => Boolean(store.get().capabilities?.models);
