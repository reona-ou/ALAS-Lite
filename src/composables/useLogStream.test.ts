import fs from 'node:fs';
import path from 'node:path';
import { describe, expect, it } from 'vitest';
import { applyRingBuffer } from './useLogStream';
import type { LogEntry } from '../types/alas';
import { resolveField } from '../utils/schemaHelpers';

function makeLogs(start: number, count: number): LogEntry[] {
  return Array.from({ length: count }, (_, idx) => ({
    id: start + idx,
    ts: '2026-12-01 20:00:00.000',
    level: 'INFO',
    msg: `Line ${start + idx}`,
  }));
}

describe('useLogStream ring buffer & ALAS schema integration', () => {
  it('caps ring buffer at maxLines and drops oldest entries', () => {
    const initial = makeLogs(1, 4500);
    const batch = makeLogs(4501, 1000);
    const result = applyRingBuffer(initial, batch, 5000);
    expect(result.length).toBe(5000);
    expect(result[0].id).toBe(501);
    expect(result[result.length - 1].id).toBe(5500);
  });

  it('handles incoming burst larger than maxLines', () => {
    const initial = makeLogs(1, 100);
    const huge = makeLogs(101, 6000);
    const result = applyRingBuffer(initial, huge, 5000);
    expect(result.length).toBe(5000);
    expect(result[0].id).toBe(1101);
    expect(result[4999].id).toBe(6100);
  });

  it('parses real ALAS menu.json, args.json, and zh-CN.json without errors', () => {
    const root = process.cwd();
    const menuPath = path.join(root, 'ref/AzurLaneAutoScript/module/config/argument/menu.json');
    const argsPath = path.join(root, 'ref/AzurLaneAutoScript/module/config/argument/args.json');
    const i18nPath = path.join(root, 'ref/AzurLaneAutoScript/module/config/i18n/zh-CN.json');

    const menu = JSON.parse(fs.readFileSync(menuPath, 'utf8'));
    const args = JSON.parse(fs.readFileSync(argsPath, 'utf8'));
    const i18n = JSON.parse(fs.readFileSync(i18nPath, 'utf8'));

    let resolvedCount = 0;
    for (const group of Object.values<any>(menu)) {
      for (const task of group.tasks) {
        const taskArgs = args[task];
        expect(taskArgs).toBeDefined();
        for (const [grpName, grpArgs] of Object.entries<any>(taskArgs)) {
          for (const [argName, argSchema] of Object.entries<any>(grpArgs)) {
            const field = resolveField(task, grpName, argName, argSchema, i18n, 'cn');
            if (field) resolvedCount++;
          }
        }
      }
    }
    expect(resolvedCount).toBeGreaterThan(200);
  });
});
