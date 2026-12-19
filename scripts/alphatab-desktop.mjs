import { packagedWorkerHash } from './desktop-provenance.mjs';
import { _electron as electron } from 'playwright';
import { createRequire } from 'node:module';
import { mkdir, mkdtemp, readdir, readFile, writeFile } from 'node:fs/promises';
import path from 'node:path';
import crypto from 'node:crypto';
import assert from 'node:assert/strict';

const root=process.cwd(), output=path.join(root,'test-results'), packaged=process.env.GUITAR_TEST_PACKAGE==='1';
await mkdir(output,{recursive:true}); const run=await mkdtemp(path.join(output,'alphatab-'));
const corpus='D:\\yingyong\\吉他',source=path.join(corpus,(await readdir(corpus)).find(n=>n.startsWith('晴天')&&n.endsWith('.pdf')));
const hash=async()=>crypto.createHash('sha256').update(await readFile(source)).digest('hex'); const before=await hash();
const env={...process.env,GUITAR_DATA_DIR:path.join(run,'settings'),GUITAR_LIBRARY_DIR:path.join(run,'library')};
if(packaged)env.GUITAR_PYTHON='Z:\\missing-python\\python.exe';
delete env.ELECTRON_RUN_AS_NODE;delete env.GUITAR_DEV_URL;
const result={packaged,version:JSON.parse(await readFile(path.join(root,'package.json'),'utf8')).version,checks:{},consoleErrors:[],countInAudibleAtMs:[]}; let app,page;
if(packaged)result.frontendSha256=crypto.createHash('sha256').update(await readFile(path.join(root,'release/弦间/resources/app/dist/index.html'))).digest('hex');
if (packaged) result.workerSha256 = await packagedWorkerHash();
const button=name=>page.getByRole('button',{name,exact:true});
const ready=()=>page.waitForFunction(()=>{const b=document.querySelector('[aria-label="播放"]');return b&&!b.disabled;},null,{timeout:30000});
const range=async(a,b)=>{if(!await page.locator('.practice-panel').isVisible())await button('练习设置').click();for(const [name,value]of[['练习起点',a],['练习终点',b]]){const i=page.getByRole('spinbutton',{name,exact:true});await i.fill(String(value));await i.blur();}};
const structure=async()=>{const d=page.locator('.measure-editor details').nth(1);if(await d.getAttribute('open')===null)await d.locator('summary').click();};
const clickFret=async(fret,index)=>{const text=page.locator('.digital-score text').filter({hasText:new RegExp(`^${fret}$`)}).nth(index);await text.click();};
async function countInDuration(expectedMs){
  await button('预备一小节').click(); assert.equal(await button('预备一小节').getAttribute('aria-pressed'),'true');
  const start=Date.now(); await button('播放').click();
  await page.locator('.transport-position strong').filter({hasText:'预备拍…'}).waitFor();
  const before=await page.locator('.transport-position small').innerText(); await page.waitForTimeout(400);
  assert.equal(await page.locator('.transport-position small').innerText(),before,'Count-in must not advance the score');
  // A click can finish well before 400 ms. Observe the next click too,
  // entirely within count-in, instead of requiring continuous drum sustain.
  let audible=false;
  while(Date.now()-start<1600&&!audible){
    assert.equal(await page.locator('.transport-position strong').innerText(),'预备拍…');
    audible=await app.evaluate(({BrowserWindow})=>BrowserWindow.getAllWindows()[0].webContents.isCurrentlyAudible());
    if(!audible)await page.waitForTimeout(40);
  }
  assert.equal(audible,true,'A native audio click must occur before score playback');
  result.countInAudibleAtMs.push(Date.now()-start);
  assert.equal(await page.locator('.transport-position small').innerText(),before);
  await page.locator('.transport-position strong').filter({hasText:'正在练习'}).waitFor({timeout:expectedMs+4000});
  const elapsedMs=Date.now()-start; assert.ok(elapsedMs>expectedMs*.8&&elapsedMs<expectedMs+1800,`Count-in ${elapsedMs} ms, expected ${expectedMs}`);
  return elapsedMs;
}
try{
  app=await electron.launch({executablePath:packaged?path.join(root,'release/弦间/弦间.exe'):createRequire(import.meta.url)('electron'),args:packaged?[]:[root],env,timeout:30000});
  // Make the async-start race deterministic, including cached addModule calls.
  await app.context().addInitScript(() => {
    const native=AudioWorklet.prototype.addModule;
    AudioWorklet.prototype.addModule=async function(...args) {
      await native.apply(this,args);
      await new Promise(resolve=>setTimeout(resolve,600));
    };
  });
  page=await app.firstWindow(); page.on('pageerror',e=>result.consoleErrors.push(e.message));
  page.on('console',e=>{if(e.type()==='error')result.consoleErrors.push(e.text());});
  await page.reload(); result.workletLoadDelayMs=600;
  await app.evaluate(({dialog},source)=>{dialog.showOpenDialog=async()=>({canceled:false,filePaths:[source]});},source);
  await button('导入第一份乐谱').click();
  await page.getByRole('heading',{name:path.basename(source,'.pdf'),exact:true}).waitFor({timeout:90000}); await ready();
  await range(1,3); await ready();
  await button('播放').click(); await button('暂停').waitFor(); await button('停止').click();
  await page.waitForTimeout(900);
  assert.equal(await button('播放').count(),1);
  result.checks.stopWhileWorkletModulePending=true;
  await range(1,3);await ready();await button('练习段数字谱').click();
  await page.waitForFunction(()=>document.querySelector('.digital-score:not(.hidden) svg text'));
  await clickFret(3,1); // Independent visual reference: first note of bar 2.
  await page.waitForFunction(()=>document.querySelector('.measure-overlay.playing')?.getAttribute('data-measure')==='1');
  assert.match(await page.locator('.transport-position small').innerText(),/^00:01/);
  assert.equal(await button('播放').count(),1); result.checks.digitalSeekWhilePaused=true;
  await button('播放').click(); await button('暂停').waitFor(); await clickFret(3,3); // First note of bar 3.
  await page.waitForFunction(()=>document.querySelector('.measure-overlay.playing')?.getAttribute('data-measure')==='2');
  assert.equal(await button('暂停').count(),1); result.checks.digitalSeekWhilePlaying=true;
  await button('停止').click(); await button('原谱').click();
  // Known repeat exercise in an isolated cache; source notes stay unchanged.
  for(let i=0;i<2;i++){
    await page.locator(`[data-measure="${i}"]`).click();await structure();
    await page.getByRole('textbox',{name:'结尾编号',exact:true}).fill('');
    await page.getByRole('checkbox',{name:'反复开始',exact:true}).setChecked(i===0);
    await page.getByRole('spinbutton',{name:'结束反复次数',exact:true}).fill(i===1?'2':'0');
    await button('保存小节结构').click();
  }
  await range(1,2);await page.getByRole('checkbox',{name:'按反复与跳转演奏',exact:true}).check();await ready();
  await button('练习段数字谱').click();await clickFret(2,2); // Same bar, second visit in the expanded score.
  await page.waitForFunction(()=>document.querySelector('.measure-overlay.playing')?.getAttribute('data-measure')==='0');
  assert.match(await page.locator('.transport-position small').innerText(),/^00:03/);
  assert.equal(await page.getByRole('spinbutton',{name:'练习起点',exact:true}).inputValue(),'1');
  assert.equal(await page.getByRole('spinbutton',{name:'练习终点',exact:true}).inputValue(),'2');
  result.checks.repeatOccurrenceKeepsPdfRange=true;
  await button('停止').click();await page.getByRole('checkbox',{name:'按反复与跳转演奏',exact:true}).uncheck();
  await range(1,1);const bpm=page.getByRole('spinbutton',{name:'播放 BPM',exact:true});await bpm.fill('60');await bpm.blur();await ready();
  result.countIn4of4={expectedMs:4000,elapsedMs:await countInDuration(4000)};result.checks.countInUsesFixedTempo=true;
  await page.getByRole('combobox',{name:'速度模式',exact:true}).selectOption('score');
  await page.locator('.transport-position strong').filter({hasText:'预备拍…'}).waitFor();
  await page.waitForTimeout(300);
  assert.equal(await page.locator('.transport-position strong').innerText(),'预备拍…');
  await page.locator('.transport-position strong').filter({hasText:'正在练习'}).waitFor({timeout:5000});
  result.checks.countInSurvivesTempoModeReload=true;
  await button('暂停').click();const paused=await page.locator('.transport-position small').innerText();
  await button('播放').click();await page.locator('.transport-position strong').filter({hasText:'预备拍…'}).waitFor();
  await page.waitForTimeout(450);assert.equal(await page.locator('.transport-position small').innerText(),paused);
  await button('停止').click();await page.waitForTimeout(550);assert.equal(await button('播放').count(),1);
  assert.match(await page.locator('.transport-position small').innerText(),/^00:00/);result.checks.resumeAndStopDuringCountIn=true;
  await button('预备一小节').click();await button('原谱').click();await page.locator('[data-measure="0"]').click();
  const notes=page.locator('.measure-editor details').first();if(await notes.getAttribute('open')===null)await notes.locator('summary').click();
  await page.getByRole('spinbutton',{name:'小节拍号分子',exact:true}).fill('3');
  await page.getByRole('textbox',{name:'小节音符校正',exact:true}).fill('4 4:2\n4 3:0\n4 2:3');
  await button('应用并确认这一小节').click();await ready();
  await bpm.fill('60');await bpm.blur();await ready();
  result.countIn3of4={expectedMs:3000,elapsedMs:await countInDuration(3000)};result.checks.countInUsesMeter=true;
  await button('停止').click();await button('预备一小节').click();await button('播放').click();
  await page.locator('.transport-position strong').filter({hasText:'正在练习'}).waitFor({timeout:1800});
  result.checks.countInCanBeDisabled=true;await button('停止').click();
  assert.equal(await hash(),before);result.sourceUnchanged=true;assert.deepEqual(result.consoleErrors,[]);
  await page.screenshot({path:path.join(output,packaged?'alphatab-package.png':'alphatab.png')});
  console.log(JSON.stringify(result,null,2));
}catch(error){result.error=error.stack;if(page)await page.screenshot({path:path.join(output,'alphatab-failure.png')});throw error;}
finally{await writeFile(path.join(output,packaged?'alphatab-package.json':'alphatab.json'),JSON.stringify(result,null,2));if(app)await app.close();}
