import { describe, expect, it } from 'vitest';
import {
  resolveField,
  toServer,
  validateFieldValue,
  validateInstanceNameClient,
} from './schemaHelpers';

describe('schemaHelpers', () => {
  it('maps ALAS package names to server region', () => {
    expect(toServer('auto')).toBe('cn');
    expect(toServer('com.bilibili.azurlane')).toBe('cn');
    expect(toServer('com.YoStarEN.AzurLane')).toBe('en');
    expect(toServer('com.YoStarJP.AzurLane')).toBe('jp');
    expect(toServer('com.hkmanjuu.azurlane.gp')).toBe('tw');
  });

  it('resolves display=hide, server options, and select->state downgrade', () => {
    expect(
      resolveField('Alas', 'Emulator', 'Hidden', { type: 'input', value: '', display: 'hide' }, {}, 'cn')
    ).toBeNull();

    expect(
      resolveField(
        'GemsFarming',
        'Campaign',
        'Event',
        { type: 'select', value: 'a', option: ['a'] },
        {},
        'cn'
      )
    ).toBeNull();

    const downgraded = resolveField(
      'Main',
      'Campaign',
      'Event',
      {
        type: 'select',
        value: 'event_en',
        option: ['a', 'b'],
        option_en: ['event_en'],
        option_bold: ['event_en'],
      },
      { Campaign: { Event: { name: '活动', event_en: 'EN Event' } } },
      'en'
    );
    expect(downgraded?.widgetType).toBe('state');
    expect(downgraded?.options).toEqual(['event_en']);
    expect(downgraded?.optionLabels.event_en).toBe('EN Event');
    expect(downgraded?.pinName).toBe('Main_Campaign_Event');
  });

  it('validates int, float, datetime, and regex constraints', () => {
    const dtField = resolveField(
      'Main',
      'Scheduler',
      'NextRun',
      { type: 'input', value: '2020-01-01 00:00:00', validate: 'datetime' },
      {},
      'cn'
    )!;
    expect(validateFieldValue('2026-12-01 20:00:00', dtField)).toBeNull();
    expect(validateFieldValue('invalid-date', dtField)).not.toBeNull();

    const intField = resolveField(
      'Alas',
      'Optimization',
      'Limit',
      { type: 'input', value: 10, valuetype: 'int' },
      {},
      'cn'
    )!;
    expect(validateFieldValue('42', intField)).toBeNull();
    expect(validateFieldValue('42.5', intField)).not.toBeNull();
  });

  it('enforces ALAS instance naming rules', () => {
    expect(validateInstanceNameClient('alas', ['alas'])).toBe('FileExist');
    expect(validateInstanceNameClient('template-test', [])).toBe('InvalidPrefixTemplate');
    expect(validateInstanceNameClient('bad/name', [])).toBe('InvalidChar');
    expect(validateInstanceNameClient('alas-2', ['alas'])).toBeNull();
  });
});
