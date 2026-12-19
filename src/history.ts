import type { RevisionChange, ScoreDocument } from './types';

const clone = <T>(value: T): T => JSON.parse(JSON.stringify(value));
function content(document: ScoreDocument) {
  const { history: _history, storageRevision: _storageRevision, ...data } = document;
  return clone(data);
}
function differences(before: any, after: any, path: (string | number)[] = []): RevisionChange[] {
  if (JSON.stringify(before) === JSON.stringify(after)) return [];
  if (before && after && typeof before === 'object' && typeof after === 'object'
      && Array.isArray(before) === Array.isArray(after)
      && (!Array.isArray(before) || before.length === after.length)) {
    return [...new Set([...Object.keys(before), ...Object.keys(after)])].flatMap(key => {
      const part = Array.isArray(before) ? Number(key) : key;
      if (Object.hasOwn(before, key) && Object.hasOwn(after, key)) return differences(before[key], after[key], [...path, part]);
      return [{ path: [...path, part], before: before[key], after: after[key], hadBefore: Object.hasOwn(before, key), hadAfter: Object.hasOwn(after, key) }];
    });
  }
  return [{ path, before, after, hadBefore: true, hadAfter: true }];
}
export function recordRevision(before: ScoreDocument, after: ScoreDocument, label: string): ScoreDocument {
  if (before.id !== after.id) throw new Error('不同乐谱不能共用修订历史');
  const changes = differences(content(before), content(after));
  const history = clone(before.history || { head: null, entries: [] });
  if (changes.length) {
    const revision = { id: crypto.randomUUID(), parent: history.head, time: new Date().toISOString(), label, changes };
    history.entries.push(revision);
    history.head = revision.id;
  }
  return { ...clone(after), history };
}
export function undoTarget(document: ScoreDocument): string | null | undefined {
  return document.history?.entries.find(e => e.id === document.history?.head)?.parent;
}
export function redoTarget(document: ScoreDocument): string | undefined {
  return document.history?.entries.filter(e => e.parent === document.history?.head).at(-1)?.id;
}
export function restoreRevision(document: ScoreDocument, target: string | null): ScoreDocument {
  const result = clone(document), history = result.history;
  if (!history || (target !== null && !history.entries.some(e => e.id === target))) throw new Error('修订版本不存在');
  const byId = new Map(history.entries.map(e => [e.id, e]));
  const chain = (head: string | null) => {
    const ids: (string | null)[] = [], seen = new Set<string>();
    while (head !== null) {
      const entry = byId.get(head);
      if (!entry || seen.has(head)) throw new Error('修订历史不完整');
      seen.add(head); ids.push(head); head = entry.parent;
    }
    ids.push(null); return ids;
  };
  const current = chain(history.head), wanted = chain(target);
  const common = current.find(id => wanted.includes(id))!;
  const apply = (changes: RevisionChange[], forward: boolean) => {
    for (const change of (forward ? changes : [...changes].reverse())) {
      let parent: any = result;
      for (const key of change.path.slice(0, -1)) {
        if (key === '__proto__' || key === 'constructor' || key === 'prototype') throw new Error('无效修订路径');
        parent = parent[key];
      }
      const key = change.path.at(-1)!;
      if (key === '__proto__' || key === 'constructor' || key === 'prototype') throw new Error('无效修订路径');
      const present = forward ? change.hadAfter : change.hadBefore;
      if (present) parent[key] = clone(forward ? change.after : change.before);
      else delete parent[key];
    }
  };
  for (const id of current.slice(0, current.indexOf(common))) apply(byId.get(id!)!.changes, false);
  for (const id of wanted.slice(0, wanted.indexOf(common)).reverse()) apply(byId.get(id!)!.changes, true);
  history.head = target;
  return result;
}
