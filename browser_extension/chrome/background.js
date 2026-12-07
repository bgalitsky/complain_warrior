import {autoPlan} from './engine.js';
import {CWError, payload, matchFormFields, matchFormLink, publicFormUrl} from './source.js';

const busy = new Set();
const pending = new Map();
const version = () => chrome.runtime.getManifest().version;
const storageKey = tabId => `cwPortalWorkflow:${tabId}`;

function portalOrigin(url) {
  const cleaned = publicFormUrl(url);
  return cleaned ? new URL(cleaned).origin : '';
}

async function readWorkflow(tabId) {
  const key = storageKey(tabId);
  return (await chrome.storage.session.get(key))[key];
}

async function writeWorkflow(tabId, workflow) {
  if (workflow) await chrome.storage.session.set({[storageKey(tabId)]: workflow});
  else await chrome.storage.session.remove(storageKey(tabId));
}

async function call(tabId, method, args = null) {
  const results = await chrome.scripting.executeScript({target:{tabId}, func:async (name, input) => {
    try {
      return {ok:true, value:await globalThis.__cwFormAgent[name](input)};
    } catch (error) {
      return {ok:false, error:error.message};
    }
  }, args:[method,args]});
  if (!results[0]?.result?.ok) {
    throw new Error(results[0]?.result?.error || 'The page changed. Click CW again.');
  }
  return results[0].result.value;
}

async function report(tabId, message, badge, options = {}) {
  await chrome.action.setBadgeText({tabId, text:badge});
  if (badge) await chrome.action.setBadgeBackgroundColor({tabId, color:badge === '!' ? '#a33030' : '#166b42'});
  await chrome.action.setTitle({tabId, title:`CW ${version()}: ${message}`});
  await call(tabId, 'report', {message:`CW ${version()}: ${message}`, ...options});
}

async function fingerprint(value) {
  const hash = await crypto.subtle.digest('SHA-256', new TextEncoder().encode(JSON.stringify(value)));
  return Array.from(new Uint8Array(hash), byte => byte.toString(16).padStart(2, '0')).join('');
}

function pageFingerprint(scan) {
  return fingerprint([scan.documentId, scan.url, scan.heading, scan.authentication,
    scan.proceedKey, scan.fields.map(field => [
      field.formId, field.id, field.name, field.label, field.type, field.section, field.autocomplete, field.options,
    ])]);
}

async function fillPage(tabId, scan, complaint, workflow) {
  const local = autoPlan(scan.fields, complaint.values, complaint.hosted_field_plan, scan.url);
  const fields = local.fields;
  const planned = new Set(fields.map(field => field.token));
  const unknown = scan.fields.filter(field => !field.currentValue && !planned.has(field.token));
  let matchingError = '';
  if (workflow && unknown.length) {
    try {
      const match = await matchFormFields({...scan, fields: unknown}, complaint.complaint_id);
      const extra = autoPlan(scan.fields, complaint.values, match, scan.url);
      fields.push(...extra.fields.filter(field => !planned.has(field.token)));
    } catch (error) {
      if (error.code === 'LOGIN_REQUIRED' || error.code === 'CASE_CHANGED') {
        await writeWorkflow(tabId, null);
        await call(tabId, 'watch', false);
        throw error;
      }
      matchingError = error.message;
    }
  }
  // Stopping the workflow during a request discards the resulting plan.
  if (workflow && (await readWorkflow(tabId))?.id !== workflow.id) return;
  const results = fields.length ? await call(tabId, 'fill', {id:scan.id, fields}) : [];
  if (workflow && (await readWorkflow(tabId))?.id !== workflow.id) return;
  const count = results.filter(result => result.status === 'filled').length;
  const needsReview = results.some(result => result.status !== 'filled' || !result.message.startsWith('Value verified'));
  const detail = count
    ? `Filled ${count} field${count === 1 ? '' : 's'} from complaint ${complaint.complaint_id}. Review the form before submitting.`
    : 'Review the form and enter any required values CW could not fill.';
  const status = [
    detail,
    needsReview ? 'Some fields need checking.' : '',
    matchingError ? `OpenAI matching: ${matchingError}` : '',
    workflow ? 'CW will follow the next step on this portal.' : '',
  ].filter(Boolean).join('\n');
  await chrome.storage.session.set({lastResult:status, lastCode:''});
  await report(tabId, status, String(count), {matchCase:complaint.complaint_id, following:!!workflow});
}

