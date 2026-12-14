// 力导向模拟：节点与边的构建、确定性初始布局与单步迭代（纯计算，不碰 DOM）。
// 契约：
// - 初始坐标只由下标决定（黄金角螺旋，无随机数），同输入同结果；
// - 节点上限 limit、边上限 limit * 6，悬空边与自环直接丢弃，任何输入都不抛错；
// - step() 只有斥力 + 弹簧 + 向心力，fx / fy 同时非空的节点被钉在原地。

const GOLDEN = Math.PI * (3 - Math.sqrt(5));
const MAX_EDGE_FACTOR = 6;

/**
 * 构建模拟图。
 * @param {{nodes?: Array<any>, edges?: Array<any>, limit?: number}} [options]
 * @returns {{sim: Array<any>, links: Array<any>, index: Map<string, any>}}
 */
export function buildGraph({ nodes = [], edges = [], limit = 300 } = {}) {
  const index = new Map();
  const sim = [];
  for (const data of Array.isArray(nodes) ? nodes : []) {
    if (sim.length >= limit) break;
    if (!data || data.id === undefined || data.id === null) continue;
    const i = sim.length;
    const degree = Number(data.degree) || 0;
    const node = {
      data,
      id: String(data.id),
      kind: String(data.kind ?? "unknown"),
      degree,
      r: 4 + Math.min(10, Math.sqrt(degree) * 2.2),
      x: 18 * Math.sqrt(i + 1) * Math.cos(i * GOLDEN),
      y: 18 * Math.sqrt(i + 1) * Math.sin(i * GOLDEN),
      vx: 0,
      vy: 0,
      fx: null,
      fy: null,
      links: new Set(),
    };
    index.set(node.id, node);
    sim.push(node);
  }

  const links = [];
  const maxEdges = limit * MAX_EDGE_FACTOR;
  for (const edge of Array.isArray(edges) ? edges : []) {
    if (links.length >= maxEdges) break;
    const from = index.get(String(edge?.source));
    const to = index.get(String(edge?.target));
    if (!from || !to || from === to) continue;
    links.push({ source: from, target: to, weight: Number(edge?.weight) || 1 });
    from.links.add(to);
    to.links.add(from);
  }
  return { sim, links, index };
}

/** 标签显示阈值：节点多于 14 个时只给度数排第 14 的及以上的节点画标签。 */
export function labelThreshold(sim) {
  const degrees = sim.map((node) => node.degree).sort((a, b) => b - a);
  return degrees.length > 14 ? degrees[13] : 0;
}

/**
 * 推进一步模拟并衰减 alpha（原地修改节点坐标）。
 * @param {Array<any>} sim
 * @param {Array<any>} links
 * @param {number} alpha
 * @returns {number} 衰减后的 alpha
 */
export function step(sim, links, alpha) {
  const repulsion = 900 * alpha;
  for (let i = 0; i < sim.length; i += 1) {
    const a = sim[i];
    for (let j = i + 1; j < sim.length; j += 1) {
      const b = sim[j];
      const dx = a.x - b.x;
      const dy = a.y - b.y;
      const dist = Math.sqrt(dx * dx + dy * dy) || 0.01;
      if (dist > 600) continue;
      const force = repulsion / (dist * dist);
      const fx = (dx / dist) * force;
      const fy = (dy / dist) * force;
      a.vx += fx;
      a.vy += fy;
      b.vx -= fx;
      b.vy -= fy;
    }
  }
  for (const link of links) {
    const dx = link.target.x - link.source.x;
    const dy = link.target.y - link.source.y;
    const dist = Math.sqrt(dx * dx + dy * dy) || 0.01;
    const force = (dist - (60 + link.source.r + link.target.r)) * 0.02 * alpha;
    const fx = (dx / dist) * force;
    const fy = (dy / dist) * force;
    link.source.vx += fx;
    link.source.vy += fy;
    link.target.vx -= fx;
    link.target.vy -= fy;
  }
  for (const node of sim) {
    node.vx -= node.x * 0.012 * alpha;
    node.vy -= node.y * 0.012 * alpha;
    if (node.fx !== null && node.fy !== null) {
      node.x = node.fx;
      node.y = node.fy;
      node.vx = 0;
      node.vy = 0;
      continue;
    }
    node.vx *= 0.86;
    node.vy *= 0.86;
    node.x += node.vx;
    node.y += node.vy;
  }
  return alpha * 0.985;
}
