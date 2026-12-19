const { spawn } = require('node:child_process');
const fs = require('node:fs/promises');
const path = require('node:path');
const crypto = require('node:crypto');
const { JsonStore, storageRevision } = require('./json-store.cjs');

class Library {
  constructor(root, dataDir) {
    this.root = root;
    this.dataDir = dataDir;
    this.jobs = new Map();
    this.writes = new Map();
    this.children = new Set();
    this.cancelVersion = 0;
    this.onProgress = () => {};
    this.storage = new JsonStore();
  }

  async init() {
    await fs.mkdir(this.dataDir, { recursive: true });
  }

  async list() {
    await this.init();
    const entries = await fs.readdir(this.dataDir);
    const records = [];
    for (const entry of entries.filter(n => /^[a-f0-9]{64}\.json$/.test(n))) {
      try {
        const record = await this.storage.read(path.join(this.dataDir, entry));
        records.push({ id: record.id, name: record.name, fileName: record.fileName, pages: record.pages.length, ready: record.measures.filter(m => !m.unresolved?.length && (m.status === 'ready' || m.confirmed)).length, total: record.measures.length });
      } catch { /* A damaged cache must not prevent importing another score. */ }
    }
    return records.sort((a, b) => a.name.localeCompare(b.name, 'zh-CN'));
  }

  file(id, extension) {
    if (!/^[a-f0-9]{64}$/.test(id)) throw new Error('无效的乐谱编号');
    return path.join(this.dataDir, `${id}.${extension}`);
  }

  async open(id) {
    const [stored, pdf] = await Promise.all([this.storage.read(this.file(id, 'json')), fs.readFile(this.file(id, 'pdf'))]);
    let document = { ...stored, storageRevision: storageRevision(stored) };
    const previous = /^tab-omr-1\.(\d+)(?:-preserved)?$/.exec(document.recognizer);
    if (previous && Number(previous[1]) < 21) {
      let snapshot;
      try { snapshot = JSON.parse(await fs.readFile(this.file(id, 'recognition.json'), 'utf8')); } catch { }
      if (snapshot && JSON.stringify(snapshot.measures) === JSON.stringify(document.measures) && !document.jumps?.length && !document.history?.entries?.length) {
        const updated = await this.recognize(this.file(id, 'pdf'));
        const keepSettings = document.settingsConfirmed || ['bpm', 'capo', 'tuning'].some(field =>
          document.settingsEvidence?.[field]?.checked || JSON.stringify(document[field]) !== JSON.stringify(snapshot[field]));
        document = { ...document, recognizer: updated.recognizer, pages: updated.pages, measures: updated.measures };
        for (const field of ['bpm', 'capo', 'tuning', 'letRing', 'settingsIssues', 'settingsEvidence', 'settingsConfirmed', 'navigationNotice']) {
          if (keepSettings && field !== 'navigationNotice') continue;
          if (JSON.stringify(document[field]) === JSON.stringify(snapshot[field])) document[field] = updated[field];
        }
      } else {
        // Changed layouts and confirmed notes remain intact. Older automatic
        // results are not silently treated as checked by the new recognizer.
        document.measures.forEach(m => { if (!m.confirmed && m.status === 'ready') { m.status = 'review'; m.issues = [...m.issues, '旧版识谱结果，请对照确认或重新识别']; } });
        document.recognizer = 'tab-omr-1.21-preserved';
      }
      await this.save(document);
    }
    // Upgrade only legacy image scores with zero measures: there are no note
    // corrections to replace. Existing tuning/BPM and the first snapshot stay.
    if (document.recognizer === 'vector-tab-0.1' && !document.measures.length && document.pages.some(p => p.kind === 'image')) {
      const located = await this.recognize(this.file(id, 'pdf'));
      document = { ...document, recognizer: located.recognizer, pages: located.pages, measures: located.measures };
      await this.save(document);
    }
    return { document, pdf: new Uint8Array(pdf) };
  }

  async save(document) {
    const filename = this.file(document.id, 'json');
    if (!Array.isArray(document.measures) || !Array.isArray(document.pages)) throw new Error('乐谱数据格式错误');
    const expectedRevision = storageRevision(document);
    const snapshot = JSON.stringify(document);
    const previous = this.writes.get(document.id) || Promise.resolve();
    const write = previous.catch(() => {}).then(async () => {
      await fs.access(this.file(document.id, 'pdf'));
      const revision = await this.storage.compareAndSwap(filename, snapshot, expectedRevision);
      // IPC callers receive their token in the result; internal imports and
      // migrations also keep the exact object that will be returned in sync.
      if ((document.storageRevision ?? 0) === expectedRevision) document.storageRevision = revision;
      return { ok: true, storageRevision: revision };
    });
    this.writes.set(document.id, write);
    try { return await write; } finally { if (this.writes.get(document.id) === write) this.writes.delete(document.id); }
  }

