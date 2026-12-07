// Executes in Chrome's isolated world. No page-accessible message listener or data attributes.
(() => {
  if (globalThis.__cwFormAgent) return;
  let snapshot = null;
  let refs = new Map();
  const documentId = crypto.randomUUID();
  const formIds = new WeakMap();
  let submissions = 0;
  let observer = null;
  let pendingChange = null;
  const statusId = '__cw_fill_status';
  const fieldSelector = 'input,textarea,select,[contenteditable="true"],[contenteditable="plaintext-only"]';
  const credentialSelector = 'input[type="password"],input[autocomplete~="username"],input[autocomplete~="one-time-code"],input[name="otp"]';
  const compact = s => String(s || '').replace(/\s+/g,' ').trim().slice(0, 600);
  const labelText = node => {
    const copy = node.cloneNode(true);
    copy.querySelectorAll('input,select,textarea,[contenteditable],button,script,style').forEach(n => n.remove());
    return compact(copy.textContent);
  };
  const fieldValue = el => el.isContentEditable
    ? String(el.innerText || el.textContent || '').replace(/\r\n/g, '\n').trim()
    : String(el.value || '');
  function info(el) {
    const root = el.getRootNode();
    const labelled = (el.getAttribute('aria-labelledby') || '').split(/\s+/)
      .map(id => root.getElementById?.(id)?.textContent || '').join(' ');
    // Jotform uses a parent question plus first/last/date sublabels.
    const labels = Array.from(el.labels || []).map(labelText).join(' ');
    const question = el.closest('.form-line')?.querySelector('.form-label')?.textContent || '';
    // Angular Material and similar component libraries frequently render the
    // visible label as a sibling rather than associating it with the control.
    const material = el.closest('mat-form-field,md-input-container,.mat-form-field,.mat-mdc-form-field,.form-group,.field-wrapper,.input-field');
    const materialLabel = material?.querySelector('mat-label,.mat-form-field-label,.mat-mdc-floating-label,label,.field-label')?.textContent || '';
    const label = compact([question, labels, labelled, el.getAttribute('aria-label') || '', materialLabel]
      .filter(Boolean).join(' ') || el.getAttribute('placeholder') || '');
    const group = el.closest('[role=group]');
    const groupLabel = (group?.getAttribute('aria-labelledby') || '').split(/\s+/)
      .map(id => root.getElementById?.(id)?.textContent || '').join(' ');
    const section = compact(el.closest('fieldset')?.querySelector('legend')?.textContent ||
      group?.getAttribute('aria-label') || groupLabel || el.closest('form')?.getAttribute('aria-label') || '');
    return {tag: el.isContentEditable ? 'contenteditable' : el.tagName.toLowerCase(), type: el.type || '', label, section,
      name: el.name || '', id: el.id || '', autocomplete: el.autocomplete || '',
      maxLength: Number.isInteger(el.maxLength) ? el.maxLength : -1, placeholder: el.getAttribute('placeholder') || '',
      dateFormat: el.getAttribute('data-format') || '', dateSeparator: el.getAttribute('data-seperator') || '',
      options: el.tagName === 'SELECT' ? Array.from(el.options).map(o =>
        ({label: o.label, value: o.value, disabled: o.disabled || !!o.closest('optgroup')?.disabled})) : []};
  }
  function visible(el) {
    if (!el.isConnected || el.closest('[inert],[aria-hidden="true"]')) return false;
    const view = el.ownerDocument.defaultView;
    // Account for hidden ancestors, including Jotform's hidden date component inputs.
    for (let node = el; node; node = node.parentElement) {
      const css = view.getComputedStyle(node);
      if (node.hidden || css.display === 'none' || css.visibility === 'hidden') return false;
    }
    return !!el.getClientRects().length && view.getComputedStyle(el).visibility === 'visible';
  }
  function eligible(el) {
    if (!visible(el) || el.disabled || el.matches(':disabled') || el.readOnly || el.multiple) return false;
    if (el.tagName === 'INPUT' && !['text','email','tel','number','date','url'].includes(el.type)) return false;
    const f = info(el);
    const sensitive = `${f.label} ${f.name} ${f.id} ${f.autocomplete}`;
    return !!f.label && !/(password|passcode|one.time|otp\b|captcha|signature|sign here|social.security|ssn\b|credit.card|card.number|cc-|passport|national.id|bank.account|routing.number|iban|certify|consent|agree to|i declare)/i.test(sensitive);
  }
  function checkPage() {
    const u = new URL(location.href);
    if (!(u.protocol === 'https:' || (u.protocol === 'http:' && ['localhost','127.0.0.1'].includes(u.hostname)))) {
      throw new Error('Open an HTTPS complaint form. Only localhost test pages may use HTTP.');
    }
  }
  function authenticationPage(root = document) {
    const path = (root.ownerDocument || root).location?.pathname || location.pathname;
    if (/(?:^|\/)(?:log[-_]?in|sign[-_]?in|authenticate|sso)(?:[./]|$)/i.test(path) ||
      Array.from(root.querySelectorAll(credentialSelector)).some(visible)) return true;
    const content = root.querySelector('main,[role="main"]') || root;
    return Array.from(content.querySelectorAll('h1,h2,[role="heading"]')).some(heading =>
      visible(heading) && /^(?:sign[ -]?in|log[ -]?in|verify (?:your )?(?:account|identity))\b/i.test(compact(heading.textContent)));
  }
  function proceedButton() {
    const root = document.querySelector('main,[role="main"]') || document.body;
    if (!root || authenticationPage() || root.querySelector('form,[role="form"]')) return null;
    const controls = 'button,input[type="button"],input[type="submit"],input[type="reset"],input[type="image"],a[href],[role="button"],[role="combobox"],[role="checkbox"],[role="radio"]';
    const inPage = el => visible(el) && !el.closest('#' + statusId + ',nav,header,footer,[role="navigation"]');
    const buttons = Array.from(root.querySelectorAll(controls)).filter(inPage);
    if (buttons.length !== 1 || Array.from(root.querySelectorAll(fieldSelector + ',iframe'))
      .some(el => !el.matches('input[type="button"],input[type="hidden"]') && inPage(el))) return null;
    const button = buttons[0];
    const label = compact(button.getAttribute('aria-label') || button.value || button.textContent);
    if (label.toLowerCase() !== 'proceed' || button.disabled || button.matches(':disabled,[aria-disabled="true"]')
      || button.form || button.closest('form,[role="form"]')) return null;
    const check = root.cloneNode(true);
    check.querySelectorAll('#' + statusId + ',nav,header,footer,script,style,[hidden],[aria-hidden="true"]').forEach(node => node.remove());
    const wording = compact(check.textContent);
    const consequential = /\b(submit\w*|review|send|confirm\w*|agree\w*|declara\w*|certify|consent|payment|purchase|pay|delete|withdraw|logout|sign out)\b/i;
    if (consequential.test(wording) || /submit|fetch|xmlhttprequest|send|confirm/i.test(button.getAttribute('onclick') || '')) return null;
    if (button.tagName === 'A') {
      let target;
      try { target = new URL(button.href, location.href); } catch { return null; }
      if (target.origin !== location.origin || target.href === location.href || button.hasAttribute('download')
        || target.username || target.password
        || (button.target && button.target !== '_self')
        || consequential.test(target.href.replace(/([a-z])([A-Z])/g, '$1 $2').replace(/[_-]/g, ' '))) return null;
    } else if (!['BUTTON', 'INPUT'].includes(button.tagName) || button.type !== 'button') {
      return null;
    }
    return {element: button, key: JSON.stringify([location.href, button.href || '', wording])};
  }
  function scan(options) {
    checkPage(); refs.clear();
    snapshot = {id: crypto.randomUUID(), url: location.href, origin: location.origin, documentId,
      submissions, blockAuthentication:!!options?.blockAuthentication};
    const fields = [];
    let authentication = false;
    let skippedFrames = 0;
    function visit(root) {
      if (authenticationPage(root)) {
        authentication = true;
        if (options?.blockAuthentication) return;
      }
      for (const el of root.querySelectorAll('*')) {
        if (fields.length >= 150) break;
        if (el.matches(fieldSelector) && eligible(el)) {
          const f = info(el), token = crypto.randomUUID();
          const value = fieldValue(el);
          const form = el.form || el.closest('form,[role="form"]');
          if (form && !formIds.has(form)) formIds.set(form, crypto.randomUUID());
          refs.set(token, {el, fingerprint: JSON.stringify(f), value, document: el.ownerDocument,
            url: el.ownerDocument.URL});
          fields.push({...f, token, formId: formIds.get(form) || '', currentValue: value.slice(0, 30000)});
        }
        if (el.shadowRoot) visit(el.shadowRoot);
        if (el.tagName === 'IFRAME') {
          try {
            if (el.contentWindow.location.origin !== location.origin || !el.contentDocument) { skippedFrames++; continue; }
            if (el.getClientRects().length && getComputedStyle(el).visibility === 'visible') visit(el.contentDocument);
          } catch { skippedFrames++; }
        }
      }
    }
    visit(document);
    const blocked = authentication && options?.blockAuthentication;
    if (blocked) refs.clear();
    snapshot.proceed = authentication || fields.length ? null : proceedButton();
    const {proceed, ...details} = snapshot;
    return {...details, title: document.title, authentication, fields: blocked ? [] : fields,
      heading: compact(document.querySelector('main h1,main h2,h1,[role="heading"]')?.textContent),
      proceedKey: proceed?.key || '', skippedFrames};
  }
  function proceed(requestId) {
    checkPage();
    if (!snapshot?.proceed || snapshot.id !== requestId || snapshot.url !== location.href) return false;
    const current = proceedButton();
    if (current?.element !== snapshot.proceed.element || current.key !== snapshot.proceed.key) return false;
    snapshot = null;
    current.element.click();
    return true;
  }
  function validate(ref) {
    return ref && ref.el.ownerDocument === ref.document && ref.document.URL === ref.url &&
      eligible(ref.el) && JSON.stringify(info(ref.el)) === ref.fingerprint && fieldValue(ref.el) === ref.value;
  }
  async function fill(request) {
    checkPage();
    if (!snapshot || request.id !== snapshot.id || location.href !== snapshot.url
      || snapshot.submissions !== submissions || (snapshot.blockAuthentication && authenticationPage())) {
      throw new Error('Page changed. Discover fields again.');
    }
    if (!Array.isArray(request.fields) || request.fields.length > 150) throw new Error('Invalid fill request.');
    const seen = new Set();
    for (const item of request.fields) {
      const ref = refs.get(item.token);
      if (seen.has(item.token) || !validate(ref)) throw new Error('A field changed since review. Discover again before filling.');
      seen.add(item.token);
      if (typeof item.value !== 'string' || item.value.length > 30000) throw new Error('Invalid value.');
      if (ref.value && !item.overwrite) throw new Error('Approve replacing an existing value first.');
      if (ref.el.maxLength >= 0 && item.value.length > ref.el.maxLength) throw new Error('A proposed value exceeds the field length limit.');
      if (ref.el.tagName === 'SELECT' && !info(ref.el).options.some(o => !o.disabled && o.value === item.value)) throw new Error('Selected option is no longer available.');
    }
    const results = [];
    for (const item of request.fields) {
      const ref = refs.get(item.token);
      if (location.href !== snapshot?.url || snapshot.submissions !== submissions || !validate(ref) ||
        (snapshot.blockAuthentication && authenticationPage(ref.document))) {
        results.push({token:item.token, status:'stopped', message:'Form changed during filling. Review the partial result and rescan.'}); break;
      }
      const el = ref.el, w = el.ownerDocument.defaultView;
      try {
        if (el.isContentEditable) {
          el.focus();
          const selection = w.getSelection();
          const range = el.ownerDocument.createRange();
          range.selectNodeContents(el);
          selection.removeAllRanges(); selection.addRange(range);
          if (!el.ownerDocument.execCommand('insertText', false, item.value)) el.textContent = item.value;
          selection.removeAllRanges();
        } else {
          const proto = el.tagName === 'SELECT' ? w.HTMLSelectElement.prototype :
            el.tagName === 'TEXTAREA' ? w.HTMLTextAreaElement.prototype : w.HTMLInputElement.prototype;
          Object.getOwnPropertyDescriptor(proto, 'value').set.call(el, item.value);
        }
        el.dispatchEvent(new w.Event('input', {bubbles:true, composed:true}));
        el.dispatchEvent(new w.Event('change', {bubbles:true, composed:true}));
        await new Promise(resolve => setTimeout(resolve, 120));
        const actualValue = fieldValue(el);
        const sameValue = actualValue === item.value || (el.type === 'tel' &&
          el.value.replace(/\D/g,'') === item.value.replace(/\D/g,'') && item.value.replace(/\D/g,'').length > 0);
        const valid = el.isConnected && sameValue;
        results.push({token:item.token, status:valid ? 'filled' : 'unverified',
          message:valid ? (el.validationMessage || 'Value verified. Review it on the page.') : 'Page replaced or rejected this field. Inspect it manually.'});
        if (!valid) break;
      } catch {
        results.push({token:item.token, status:'unverified', message:'Could not verify this field. Inspect it manually.'}); break;
      }
    }
    // A completed/partial batch requires a new scan. Never silently replay a fill.
    refs.clear(); snapshot = null;
    return results;
  }
  function notifyChange() {
    if (!observer || pendingChange !== null) return;
    pendingChange = setTimeout(() => {
      pendingChange = null;
      chrome.runtime.sendMessage({type:'cw.portal-step'}).catch(() => {});
    }, 350);
  }
  function afterSubmission() {
    submissions++;
    notifyChange();
  }
  function watch(enabled) {
    if (enabled === !!observer) return;
    if (enabled) {
      observer = new MutationObserver(records => {
        if (records.some(record => {
          if (record.target.closest?.('#' + statusId) || record.target.parentElement?.closest('#' + statusId)) return false;
          const nodes = [...record.addedNodes, ...record.removedNodes];
          return !nodes.length || nodes.some(node => node.id !== statusId);
        })) notifyChange();
      });
      observer.observe(document.documentElement, {subtree:true, childList:true, characterData:true, attributes:true,
        attributeFilter:['class','style','hidden','disabled','aria-hidden','aria-disabled','aria-label','href']});
      document.addEventListener('submit', afterSubmission, true);
      window.addEventListener('hashchange', notifyChange);
      window.addEventListener('popstate', notifyChange);
    } else {
      observer.disconnect();
      observer = null;
      snapshot = null;
      refs.clear();
      clearTimeout(pendingChange);
      pendingChange = null;
      document.removeEventListener('submit', afterSubmission, true);
      window.removeEventListener('hashchange', notifyChange);
      window.removeEventListener('popstate', notifyChange);
    }
  }
  function report(result) {
    const {message, matchCase, following} = typeof result === 'string' ? {message:result} : result;
    document.getElementById(statusId)?.remove();
    const box = document.createElement('div'); box.id = statusId;
    box.setAttribute('role', 'status');
    box.style.cssText = 'position:fixed;right:16px;bottom:16px;z-index:2147483647;background:#12344d;color:white;padding:16px;border-radius:10px;max-width:430px;font:14px/1.5 system-ui;box-shadow:0 4px 24px #0005;white-space:pre-wrap';
    const text = document.createElement('span'); text.textContent = message;
    box.append(text);
    if (matchCase) {
      const inspect = document.createElement('button');
      inspect.type = 'button';
      inspect.textContent = 'Inspect this form with OpenAI';
      inspect.style.cssText = 'display:block;margin-top:8px;padding:5px 10px';
      const status = document.createElement('div');
      inspect.addEventListener('click', async event => {
        if (!event.isTrusted) return;
        inspect.disabled = true;
        status.textContent = 'Opening field matching in Complaint Warrior…';
        try {
          const response = await chrome.runtime.sendMessage({type:'cw.match-form',complaintId:matchCase});
          status.textContent = response?.ok ? 'Continue in the Complaint Warrior tab.' :
            (response?.error || 'Could not open field matching.');
        } catch {
          status.textContent = 'Could not open field matching. Click CW again.';
        } finally {
          inspect.disabled = false;
        }
      });
      box.append(inspect, status);
    }
    if (following) {
      const stop = document.createElement('button');
      stop.type = 'button';
      stop.textContent = 'Stop following portal';
      stop.style.cssText = 'display:block;margin-top:8px;padding:5px 10px';
      stop.addEventListener('click', event => {
        if (event.isTrusted) chrome.runtime.sendMessage({type:'cw.stop-portal'}).catch(() => {});
      });
      box.append(stop);
    }
    const close = document.createElement('button'); close.type='button'; close.textContent='Dismiss';
    close.style.cssText='display:block;margin-top:8px;padding:5px 10px'; close.onclick=()=>box.remove();
    box.append(close); document.body.append(box);
  }
  globalThis.__cwFormAgent = {scan, fill, report, watch, proceed};
})();

