import { afterEach, expect, test, vi } from 'vitest';
import { leaveLive, LiveDocument, openLive, openTemplate, useLive, whenFree } from './macLive';
import { renderHook } from '@testing-library/react';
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

const values=(value:Record<string,unknown>)=>({data:{document:'a'.repeat(32),result:'ok',...value}});
async function deck(template?:string) {
  vi.useFakeTimers();
  post.mockResolvedValue(values({}));
  const doc = new LiveDocument({kind:'slides',text:'draft',format:'plain',page:0} as Tab,false,undefined,undefined,undefined,template);
  await vi.advanceTimersByTimeAsync(0);
  return doc;
}
const bodies=()=>post.mock.calls.map(([,,options])=>(options as {body:Record<string,unknown>}).body);

test('a template is opened by its name, without the text of the draft',async()=>{
  const doc=await deck('project-report');
  expect(bodies()[0]).toMatchObject({operation:'start',template:'project-report',text:''});
  expect(doc.dirty).toBe(false);
  expect(doc.emptySlide).toBe(false);
});

test('a typed name is proposed for the next file, and never carries a folder',async()=>{
  const doc=await deck();
  doc.rename('  ../Reports/Q1:plan.pptx ');
  expect(doc.name).not.toMatch(/[/\\:]/);
  doc.send('save');
  await vi.advanceTimersByTimeAsync(0);
  expect(bodies().at(-1)).toMatchObject({operation:'save',text:doc.name.replace('.pptx','')});
  post.mockResolvedValue(values({name:'Plan.pptx',recent:4}));
  doc.send('save');
  await vi.advanceTimersByTimeAsync(0);
  expect([doc.name,doc.savedAs]).toEqual(['Plan.pptx',4]);
});

test('viewing sends no change, but still moves, copies and saves',async()=>{
  const doc=await deck();
  doc.setMode('view');
  post.mockClear();
  for (const operation of ['bold','text','drag','paste','delete','ink','transition','merge']) doc.send(operation,'x');
  doc.send('key','Backspace');
  await vi.advanceTimersByTimeAsync(0);
  expect(post).not.toHaveBeenCalled();
  expect(doc.status).toContain('viewing');
  for (const operation of ['copy','part','find','save']) doc.send(operation);
  doc.send('key','ArrowDown');
  await vi.advanceTimersByTimeAsync(0);
  expect(bodies().map(body=>body.operation)).toEqual(['copy','part','find','save','key']);
});

test('what the slides contain is asked again after the slides change',async()=>{
  const doc=await deck();
  post.mockResolvedValue(values({effects:[{transition:1,animations:0}]}));
  doc.send('effects');
  await vi.advanceTimersByTimeAsync(0);
  expect(doc.effects).toEqual([{transition:1,animations:0}]);
  expect(doc.dirty).toBe(false);
  post.mockResolvedValue(values({rebuilt:true}));
  doc.send('transition','',2,0);
  await vi.advanceTimersByTimeAsync(0);
  expect(doc.effects).toBeUndefined();
  expect(doc.dirty).toBe(true);
  expect(doc.status).toContain('Undo starts again');
});

test('a high-density screen gets a picture with twice the pixels, an ordinary one does not',async()=>{
  vi.useFakeTimers();
  post.mockResolvedValue(values({geometry:Array(15).fill(1),png:'BBBB',selection:{}}));
  expect(openTemplate({kind:'slides',text:'',format:'plain',page:0} as Tab,'project-report','Project report')).toBe(true);
  // One document for each editor: a second template never replaces it.
  expect(openTemplate({kind:'slides',text:'',format:'plain',page:0} as Tab,'sales-presentation','Sales')).toBe(false);
  const {result}=renderHook(()=>useLive('slides'));
  const doc=result.current.doc;
  for (const [density,operation] of [[2,'sharp'],[1,'selection']] as const) {
    vi.stubGlobal('devicePixelRatio',density);
    doc?.send('view');
    await vi.advanceTimersByTimeAsync(700);
    expect(bodies().at(-1)?.operation).toBe(operation);
  }
  vi.unstubAllGlobals();
});

