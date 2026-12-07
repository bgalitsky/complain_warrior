import test from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {setTimeout as delay} from 'node:timers/promises';
import {JSDOM} from 'jsdom';

const pageAgent = readFileSync(new URL('../chrome/page-agent.js', import.meta.url), 'utf8');

async function eventually(predicate) {
  for (let attempt = 0; attempt < 100; attempt++) {
    if (predicate()) return;
    await delay(20);
  }
  assert.ok(predicate(), 'expected the portal workflow to advance');
}

test('one CW click follows login, standalone navigation, and consecutive forms', async t => {
  const origin = 'https://portal.example';
  const listeners = new Map();
  const session = new Map();
  const opened = [];
  const requests = [];
  let page;
  let navigations = 0;
  let submissions = 0;
  let title = '';

  const event = name => ({addListener: listener => listeners.set(name, listener)});
  function navigate(path, markup) {
    const url = new URL(path, origin).href;
    const dom = new JSDOM(markup, {url, runScripts:'outside-only', pretendToBeVisual:true});
    opened.push(dom);
    page = dom.window;
    page.HTMLElement.prototype.getClientRects = function () {
      return this.hidden ? [] : [{width:100, height:20}];
    };
    page.chrome = {runtime:{sendMessage: message => new Promise(resolve => {
      const keepOpen = listeners.get('message')(message, {frameId:0, tab:{id:1}, url}, resolve);
      if (keepOpen !== true) resolve();
    })}};
    listeners.get('updated')?.(1, {status:'complete', url});
    return page.document;
  }
  const chromeFake = {
    runtime:{
      getManifest:()=>({version:'0.4.6'}),
      onInstalled:event('installed'),
      onMessage:event('message'),
    },
    action:{
      onClicked:event('clicked'),
      setBadgeText:async()=>{},
      setBadgeBackgroundColor:async()=>{},
      setTitle:async data=>{title=data.title;},
    },
    tabs:{
      get:async()=>({id:1, url:page.location.href}),
      onUpdated:event('updated'),
      onRemoved:event('removed'),
    },
    storage:{session:{
      get:async key=>({[key]:structuredClone(session.get(key))}),
      set:async values=>{for (const [k,v] of Object.entries(values)) session.set(k,structuredClone(v));},
      remove:async key=>{session.delete(key);},
    }},
    scripting:{executeScript:async ({files, args})=>{
      if (files) {
        page.eval(pageAgent);
        return [];
      }
      const [method, parameter] = args;
      try {
        return [{result:{ok:true,value:await page.__cwFormAgent[method](parameter)}}];
      } catch (error) {
        return [{result:{ok:false,error:error.message}}];
      }
    }},
  };
  globalThis.chrome = chromeFake;
  t.after(() => { delete globalThis.chrome; });
  t.mock.method(globalThis, 'fetch', async (url, request) => {
    if (url.endsWith('/form-match')) {
      const body = JSON.parse(request.body);
      requests.push(body);
      return Response.json({status:'form_found', form_url:body.form_url,
        fields:[{label:'Write about your experience', key:'complaint.narrative'}]});
    }
    return Response.json({schema:'cw.form-assistant.v1', complaint_id:'case-1',
      portal_url:origin + '/login', values:{
        'consumer.email':'customer@example.com',
        'complaint.narrative':'The original complaint.',
        'complaint.reference':'REFERENCE-123',
      }});
  });
  t.after(() => opened.forEach(dom=>dom.window.close()));
  await import('../chrome/background.js');

  const login = navigate('/access','<main><h1>Sign in to your account</h1><form><label>Email<input type="email"></label><button>Proceed</button></form></main>');
  await listeners.get('clicked')({id:1,url:origin+'/access'});
  await eventually(()=>title.includes('Sign in on the portal'));
  assert.equal(login.querySelector('input').value,'');
  assert.match(title,/Sign in on the portal/);

  const landing = navigate('/intro','<main><h1>Customer service</h1><button type="button">Proceed</button></main>');
  landing.querySelector('button').addEventListener('click', () => {
    navigations++;
    const step = navigate('/start','<main><h1>Help with an existing reservation</h1><button type="button">Proceed</button></main>');
    step.querySelector('button').addEventListener('click', () => {
      navigations++;
      const document = navigate('/complaint','<main><h1>About the issue</h1><form><label>Write about your experience<textarea></textarea></label><button>Proceed</button></form></main>');
      document.querySelector('form').addEventListener('submit', event => {
        event.preventDefault();
        submissions++;
        document.querySelector('main').innerHTML = '<h1>Reservation details</h1><form><label>Rental Agreement Number<input></label><button>Submit</button></form>';
      });
    });
  });

  await eventually(()=>page.document.querySelector('textarea')?.value==='The original complaint.');
  assert.equal(navigations,2);
  assert.equal(submissions,0);
  assert.deepEqual(requests,[{complaint_id:'case-1', form_url:origin+'/complaint',
    fields:[{label:'Write about your experience',kind:'textarea'}]}]);
  page.document.querySelector('form').requestSubmit();
  await eventually(()=>page.document.querySelector('input')?.value==='REFERENCE-123');
  assert.equal(submissions,1);
  assert.equal(requests.length,1);
  await eventually(()=>page.document.getElementById('__cw_fill_status')?.textContent.includes('Filled 1 field'));
  assert.match(page.document.getElementById('__cw_fill_status').textContent, /Stop following portal/);

  const other = navigate('https://another.example/next','<main><label>Email<input type="email"></label></main>');
  await eventually(()=>title.includes('click to resume'));
  assert.ok(!session.has('cwPortalWorkflow:1'));
  assert.equal(other.querySelector('input').value,'');
});
