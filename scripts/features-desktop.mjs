import { packagedWorkerHash } from './desktop-provenance.mjs';
import { expandDesktopControls } from './desktop-panels.mjs';
import { _electron as electron } from 'playwright';
import { createRequire } from 'node:module';
import { mkdir, mkdtemp, readdir, readFile, writeFile } from 'node:fs/promises';
import path from 'node:path';
import assert from 'node:assert/strict';
import crypto from 'node:crypto';

const root=process.cwd(), output=path.join(root,'test-results'), packaged=process.env.GUITAR_TEST_PACKAGE==='1';
await mkdir(output,{recursive:true}); const run=await mkdtemp(path.join(output,'features-'));
const corpus='D:\\yingyong\\吉他', source=path.join(corpus,(await readdir(corpus)).find(n=>n.startsWith('晴天')&&n.endsWith('.pdf')));
const hash=async()=>crypto.createHash('sha256').update(await readFile(source)).digest('hex'); const before=await hash();
const env={...process.env,GUITAR_DATA_DIR:path.join(run,'settings'),GUITAR_LIBRARY_DIR:path.join(run,'library')};
if(packaged) env.GUITAR_PYTHON='Z:\\missing-python\\python.exe';
delete env.ELECTRON_RUN_AS_NODE; delete env.GUITAR_DEV_URL;
const results={packaged,version:JSON.parse(await readFile(path.join(root,'package.json'),'utf8')).version,checks:{},consoleErrors:[]};
if(packaged) results.frontendSha256=crypto.createHash('sha256').update(await readFile(path.join(root,'release/弦间/resources/app/dist/index.html'))).digest('hex');
if (packaged) results.workerSha256 = await packagedWorkerHash();
let app,page;
const launch=async()=>{
  app=await electron.launch({executablePath:packaged?path.join(root,'release/弦间/弦间.exe'):createRequire(import.meta.url)('electron'),args:packaged?[]:[root],env,timeout:30000});
  page=await app.firstWindow(); await expandDesktopControls(page);
  page.on('pageerror',e=>results.consoleErrors.push(e.message));
  page.on('console',e=>{if(e.type()==='error') results.consoleErrors.push(e.text());});
  await page.addInitScript(()=>{ const Native=window.AudioContext; window.testContexts=[]; window.AudioContext=class extends Native { constructor(...args){super(...args);window.testContexts.push(this);} }; });
  await page.reload();
  await page.locator('.version').waitFor();
  assert.equal(await page.locator('.version').innerText(), results.version);
};
const ready=()=>page.waitForFunction(()=>{const play=document.querySelector('[aria-label="播放"]');return play&&!play.disabled;},null,{timeout:30000});
const range=async(a,b)=>{for(const [name,value] of [['练习起点',a],['练习终点',b]]){const input=page.getByRole('spinbutton',{name,exact:true});await input.fill(String(value));await input.blur();}};
const details=async(index)=>{const element=page.locator('.measure-editor details').nth(index);if(await element.getAttribute('open')===null)await element.locator('summary').click();};
async function dragAcross(first,last,direction){
  await first.evaluate(e=>e.scrollIntoView({block:'center',behavior:'instant'})); await page.waitForTimeout(250); const start=await first.boundingBox();
  await page.mouse.move(start.x+start.width/2,start.y+start.height/2); await page.mouse.down();
  const scroller=await page.locator('.score-scroll').boundingBox();
  await page.mouse.move(start.x+start.width/2,direction>0?scroller.y+scroller.height-8:scroller.y+8,{steps:10});
  let box;
  for(let i=0;i<80;i++){
    box=await last.boundingBox();
    if(box&&box.y>scroller.y+25&&box.y+box.height<scroller.y+scroller.height-25)break;
    await page.waitForTimeout(100);
  }
  assert.ok(box&&box.y>scroller.y&&box.y+box.height<scroller.y+scroller.height,'Auto-scroll must bring the other page into view');
  await page.mouse.move(box.x+box.width/2,box.y+box.height/2,{steps:5}); await page.mouse.up();
}
try{
  await launch(); await page.getByRole('heading',{name:/让陌生的谱子/}).waitFor();
  await app.evaluate(({dialog},source)=>{dialog.showOpenDialog=async()=>({canceled:false,filePaths:[source]});},source);
  await page.getByRole('button',{name:'导入第一份乐谱'}).click();
  await page.getByRole('heading',{name:path.basename(source,'.pdf'),exact:true}).waitFor({timeout:90000}); await ready();
  const last0=page.locator('[data-page="0"] .measure-overlay').last(), first1=page.locator('[data-page="1"] .measure-overlay').first();
  const a=Number(await last0.getAttribute('data-measure')),b=Number(await first1.getAttribute('data-measure'));
  await dragAcross(last0,first1,1);
  assert.equal(await page.getByRole('spinbutton',{name:'练习起点',exact:true}).inputValue(),String(a+1));
  assert.equal(await page.getByRole('spinbutton',{name:'练习终点',exact:true}).inputValue(),String(b+1));
  await dragAcross(first1,last0,-1);
  assert.equal(await page.locator('.measure-overlay.selected').count(),b-a+1);
  results.checks.continuousDragBothDirections=true;
  await page.locator('[data-measure="0"]').click(); await range(1,1); await details(0);
  let editor=page.getByRole('textbox',{name:'小节音符校正',exact:true}); const original=await editor.inputValue();
  const voices='[声部 1]\n4 1:0\n4 1:2\n4 1:3\n4 1:2\n\n[声部 2]\n1 6:3';
  await editor.fill(voices); await page.getByRole('button',{name:'应用并确认这一小节',exact:true}).click(); await ready();
  await page.getByRole('button',{name:'撤销修改',exact:true}).click(); assert.equal(await editor.inputValue(),original);
  await page.getByRole('button',{name:'重做修改',exact:true}).click(); assert.equal(await editor.inputValue(),voices); await ready();
  await page.getByRole('button',{name:'播放',exact:true}).click();
  let audible=false;for(let i=0;i<30&&!audible;i++){audible=await app.evaluate(({BrowserWindow})=>BrowserWindow.getAllWindows()[0].webContents.isCurrentlyAudible());if(!audible)await page.waitForTimeout(150);}
  assert.equal(audible,true); await page.waitForTimeout(1000);
  results.browserAudio=await page.evaluate(()=>window.testContexts.map(c=>({sampleRate:c.sampleRate,baseLatencyMs:c.baseLatency*1000,outputLatencyMs:c.outputLatency*1000,outputTimestamp:c.getOutputTimestamp(),state:c.state})));
  await page.getByRole('button',{name:'停止',exact:true}).click(); results.checks.multivoiceAudioAndUndoRedo=true;
  await details(1); await page.getByRole('checkbox',{name:'Segno 返回起点',exact:true}).check();
  await page.getByRole('button',{name:'保存小节结构',exact:true}).click();
  await page.getByRole('button',{name:'保存校正',exact:true}).click(); await page.waitForFunction(()=>!document.querySelector('.unsaved'));
  await app.close(); app=null; await launch();
  editor=page.getByRole('textbox',{name:'小节音符校正',exact:true});
  await page.locator('.library-item').first().click(); await page.getByRole('heading',{name:path.basename(source,'.pdf'),exact:true}).waitFor();
  await page.locator('[data-measure="0"]').click(); await details(0); assert.equal(await editor.inputValue(),voices);
  await details(1); assert.equal(await page.getByRole('checkbox',{name:'Segno 返回起点',exact:true}).isChecked(),true);
  await page.getByRole('button',{name:'撤销修改',exact:true}).click(); assert.equal(await page.getByRole('checkbox',{name:'Segno 返回起点',exact:true}).isChecked(),false);
  await page.getByRole('button',{name:'重做修改',exact:true}).click();
  await page.getByRole('button',{name:'修订历史',exact:true}).click();
  const dialog=page.getByRole('dialog',{name:'修订历史',exact:true}); assert.equal(await dialog.locator('.revision-list button').count(),2);
  await dialog.getByRole('button',{name:'恢复历史起点',exact:true}).click(); await dialog.getByRole('button',{name:'关闭历史',exact:true}).click();
  assert.equal(await editor.inputValue(),original); await page.getByRole('button',{name:'重做修改',exact:true}).click(); assert.equal(await editor.inputValue(),voices);
  results.checks.historySurvivesRestartAndRestoresBaseline=true;
  // Independent navigation exercise in the test cache. Clear the PDF's own
  // ending brackets in these bars before adding the known D.C. al Fine path.
  for(let i=0;i<3;i++){
    await page.locator(`[data-measure="${i}"]`).click(); await details(1);
    await page.getByRole('textbox',{name:'结尾编号',exact:true}).fill('');
    await page.getByRole('checkbox',{name:'反复开始',exact:true}).uncheck();
    await page.getByRole('spinbutton',{name:'结束反复次数',exact:true}).fill('0');
    await page.getByRole('button',{name:'保存小节结构',exact:true}).click();
  }
  await page.locator('[data-measure="1"]').click(); await details(1);
  await page.getByRole('checkbox',{name:'Fine 返回后结束',exact:true}).check();
  await page.getByRole('button',{name:'保存小节结构',exact:true}).click();
  await page.locator('[data-measure="2"]').click(); await details(1);
  await page.getByRole('combobox',{name:'返回指令',exact:true}).selectOption('dc');
  await page.getByRole('combobox',{name:'返回结束方式',exact:true}).selectOption('fine');
  await page.getByRole('button',{name:'保存小节结构',exact:true}).click();
  await range(1,3); await page.getByRole('checkbox',{name:'按反复与跳转演奏',exact:true}).check(); await ready();
  await page.evaluate(()=>{
    window.testVisits=[]; window.testObserver=new MutationObserver(()=>{
      if(!document.querySelector('[aria-label="暂停"]'))return; // End-of-playback rewind is not another played visit.
      const index=document.querySelector('.measure-overlay.playing')?.getAttribute('data-measure');
      if(index!==null&&index!==undefined&&window.testVisits.at(-1)!==Number(index))window.testVisits.push(Number(index));
    });window.testObserver.observe(document.querySelector('.pdf-pages'),{subtree:true,attributes:true,attributeFilter:['class']});
  });
  await page.getByRole('button',{name:'播放',exact:true}).click(); await page.getByRole('button',{name:'暂停',exact:true}).waitFor();
  await page.waitForFunction(()=>window.testVisits.length>=5&&!document.querySelector('[aria-label="暂停"]'),null,{timeout:20000});
  const visits=await page.evaluate(()=>{window.testObserver.disconnect();return window.testVisits;});
  assert.deepEqual(visits.slice(0,5),[0,1,2,0,1]);
  assert.ok(visits.length===5 || (visits.length===6&&visits[5]===0),'Only the expected end-of-playback rewind may follow Fine');
  results.dcFinePlayedSequence=visits.slice(0,5);
  results.endRewoundToStart=visits.length===6;
  results.checks.dcFineAudioReturnsAndStops=true;
  for(let i=0;i<5;i++){
    await page.locator(`[data-measure="${i}"]`).click(); await details(1);
    await page.getByRole('textbox',{name:'结尾编号',exact:true}).fill('');
    await page.getByRole('checkbox',{name:'反复开始',exact:true}).uncheck();
    await page.getByRole('spinbutton',{name:'结束反复次数',exact:true}).fill('0');
    await page.getByRole('checkbox',{name:'Segno 返回起点',exact:true}).setChecked(i===0);
    await page.getByRole('checkbox',{name:'To Coda 返回后进入尾声',exact:true}).setChecked(i===1);
    await page.getByRole('checkbox',{name:'Coda 尾声起点',exact:true}).setChecked(i===3);
    await page.getByRole('combobox',{name:'返回指令',exact:true}).selectOption(i===2?'ds':'');
    await page.getByRole('combobox',{name:'返回结束方式',exact:true}).selectOption('coda');
    await page.getByRole('button',{name:'保存小节结构',exact:true}).click();
  }
  await range(1,3); assert.equal(await page.getByRole('button',{name:'播放',exact:true}).isDisabled(),true);
  await page.locator('.notice.error').filter({hasText:'Coda 终点'}).waitFor();
  await range(1,5); await ready();
  assert.equal(await page.locator('.notice.error').filter({hasText:'Coda 终点'}).count(),0);
  await page.evaluate(()=>{window.testVisits=[]; window.testObserver.observe(document.querySelector('.pdf-pages'),{subtree:true,attributes:true,attributeFilter:['class']});});
  await page.getByRole('button',{name:'播放',exact:true}).click(); await page.getByRole('button',{name:'暂停',exact:true}).waitFor();
  await page.waitForFunction(()=>window.testVisits.length>=7&&!document.querySelector('[aria-label="暂停"]'),null,{timeout:25000});
  const codaVisits=await page.evaluate(()=>{window.testObserver.disconnect();return window.testVisits;});
  assert.deepEqual(codaVisits.slice(0,7),[0,1,2,0,1,3,4]);
  assert.ok(codaVisits.length===7 || (codaVisits.length===8&&codaVisits[7]===0));
  results.dsCodaPlayedSequence=codaVisits.slice(0,7); results.checks.dsCodaAudioAndMissingTargetGate=true;
  assert.equal(before,await hash()); results.sourceUnchanged=true; assert.deepEqual(results.consoleErrors,[]);
  await page.screenshot({path:path.join(output,packaged?'features-package.png':'features.png')});
  console.log(JSON.stringify(results,null,2));
}catch(error){results.error=error.stack;if(page)await page.screenshot({path:path.join(output,'features-failure.png')});throw error;}
finally{await writeFile(path.join(output,packaged?'features-package.json':'features.json'),JSON.stringify(results,null,2));if(app)await app.close();}
