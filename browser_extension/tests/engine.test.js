import test from 'node:test';
import assert from 'node:assert/strict';
import {autoPlan, parseComplaint, propose, SCHEMA} from '../chrome/engine.js';
import {hostedInspectionLink, matchFormLink} from '../chrome/source.js';
const values = {'consumer.email':'a@example.com','business.email':'company@example.com',
 'consumer.state':'CA','jurisdiction.state':'Florida','business.name':'Acme',
 'consumer.full_name':'Alice','complaint.narrative':'A missing refund.',
 'complaint.reference':'350103025'};
const field=(label,section='', extra={})=>({label,section,tag:'input',autocomplete:'',...extra});
test('party separation from fieldset and explicit labels',()=>{
 assert.equal(propose(field('Email','Business details'),values).key,'business.email');
 assert.equal(propose(field('Your email','Business details'),values).key,'consumer.email');
 assert.equal(propose(field('Email','Your contact details'),values).key,'consumer.email');
 assert.equal(propose(field('Nombre de la empresa'),values).key,'business.name');
});
test('ambiguous party is never a strong suggestion',()=>{
 assert.ok(propose(field('Email'),values).confidence<.9);
 assert.equal(propose(field('Business consumer email'),values),null);
});
test('jurisdiction is not residence',()=>{
 assert.equal(propose(field('State','Filing jurisdiction'),values).key,'jurisdiction.state');
 assert.equal(propose(field('State','Your address'),values).key,'consumer.state');
});
test('selects require exact unique enabled option',()=>{
 const f=field('State','Your address',{tag:'select',options:[{label:'California',value:'CA',disabled:false}]});
 assert.equal(propose(f,values).value,'CA');
 assert.equal(propose({...f,options:[{label:'California',value:'CA',disabled:true}]},values),null);
 assert.equal(propose({...f,options:[...f.options,...f.options]},values),null);
});
test('unknown fields and missing facts left manual',()=>{
 assert.equal(propose(field('Category'),values),null);
 assert.equal(propose(field('First name'),values),null);
 assert.equal(propose(field('Signature name'),values),null);
 assert.equal(propose(field('Order number'),{...values,'complaint.reference':''}),null);
});
test('Budget description and rental agreement fields use complaint and attachment facts',()=>{
 assert.equal(propose(field('Description'),values).key,'complaint.narrative');
 assert.equal(propose(field('Rental Agreement Number'),values).key,'complaint.reference');
 assert.equal(propose(field('Rental Agreement Number'),values).value,'350103025');
});
test('server bridge accepts company website',()=>{
 const parsed=parseComplaint({schema:SCHEMA,complaint_id:'budget-1',values:{
  'business.name':'Budget','business.website':'https://www.budget.com',
  'complaint.subject':'Rental complaint'
 }});
 assert.equal(parsed.values['business.website'],'https://www.budget.com');
});
test('import strict schema no auth material',()=>{
 assert.deepEqual(parseComplaint({schema:SCHEMA,complaint_id:'1',values}).values,values);
 for(const input of [{schema:'other'}, {schema:SCHEMA,complaint_id:'1',values:{password:'x'}},
  {schema:SCHEMA,complaint_id:'1',values:{'consumer.email':{value:'x'}}}])assert.throws(()=>parseComplaint(input));
});

test('reviewed hosted matches apply to unique blank fields on the exact form page', () => {
  const url = 'https://support.example.com/complaints';
  const match = {label: 'Tell us what went wrong', key: 'complaint.narrative'};
  const guide = parseComplaint({
    schema: SCHEMA, complaint_id: '1', values,
    hosted_field_plan: {url, fields: [match, {label: 'Unknown', key: 'password'}]},
  }).hosted_field_plan;
  assert.deepEqual(guide.fields, [match]);
  const target = field(match.label, '', {tag: 'textarea', token: 'description', currentValue: ''});
  assert.deepEqual(autoPlan([target], values, guide, url).fields,
    [{token: 'description', value: 'A missing refund.', overwrite: false}]);
  assert.deepEqual(autoPlan([target], values, guide, url + '/other').fields, []);
  assert.deepEqual(autoPlan([target, {...target, token: 'duplicate'}], values, guide, url).fields, []);
  assert.deepEqual(autoPlan([{...target, currentValue: 'My draft'}], values, guide, url).fields, []);
});

test('cloud inspection link carries the portal path and case ID to Complaint Warrior', () => {
  const form = 'https://budget.us.abgcustomerservice.com/createTicket';
  const link = new URL(hostedInspectionLink(form + '?reference=private#personal', 'case-1'));
  assert.equal(link.origin, 'https://app.knowledge-trail.com');
  assert.equal(link.pathname, '/complaint_warrior/');
  assert.deepEqual(Object.fromEntries(link.searchParams), {cw_case:'case-1', cw_inspect:form});
  assert.equal(link.hash, '#cw-hosted-portal');
  assert.equal(hostedInspectionLink('https://user:password@example.com/form', 'case-1'), '');
});

test('signed-in scan sends only blank field labels and types', async t => {
  const form='https://budget.us.abgcustomerservice.com/createTicket';
  const scanId='ABCDEFGHIJKLMNOPQRSTUVWXYZ'.slice(0,24);
  const send=t.mock.method(globalThis,'fetch',async () => Response.json({form_url:form,scan_id:scanId}));
  const scan={url:form+'?session=private',fields:[
    {label:'Rental agreement number',tag:'input',type:'text',currentValue:'12345'},
    {label:'Your description',tag:'textarea',type:'textarea',currentValue:'',token:'internal-token'},
    {label:'Password',tag:'input',type:'password',currentValue:''},
  ]};
  const link=new URL(await matchFormLink(scan,'case-1'));
  assert.equal(link.searchParams.get('cw_scan'),scanId);
  const [url,request]=send.mock.calls[0].arguments;
  assert.equal(url,'https://app.knowledge-trail.com/auth/extension/form-scan');
  assert.deepEqual(JSON.parse(request.body),{complaint_id:'case-1',form_url:form,
    fields:[{label:'Your description',kind:'textarea'}]});
});