test('Save writes to the known file, and asks for a place when there is none',async()=>{
  const doc=await deck();
  post.mockResolvedValue(values({name:'Talk.pptx',recent:7}));
  doc.save();
  await vi.advanceTimersByTimeAsync(0);
  expect(bodies().at(-1)).toMatchObject({operation:'save'});
  doc.save();
  await vi.advanceTimersByTimeAsync(0);
  expect(bodies().at(-1)).toMatchObject({operation:'savesame'});
  post.mockResolvedValue({data:{result:'changed_outside'}});
  doc.save();
  await vi.advanceTimersByTimeAsync(0);
  expect(doc.status).toMatch(/changed, moved or deleted/);
  doc.save();
  expect(doc.hasFile).toBe(false);
});

test('a renamed document renames its file, and a refused name leaves it alone',async()=>{
  const doc=await deck();
  doc.hasFile=true;
  doc.name='Talk.pptx';
  post.mockResolvedValue({data:{result:'name_taken'}});
  doc.rename('Other');
  await vi.advanceTimersByTimeAsync(0);
  expect(bodies().at(-1)).toMatchObject({operation:'renamefile',text:'Other'});
  expect(doc.name).toBe('Talk.pptx');
  post.mockResolvedValue(values({name:'Other.pptx'}));
  doc.dirty=true;
  doc.rename('Other');
  await vi.advanceTimersByTimeAsync(0);
  expect([doc.name,doc.dirty]).toEqual(['Other.pptx',true]);
});

test('a cell that begins with an equals sign is sent as a formula, and kept when it is refused',async()=>{
  const doc=await sheet();
  post.mockResolvedValue({data:{result:'refused'}});
  doc.setCell('=SUMM(A1)');
  doc.send('key','Enter');
  await vi.advanceTimersByTimeAsync(0);
  expect(bodies().at(-1)).toMatchObject({operation:'formula',text:'=SUMM(A1)'});
  expect(doc.cell).toBe('=SUMM(A1)');
  expect(doc.status).toMatch(/formula was not accepted/);
});

test('a question resolves to its answer, or to nothing when it is refused or dropped',async()=>{
  const doc=await deck();
  post.mockResolvedValue(values({headings:['A']}));
  const first=doc.ask('headings');
  await vi.advanceTimersByTimeAsync(0);
  expect((await first)?.headings).toEqual(['A']);
  expect(doc.dirty).toBe(false);
  post.mockResolvedValue({data:{result:'refused'}});
  const all=[doc.ask('headings'),doc.ask('object')];
  await vi.advanceTimersByTimeAsync(0);
  expect(await Promise.all(all)).toEqual([undefined,undefined]);
});

test('a second view never replaces the main picture',async()=>{
  const doc=await sheet();
  doc.png='main';
  post.mockResolvedValue(values({png:'other',geometry:Array(15).fill(1)}));
  const reply=doc.ask('peek','',2,0);
  await vi.advanceTimersByTimeAsync(0);
  expect([(await reply)?.png,doc.png,doc.dirty]).toEqual(['other','main',false]);
});

test('a long paste reaches Writer in parts, whole and in order, and Sheets says that it is too long',async()=>{
  vi.useFakeTimers();
  post.mockResolvedValue({data:{document:'a'.repeat(32),result:'ok'}});
  const doc = new LiveDocument({kind:'writer',text:'',format:'plain',page:0} as Tab,false);
  await vi.advanceTimersByTimeAsync(0);
  post.mockClear();
  const text = 'x'.repeat(7999)+'😀'+'भारत '.repeat(3000);
  doc.send('text',text);
  await vi.advanceTimersByTimeAsync(0);
  const parts = post.mock.calls.map(call=>call[2].body).filter(body=>body.operation==='text').map(body=>body.text as string);
  expect(parts.length).toBeGreaterThan(2);
  expect(parts.some(part=>/^[\uDC00-\uDFFF]/.test(part))).toBe(false);
  expect(parts.join('')).toBe(text);
  expect(parts.every(part=>part.length<=8192)).toBe(true);
  const grid = await sheet();
  grid.send('text',text);
  expect(grid.status).toContain('8,000 characters');
});

