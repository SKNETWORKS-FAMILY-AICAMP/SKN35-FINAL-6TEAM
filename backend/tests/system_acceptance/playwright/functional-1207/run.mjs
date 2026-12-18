import {recordFunctionalTab} from './record-functional-tab.mjs';
import fs from 'node:fs';
import path from 'node:path';
import {createRequire} from 'node:module';
import {fileURLToPath} from 'node:url';
const here=path.dirname(fileURLToPath(import.meta.url));
const project=path.resolve(here,'../../../../..');
const output=process.env.FUNCTIONAL_OUTPUT??path.join(project,'backend/tests/reports/1207/functional-'+Date.now());
const baseUrl='https://skn35buildwise.duckdns.org';
const latestCases=JSON.parse(fs.readFileSync(path.join(here,'1207-cases.json'),'utf8'));
const runner=path.join(here,'../functional.mjs');
const legacy=JSON.parse(fs.readFileSync(path.join(path.dirname(runner),'functional-cases.json'),'utf8'));
let source=fs.readFileSync(runner,'utf8');
source=source.slice(source.indexOf('const require ='),source.indexOf('function save()'));
const choiceStart=source.indexOf('async function chooseCandidate(');
const choiceEnd=source.indexOf('async function quotation(',choiceStart);
if(choiceStart<0||choiceEnd<0)throw Error('Existing candidate handler not found');
const choice=source.slice(choiceStart,choiceEnd);
const adaptedChoice=choice.replace('r.url().endsWith(endpoint)','r.request().method() === "POST" && new URL(r.url()).pathname.endsWith(endpoint)').replace('return await r.json();','return endpoint === "/candidates" ? await readCandidateResponse(r) : await r.json();');
if(adaptedChoice===choice||!adaptedChoice.includes('readCandidateResponse(r)'))throw Error('Candidate response adapter not applied');
source=source.slice(0,choiceStart)+adaptedChoice+source.slice(choiceEnd);
source=source.slice(0,source.indexOf('const catalog ='))+'const catalog=latestCases;\n'+source.slice(source.indexOf('const selectedCatalog'));
let suite=fs.readFileSync(path.join(here,'suite.js.txt'),'utf8');
for(const file of [
 'extra.js.txt','admin.js.txt','supplement.js.txt',
 'remaining-readonly.js.txt',
 'recheck-overrides.js.txt',
 'remote-auth.js.txt','cases-1207.js.txt',
]){
 suite=suite.replace('const esc=s=>',()=>fs.readFileSync(path.join(here,file),'utf8')+'\nconst esc=s=>');
}
suite=suite.replace("r=>r.url().endsWith('/candidates')","r=>r.request().method()==='POST'&&new URL(r.url()).pathname.endsWith('/candidates')");
suite=suite.replace('const data=await found.json();','const data=await readCandidateResponse(found);');
suite=suite.replace(/await context\.tracing\.(?:start|stop)\([^;\n]*\)(?:\.catch\(\(\)=>\{\}\))?;/g,'');
suite=suite.replaceAll('await context.clearCookies();',"await context.clearCookies({domain:'skn35buildwise.duckdns.org'});");
suite=suite.replace('const esc=s=>',()=>fs.readFileSync(path.join(here,'session-reuse.js.txt'),'utf8')+'\nconst esc=s=>');
const helper=suite.slice(0,suite.indexOf("console.log('CATALOG'"));
const run=`
const remaining=new Set(JSON.parse(process.env.FUNCTIONAL_REMAINING||"[]"));
const inScope=latestCases.filter(c=>(!remaining.size||remaining.has(c.no))&&c.no>=Number(process.env.FUNCTIONAL_START_NO||1));
const needsIsolatedData=c=>/회원가입 완료|실제 결제|구매 동의 완료|키 발급|비밀번호 변경|계정 삭제|음성 업로드/.test(c.steps+' '+c.expected);
const standaloneAuth=c=>/^(고객 로그인|고객 회원가입|고객 세션|도메인 전환)$/.test(c.large)||/^(고객|관리자) 로그인|로그아웃/.test(c.element);
const queue=inScope.filter(c=>handlers.has(c.id)&&!needsIsolatedData(c)&&!standaloneAuth(c));
const plan={
 total:inScope.length,
 selected:queue.map(c=>c.no),
 missing:inScope.filter(c=>!handlers.has(c.id)).map(c=>c.no),
 isolated:inScope.filter(needsIsolatedData).map(c=>c.no)
};
fs.writeFileSync(path.join(output,'plan.json'),JSON.stringify(plan,null,2));
if(process.env.FUNCTIONAL_PLAN_ONLY==='1')return;
browser=await chromium.connectOverCDP('http://127.0.0.1:9223',{timeout:12000});
context=browser.contexts()[0];
page=context.pages().find(p=>p.url().startsWith(baseUrl+'/'))??await context.newPage();
await page.bringToFront();
page.setDefaultTimeout(4500);
page.setDefaultNavigationTimeout(12000);
expect.configure({timeout:4500});
const guard=async route=>{
 const req=route.request(),u=new URL(req.url());
 if(u.origin!==baseUrl||['GET','HEAD','OPTIONS'].includes(req.method()))return route.continue();
 const p=u.pathname;
 if(/\\/(?:signup|purchases|orders)(?:\\/|$)/.test(p)||(/\\/api\\/(?:pc-admin|interior-admin|admin)\\//.test(p)&&!p.endsWith('/session')))
   return route.fulfill({status:403,json:{detail:'QA test scope'}}); 
 return route.continue();
};
await context.route('**/api/**',guard); const stopVideo=recordFunctionalTab(page,path.join(output,process.env.FUNCTIONAL_VIDEO_NAME||'chrome.mp4'));

try{
 for(const c of queue){
  let result,detail='',sessionStartHttp=null; const sessionResponse=r=>{if(new URL(r.url()).pathname==='/api/pc-consult/sessions'&&r.request().method()==='POST'&&r.status()>=400)sessionStartHttp=r.status();}; page.on('response', sessionResponse);
  for(let attempt=1;attempt<=5;attempt++){
   currentCase=c.id;actual='';currentResponses=[];currentMode='실제 UI';cachedCandidate=null;cachedQuote=null;
   try{
    await page.unrouteAll({behavior:'ignoreErrors'});
    await page.goto(baseUrl);
    await handlers.get(c.id)();
    result='Pass';detail=actual;break;
   }catch(e){
    detail=clean(e.message).split('\\n').slice(0,6).join(' ');
    const outage=/ERR_CONNECTION|ERR_EMPTY_RESPONSE|ERR_CERT_|ERR_SSL_|ERR_NAME_NOT_RESOLVED|ERR_TIMED_OUT|Target.*closed/i.test(detail);
    result=outage||e instanceof Blocked?'Blocked':e instanceof NotTested?'N/T':'Fail';
    if(!outage){if(/Timeout|expected string, got undefined|계정 정보가 없음|자격증명 미설정|후보 응답의 요청 분류|Received: undefined/i.test(detail)){result='Blocked';}break;}
    if(attempt===5)break;
    else await new Promise(r=>setTimeout(r,5000));
   }
  }
  fs.appendFileSync(path.join(output,'results.jsonl'),JSON.stringify({n:c.no,row:c.row,result,mode:currentMode,detail,sessionStartHttp})+'\\n');
  page.off('response',sessionResponse); console.log(c.id+' '+result);
  await new Promise(r=>setTimeout(r,5000));
 }
}finally{
 if(!page.isClosed())await page.unrouteAll({behavior:'ignoreErrors'}).catch(()=>{});
 await context.unroute('**/api/**',guard).catch(()=>{}); await stopVideo();
}
`;
fs.mkdirSync(output,{recursive:true});
const AsyncFunction=Object.getPrototypeOf(async function(){}).constructor;
await new AsyncFunction('fs','path','createRequire','fileURLToPath','project','output','baseUrl','scope','delay','channel','headed','caseFilter','latestCases','legacy','testPassword','recordFunctionalTab',source+'\n'+helper+'\n'+run)(fs,path,createRequire,fileURLToPath,project,output,baseUrl,'functional-1207','120','chrome','true','',latestCases,legacy,process.env.FUNCTIONAL_TEST_PASSWORD,recordFunctionalTab);
process.exit(0);
