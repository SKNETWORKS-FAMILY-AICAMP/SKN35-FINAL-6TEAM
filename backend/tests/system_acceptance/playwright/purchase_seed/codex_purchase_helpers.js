(cfg)=>{
  const sid=cfg.spreadsheetId, sheetId=cfg.scenarioSheetId;
  if(typeof sid!=='string'||!/^[A-Za-z0-9_-]+$/.test(sid)||!Number.isInteger(sheetId)||!cfg.projectRoot||!cfg.scriptDir||!cfg.workDir)throw Error('Specify spreadsheetId, scenarioSheetId, projectRoot, scriptDir and workDir');
  const psq=v=>"'"+v.replace(/'/g,"''")+"'";
  const prefix="$env:BUILDWISE_QA_PROJECT_ROOT="+psq(cfg.projectRoot)+"; $env:BUILDWISE_QA_JOURNAL_DIR="+psq(cfg.workDir)+"; ";
  const get=async(sheet_name,range)=>{
    const r=await tools.mcp__codex_apps__google_drive_get_spreadsheet_range({spreadsheet_id:sid,sheet_name,range});
    if(!r.structuredContent?.values)throw Error('sheet read failed: '+range);
    return r.structuredContent.values;
  };
  const readDB=async()=>{
    const r=await tools.exec_command({cmd:prefix+"$env:PYTHONIOENCODING='utf-8'; .\\.venv\\Scripts\\python.exe -B "+psq(cfg.scriptDir+"\\bw-purchase-readback-1221.py"),workdir:cfg.projectRoot+"\\backend",sandbox_permissions:"require_escalated",justification:"지정 QA 계정의 기존 구매 내역과 재고 총량을 읽기 전용 확인",max_output_tokens:50000,yield_time_ms:30000});
    if(r.exit_code!==0)throw Error('DB readback unavailable');
    const d=JSON.parse(r.output.trim());if(d.accounts.length!==600)throw Error('account scope mismatch');return d;
  };
  const readJournal=async()=>{
    const events=[];
    for(let lo=5;lo<=604;lo+=100){
      const hi=lo+99;
      const r=await tools.exec_command({cmd:"$ErrorActionPreference='Stop'; Get-Content -LiteralPath 'bw-purchase-1221.jsonl' -Encoding UTF8 | ConvertFrom-Json | Where-Object { $_.row -ge "+lo+" -and $_.row -le "+hi+" -and $_.status -in 'survey_verified','survey_limitation','quote_verified','approval_verified','purchase_sent','purchase_verified','blocked','observed_failure' } | ForEach-Object { $_ | Select-Object row,status,quoteId,reason,stage | ConvertTo-Json -Compress }",workdir:cfg.workDir,max_output_tokens:30000});
      if(r.exit_code!==0)throw Error('journal read failed');
      events.push(...r.output.trim().split(/\r?\n/).filter(Boolean).map(JSON.parse));
    }
    return events;
  };
  async function validate(){
    const m=(await tools.mcp__codex_apps__google_drive_get_spreadsheet_metadata({spreadsheet_id:sid})).structuredContent;
    if(!m?.sheets?.some(s=>s.properties.sheetId===sheetId&&s.properties.title==='set_scenario'&&s.properties.gridProperties.columnCount>=33))throw Error('sheet mismatch');
    const headers=(await get('set_scenario','AA2:AG2'))[0];
    if(JSON.stringify(headers)!==JSON.stringify(['추가 구매 시나리오','구매 설문 상태','견적 생성 상태','견적 승인 상태','모의결제 저장 상태','구매 견적 ID','구매 비고']))throw Error('purchase headers changed');
  }
  async function runPurchase(indices){
    await validate();
    if(!Array.isArray(indices)||!indices.length||indices.length>40||new Set(indices).size!==indices.length||indices.some(r=>!Number.isInteger(r)||r<5||r>604)||indices.filter(r=>r<305).length>20||indices.filter(r=>r>=305).length>20)throw Error('batch scope');
    const [db,journal]=await Promise.all([readDB(),readJournal()]);
    const rows=[],roleMap={'거실':'소파','일반 침실':'침대','넓은 침실':'옷장','원룸':'테이블','소형 방':'책상'};
    for(const row of indices){
      if(db.accounts.find(x=>x.row===row)?.purchaseCount!==0||journal.some(x=>x.row===row&&x.status==='purchase_sent'))throw Error('existing purchase or ambiguous submission: '+row);
      const sr=row-2;
      const [sc,ac,st]=await Promise.all([get('set_scenario',`A${sr}:V${sr}`),get("'테스트 계정'",`C${row}:H${row}`),get('set_scenario',`AA${sr}:AG${sr}`)]);
      const s=sc[0],a=ac[0],p=st[0],pc=row<305;
      if(+s[1]!==row||s[2]!==a[1]||String(a[5]).toUpperCase()!=='TRUE'||p[4]!=='미실행')throw Error('identity or status mismatch: '+row);
      const role=pc?'':s[19]==='구매 가구 선택'?s[20]:roleMap[s[14]];
      if(!pc&&!role)throw Error('purchase role unavailable');
      rows.push({scenario:s[0],row,id:a[1],pw:a[2],domain:pc?'pc':'interior',budget:+s[12],hz:+s[13]||0,width:+s[15]||0,depth:+s[16]||0,height:+s[17]||0,aisle:+s[18]||0,role,topic:s[5]+' '+s[6]});
    }
    let r=await tools.exec_command({cmd:prefix+'node '+psq(cfg.scriptDir+"\\bw-purchase-1221.cjs"),workdir:cfg.workDir,tty:true,sandbox_permissions:'require_escalated',justification:'승인된 QA 계정의 Chrome 모의결제 배치 실행 (판매점 재고 차감)',yield_time_ms:10000});
    let out=r.output||'';
    for(let i=0;i<6&&r.session_id&&!out.includes('READY_PRIVATE_STDIN');i++){r=await tools.write_stdin({session_id:r.session_id,chars:'',yield_time_ms:10000});out+=r.output||''}
    if(!r.session_id||!out.includes('READY_PRIVATE_STDIN'))throw Error('runner startup failed');
    const session=r.session_id;store('purchaseSession',session);
    const chunks=(JSON.stringify(rows)+'\r').match(/[\s\S]{1,1000}/g);
    for(let i=0;i<chunks.length;i++)await tools.write_stdin({session_id:session,chars:chunks[i],yield_time_ms:i===chunks.length-1?1000:100});
    text({session,rows:indices});
  }
  async function syncPurchase(){
    await validate();
    const [db,journal]=await Promise.all([readDB(),readJournal()]);
    const events=new Map();
    for(const e of journal)if(e.row){if(!events.has(e.row))events.set(e.row,[]);events.get(e.row).push(e)}
    const reqs=[],written=[],existingRows=new Map();
    for(let lo=5;lo<=604;lo+=100){
      if(![...events.keys()].some(row=>row>=lo&&row<=lo+99))continue;
      const start=lo-2,end=lo+97;
      const result=await tools.mcp__codex_apps__google_drive_get_spreadsheet_cells({spreadsheet_id:sid,ranges:[`set_scenario!AB${start}:AG${end}`],cell_fields:'userEnteredValue,dataValidation,formattedValue'});
      const grid=result.structuredContent?.sheets?.[0]?.data?.[0];
      if(!grid||grid.startColumn!==27||grid.startRow!==start-1)throw Error('status range mismatch');
      for(let i=0;i<100;i++)existingRows.set(lo+i,grid.rowData?.[i]?.values||[]);
    }
    for(const [row,es] of events){
      const srow=row-2;
      const old=existingRows.get(row);
      if(!old)throw Error('status row not loaded: '+row);
      if(old.some(x=>x.dataValidation||x.userEnteredValue?.formulaValue))throw Error('protected status row '+row);
      const state=db.accounts.find(x=>x.row===row);if(!state)throw Error('unknown account');
      const status=k=>es.some(x=>x.status===k);
      const blocked=es.filter(x=>x.status==='blocked').at(-1);
      let quote=es.filter(x=>x.quoteId).at(-1)?.quoteId;
      const paid=state.purchaseCount===1&&state.quoteId===quote;
      const notes=[...new Set([...es.filter(x=>['survey_limitation','observed_failure'].includes(x.status)).map(x=>x.reason),row>=305&&status('survey_verified')?'인테리어 설문 화면 입력 확인; 구매 영수증은 방 가로·세로만 보관':null,blocked?.reason?(paid?'이전 시도 실패 후 구매 저장 확인: ':'')+blocked.reason:null].filter(Boolean))].join(' / ');
      const values=[status('survey_verified')?(row<305?'제출 완료':'입력 완료'):blocked?.stage==='survey'?'미완료':'미실행',status('quote_verified')?'완료':blocked?.stage==='quote'?'미완료':'미실행',status('approval_verified')?'완료':blocked?.stage==='approval'?'미완료':'미실행',paid?'TRUE':blocked?.stage==='payment'?'미완료':'미실행',quote||'',notes];
      if(state.purchaseCount>0&&!paid)throw Error('DB receipt mismatch: '+row);
      if(old[3]?.userEnteredValue?.boolValue===true&&!paid)throw Error('existing paid status conflict: '+row);
      let cells=values.map((v,i)=>i===3&&v==='TRUE'?{userEnteredValue:{boolValue:true}}:v?{userEnteredValue:{stringValue:v}}:{});
      if(cells.every((cell,i)=>JSON.stringify(cell.userEnteredValue??null)===JSON.stringify(old[i]?.userEnteredValue??null)))continue;
      reqs.push({updateCells:{range:{sheetId,startRowIndex:srow-1,endRowIndex:srow,startColumnIndex:27,endColumnIndex:33},rows:[{values:cells}],fields:'userEnteredValue'}});
      written.push(row);
    }
    if(reqs.length){let r=await tools.mcp__codex_apps__google_drive_batch_update_spreadsheet({spreadsheet_id:sid,requests:reqs});if(r.isError)throw Error('sync failed')}
    const verified=(await get('set_scenario','AE3:AE602')).flat().filter(x=>String(x).toUpperCase()==='TRUE').length;
    text({written,paidDB:db.accounts.filter(a=>a.purchaseCount>0).length,sheetPaid:verified});
  }
  return {runPurchase,syncPurchase};
}