test('a file waits for the document that is being closed, and is refused while one stays open',async()=>{
  vi.useFakeTimers();
  const tab={kind:'writer',text:'',format:'plain',page:0} as Tab;
  const opened=()=>renderHook(()=>useLive('writer')).result.current.doc;
  const start=vi.fn();
  post.mockResolvedValue({data:{document:'b'.repeat(32),result:'ok'}});
  expect(whenFree('writer',()=>openLive(tab))).toBe(true);
  await vi.advanceTimersByTimeAsync(0);
  expect(whenFree('writer',start)).toBe(false);

  // The service cannot close it: nothing else is opened, and the editor is shown.
  const doc=opened() as LiveDocument;
  post.mockRejectedValueOnce(new Error('offline'));
  leaveLive(doc);
  expect(whenFree('writer',start)).toBe(true);
  await vi.advanceTimersByTimeAsync(0);
  expect(opened()).toBe(doc);
  expect(start).not.toHaveBeenCalled();
  expect(window.location.hash).toBe('#/writer');

  let answer=(value:unknown)=>{void value;};
  post.mockReturnValueOnce(new Promise(resolve=>{answer=resolve;}));
  leaveLive(doc);
  expect(whenFree('writer',start)).toBe(true);
  expect(start).not.toHaveBeenCalled();
  answer({data:{result:'closed'}});
  await vi.advanceTimersByTimeAsync(0);
  expect(start).toHaveBeenCalledTimes(1);
  expect(opened()).toBeUndefined();
});

test('the last read after a command fetches the picture again, so early typing is not left blank',async()=>{
  vi.useFakeTimers();
  vi.stubGlobal('devicePixelRatio',1);
  post.mockResolvedValue(values({geometry:Array(15).fill(1),png:'EARLY',selection:{}}));
  expect(openTemplate({kind:'writer',text:'',format:'plain',page:0} as Tab,'project-report','Report')).toBe(true);
  const {result}=renderHook(()=>useLive('writer'));
  const doc=result.current.doc as LiveDocument;
  await vi.advanceTimersByTimeAsync(0);
  doc.send('text','Hello');
  await vi.advanceTimersByTimeAsync(0);
  expect(doc.png).toBe('EARLY');
  post.mockResolvedValue(values({geometry:Array(15).fill(1),png:'LATE',selection:{}}));
  await vi.advanceTimersByTimeAsync(4000);
  const ops=bodies().map(b=>b.operation);
  expect(ops.slice(ops.indexOf('text')+1).filter(o=>o!=='checkpoint')).toEqual(['selection','selection','view']);
  expect(doc.png).toBe('LATE');
  vi.unstubAllGlobals();
});

test('a slow first start says why it takes long, and does not overwrite an answer that arrived',async()=>{
  vi.useFakeTimers();
  let release:(v:unknown)=>void=()=>undefined;
  post.mockReturnValue(new Promise(resolve=>{release=resolve;}));
  const doc=new LiveDocument({kind:'sheets',text:'',format:'plain',page:0} as Tab,false);
  await vi.advanceTimersByTimeAsync(9000);
  expect(doc.status).toMatch(/first start after installing/);
  release({data:{result:'ok',document:'a'.repeat(32),geometry:Array(15).fill(1),png:'AAAA',selection:{}}});
  await vi.advanceTimersByTimeAsync(0);
  expect(doc.status).toBe('');
});
