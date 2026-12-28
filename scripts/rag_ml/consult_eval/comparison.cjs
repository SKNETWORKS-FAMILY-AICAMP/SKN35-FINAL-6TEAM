// 16:9 발표용 표. 백분율과 분모는 저장된 짝비교 결과에서만 읽는다.
const fs=require('node:fs'), path=require('node:path');
const {chromium}=require('../../../frontend/node_modules/playwright');
const dir=path.resolve(process.argv[2]), {scores:s}=JSON.parse(fs.readFileSync(path.join(dir,'summary.json')));
const site=!!s.all.answer, main=site?'answer':'answer_rules';
const n=s.all[main].n, half=n/2, pilot=n===240&&!site;
if (![240,1200,48000].includes(n)||s.pc[main].n!==half||s.interior[main].n!==half) throw Error('총수 확인');
const four=site && 'mini41' in s.all.answer;
const fresh=four && fs.existsSync(path.join(dir,'fresh-audit.json'));
const fmt=n=>n.toLocaleString('ko-KR');
const rows=site?[
['의도 분류 일치','intent'],['RAG 정답 문단 1위','rag1'],['RAG 정답 문단 상위 3개','rag3'],
['기본 정보','answer','info'],['견적 및 가격 계산','answer','budget'],['상품 비교 및 추천','answer','choice'],
['부품 호환성 및 배치 검사','answer','fit'],['대화 기억 및 예산 정정','answer','memory'],['여러 비용과 예산 한도','answer','complex'],
four?['네 경로 모두 모델 호출','called']:['양쪽 모두 모델을 호출한 상담','both_called'],['전체 상담 자동 통과율','answer']
]:[
['의도 파악','intent_field'],['RAG 정답 문단 1위','items_top1'],['RAG 정답 문단 상위 3개','items_top3'],
['기본 정보','answer_rules','info'],['예산 및 가격 계산','answer_rules','budget'],['상품 추천 및 비교','answer_rules','choice'],['호환성 및 한도 판단','answer_rules','fit'],['이전 대화 기억 및 조건 반영','answer_rules','memory'],['복합 질문 및 예외 상황','answer_rules','complex'],
...(pilot?[]:[['기본 시험 답변 통과율','answer_rules','core']]),
['전체 답변 자동 통과율','answer_rules']];
const pct=x=>x.toFixed(1)+'%';
const body=rows.map(([label,metric,kind],i)=>{
 const a=['pc','interior'].map(d=>s[d+(kind?'/'+kind:'')][metric]);
 let nums=a.map(v=>fmt(v.n));const cnt=nums[0]===nums[1]?nums[0]:nums.join(' / ');
 return '<tr class="r'+i+(i===rows.length-1?' total':'')+'"><th>'+label+'</th><td class="num">'+cnt+'</td>'+a.map(v=>(four?[v.buildwise,v.mini4o,v.mini41,v.sol]:[v.buildwise_n,v.other_n]).map((k,idx,arr)=>'<td class="data '+(idx?'sol':'bw')+' '+(k>Math.max(...arr.filter((_,i)=>i!==idx))?'win':'')+'"><span>'+pct(100*k/v.n)+'</span></td>').join('')).join('')+'</tr>';
}).join('');
const columns=four?'<th>BUILDWISE</th><th>GPT-4o mini</th><th>GPT-4.1 mini</th><th>GPT-6.2 Sol</th>':'';
const count=four?4:2;
const html=`<!DOCTYPE html><html lang="ko"><meta charset="utf-8"><style>
*{box-sizing:border-box}body{margin:0;background:white;width:1920px;height:1080px;font-family:"Apple SD Gothic Neo","Malgun Gothic",sans-serif;color:#142842;padding:48px 80px 28px;font-variant-numeric:tabular-nums;}header{display:flex;justify-content:space-between;align-items:center;color:#0c7160;font:700 21px Arial;letter-spacing:2.5px}header i{display:inline-block;width:16px;height:16px;background:#00a083;margin-right:11px;transform:rotate(45deg)}header span{font:600 22px "Apple SD Gothic Neo";color:#435976;letter-spacing:0}h1{font-size:52px;font-weight:800;margin:15px 0 22px;letter-spacing:-1.9px}table{width:100%;border-collapse:collapse;table-layout:fixed;text-align:center;font-size:26px}th{font-weight:700}thead{background:#132943;color:white}thead th{height:49px;font-size:25px}thead tr:nth-child(2){background:#eef3f8;color:#254363}thead tr:nth-child(2) th{font-size:23px;height:52px}thead tr:nth-child(2) th:nth-child(odd){background:#e0f4ee;color:#005e53}thead tr:first-child th:nth-child(4){border-left:2px solid white}tbody tr{height:${pilot?60:54}px;border-bottom:1px solid #dce3ed}tbody th{text-align:left;padding-left:26px;font-size:25px}td.num{font:500 22px Arial;color:#566982}td.data{font:500 27px Arial;color:#455a72}td.bw{border-left:2px solid #dce3ed}.data.win span{font-weight:700;color:#153c78}.data.win.bw span{color:#006b57}tr.r3{border-top:3px solid #90a6b9}tr.total{height:72px;background:#112c49;border-top:3px solid white}.total td,.total td.data span,.total th{color:white;font-weight:700}.total td.data{font-size:33px}.total td.bw{border-left:1px solid #647388}.total td.bw span{color:#77eed0}${pilot?'':'tr.r9{background:#edf4fa;border-top:2px solid #90a6b9}tr.r9 th{font-weight:800}'}
footer{margin-top:19px;font-size:21px;color:#435976;line-height:1.54;letter-spacing:-0.19px}b{color:#162f50}footer strong{margin:0 12px;font-weight:400;color:#a6b4c9}${four?'thead tr:nth-child(2) th{font-size:21px;background:#eef3f8!important;color:#254363!important}thead tr:nth-child(2) th:nth-child(4n+1){background:#e0f4ee!important;color:#005e53!important}tbody th{font-size:23px}td.data{font-size:25px}tr.total td.data{font-size:29px}':''}</style>
<header><div><i></i>BUILDWISE &nbsp; / &nbsp; MODEL EVALUATION</div><span>${site?'상담 서버 평가':pilot?'사전 평가':'전체 평가'} &nbsp; · &nbsp; ${site?'합성 상담':'합성 문항'} ${fmt(n)}건 &nbsp; · &nbsp; 분야별 ${fmt(half)}건</span></header>
<h1>${fresh?'새 질문으로 비교한 PC·인테리어 상담 1,200건':site?'PC·인테리어 상담 비교　|　DB·RAG·계산·후처리 적용':'PC·인테리어 상담 성능 비교'}</h1>
<table><colgroup><col style="width:${four?340:392}px"><col style="width:${four?145:160}px">${'<col>'.repeat(count*2)}</colgroup><thead><tr><th rowspan="2">평가 항목</th><th rowspan="2">문항 수</th><th colspan="${count}">PC</th><th colspan="${count}">인테리어</th></tr><tr>${four?columns.repeat(2):'<th>V5 의도 · V12 답변</th><th>GPT-6.2 Sol</th><th>Qwen3.5-9B</th><th>GPT-6.2 Sol</th>'}</tr></thead><tbody>${body}</tbody></table>
<footer>${four?'<b>평가 기준</b>　분야별 문항 수는 PC, 인테리어 순입니다. 의도는 분류 결과, RAG는 지정 문단 순위, 나머지는 최종 답변의 자동 통과율입니다.<br><b>평가 범위</b>　PC는 V5와 V12, 인테리어는 Qwen3.5-9B를 사용했습니다. '+(fresh?'네 경로에 새 문항을 동일하게 제시했습니다.':'같은 문항으로 다시 평가했습니다.')+' 전체에는 서버가 직접 처리한 답변도 포함합니다.':site?'<b>읽는 법</b>　문항 수는 분야별 기준이며 두 값은 PC / 인테리어 순입니다. PC는 상담 의도, 인테리어는 추천 화면에서의 요청을 분류했습니다.<br><b>평가 조건</b>　배포 서버 코드를 격리 실행했습니다. 전체에는 서버가 직접 처리한 응답도 포함됩니다. RAG는 정보 질문의 지정 문단을 기준으로 채점했습니다.':`<b>읽는 법</b>　${pilot?'문항 수는 분야별 기준이며, 두 값이 있으면 PC / 인테리어 순입니다. 의도와 검색어는 JSON의 해당 항목을 따로 평가했습니다.':'분야별 문항 수입니다. 기본 시험은 6개 유형 각 1,000건이며, 전체 시험은 기억·복합 유형을 각각 10,000건으로 늘렸습니다.'}<br><b>평가 조건</b>　동일한 BM25 검색기와 답변 근거를 사용했습니다. 금액은 요청한 결과만 써야 통과하며 운영 사이트의 계산·후처리는 제외했습니다.`}</footer></html>`;
(async()=>{let browser=await chromium.launch({channel:'chrome',headless:true,args:['--disable-background-networking']});try{for(const s of [2,0.75]){let p=await browser.newPage({viewport:{width:1920,height:1080},deviceScaleFactor:s});await p.setContent(html);await p.evaluate(()=>document.fonts.ready);let end=await p.locator('footer').boundingBox();if(end.y+end.height>1070)throw Error('표 높이 '+JSON.stringify(end));await p.screenshot({path:path.join(dir,s===2?'comparison-4k.png':'comparison-preview.png')});await p.close()}}finally{await browser.close()}})();

