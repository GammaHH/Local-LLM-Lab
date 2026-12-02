'use strict';
function expandMaterials(recipes, item, amount) {
  const raw = {};
  const seen = new Set();
  const go = (id, amt, path) => {
    if (amt === 0) return;
    if (!Object.prototype.hasOwnProperty.call(recipes, id)) { raw[id] = (raw[id] || 0) + amt; return; }
    if (path.has(id)) throw new Error('cycle detected');
    path.add(id);
    const r = recipes[id];
    const b = Math.ceil(amt / r.output);
    for (const [dep, q] of Object.entries(r.inputs || {})) go(dep, b * q, path);
    path.delete(id);
  };
  go(item, amount, seen);
  return raw;
}
module.exports = { expandMaterials };
