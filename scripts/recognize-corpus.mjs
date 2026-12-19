// Fresh imports with the delivered worker; actual GUI/audio checks run separately.
import { createRequire } from 'node:module';
import { mkdir, mkdtemp, cp, readFile, writeFile, readdir } from 'node:fs/promises';
import path from 'node:path';
import crypto from 'node:crypto';
import assert from 'node:assert/strict';
const root = process.cwd(), output = path.join(root, 'test-results/playback-corpus');
const appRoot = path.join(root, 'release/弦间/resources/app');
const { Library } = createRequire(import.meta.url)(path.join(appRoot, 'electron/library.cjs'));
const hash = file => readFile(file).then(bytes => crypto.createHash('sha256').update(bytes).digest('hex'));
const version=JSON.parse(await readFile(path.join(root,'package.json'),'utf8')).version;
const workerSha256=await hash(path.join(appRoot,'backend/recognizer/recognizer.exe'));
const retry=process.argv.includes('--retry-failed');
await mkdir(output,{recursive:true});
let report,directory;
if(retry){
  report=JSON.parse(await readFile(path.join(output,'fresh-import-report.json'),'utf8'));
  assert.equal(report.version,version);assert.equal(report.workerSha256,workerSha256,'A new worker needs a fresh run');
  directory=report.library;
}else{
  directory=await mkdtemp(path.join(process.env.GUITAR_VALIDATION_LIBRARY_ROOT||output,'.playback-validation-'));
  let reusedOcr = true;
  try { await cp(path.join(output,'final-cache/.ocr'),path.join(directory,'.ocr'),{recursive:true}); }
  catch(error) { if (error.code !== 'ENOENT') throw error; reusedOcr = false; }
  report={version,library:directory,workerSha256,
    scope:'Fresh source imports with packaged Library and frozen worker. No recognized score cache reused.',reusedOcr,files:[]};
}
await writeFile(path.join(output,'current-run.json'),JSON.stringify({library:directory}));
process.env.GUITAR_PYTHON = 'Z:\\missing-python\\python.exe';
const library = new Library(appRoot, directory), folder = 'D:\\yingyong\\吉他';
const names = (await readdir(folder)).filter(n => n.endsWith('.pdf')).sort();
const queue=names.map((name,index)=>({name,index})).filter(({name})=>!retry||!report.files.some(f=>f.name===name&&f.pass));
const concurrency=Number(process.env.GUITAR_CORPUS_WORKERS|| (retry?'1':'3'));
assert.ok(Number.isInteger(concurrency)&&concurrency>=1&&concurrency<=3);
if(retry)report.retryConcurrency=concurrency;else report.concurrency=concurrency;
let cursor = 0;
const workers = Array.from({ length: concurrency }, async () => {
  while (cursor < queue.length) {
    const {index,name}=queue[cursor++], source = path.join(folder, name);
    const record = { index, name, sha256: await hash(source) };
    const previous=report.files.find(f=>f.name===name);
    if(previous?.failure)record.previousFailures=[...(previous.previousFailures||[]),previous.failure];
    report.files=report.files.filter(f=>f.name!==name);
    report.files.push(record);
    console.log(`RECOGNIZE ${index + 1}/${names.length} ${name}`);
    try {
      const opened = await library.importPdf(source), document = opened.document;
      assert.equal(document.recognizer, 'tab-omr-1.21');
      assert.equal(document.id, record.sha256);
      assert.equal(await hash(source), record.sha256);
      assert.deepEqual(JSON.parse(await readFile(path.join(directory, `${document.id}.json`), 'utf8')), document);
      const { storageRevision, ...recognition } = document;
      assert.equal(storageRevision, 1);
      assert.deepEqual(JSON.parse(await readFile(path.join(directory, `${document.id}.recognition.json`), 'utf8')), recognition);
      Object.assign(record, { pages: document.pages.length, measures: document.measures.length, sourceUnchanged: true, pass: true });
    } catch (error) { record.failure = error.stack; record.pass = false; }
    await writeFile(path.join(output, 'fresh-import-report.json'), JSON.stringify(report, null, 2));
    console.log(`RECOGNIZED ${index + 1} pass=${record.pass}`);
  }
});
await Promise.all(workers);
report.files.sort((a, b) => a.index - b.index);
await writeFile(path.join(output, 'fresh-import-report.json'), JSON.stringify(report, null, 2));
assert.ok(names.length > 0);
assert.equal(report.files.length, names.length);
assert.ok(report.files.every(f => f.pass));
assert.ok((await Promise.all(report.files.map(async f=>await hash(path.join(folder,f.name))===f.sha256))).every(Boolean));
console.log(`All ${report.files.length} fresh imports passed; GUI library: ${directory}`);
