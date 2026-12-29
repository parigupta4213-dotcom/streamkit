/* Exercise the actual Alerts renderer and snapshot flow in a minimal DOM harness.
 * Browser layout and native focus behavior are covered by manual browser checks.
 */
'use strict';
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

function element(dataset = {}) {
  return {
    dataset, attributes: {}, textContent: '', innerHTML: '', disabled: false,
    isConnected: true, classList: { toggle() {}, add() {}, remove() {} },
    setAttribute(k, v) { this.attributes[k] = v; },
    getAttribute(k) { return this.attributes[k]; },
    contains() { return false; }, querySelectorAll() { return []; },
  };
}

async function main() {
  const ids = Object.fromEntries(['alerts-content', 'alerts-filters', 'alerts-all-label', 'alerts-unread-label', 'alerts-unread-count', 'alerts-announcement', 'alerts-refresh', 'alerts-ack-all'].map(id => [id, element()]));
  ids['alerts-refresh'].id = 'alerts-refresh';
  const all = element({ alertFilter: 'all' });
  const unread = element({ alertFilter: 'unread' });
  ids['alerts-filters'].querySelectorAll = () => [all, unread];
  let respond;
  const context = vm.createContext({
    window: { sessionStorage: { getItem: () => '' } },
    document: { querySelector: selector => ids[selector.slice(1)], getElementById: id => ids[id], activeElement: all },
    fetch: (...args) => respond(...args), console,
  });
  const source = fs.readFileSync(path.join(__dirname, '../streamkit/web/app.js'), 'utf8');
  assert.equal(source.split('  boot();').length, 2);
  vm.runInContext(source.replace('  boot();', `
    // Isolate dashboard chrome from the renderer in this test, not production.
    renderAll = renderAlertsContent;
    toast = () => {};
    globalThis.alertsTest = { app, sync, renderAlertsContent, loadSnapshot, refreshNow };
  `), context);
  const { app, sync, renderAlertsContent: render, loadSnapshot, refreshNow } = context.alertsTest;
  app.page = 'alerts';
  const root = ids['alerts-content'];
  const status = ids['alerts-announcement'];
  const refresh = ids['alerts-refresh'];
  const state = (items, revision = 1, error = null) => ({ revision, alerts: { items, unread_count: items.filter(item => !item.acknowledged).length, error } });
  const alert = { id: 'fixture-a', type: 'low_bitrate', severity: 'warning', message: 'Synthetic <alert>', acknowledged: false };
  const response = payload => ({ ok: true, status: 200, json: async () => payload });
  const expects = kind => assert.match(root.innerHTML, new RegExp(`data-alert-state="${kind}"`));
  // Initial render must announce loading, never no alerts before a response.
  render(); expects('loading'); assert.equal(root.attributes['aria-busy'], 'true');
  respond = async () => response(state([]));
  await loadSnapshot({ quiet: true });
  sync.state = 'online'; render(); expects('first-use');
  assert.equal(root.attributes['aria-busy'], 'false');
  assert.equal(status.textContent, 'No alerts yet.');
  assert.equal(all.attributes['aria-pressed'], 'true');
  // Acknowledged-only list is visible under All, not under Unread.
  app.state = state([{ ...alert, acknowledged: true }]);
  render(); assert.match(root.innerHTML, /Acknowledged/); assert.doesNotMatch(root.innerHTML, /data-alert-state/);
  app.alertFilter = 'unread'; context.document.activeElement = unread;
  render(); expects('no-results'); assert.equal(unread.attributes['aria-pressed'], 'true');
  assert.equal(context.document.activeElement, unread);
  // A populated unread list retains existing behavior and escapes strings.
  app.state = state([alert]); render();
  assert.doesNotMatch(root.innerHTML, /data-alert-state/);
  assert.match(root.innerHTML, /Synthetic &lt;alert&gt;/);
  assert.match(root.innerHTML, /data-alert-ack="fixture-a"/);
  // A rejected request must keep previously confirmed alerts, not show empty.
  respond = async () => { throw new Error('offline'); };
  await loadSnapshot({ quiet: true }); expects('recoverable-error');
  assert.match(root.innerHTML, /Synthetic &lt;alert&gt;/);
  assert.equal(refresh.textContent, 'Try again');
  // Real retry calls the same /api/state snapshot flow, clears the error and preserves filter.
  let requests = 0;
  respond = async url => { assert.equal(url, '/api/state'); requests++; return response(state([alert], 2)); };
  await refreshNow(refresh);
  assert.equal(requests, 1);
  assert.doesNotMatch(root.innerHTML, /data-alert-state/);
  assert.equal(app.alertFilter, 'unread');
  assert.equal(refresh.textContent, 'Refresh alerts');
  assert.equal(unread.attributes['aria-pressed'], 'true');
  // Server-side alert store error isn't treated as an empty list.
  app.state = state([], 3, 'fixture store error'); render(); expects('recoverable-error');
  // Loading with no results must not flash the empty state while the request is pending.
  app.state = state([], 4); app.alertSnapshotError = false;
  let resolve;
  respond = () => new Promise(r => { resolve = r; });
  const pending = loadSnapshot({ quiet: true });
  expects('loading'); assert.equal(refresh.attributes['aria-disabled'], 'true');
  resolve(response(state([], 5))); await pending; expects('first-use');
  assert.equal(refresh.attributes['aria-disabled'], 'false');
  // The app's connection failure status must override a previously empty snapshot.
  sync.state = 'offline'; render(); expects('recoverable-error');
  assert.equal(refresh.textContent, 'Try again');
  assert.equal(app.alertFilter, 'unread');
  console.log('Alerts UI fixtures passed: initial/loading, empty, filtered, populated, failed request/retry, store error and offline.');
}
main().catch(error => { console.error(error); process.exitCode = 1; });