async function runStep(tabId, manually) {
  const previous = await readWorkflow(tabId);
  if (!manually && !previous) return;
  const tab = await chrome.tabs.get(tabId);
  if (!manually && portalOrigin(tab.url) !== previous.origin) {
    await writeWorkflow(tabId, null);
    await chrome.action.setBadgeText({tabId, text:''});
    await chrome.action.setTitle({tabId, title:'CW: click to resume after returning to the company portal'});
    return;
  }
  try {
    await chrome.scripting.executeScript({target:{tabId}, files:['page-agent.js']});
  } catch {
    throw new CWError('UNSUPPORTED_FORM', 'Open a regular website form and click CW there.');
  }
  const scan = await call(tabId, 'scan', {blockAuthentication:true});
  if (tab.url && tab.url !== scan.url) return;
  const step = await pageFingerprint(scan);
  if (!manually && previous.step === step) return;

  const complaint = await payload();
  const origin = portalOrigin(complaint.portal_url);
  const follows = origin && origin === scan.origin;
  const sameWorkflow = previous?.caseId === complaint.complaint_id && previous.origin === origin;
  if (!manually && (await readWorkflow(tabId))?.id !== previous.id) return;
  if (!manually && (!follows || !sameWorkflow)) {
    await writeWorkflow(tabId, null);
    await call(tabId, 'watch', false);
    await report(tabId, 'The selected complaint or portal changed. Click CW to start with the current complaint.', '!');
    return;
  }
  const workflow = follows ? {
    id: sameWorkflow ? previous.id : crypto.randomUUID(),
    caseId: complaint.complaint_id,
    origin,
    step,
    proceeded: sameWorkflow && !scan.fields.length ? previous.proceeded : [],
  } : null;
  await writeWorkflow(tabId, workflow);
  await call(tabId, 'watch', !!workflow);

  if (scan.authentication) {
    await report(tabId, 'Sign in on the portal. Open the complaint form when you are signed in.', '…', {following:!!workflow});
    return;
  }
  if (scan.fields.length) {
    await report(tabId, 'Matching this form to your complaint…', '…', {following:!!workflow});
    await fillPage(tabId, scan, complaint, workflow);
    return;
  }
  if (workflow && scan.proceedKey) {
    const key = await fingerprint(scan.proceedKey);
    if (!workflow.proceeded.includes(key) && workflow.proceeded.length < 20) {
      if ((await readWorkflow(tabId))?.id !== workflow.id) return;
      workflow.proceeded = [...workflow.proceeded, key];
      await writeWorkflow(tabId, workflow);
      if (await call(tabId, 'proceed', scan.id)) return;
    }
  }
  await report(tabId, workflow
    ? 'CW is following this portal. Open the complaint form or choose the next step.'
    : 'Open the company complaint form and click CW there.', '…', {following:!!workflow});
}

async function scheduleStep(tabId, manually = false) {
  if (busy.has(tabId)) {
    pending.set(tabId, manually || !!pending.get(tabId));
    return;
  }
  busy.add(tabId);
  try {
    await runStep(tabId, manually);
  } catch (error) {
    const message = error.message || 'CW could not complete this step. Click CW to try again.';
    await chrome.storage.session.set({lastResult:message, lastCode:error.code || 'FILL_FAILED'});
    try {
      await report(tabId, message, '!', {following:!!(await readWorkflow(tabId))});
    } catch {
      if (manually && error.code === 'UNSUPPORTED_FORM') await chrome.runtime.openOptionsPage();
    }
  } finally {
    busy.delete(tabId);
    if (pending.has(tabId)) {
      const requested = pending.get(tabId);
      pending.delete(tabId);
      void scheduleStep(tabId, requested);
    }
  }
}

chrome.runtime.onInstalled.addListener(async details => {
  await chrome.storage.local.remove(['cwOrigin','sourceMode']);
  await chrome.storage.session.clear();
  if (details.reason === 'install') await chrome.runtime.openOptionsPage();
});
chrome.action.onClicked.addListener(tab => scheduleStep(tab.id, true));
chrome.tabs.onUpdated.addListener((tabId, change) => {
  if (change.status === 'complete' || change.url) void scheduleStep(tabId);
});
chrome.tabs.onRemoved.addListener(tabId => {
  pending.delete(tabId);
  void writeWorkflow(tabId, null);
});

chrome.runtime.onMessage.addListener((message, sender, reply) => {
  if (sender.frameId !== 0 || !sender.tab?.id) return;
  const tabId = sender.tab.id;
  if (message?.type === 'cw.portal-step') {
    void scheduleStep(tabId);
    return;
  }
  if (message?.type === 'cw.stop-portal') {
    pending.delete(tabId);
    (async () => {
      await writeWorkflow(tabId, null);
      await call(tabId, 'watch', false);
      await report(tabId, 'Stopped following this portal. Click CW to start again.', '');
    })().then(() => reply({ok:true}), error => reply({ok:false, error:error.message}));
    return true;
  }
  if (message?.type !== 'cw.match-form') return;
  (async () => {
    if (busy.has(tabId)) throw new Error('Wait for CW to finish the current step.');
    const scan = await call(tabId, 'scan', {blockAuthentication:true});
    if (scan.url !== sender.url || scan.authentication) throw new Error('Open the signed-in complaint form and click CW.');
    const url = await matchFormLink(scan, message.complaintId);
    await chrome.tabs.create({url});
  })().then(() => reply({ok:true}), error => reply({ok:false, error:error.message}));
  return true;
});
