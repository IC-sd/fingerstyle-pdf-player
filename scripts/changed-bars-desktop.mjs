// Audit every musical-data change against its original PDF in the delivered app.
import { _electron as electron } from 'playwright';
import { readFile,writeFile,mkdtemp } from 'node:fs/promises';
import path from 'node:path';
import crypto from 'node:crypto';
import assert from 'node:assert/strict';
import { expandDesktopControls } from './desktop-panels.mjs';
import { prepareAudition } from '../src/audition.ts';

const root=process.cwd(),out=path.join(root,'test-results'),appRoot=path.join(root,'release/弦间/resources/app');
const update=JSON.parse(await readFile(path.join(out,'recognition-update.json'),'utf8'));
const library=JSON.parse(await readFile(path.join(out,'playback-corpus/current-run.json'),'utf8')).library;
const run=await mkdtemp(path.join(out,'changed-bars-'));
const hash=async file=>crypto.createHash('sha256').update(await readFile(file)).digest('hex');
const result={version:update.version,packaged:true,frontendSha256:await hash(path.join(appRoot,'dist/index.html')),
  workerSha256:await hash(path.join(appRoot,'backend/recognizer/recognizer.exe')),bars:[],consoleErrors:[]};
const env={...process.env,GUITAR_DATA_DIR:run,GUITAR_LIBRARY_DIR:library,GUITAR_PYTHON:'Z:\\missing.exe'};
delete env.ELECTRON_RUN_AS_NODE;delete env.GUITAR_DEV_URL;
let app,page;
try{
  app=await electron.launch({executablePath:path.join(root,'release/弦间/弦间.exe'),env});
  page=await app.firstWindow();await expandDesktopControls(page);
  page.on('pageerror',e=>result.consoleErrors.push(e.message));
  for(const file of update.files.filter(f=>f.changedMeasures.length)){
    const cache=path.join(library,`${file.sourceSha256}.json`),before=await hash(cache);
    const score=JSON.parse(await readFile(cache,'utf8'));
    await page.locator('.library-item').filter({hasText:score.name}).click();
    await page.getByRole('heading',{name:score.name,exact:true}).waitFor();
    const settings=page.getByRole('dialog',{name:'乐谱设置',exact:true});
    if(await settings.count())await settings.getByRole('button',{name:'关闭设置',exact:true}).click();
    for(const change of file.changedMeasures){
      for(const name of ['练习起点','练习终点']){
        const input=page.getByRole('spinbutton',{name,exact:true});await input.fill(String(change.measure));await input.blur();
      }
      const bar=score.measures[change.measure-1],prepared=prepareAudition(score,[bar]);
      assert.ok(prepared.document,prepared.error);
      await page.waitForFunction(()=>document.querySelector('.play-button')?.disabled===false,null,{timeout:45000});
      await page.getByRole('button',{name:'播放',exact:true}).click();
      if(prepared.estimated.length){
        const dialog=page.getByRole('dialog',{name:'节奏待核对',exact:true});await dialog.waitFor();
        await dialog.getByRole('button',{name:'按估计节奏播放',exact:true}).click();
      }
      await page.waitForFunction(i=>document.querySelector(`.measure-overlay.playing[data-measure="${i}"]`),change.measure-1,{timeout:15000});
      let audible=false;
      for(let i=0;i<40&&!audible;i++){
        audible=await app.evaluate(({BrowserWindow})=>BrowserWindow.getAllWindows()[0].webContents.isCurrentlyAudible());
        if(!audible)await page.waitForTimeout(100);
      }
      assert.equal(audible,true);
      await page.getByRole('button',{name:'停止',exact:true}).click();
      assert.equal(await hash(cache),before);
      result.bars.push({fileName:file.fileName,measure:change.measure,audible,highlighted:true,estimated:prepared.estimated,
        rawUnchanged:true,confirmed:bar.confirmed,notes:bar.beats.flatMap(b=>b.notes).length});
    }
  }
  assert.equal(result.bars.length,update.changedMeasures);assert.equal(result.consoleErrors.length,0);
}catch(error){result.failure=error.stack;throw error;}
finally{await app?.close();await writeFile(path.join(out,'changed-bars-playback.json'),JSON.stringify(result,null,2));}
console.log(JSON.stringify(result));
