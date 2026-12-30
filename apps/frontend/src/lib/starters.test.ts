import {expect, test} from 'vitest';
import {STARTERS} from './starters';
import {draftAggregate,displayCell} from './macSheet';

test('every sheet starter uses supported earlier-row formulas and decks have multiple named slides',()=>{
  expect(new Set(STARTERS.map(s=>s.name)).size).toBe(STARTERS.length);
  for(const item of STARTERS) {
    if(item.kind==='slides') {
      const pages=item.text.split('\f');
      expect(pages.length).toBeGreaterThan(2);
      expect(pages.every(page=>page.split('\n')[0])).toBe(true);
    } else {
      const rows=item.text.split('\n').map(line=>line.split('\t'));
      rows.forEach((row,r)=>row.forEach((value,c)=>{
        if(value.startsWith('=')){
          expect(draftAggregate(value,r,c)).toBeTruthy();
          expect(displayCell(rows,r,c,new Map())).toBe('0');
        }
      }));
    }
  }
});
