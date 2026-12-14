// Optional integration check: NODE_PATH=/path/to/theme/node_modules node scripts/check-theme.cjs /path/to/deco.js /path/to/snapshot.json
const fs = require('node:fs');
const assert = require('node:assert/strict');
const { JSDOM } = require('jsdom');
const [source, snapshot] = process.argv.slice(2);
const data = JSON.parse(fs.readFileSync(snapshot, 'utf8'));
const document = new JSDOM('<html><body></body></html>').window.document;
String.prototype.format = function(...args) {
  let index = 0;
  return this.replace(/%[sdt]/g, () => String(args[index++]));
};
function E(tag, attrs = {}, children = []) {
  const element = document.createElement(tag);
  Object.entries(attrs).forEach(([key, value]) => typeof value === 'function'
    ? element.addEventListener(key, value) : element.setAttribute(key, value));
  for (const child of Array.isArray(children) ? children : [children])
    if (child != null) element.append(child);
  return element;
}
const panel = Function('baseclass', 'rpc', '_', 'E', fs.readFileSync(source, 'utf8'))(
  {extend: object => object}, {declare: () => () => Promise.resolve(data)}, value => value, E);
const rendered = panel.render(data, {});
assert.equal(rendered.querySelectorAll('details').length, data.nodes.length);
assert.doesNotMatch(rendered.textContent, /invalid status snapshot|Update required|Install and configure/);
for (const node of data.nodes) assert.ok(rendered.textContent.includes(node.name));
assert.doesNotMatch(rendered.textContent, /\d+\.\d+ Mbit\/s/);
const topology = panel.renderTopology(data, {});
assert.equal(topology.querySelectorAll('.sw-mesh-ap').length, data.nodes.length);
const reported = data.nodes.reduce((total, node) => total + new Set((node.clients || []).map(client => client.mac)).size, 0);
assert.equal(topology.querySelectorAll('.sw-mesh-clients li').length, reported);
assert.ok(Array.from(topology.querySelectorAll('details')).every(details => !details.open));
console.log(`Installed theme rendered ${data.nodes.length} topology nodes and ${reported} reported clients; unknown rates suppressed.`);
