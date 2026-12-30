import { afterEach, expect, test, vi } from 'vitest';
import { LiveDocument } from './macLive';
import type { Tab } from './macDrafts';

const post = vi.hoisted(()=>vi.fn());
vi.mock('./api',()=>({apiPost:post}));
afterEach(()=>{post.mockReset();vi.useRealTimers();});

async function sheet() {
  vi.useFakeTimers();
  post.mockResolvedValue({data:{document:'a'.repeat(32),result:'ok'}});
  const doc = new LiveDocument({kind:'sheets',text:'',format:'plain',page:0} as Tab,false);
  await vi.advanceTimersByTimeAsync(0);
  return doc;
}

test('a saturated command queue preserves an unapplied cell',async()=>{
  const doc = await sheet();
  doc.busy=true;
  for (let i=0;i<99;i++) doc.send('view');
  doc.setCell('भारत');
  doc.send('sheet','',1);
  expect(doc.cell).toBe('भारत');
  expect(doc.queue).toHaveLength(99);
});

test('failed cell update keeps the text and stops the sheet switch',async()=>{
  const doc = await sheet();
  post.mockRejectedValueOnce(new Error('offline'));
  doc.setCell('Budget');
  doc.send('sheet','',1);
  await vi.advanceTimersByTimeAsync(0);
  expect(doc.cell).toBe('Budget');
  expect(post).toHaveBeenCalledTimes(2);
});

test('checkpoints separated by edits stay ordered',async()=>{
  const doc = await sheet();
  doc.busy=true;
  doc.send('checkpoint');
  doc.send('text','A');
  doc.send('checkpoint');
  doc.send('checkpoint');
  expect(doc.queue.map(item=>item.operation)).toEqual(['checkpoint','text','checkpoint']);
});