  async importPdf(source) {
    await this.init();
    if (path.extname(source).toLowerCase() !== '.pdf') throw new Error('请选择 PDF 乐谱');
    const info = await fs.stat(source);
    if (info.size > 100 * 1024 * 1024) throw new Error('目前支持 100 MB 以内的 PDF');
    const data = await fs.readFile(source);
    const id = crypto.createHash('sha256').update(data).digest('hex');
    // Only a genuinely absent record is a new import. Parse/read/migration
    // errors must never cause existing user corrections to be overwritten.
    const exists = await fs.access(this.file(id, 'json')).then(() => true, error => { if (error.code === 'ENOENT') return false; throw error; });
    const backupExists = await fs.access(this.file(id, 'json.bak')).then(() => true, error => { if (error.code === 'ENOENT') return false; throw error; });
    if (exists || backupExists) return this.open(id);
    if (this.jobs.has(id)) return this.jobs.get(id);
    const cached = [];
    for (const extension of ['pdf', 'recognition.json']) {
      const present = await fs.access(this.file(id, extension)).then(() => true, error => { if (error.code === 'ENOENT') return false; throw error; });
      cached.push(present);
    }
    if (cached.every(Boolean)) {
      const recovery = (async () => {
        const pdf = await fs.readFile(this.file(id, 'pdf'));
        const document = JSON.parse(await fs.readFile(this.file(id, 'recognition.json'), 'utf8'));
        if (crypto.createHash('sha256').update(pdf).digest('hex') !== id || document.id !== id
            || !Array.isArray(document.pages) || !Array.isArray(document.measures) || typeof document.name !== 'string') {
          throw new Error('此乐谱的本地缓存不完整，已保留现有文件；请检查应用数据目录');
        }
        document.storageRevision = 0;
        await this.save(document);
        return this.open(id);
      })().finally(() => this.jobs.delete(id));
      this.jobs.set(id, recovery);
      return recovery;
    }
    if (cached.some(Boolean)) throw new Error('此乐谱的本地缓存不完整，已保留现有文件；请检查应用数据目录');
    const job = this.recognize(source).then(async document => {
      await fs.writeFile(this.file(id, 'pdf'), data);
      document.id = id;
      await fs.writeFile(this.file(id, 'recognition.json'), JSON.stringify(document), 'utf8');
      await this.save(document);
      return { document, pdf: new Uint8Array(data) };
    }).finally(() => this.jobs.delete(id));
    this.jobs.set(id, job);
    return job;
  }

  cancel() { this.cancelVersion++; for (const child of this.children) { child.cancelled = true; child.kill(); } }

  async rerecognize(document, ids, mode = 'optical') {
    const version = this.cancelVersion;
    const source = this.file(document.id, 'pdf');
    await fs.access(source);
    if (!Array.isArray(ids) || ids.some(id => typeof id !== 'string') || !['optical', 'neural'].includes(mode)) throw new Error('无效的识谱请求');
    const settings = await this.runtimeSettings();
    if (mode === 'neural') await fs.access(path.join(settings.modelDir, 'best.pt')).catch(() => { throw new Error('本地识谱模型未安装，请先运行 npm run setup:model'); });
    if (version !== this.cancelVersion) throw new Error('已取消识谱，原有校正保留');
    return this.run('omr.py', [source, '--mode', mode, '--model-dir', settings.modelDir], { document, ids }, mode === 'neural');
  }

  async runtimeSettings() {
    let settings = {};
    try { settings = JSON.parse(await fs.readFile(path.join(this.root, 'runtime.json'), 'utf8')); } catch { }
    return { python: process.env.GUITAR_PYTHON || settings.python || 'python', modelDir: process.env.GUITAR_MODEL_DIR || settings.modelDir || path.join(this.root, '.cache/models/guitar-tab-omr'), pythonPath: settings.pythonPath || path.join(this.root, '.cache/python') };
  }

  recognize(source) { return this.run('recognizer.py', [source]); }

  async run(script, args, input, neural = false) {
    const version = this.cancelVersion;
    const settings = await this.runtimeSettings();
    if (version !== this.cancelVersion) throw new Error('已取消识谱，原有校正保留');
    return new Promise((resolve, reject) => {
      const executable = path.join(this.root, 'backend', 'recognizer', 'recognizer.exe');
      const bundled = !neural && require('node:fs').existsSync(executable);
      const child = spawn(bundled ? executable : settings.python, bundled ? [script, ...args] : [path.join(this.root, 'backend', script), ...args], {
        cwd: this.root, windowsHide: true, shell: false,
        env: { ...process.env, PYTHONIOENCODING: 'utf-8', PYTHONDONTWRITEBYTECODE: '1', PYTHONPATH: settings.pythonPath, GUITAR_CACHE_DIR: path.join(this.dataDir, '.ocr') },
      });
      this.children.add(child);
      child.stdin.on('error', () => {});
      if (input) child.stdin.end(JSON.stringify(input)); else child.stdin.end();
      let out = '', err = '';
      const timer = setTimeout(() => { child.kill(); reject(new Error('识谱超时，请缩小选区后重试')); }, neural ? 600000 : 180000);
      let buffer = '', result;
      child.stdout.on('data', chunk => {
        out += chunk; buffer += chunk;
        const lines = buffer.split('\n'); buffer = lines.pop();
        for (const line of lines) {
          try { const item = JSON.parse(line); if (item.progress) this.onProgress(item); else if ('ok' in item) result = item; } catch { }
        }
      });
      child.stderr.on('data', chunk => { err += chunk; });
      child.on('error', error => { clearTimeout(timer); reject(new Error(`无法启动识谱程序：${error.message}。请安装 Python 和 requirements.txt 中的依赖。`)); });
      child.on('close', code => {
        clearTimeout(timer);
        this.children.delete(child);
        try {
          if (child.cancelled) throw new Error('已取消识谱，原有校正保留');
          const parsed = result || JSON.parse(out);
          if (!parsed.ok) throw new Error(parsed.error);
          resolve(parsed.document);
        } catch (error) {
          reject(new Error(child.cancelled ? '已取消识谱，原有校正保留' : code && err.includes('ModuleNotFoundError') ? '缺少 PDF 识别依赖，请运行 python -m pip install -r requirements.txt' : `识谱失败：${error.message}`));
        }
      });
    });
  }
}

module.exports = { Library };
