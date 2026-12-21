// Visible Chrome, QA accounts only. Existing consultation histories are not overwritten.
const fs = require('node:fs');
const path = require('node:path');
const {spawn} = require('node:child_process');
const {setTimeout:sleep} = require('node:timers/promises');
if (!process.env.BUILDWISE_QA_PROJECT_ROOT || !process.env.BUILDWISE_QA_JOURNAL_DIR) {
  throw Error('Set BUILDWISE_QA_PROJECT_ROOT and BUILDWISE_QA_JOURNAL_DIR');
}
const root = path.resolve(process.env.BUILDWISE_QA_PROJECT_ROOT);
const journalDir = path.resolve(process.env.BUILDWISE_QA_JOURNAL_DIR);
const relativeJournal = path.relative(root, journalDir);
if (!relativeJournal || (!relativeJournal.startsWith('..'+path.sep) && relativeJournal !== '..' && !path.isAbsolute(relativeJournal))) {
  throw Error('Purchase journal must be outside the repository');
}
const {chromium} = require(path.join(root,'frontend/node_modules/playwright'));
const origin = 'http://127.0.0.1:5173';
const journal = path.join(journalDir,'bw-purchase-1221.jsonl');
if (!fs.existsSync(journal)) throw Error('Restore the existing purchase journal before resuming');
const children = [];
let browser, failed=false;
function record(status, data={}) {
  const e={time:new Date().toISOString(),status,...data};
  fs.appendFileSync(journal,JSON.stringify(e)+'\n');
  console.log(status,JSON.stringify(data));
}
function ensure(ok,label){if(!ok||failed)throw Error(label)}
function server(exe,args,dir){
  const p=spawn(exe,args,{cwd:path.join(root,dir),windowsHide:true,stdio:'ignore',env:{...process.env,VITE_API_PROXY_TARGET:'http://127.0.0.1:8000',PYTHONDONTWRITEBYTECODE:'1',...(dir==='backend'?{BUILDWISE_CONSULTATION_PROVIDER:'openai'}:{})}});
  children.push(p);p.on('exit',()=>failed=true);p.on('error',()=>failed=true);
}
async function ready(url,status){
  for(let i=0;i<60;i++){
    ensure(true,'server exited');
    try{if((await fetch(url,{signal:AbortSignal.timeout(1500)})).status===status)return}catch{}
    await sleep(500);
  }
  throw Error('server startup timeout');
}
function privateInput(){
  ensure(process.stdin.isTTY,'private stdin required');
  process.stdin.setRawMode(true);process.stdin.setEncoding('utf8');
  console.log('READY_PRIVATE_STDIN');
  return new Promise((resolve,reject)=>{
    let buf='';const timer=setTimeout(()=>reject(Error('input expired')),180000);
    process.stdin.on('data',s=>{buf+=s;if(!/[\r\n]/.test(buf))return;clearTimeout(timer);process.stdin.removeAllListeners('data');process.stdin.pause();try{resolve(JSON.parse(buf.trim()))}catch{reject(Error('input invalid'))}buf='';});
  });
}
async function visible(x,timeout=60000){await x.waitFor({state:'visible',timeout})}
async function navigateButton(locator){
  await visible(locator,30000);
  ensure(await locator.isEnabled(),'navigation button disabled');
  await locator.scrollIntoViewIfNeeded();
  await locator.press('Enter');
}
async function purchase(r){
  const meta={row:r.row,domain:r.domain,scenario:r.scenario};
  const ctx=await browser.newContext({serviceWorkers:'block'});
  let stage='login',rateLimited=false,attempted=false,quoteId=null;
  const pc=r.domain==='pc',prefix='/api/'+(pc?'pc-consult':'interior-consult');
  const history=prefix+'/purchases';
  try{
    const page=await ctx.newPage();page.setDefaultTimeout(60000);
    const login='/api/customers/'+r.domain+'/session';
    await ctx.route('**/*',async route=>{
      const req=route.request(),u=new URL(req.url()),p=u.pathname;
      if(u.origin!==origin||rateLimited||failed)return route.abort();
      if(req.method()==='GET')return route.continue();
      if(req.method()!=='POST')return route.abort();
      if(p===login){const body=req.postDataJSON();return body.login_id===r.id&&body.password===r.pw?route.continue():route.abort();}
      const payment=pc?/^\/api\/pc-consult\/sessions\/[^/]+\/purchases$/.test(p):p===history;
      if(payment){
        if(stage!=='payment'||attempted||!quoteId)return route.abort();
        const b=req.postDataJSON();if(b.quote_id!==quoteId)return route.abort();
        attempted=true;record('purchase_sent',{...meta,quoteId});return route.continue();
      }
      if(pc&&(p===prefix+'/sessions'||/^\/api\/pc-consult\/sessions\/[^/]+\/(plan|candidates|validations|quotes|quotes\/\d+\/confirm)$/.test(p)))return route.continue();
      if(!pc&&p===prefix+'/quotes/confirm')return route.continue();
      return route.abort();
    });
    page.on('response',res=>{if(res.status()===429)rateLimited=true});
    const waitPost=(match,timeout=150000)=>page.waitForResponse(res=>res.request().method()==='POST'&&match(new URL(res.url()).pathname),{timeout});
    const clickPost=async (locator,match)=>{
      const [res]=await Promise.all([waitPost(match),locator.click()]);
      if(!res.ok()){record('http_failure',{...meta,stage,code:res.status()});throw Error('HTTP '+res.status());}
      return res;
    };
    await page.goto(origin+'/?storefront='+r.domain,{waitUntil:'domcontentloaded'});
    const form=page.locator('form:has(input[name=userId])');
    ensure(await form.locator('select').inputValue()===r.domain,'storefront mismatch');
    await form.locator('input[name=userId]').fill(r.id);await form.locator('input[name=password]').fill(r.pw);
    const auth=await clickPost(form.locator('button[type=submit]'),p=>p===login);
    const who=await auth.json();
    ensure(who.login_id===r.id&&who.company_id===(pc?1:2026113001),'identity mismatch');
    const previous=await ctx.request.get(origin+history);
    ensure(previous.ok(),'purchase history unavailable');
    const existing=await previous.json();ensure(Array.isArray(existing)&&existing.length===0,'existing purchase - no replay');
    record('login_verified',meta);stage='survey';
    const limit=r.budget*10000;
    if(pc){
      await page.getByRole('button',{name:/새 PC 구성하기/}).click();
      await page.locator('#pc-budget').fill(String(limit));
      const purpose=/게임|게이밍|FPS/.test(r.topic)?'gaming':/영상|렌더링|동영상/.test(r.topic)?'video':/사진|이미지|디자인/.test(r.topic)?'image':'other';
      await page.locator('input[type=checkbox][value='+purpose+']').check();
      if(/4K|UHD/i.test(r.topic))await page.getByLabel('목표 해상도').selectOption('4k');
      else if(/QHD/i.test(r.topic))record('survey_limitation',{...meta,reason:'시나리오 운영 기준상 QHD 선택 금지'});
      if([60,144].includes(r.hz))await page.getByLabel('목표 프레임').selectOption(String(r.hz));
      await page.getByRole('button',{name:/입력 내용 확인/}).click();
      const [plan]=await Promise.all([waitPost(p=>p.endsWith('/plan')),page.getByRole('button',{name:'상담 시작',exact:false}).click()]);
      ensure(plan.ok(),'survey plan HTTP '+plan.status());
      record('survey_verified',{...meta,sessionId:new URL(plan.url()).pathname.split('/')[4],budget:r.budget,hz:r.hz,purpose,hzSupported:[60,144].includes(r.hz)});
      if(![60,144].includes(r.hz))record('survey_limitation',{...meta,reason:'목표 주사율 별도 입력 없음; 목표 프레임 60/144 FPS만 지원'});
      stage='quote';
      const cards=page.locator('.pc-selection .pc-candidate-list article.pc-candidate').filter({has:page.getByRole('button',{name:/ 선택$/})}).filter({hasNot:page.locator('.pc-status')});
      const rec=cards.filter({has:page.getByRole('button',{name:/ 선택$/})});
      const errorPanel=page.locator('.pc-selection .pc-empty[role="alert"]');
      const confirm=page.getByRole('button',{name:'이 견적으로 확정'});
      let quote;
      const observe=res=>{if(res.request().method()==='POST'&&new URL(res.url()).pathname.endsWith('/quotes')&&res.ok())quote=res};
      page.on('response',observe);
      for(let i=0;i<10;i++){
        await visible(rec.or(confirm).or(errorPanel).first(),90000);
        if(await errorPanel.isVisible()){
          const detail=await errorPanel.locator('p').first().innerText().catch(()=>'후보 조회 실패');
          throw Error(detail.slice(0,100));
        }
        if(await confirm.isVisible())break;
        const current=await page.locator('.pc-steps button[aria-current="step"]').innerText().catch(()=>'');
        const available=[];
        for(const card of await rec.all()){
          const button=card.getByRole('button',{name:/ 선택$/});
          if(await button.isEnabled())available.push(card);
        }
        ensure(available.length>0,'no enabled passed candidates');
        const selected=available[(r.row+i)%available.length];
        record('component_chosen',{...meta,step:current,sourceKey:await selected.getAttribute('data-source-key')});
        await navigateButton(selected.getByRole('button',{name:/ 선택$/}));
        for(let retry=0;retry<90;retry++){
          if(await confirm.isVisible()||await page.locator('.pc-steps button[aria-current="step"]').innerText().catch(()=>'')!==current)break;
          await sleep(500);
        }
      }
      await visible(confirm,90000);
      ensure(quote,'server quote response not observed');
      const q=await quote.json();quoteId=q.quote_id;
      ensure(quoteId&&q.items?.length&&q.total_amount>0&&q.total_amount<=limit&&q.validation?.status==='PASS','quote not valid or over budget');
      record('quote_verified',{...meta,quoteId,total:q.total_amount});
      stage='approval';await confirm.click();
      const check=page.getByRole('dialog').getByRole('checkbox');
      ensure(!(await check.isVisible()),'quote warning requires human review');
      const approved=await clickPost(page.getByRole('button',{name:'확인하고 견적 승인'}),p=>/\/quotes\/\d+\/confirm$/.test(p));
      ensure((await approved.json()).storage==='session','nonpersistent quote');
      record('approval_verified',{...meta,quoteId});
      await page.getByRole('button',{name:/결제 화면으로 이동/}).click();
      stage='payment';
      await clickPost(page.getByRole('button',{name:'결제하기',exact:true}),p=>p.endsWith('/purchases'));
    }else{
      await page.getByTestId('room-width').fill(String(r.width));await page.getByTestId('room-depth').fill(String(r.depth));
      await page.getByLabel('천장 높이').fill(String(r.height));await page.getByLabel('가구에 쓸 돈').fill(String(limit));
      await page.getByRole('group',{name:'지나다닐 폭'}).getByText(r.aisle+'cm',{exact:true}).click();
      const roles=r.role.split(' · ');
      for(const role of roles){
        ensure(['소파','침대','테이블','책상','옷장','의자'].includes(role),'unsupported purchase role');
        await page.locator('.ic-roles li').filter({has:page.getByText(role,{exact:true})}).getByRole('button',{name:'살 거예요',exact:true}).click();
      }
      await page.getByRole('button',{name:'가구 고르기',exact:true}).click();
      record('survey_verified',{...meta,budget:r.budget,width:r.width,depth:r.depth,height:r.height,aisle:r.aisle,roles});
      stage='quote';
      for(let i=0;i<roles.length;i++){
        const candidates=page.getByTestId('candidate').filter({has:page.locator('[data-fit="fits"]')}).filter({hasNot:page.locator('.ic-over')});
        await visible(candidates.first());
        const count=await candidates.count();await candidates.nth((r.row+i)%count).getByRole('button',{name:/선택$/}).click();
        if(i+1<roles.length)await page.getByRole('button',{name:/고르기$/}).last().click();
      }
      const placement=page.getByRole('heading',{name:'배치 확인',exact:true});
      const nextPlacement=page.getByRole('button',{name:'배치 확인하기'});
      await visible(placement.or(nextPlacement).first(),30000);
      if(!(await placement.isVisible()))await navigateButton(nextPlacement);
      await visible(placement);
      record('layout_verified',{...meta});
      await navigateButton(page.getByRole('button',{name:'이대로 견적 보기'}));
      record('quote_navigation',meta);
      const totalText=await page.getByTestId('quote-total').innerText();
      const total=Number(totalText.replace(/[^0-9]/g,''));
      ensure(total>0&&total<=limit&&!(await page.locator('.ic-verdict[data-blocked]').count()),'quote over budget or invalid placement');
      record('quote_verified',{...meta,total});
      stage='approval';const approval=await clickPost(page.getByRole('button',{name:/구성으로 확인/}),p=>p===prefix+'/quotes/confirm');
      quoteId=await approval.json();ensure(typeof quoteId==='string'&&quoteId.length>0,'quote ID missing');
      record('approval_verified',{...meta,quoteId,sessionId:approval.request().postDataJSON().session_id});
      await page.getByRole('button',{name:'결제하기',exact:true}).click();
      await page.getByRole('dialog',{name:'모의 결제'}).getByText(/실제 금액은 청구되지 않습니다/).waitFor();
      stage='payment';await clickPost(page.getByRole('button',{name:'동의하고 결제하기'}),p=>p===history);
    }
    await visible(page.getByRole('dialog',{name:'결제가 성공적으로 되었습니다!'}));
    const check=await ctx.request.get(origin+history);
    ensure(check.ok(),'purchase readback failed');
    const receipts=await check.json();
    ensure(receipts.some(x=>x.quote_id===quoteId),'purchase record missing');
    record('purchase_verified',{...meta,quoteId});
    return {success:true,rateLimited};
  }catch(e){
    const reason=e.name==='TimeoutError'?'UI or response timeout: '+String(e.message).split('\n')[0].slice(0,160):String(e.message).slice(0,100);
    record('blocked',{...meta,stage,attempted,quoteId,reason});
    return {success:false,rateLimited,attempted};
  }finally{await ctx.close()}
}
async function run(){
  ensure(process.env.BUILDWISE_QA_PROJECT_ROOT,'project root required');
  for(const port of [5173,8000]){
    let occupied=false;try{await fetch('http://127.0.0.1:'+port,{signal:AbortSignal.timeout(1000)});occupied=true}catch{}
    ensure(!occupied,'port already in use');
  }
  const old=fs.existsSync(journal)?fs.readFileSync(journal,'utf8').trim().split('\n').filter(Boolean).map(JSON.parse):[];
  const last=old.filter(x=>x.status==='batch_started').at(-1);
  if(last)ensure(Date.now()-Date.parse(last.time)>=305000,'batch interval');
  const lastFinished=old.filter(x=>x.status==='batch_finished').at(-1);
  if(lastFinished)ensure(Date.now()-Date.parse(lastFinished.time)>=30000,'case cooldown between batches');
  server(path.join(root,'backend/.venv/Scripts/python.exe'),['-B','-m','uvicorn','app.main:app','--host','127.0.0.1','--port','8000','--no-access-log'],'backend');
  server(process.execPath,['node_modules/vite/bin/vite.js','--host','127.0.0.1','--strictPort'],'frontend');
  await ready(origin+'/',200);await ready(origin+'/api/customers/pc/session',401);
  browser=await chromium.launch({channel:'chrome',headless:false});
  const rows=await privateInput();
  ensure(Array.isArray(rows)&&rows.length>=1&&rows.length<=40&&new Set(rows.map(x=>x.row)).size===rows.length,'batch size');
  for(const domain of ['pc','interior'])ensure(rows.filter(x=>x.domain===domain).length<=20,'domain limit');
  for(const r of rows){
    const pc=r.row<305,i=(r.row-5)%300;
    ensure(Number.isInteger(r.row)&&r.row>=5&&r.row<=604&&r.domain===(pc?'pc':'interior')&&r.id===(pc?'PCcounselTest':'FurnitureCounselTest')+['Non','Slang','Sys'][Math.floor(i/100)]+(i%100+1)&&r.pw.length>=12&&r.budget>0&&r.budget<=500&&!old.some(x=>x.row===r.row&&x.status==='purchase_sent'),'invalid or previously submitted');
  }
  record('batch_started',{rows:rows.map(x=>x.row)});
  const failedByDomain={pc:0,interior:0};
  let previousCase=false;
  for(const r of rows){
    if(failedByDomain[r.domain]>=5)continue;
    if(previousCase){
      record('case_cooldown',{nextRow:r.row,seconds:30});
      await sleep(30000);
    }
    const result=await purchase(r);
    previousCase=true;
    if(result.rateLimited||(!result.success&&result.attempted))break;
    if(!result.success)failedByDomain[r.domain]++;
    else failedByDomain[r.domain]=0;
  }
  record('batch_finished');
}
run().catch(e=>{record('stopped',{reason:String(e.message).slice(0,100)});process.exitCode=1}).finally(async()=>{await browser?.close().catch(()=>{});for(const p of children)if(p.exitCode===null)p.kill();process.exit(process.exitCode||0)});
