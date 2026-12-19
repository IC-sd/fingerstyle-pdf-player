const fs = require('node:fs/promises');
const crypto = require('node:crypto');
const path = require('node:path');

// All Library / JsonStore objects in this process share the same CAS queue.
// The Electron single-instance lock keeps the application in one writer process.
const revisionWrites = new Map();

function storageRevision(document) {
  const value = document.storageRevision ?? 0;
  if (!Number.isSafeInteger(value) || value < 0) throw new Error('乐谱存储修订号无效');
  return value;
}

// Some Windows profile directories reject rename with EXDEV even within one
// directory. Keep a verified previous record before copying over the primary.
class JsonStore {
  constructor(io = fs) { this.io = io; }

  async optional(file) {
    try { return await this.io.readFile(file, 'utf8'); }
    catch (error) { if (error.code === 'ENOENT') return undefined; throw error; }
  }

  valid(raw) {
    if (raw === undefined) return false;
    try { JSON.parse(raw); return true; } catch { return false; }
  }

  async preserve(file, raw) {
    await this.io.writeFile(`${file}.corrupt-${crypto.randomUUID()}`, raw, { encoding: 'utf8', flag: 'wx', flush: true });
  }

  async copyChecked(source, target, expected) {
    await this.io.copyFile(source, target);
    if (await this.io.readFile(target, 'utf8') !== expected) throw new Error('乐谱缓存写入校验失败');
    const handle = await this.io.open(target, 'r+');
    try { await handle.sync(); } finally { await handle.close(); }
  }

  async read(file) {
    const raw = await this.optional(file);
    if (this.valid(raw)) return JSON.parse(raw);
    const backup = await this.optional(`${file}.bak`);
    if (this.valid(backup)) {
      if (raw !== undefined) await this.preserve(file, raw);
      await this.copyChecked(`${file}.bak`, file, backup);
      return JSON.parse(backup);
    }
    // Preserve the original parse / missing-file error when no valid recovery
    // exists. In particular, never substitute the first recognition for edits.
    return JSON.parse(raw === undefined ? await this.io.readFile(file, 'utf8') : raw);
  }

  async compareAndSwap(file, snapshot, expectedRevision) {
    storageRevision({ storageRevision: expectedRevision });
    const document = JSON.parse(snapshot);
    const resolved = path.resolve(file);
    const key = process.platform === 'win32' ? resolved.toLowerCase() : resolved;
    const previous = revisionWrites.get(key) || Promise.resolve();
    const write = previous.catch(() => {}).then(async () => {
      const primary = await this.optional(file);
      const backup = primary === undefined ? await this.optional(`${file}.bak`) : undefined;
      // A malformed record or backup is an error, never an empty new score.
      const current = primary === undefined && backup === undefined ? 0 : storageRevision(await this.read(file));
      if (current !== expectedRevision) {
        throw Object.assign(new Error('乐谱已被其他窗口或保存任务修改，未覆盖现有校正；请重新打开乐谱后再编辑。'), { code: 'STORAGE_CONFLICT', currentRevision: current });
      }
      if (current === Number.MAX_SAFE_INTEGER) throw new Error('乐谱存储修订号已达上限');
      const revision = current + 1;
      await this.write(file, JSON.stringify({ ...document, storageRevision: revision }));
      return revision;
    });
    revisionWrites.set(key, write);
    try { return await write; } finally { if (revisionWrites.get(key) === write) revisionWrites.delete(key); }
  }

  async write(file, snapshot) {
    JSON.parse(snapshot);
    const temp = `${file}.${crypto.randomUUID()}.tmp`;
    let retainTemp = false;
    try {
      await this.io.writeFile(temp, snapshot, { encoding: 'utf8', flag: 'wx', flush: true });
      try { await this.io.rename(temp, file); }
      catch (error) {
        if (error.code !== 'EXDEV') throw error;
        const backupFile = `${file}.bak`;
        const previous = await this.optional(file);
        if (this.valid(previous)) {
          await this.copyChecked(file, backupFile, previous);
        } else {
          if (previous !== undefined) await this.preserve(file, previous);
          if (!this.valid(await this.optional(backupFile))) await this.copyChecked(temp, backupFile, snapshot);
        }
        // The backup is complete and flushed before the primary is touched.
        try { await this.copyChecked(temp, file, snapshot); }
        catch (copyError) {
          retainTemp = true;
          const backup = await this.io.readFile(backupFile, 'utf8');
          await this.copyChecked(backupFile, file, backup).catch(() => {});
          throw new Error('乐谱保存未完成，已保留校正备份，请重试。', { cause: copyError });
        }
      }
      return true;
    } finally {
      if (!retainTemp) await this.io.unlink(temp).catch(() => {});
    }
  }
}

module.exports = { JsonStore, storageRevision };
