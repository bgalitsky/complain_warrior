import {parseComplaint} from './engine.js';
export const CW_ORIGIN = 'https://app.knowledge-trail.com';
export function publicFormUrl(pageUrl) {
  try {
    const page = new URL(pageUrl);
    if (page.protocol !== 'https:' || page.username || page.password || page.port) return '';
    return page.origin + page.pathname;
  } catch {
    return '';
  }
}

export function hostedInspectionLink(pageUrl, complaintId, scanId) {
  const formUrl = publicFormUrl(pageUrl);
  if (!formUrl || !complaintId) return '';
  const target = new URL('/complaint_warrior/', CW_ORIGIN);
  target.searchParams.set('cw_case', complaintId);
  target.searchParams.set('cw_inspect', formUrl);
  if (scanId) target.searchParams.set('cw_scan', scanId);
  target.hash = 'cw-hosted-portal';
  return target.href;
}
const FIELD_KINDS = new Set(['text','email','tel','number','date','url','textarea','select','contenteditable']);

async function sendFormDescription(scan, complaintId, endpoint, timeout) {
  const formUrl = publicFormUrl(scan.url);
  if (!formUrl) throw new Error('Open the company complaint form over HTTPS.');
  const fields = [];
  for (const field of scan.fields) {
    const kind = field.tag === 'input' ? field.type : field.tag;
    if (!field.currentValue && FIELD_KINDS.has(kind) && field.label.length <= 160) {
      fields.push({label: field.label, kind});
      if (fields.length === 40) break;
    }
  }
  if (!fields.length) throw new Error('The form needs a supported blank field to match.');
  let response;
  try {
    response = await fetch(CW_ORIGIN + '/auth/extension/' + endpoint, {
      method:'POST', credentials:'include', cache:'no-store', redirect:'error',
      headers:{'X-CW-Extension':'1','Content-Type':'application/json'},
      signal:AbortSignal.timeout(timeout),
      body:JSON.stringify({complaint_id:complaintId,form_url:formUrl,fields}),
    });
  } catch {
    throw new Error('Could not send the form description to Complaint Warrior.');
  }
  if(response.status===404)throw new Error('Update the Complaint Warrior server to use signed-in form matching.');
  const data = await response.json();
  if (!response.ok) {
    const code = response.status === 401 ? 'LOGIN_REQUIRED' : data.code;
    throw new CWError(code, data.error || 'Complaint Warrior could not read the form description.');
  }
  if (data.form_url !== formUrl) throw new Error('Complaint Warrior returned matches for a different form.');
  return data;
}

export async function matchFormLink(scan, complaintId) {
  const data = await sendFormDescription(scan, complaintId, 'form-scan', 15000);
  if (typeof data.scan_id !== 'string' || !/^[a-zA-Z0-9_-]{24}$/.test(data.scan_id)) {
    throw new Error('Complaint Warrior returned an invalid form match link.');
  }
  return hostedInspectionLink(data.form_url, complaintId, data.scan_id);
}

export async function matchFormFields(scan, complaintId) {
  const data = await sendFormDescription(scan, complaintId, 'form-match', 29000);
  if (data.status !== 'form_found' || !Array.isArray(data.fields) || data.fields.length > 40) {
    throw new Error('Complaint Warrior returned an invalid set of field matches.');
  }
  return {url: scan.url, fields: data.fields};
}
export class CWError extends Error {
  constructor(code, message) { super(message); this.code=code; }
}
export async function payload() {
  // Always request the current cookie-authenticated account. Never reuse local JSON.
  let response;
  try {
    response=await fetch(CW_ORIGIN+'/auth/extension/complaint', {
      credentials:'include', cache:'no-store', redirect:'error',
      headers:{'X-CW-Extension':'1','X-CW-Extension-Version':chrome.runtime.getManifest().version}, signal:AbortSignal.timeout(15000)
    });
  } catch { throw new CWError('SERVER_UNAVAILABLE','CW server unavailable. Check your connection and try again.'); }
  if(response.status===401)throw new CWError('LOGIN_REQUIRED','CW login expired or unavailable. Sign in to CW in this browser profile, then select a complaint.');
  let data;
  try { data=await response.json(); }
  catch { throw new CWError('SERVER_UNAVAILABLE','CW server unavailable: the complaint endpoint returned a webpage instead of JSON. Contact CW support.'); }
  if(response.status===404 && data.code==='NO_SELECTION')throw new CWError('NO_SELECTION','No complaint selected for this login. Open CW and select your complaint again.');
  if(!response.ok)throw new CWError('SERVER_UNAVAILABLE','CW server unavailable or not updated. Contact CW support.');
  try { return parseComplaint(data); }
  catch { throw new CWError('INVALID_DATA','CW returned invalid complaint data. Contact CW support.'); }
}

