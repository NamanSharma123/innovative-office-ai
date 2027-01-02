import { act, cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, beforeEach, expect, test, vi } from 'vitest';
import { useDrafts, type Kind } from '../lib/macDrafts';
import { LiveOffice } from './LiveOffice';

const send = vi.fn();
const rename = vi.fn();
const save = vi.fn();
const ask = vi.fn(async ()=>undefined as unknown);
const setSources = vi.fn();
const setMode = vi.fn();
let selection: Record<string,string> = {};
let extra: Record<string,unknown> = {};
const saved = vi.fn(async () => true);
let chosen: Record<string,unknown> = {};
vi.mock('../lib/preferences', () => ({
  usePreferences: () => ({theme:'light',...chosen}), currentPreferences: () => ({theme:'light',...chosen}),
  savePreferences: (...change: unknown[]) => (saved as (...all: unknown[]) => Promise<boolean>)(...change),
}));
vi.mock('../lib/macLive', () => ({
  useLive: (kind: Kind) => {
    const doc = {
      selection:{bold:'true',italic:'false',cell:'Sample',...selection}, rename, save, ask, setSources, sources:[], setMode, mode:'edit', people:'', savedAs:null, sheets:['Sheet1','Budget'],
      id:'test', name:'Untitled', kind, send, busy:false, dirty:false, autosave:true,
      png:'iVBOR', geometry:[13590,9690,0,1,0,9690,0,0,0,0,0,0,0,0,0],
      cell:'', headers:{rows:[],columns:[]}, thumbnails:new Map(), ...extra,
    };
    return {doc,documents:[doc]};
  },
}));

function Editor({kind}:{kind:Kind}) {
  return <LiveOffice tab={useDrafts().current(kind)} draft={()=>{}} />;
}
beforeEach(()=>{ selection={}; extra={}; chosen={}; });
afterEach(()=>{ cleanup(); vi.clearAllMocks(); vi.unstubAllGlobals(); });
const tab=(name:string)=>screen.getByRole('tab',{name});
const button=(name:string)=>screen.getByRole('button',{name});

test('ribbon keyboard navigation and display toggles do not edit the document',()=>{
  render(<Editor kind="writer"/>);
  fireEvent.keyDown(tab('Home'),{key:'ArrowRight'});
  expect(tab('Insert').getAttribute('aria-selected')).toBe('true');
  fireEvent.click(button('Collapse ribbon'));
  expect(screen.queryByRole('tabpanel')).toBeNull();
  fireEvent.click(button('Expand ribbon'));
  expect(send).not.toHaveBeenCalled();
  fireEvent.click(button('Table'));
  fireEvent.click(button('Insert 3 × 3'));
  expect(send).toHaveBeenCalledWith('table','',3,3);
});

test('styles, paper presets and font controls dispatch typed commands',()=>{
  render(<Editor kind="writer"/>);
  fireEvent.click(button('Heading 1'));
  expect(send).toHaveBeenCalledWith('style','Heading 1');
  fireEvent.change(screen.getByLabelText('Font size'),{target:{value:'13'}});
  fireEvent.click(button('Increase font size'));
  expect(send).toHaveBeenLastCalledWith('size','',14);
  fireEvent.click(tab('Layout'));
  fireEvent.click(button('Size'));
  fireEvent.click(button('A4'));
  expect(send).toHaveBeenLastCalledWith('paper','',21000,29700);
});

test('Sheets exposes data actions and refuses formula replacement text',()=>{
  render(<Editor kind="sheets"/>);
  fireEvent.click(tab('Insert'));
  fireEvent.click(button('Chart'));
  expect(screen.getByRole('dialog',{name:'Chart'})).toBeTruthy();
  fireEvent.click(tab('Data'));
  fireEvent.click(button('Find and replace'));
  fireEvent.change(screen.getByLabelText('Find text'),{target:{value:'Item'}});
  fireEvent.change(screen.getByLabelText('Replacement'),{target:{value:'=1+1'}});
  expect(button('Replace all').hasAttribute('disabled')).toBe(true);
});

test('Slides prevents deleting the only slide and moving past the deck',()=>{
  render(<Editor kind="slides"/>);
  for (const name of ['Move up','Move down','Delete slide']) expect(button(name).hasAttribute('disabled')).toBe(true);
  fireEvent.click(tab('Slide Show'));
  fireEvent.click(button('Duplicate'));
  expect(send).toHaveBeenCalledWith('duplicate');
});

test('format buttons reflect engine values',()=>{
  render(<Editor kind="writer"/>);
  expect(button('Bold').getAttribute('aria-pressed')).toBe('true');
  expect(button('Italic').getAttribute('aria-pressed')).toBe('false');
});

test('worksheet tabs show the active value, block duplicate names and accept Hindi names',()=>{
  render(<Editor kind="sheets"/>);
  expect((screen.getByLabelText('Cell entry') as HTMLInputElement).value).toBe('Sample');
  fireEvent.click(button('Budget'));
  expect(send).toHaveBeenCalledWith('sheet','',1);
  fireEvent.click(button('New worksheet'));
  fireEvent.change(screen.getByLabelText('Worksheet name'),{target:{value:'budget'}});
  expect(button('Add sheet').hasAttribute('disabled')).toBe(true);
  fireEvent.change(screen.getByLabelText('Worksheet name'),{target:{value:'बजट'}});
  fireEvent.click(button('Add sheet'));
  expect(send).toHaveBeenCalledWith('addsheet','बजट');
});

test('worksheet arrow navigation moves focus without changing the data',()=>{
  render(<Editor kind="sheets"/>);
  fireEvent.keyDown(button('Sheet1'), {key:'ArrowRight'});
  expect(document.activeElement).toBe(button('Budget'));
  expect(send).not.toHaveBeenCalled();
});

test('keyboard context menu preserves selection until an action is chosen',()=>{
  render(<Editor kind="writer"/>);
  const panel = document.querySelector<HTMLDialogElement>('.lok-context');
  if (!panel) throw new Error('Missing selection dialog');
  panel.showModal = () => panel.setAttribute('open','');
  panel.close = () => panel.removeAttribute('open');
  fireEvent.keyDown(screen.getByLabelText('LibreOffice keyboard input'),{key:'F10',shiftKey:true});
  expect(panel.open).toBe(true);
  expect(send).not.toHaveBeenCalled();
  const first = panel.querySelector('button');
  if (!first) throw new Error('Missing menu action');
  fireEvent.keyDown(first,{key:'ArrowDown'});
  expect(document.activeElement?.textContent).toBe('Copy');
  if (!document.activeElement) throw new Error('Menu focus was lost');
  fireEvent.click(document.activeElement);
  expect(send).toHaveBeenCalledWith('copy');
  expect(panel.open).toBe(false);
});

const choose=(menu:string,item:string)=>{ fireEvent.click(button(menu)); fireEvent.click(button(item)); };

test('Writer has the Office tabs, and its menus send only positions and fixed commands',()=>{
  render(<Editor kind="writer"/>);
  expect(screen.getAllByRole('tab').map(item=>item.textContent)).toEqual(
    ['File','Home','Insert','Draw','Design','Layout','References','Mailings','Review','View','Help']);
  choose('Font colour','Red');
  expect(send).toHaveBeenLastCalledWith('color','',2);
  choose('Text highlight','No highlight');
  expect(send).toHaveBeenLastCalledWith('highlight','',12);
  choose('Change case','UPPERCASE');
  expect(send).toHaveBeenLastCalledWith('upper');
  fireEvent.click(tab('Insert'));
  send.mockClear();
  choose('Page number','Bottom of page');
  expect(send.mock.calls).toEqual([['footer'],['tofooter'],['pagenumber']]);
  fireEvent.click(tab('Review'));
  send.mockClear();
  fireEvent.click(button('New comment'));
  expect(button('Add').hasAttribute('disabled')).toBe(true);
  fireEvent.change(screen.getByLabelText('Comment'),{target:{value:'जाँचें'}});
  fireEvent.click(button('Add'));
  expect(send.mock.calls).toEqual([['comment','जाँचें'],['key','Escape']]);
  fireEvent.click(button('Track changes'));
  expect(send).toHaveBeenLastCalledWith('track','',1);
});

test('a menu closes with Escape or a click elsewhere and sends nothing',()=>{
  render(<Editor kind="writer"/>);
  fireEvent.click(button('Font colour'));
  fireEvent.keyDown(button('Red'),{key:'Escape'});
  expect(screen.queryByRole('button',{name:'Red'})).toBeNull();
  expect(document.activeElement).toBe(button('Font colour'));
  fireEvent.click(button('Font colour'));
  fireEvent.pointerDown(document.body);
  expect(screen.queryByRole('button',{name:'Red'})).toBeNull();
  expect(send).not.toHaveBeenCalled();
});

test('Sheets fills, borders and renames, and refuses an unsafe worksheet name',()=>{
  render(<Editor kind="sheets"/>);
  choose('Fill colour','Yellow');
  expect(send).toHaveBeenLastCalledWith('fill','',7);
  choose('Borders','All borders');
  expect(send).toHaveBeenLastCalledWith('borders','',1);
  send.mockClear();
  fireEvent.click(button('Format'));
  fireEvent.change(screen.getByRole('textbox',{name:'Worksheet name'}),{target:{value:'a/b'}});
  expect(button('Rename').hasAttribute('disabled')).toBe(true);
  fireEvent.change(screen.getByRole('textbox',{name:'Worksheet name'}),{target:{value:'बजट'}});
  fireEvent.click(button('Rename'));
  expect(send.mock.calls).toEqual([['renamesheet','बजट',1]]);
});

test('Slides inserts and formats shapes',()=>{
  selection={context:'Draw'};
  render(<Editor kind="slides"/>);
  fireEvent.click(tab('Shape Format'));
  choose('Shapes','Star');
  expect(send).toHaveBeenLastCalledWith('star');
  choose('Shape fill','Green');
  expect(send).toHaveBeenLastCalledWith('shapefill','',3);
  choose('Align','Centre');
  expect(send).toHaveBeenLastCalledWith('objectcenter');
  fireEvent.click(tab('Design'));
  choose('Slide size','Standard (4:3)');
  expect(send).toHaveBeenLastCalledWith('slidesize','',25400,19050);
});

const input=()=>screen.getByLabelText('LibreOffice keyboard input');

test('the document name is edited in place: Enter keeps it and Escape does not',()=>{
  render(<Editor kind="writer"/>);
  const name=screen.getByLabelText('Document name');
  fireEvent.change(name,{target:{value:'Offer letter'}});
  fireEvent.keyDown(name,{key:'Enter'});
  fireEvent.blur(name);
  expect(rename).toHaveBeenCalledWith('Offer letter');
  rename.mockClear();
  fireEvent.focus(name);
  fireEvent.change(name,{target:{value:'Wrong'}});
  fireEvent.keyDown(name,{key:'Escape'});
  fireEvent.blur(name);
  expect(rename).not.toHaveBeenCalled();
  expect((name as HTMLInputElement).value).toBe('Untitled');
  expect(screen.getByRole('img',{name:'Writer'}).textContent).toBe('W');
});

test('Quick Access holds the chosen commands, and undo, redo, cut and copy follow the engine',()=>{
  selection={canundo:'disabled',canredo:'enabled',cancut:'disabled'};
  chosen={quick_access:['undo','redo','bold','not-a-command']};
  render(<Editor kind="writer"/>);
  const bar=screen.getByRole('toolbar',{name:'Quick Access'});
  expect(Array.from(bar.querySelectorAll('button')).map(item=>item.getAttribute('aria-label')))
    .toEqual(['Undo','Redo','Bold','Customise Quick Access and ribbon']);
  expect(button('Undo').hasAttribute('disabled')).toBe(true);
  fireEvent.click(button('Redo'));
  expect(send).toHaveBeenLastCalledWith('redo');
  for (const name of ['Cut','Copy']) expect(button(name).hasAttribute('disabled')).toBe(true);
});

test('the ribbon can be arranged: commands, tabs and size are saved, and hidden tabs go away',()=>{
  chosen={ribbon_hidden:['References'],ribbon_compact:true};
  const {container}=render(<Editor kind="writer"/>);
  expect(screen.queryByRole('tab',{name:'References'})).toBeNull();
  expect(container.querySelector('[data-compact=true]')).toBeTruthy();
  fireEvent.click(button('Customise Quick Access and ribbon'));
  fireEvent.click(screen.getByLabelText('Print',{selector:'input'}));
  expect(saved).toHaveBeenLastCalledWith({quick_access:['save','undo','redo','print']});
  fireEvent.click(screen.getByLabelText('References',{selector:'input'}));
  expect(saved).toHaveBeenLastCalledWith({ribbon_hidden:[]});
  fireEvent.click(screen.getByLabelText('Compact ribbon'));
  expect(saved).toHaveBeenLastCalledWith({ribbon_compact:false});
  expect(screen.queryByLabelText('Home',{selector:'input'})).toBeNull();
});

test('table and shape tabs appear only while one is selected',()=>{
  selection={context:'Table'};
  const {rerender}=render(<Editor kind="writer"/>);
  fireEvent.click(tab('Table Tools'));
  fireEvent.click(button('Delete table'));
  expect(send).toHaveBeenLastCalledWith('deletetable');
  selection={context:'Text'};
  rerender(<Editor kind="writer"/>);
  expect(screen.queryByRole('tab',{name:'Table Tools'})).toBeNull();
  expect(tab('Home').getAttribute('aria-selected')).toBe('true');
  selection={context:'Draw',cangroup:'disabled'};
  rerender(<Editor kind="writer"/>);
  expect(tab('Shape Format')).toBeTruthy();
});

test('viewing refuses edits, suggesting turns tracking on',()=>{
  const {rerender}=render(<Editor kind="writer"/>);
  const mode=screen.getByLabelText('Editing mode');
  fireEvent.change(mode,{target:{value:'suggest'}});
  expect(send).toHaveBeenLastCalledWith('track','',1);
  fireEvent.change(mode,{target:{value:'view'}});
  expect(setMode).toHaveBeenLastCalledWith('view');
  extra={mode:'view'};
  rerender(<Editor kind="writer"/>);
  expect((button('Bold').closest('fieldset') as HTMLFieldSetElement).disabled).toBe(true);
  fireEvent.click(tab('View'));
  expect((button('Customise').closest('fieldset') as HTMLFieldSetElement).disabled).toBe(false);
});

test('Share makes files on this computer and can show the saved one',async()=>{
  extra={savedAs:7};
  const fetchMock=vi.fn(async(...request:Parameters<typeof fetch>)=>new Response(JSON.stringify(request.length?{shown:true}:{})));
  vi.stubGlobal('fetch',fetchMock);
  render(<Editor kind="writer"/>);
  choose('Share','Save as PDF…');
  expect(send).toHaveBeenLastCalledWith('pdf');
  choose('Share','Show in Finder');
  expect(String(fetchMock.mock.calls[0]?.[0])).toBe('/api/v1/documents/recent/reveal/');
  expect(fetchMock.mock.calls[0]?.[1]?.body).toBe('{"recent_id":7}');
});

test('a drawing stays on its own layer until it is added, in the units of the document',()=>{
  render(<Editor kind="slides"/>);
  fireEvent.click(tab('Draw'));
  fireEvent.click(button('Pen'));
  const layer=screen.getByRole('img',{name:'Drawing area'});
  layer.getBoundingClientRect=()=>({left:0,top:0,width:1359,height:969,right:1359,bottom:969,x:0,y:0,toJSON:()=>({})});
  const stroke=(points:[number,number][])=>{
    const [first,...rest]=points;
    fireEvent(layer,new MouseEvent('pointerdown',{bubbles:true,button:0,clientX:first?.[0],clientY:first?.[1]}));
    for (const [clientX,clientY] of rest) fireEvent(layer,new MouseEvent('pointermove',{bubbles:true,clientX,clientY}));
    fireEvent(layer,new MouseEvent('pointerup',{bubbles:true}));
  };
  stroke([[10,20],[11,20],[50,60]]);
  stroke([[100,100]]);
  stroke([[100,100],[2000,100]]);
  expect(send.mock.calls.filter(([op])=>op==='ink'||op==='click'||op==='drag')).toEqual([]);
  fireEvent.keyDown(input(),{key:'ArrowDown'});
  expect(send).not.toHaveBeenCalledWith('key','ArrowDown');
  choose('Pen colour','Red');
  fireEvent.click(button('Thick'));
  fireEvent.click(button('Add drawing'));
  expect(send).toHaveBeenCalledWith('ink','100 200 500 600;1000 1000 13590 1000',2,2);
  expect(screen.queryByRole('img',{name:'Drawing area'})).toBeNull();
});

test('letters need a list of people whose first line names the fields',()=>{
  render(<Editor kind="writer"/>);
  fireEvent.click(tab('Mailings'));
  expect(button('Letters to PDF').hasAttribute('disabled')).toBe(true);
  fireEvent.click(button('Choose recipients'));
  const list=screen.getByLabelText(/One person on each line/);
  fireEvent.change(list,{target:{value:'Name,Name\nAsha,Pune'}});
  expect(button('Use this list').hasAttribute('disabled')).toBe(true);
  fireEvent.change(list,{target:{value:'Name,City\nAsha,Pune\nRavi,Delhi'}});
  expect(screen.getByText('2 people')).toBeTruthy();
  expect(button('Use this list').hasAttribute('disabled')).toBe(false);
  cleanup();
  extra={people:'Name,City\nAsha,Pune'};
  render(<Editor kind="writer"/>);
  fireEvent.click(tab('Mailings'));
  choose('Insert field','City');
  expect(send).toHaveBeenLastCalledWith('text','«City»');
  fireEvent.click(button('Letters to PDF'));
  expect(send).toHaveBeenLastCalledWith('merge','Name,City\nAsha,Pune');
});

test('transitions and animations show what the slide has, and all slides can get the same one',()=>{
  extra={effects:[{transition:2,animations:3}]};
  render(<Editor kind="slides"/>);
  fireEvent.click(tab('Transitions'));
  expect(button('Push').getAttribute('aria-pressed')).toBe('true');
  fireEvent.click(button('Fade'));
  expect(send).toHaveBeenLastCalledWith('transition','',1,0);
  fireEvent.click(button('Apply to all slides'));
  expect(send).toHaveBeenLastCalledWith('transition','',2,1);
  fireEvent.click(tab('Animations'));
  expect(screen.getByText(/3 objects are animated/)).toBeTruthy();
  fireEvent.click(button('Fly in'));
  expect(send).toHaveBeenLastCalledWith('animate','',3);
  expect(send).not.toHaveBeenCalledWith('effects');
  cleanup();
  extra={};
  render(<Editor kind="slides"/>);
  fireEvent.click(tab('Transitions'));
  expect(send).toHaveBeenLastCalledWith('effects');
});

test('margins, worksheet page setup and saving a template send fixed choices',()=>{
  render(<Editor kind="writer"/>);
  fireEvent.click(tab('Layout'));
  choose('Margins','Narrow (1.27 cm)');
  expect(send).toHaveBeenLastCalledWith('margins','',1);
  fireEvent.click(tab('File'));
  fireEvent.click(button('Save as template'));
  fireEvent.change(screen.getByLabelText('Template name'),{target:{value:'दफ़्तर पत्र'}});
  fireEvent.click(button('Save template'));
  expect(send).toHaveBeenLastCalledWith('savetemplate','दफ़्तर पत्र');
  cleanup();
  render(<Editor kind="sheets"/>);
  fireEvent.click(tab('Layout'));
  choose('Page setup','Landscape, narrow margins');
  expect(send).toHaveBeenLastCalledWith('sheetpage','',1,1);
});

test('native shortcuts work in the document and are announced on their buttons',()=>{
  render(<Editor kind="writer"/>);
  for (const [key,op] of [['b','bold'],['l','left'],['e','center'],['r','right'],['j','justify'],['z','undo']] as const) {
    fireEvent.keyDown(input(),{key,metaKey:true});
    expect(send).toHaveBeenLastCalledWith(op);
  }
  fireEvent.keyDown(input(),{key:'z',metaKey:true,shiftKey:true});
  expect(send).toHaveBeenLastCalledWith('redo');
  expect(button('Bold').title).toBe('Bold (⌘B)');
  expect(button('Bold').getAttribute('aria-keyshortcuts')).toBe('Meta+B');
  expect(button('Redo').getAttribute('aria-keyshortcuts')).toBe('Shift+Meta+Z');
  cleanup();
  send.mockClear();
  render(<Editor kind="sheets"/>);
  fireEvent.keyDown(input(),{key:'r',metaKey:true});
  expect(send).not.toHaveBeenCalled();
});

test('every ribbon control has a name and a tooltip or visible words, on every tab',()=>{
  selection={context:'Table'};
  for (const kind of ['writer','sheets','slides'] as const) {
    render(<Editor kind={kind}/>);
    for (const item of screen.getAllByRole('tab')) {
      fireEvent.click(item);
      for (const control of screen.getByRole('tabpanel').querySelectorAll('button')) {
        expect(control.getAttribute('aria-label') || control.textContent, item.textContent ?? '').toBeTruthy();
        if (!control.textContent) expect(control.title).toBeTruthy();
        for (const icon of control.querySelectorAll('svg:not(.rb-chevron) > path')) expect(icon.getAttribute('d'), control.outerHTML).toBeTruthy();
      }
    }
    cleanup();
  }
});

test('fonts are listed in their own shapes, and the help tab lists the shortcuts',()=>{
  selection={family:'Georgia'};
  render(<Editor kind="writer"/>);
  fireEvent.click(button('Font family'));
  expect(button('Georgia').getAttribute('aria-pressed')).toBe('true');
  expect(button('Courier New').style.fontFamily).toContain('Courier New');
  fireEvent.click(button('Verdana'));
  expect(send).toHaveBeenLastCalledWith('font','Verdana');
  fireEvent.click(tab('Help'));
  expect(screen.getByRole('tabpanel').textContent).toContain('⌘F Find');
});

test('find works in Slides without replace, and says when nothing matches',()=>{
  selection={search:'none'};
  render(<Editor kind="slides"/>);
  fireEvent.keyDown(window,{key:'f',metaKey:true});
  fireEvent.change(screen.getByLabelText('Find text'),{target:{value:'zebra'}});
  fireEvent.click(button('Find next'));
  expect(send).toHaveBeenLastCalledWith('find','zebra');
  expect(screen.getByText('Not found')).toBeTruthy();
  expect(screen.queryByLabelText('Replacement')).toBeNull();
});

test('commands that do not fit get a button at the end',()=>{
  const width=vi.spyOn(HTMLElement.prototype,'scrollWidth','get').mockReturnValue(2000);
  const seen=vi.spyOn(HTMLElement.prototype,'clientWidth','get').mockReturnValue(800);
  const {container}=render(<Editor kind="writer"/>);
  const row=container.querySelector('.rb-groups');
  if (!row) throw new Error('Missing ribbon row');
  const scrollBy=vi.fn();
  row.scrollBy=scrollBy;
  expect(screen.queryByRole('button',{name:'Earlier ribbon commands'})).toBeNull();
  fireEvent.click(button('More ribbon commands'));
  expect(scrollBy).toHaveBeenCalledWith({left:560});
  row.scrollLeft=1200;
  fireEvent.scroll(row);
  expect(button('Earlier ribbon commands')).toBeTruthy();
  expect(screen.queryByRole('button',{name:'More ribbon commands'})).toBeNull();
  width.mockRestore();
  seen.mockRestore();
});

test('each control of the Paragraph, Number, Editing, Formulas and Review groups sends its own command',()=>{
  const press=(group:string,expected:Record<string,string>)=>{
    const box=screen.getAllByRole('group',{name:group})[0];
    if (!box) throw new Error('Missing group '+group);
    for (const [label,op] of Object.entries(expected)) {
      const item=Array.from(box.querySelectorAll('button')).find(entry=>entry.getAttribute('aria-label')===label);
      if (!item) throw new Error('Missing '+label);
      fireEvent.click(item);
      expect(send,label).toHaveBeenLastCalledWith(op);
    }
  };
  render(<Editor kind="writer"/>);
  press('Paragraph',{'Bullet list':'bullets','Numbered list':'numbers','Decrease indent':'outdent','Increase indent':'indent',
    'Align left':'left',Centre:'center','Align right':'right',Justify:'justify','Show paragraph marks':'marks'});
  choose('Line and paragraph spacing','1.5 lines');
  expect(send).toHaveBeenLastCalledWith('onehalf');
  press('Editing',{'Select all':'all'});
  fireEvent.click(tab('Review'));
  press('Changes',{'Accept all':'accept','Reject all':'reject'});
  cleanup();
  render(<Editor kind="sheets"/>);
  press('Number',{Currency:'currency',Percent:'percent','Thousands separator':'thousands','Date format':'dateformat',
    'Add decimal':'decimalup','Remove decimal':'decimaldown',General:'general'});
  fireEvent.click(tab('Formulas'));
  const builder=document.querySelector<HTMLDialogElement>('.sheet-builder');
  if (!builder) throw new Error('Missing Formula Builder');
  const open=vi.fn();
  builder.showModal=open;
  fireEvent.click(button('Insert function'));
  expect(open).toHaveBeenCalled();
});

test('the controls move into the top bar when it appears together with the editor',()=>{
  const {container}=render(<><Editor kind="writer"/><header id="office-quick"/><div id="office-share"/></>);
  expect(container.querySelector('#office-quick .rb-quick')).toBeTruthy();
  expect(container.querySelector('#office-share .rb-side')).toBeTruthy();
  expect(container.querySelectorAll('.rb-quick, .rb-side')).toHaveLength(2);
});

test('Command S writes to the same file',()=>{
  render(<Editor kind="writer"/>);
  fireEvent.keyDown(input(),{key:'s',metaKey:true});
  expect(save).toHaveBeenCalledOnce();
  expect(send).not.toHaveBeenCalledWith('save');
});

const dialog=(name:string)=>screen.getByRole('dialog',{name});
const type=(label:string|RegExp,value:string)=>fireEvent.change(screen.getByLabelText(label),{target:{value}});

test('Writer: links are checked before they are inserted',()=>{
  render(<Editor kind="writer"/>);
  fireEvent.click(tab('Insert'));
  fireEvent.click(button('Link'));
  const insert=()=>within(dialog('Link')).getByRole('button',{name:'Insert'});
  for (const bad of ['javascript:alert(1)','file:///etc/passwd','https://me@site.in/','www.site.in']) {
    type('Web or mail address',bad);
    expect(insert().hasAttribute('disabled'),bad).toBe(true);
  }
  type('Text to show','हमारी साइट');
  type('Web or mail address','https://site.in/a?b=1');
  fireEvent.click(insert());
  expect(send).toHaveBeenLastCalledWith('link','हमारी साइट\nhttps://site.in/a?b=1');
  fireEvent.click(button('Link'));
  type('Web or mail address','help@site.in');
  fireEvent.click(insert());
  expect(send).toHaveBeenLastCalledWith('link','help@site.in\nmailto:help@site.in');
});

test('Writer: spelling shows each word with its suggestions',async()=>{
  ask.mockResolvedValue({result:'ok',words:[{word:'sentense',count:2,guesses:['sentence','sentences']},{word:'Nishaant',count:1,guesses:[]}]});
  render(<Editor kind="writer"/>);
  fireEvent.click(tab('Review'));
  fireEvent.click(button('Spelling'));
  fireEvent.click(await screen.findByRole('button',{name:'Change sentense to sentence'}));
  expect(send).toHaveBeenLastCalledWith('replace','sentense\nsentence');
  fireEvent.click(button('Ignore Nishaant'));
  expect(screen.getByText('No unknown words.')).toBeTruthy();
});

test('Writer: the navigation panel goes to a heading',async()=>{
  ask.mockResolvedValue({result:'ok',headings:[{text:'Budget',level:1,skip:0},{text:'Staff',level:2,skip:3}]});
  render(<Editor kind="writer"/>);
  fireEvent.click(tab('View'));
  fireEvent.click(button('Navigation'));
  fireEvent.click(await screen.findByRole('button',{name:'Staff'}));
  expect(send).toHaveBeenLastCalledWith('jump','Staff',3);
});

test('Writer: citations use author and year, and the list is in order',()=>{
  extra={sources:[{author:'Sen',year:'2020',title:'Trade',publisher:''},{author:'Rao',year:'2024',title:'Cities',publisher:'Mint'}]};
  render(<Editor kind="writer"/>);
  fireEvent.click(tab('References'));
  fireEvent.click(button('Citations'));
  fireEvent.click(screen.getAllByRole('button',{name:'Insert citation'})[0] as HTMLElement);
  expect(send).toHaveBeenLastCalledWith('text','(Sen, 2020)');
  fireEvent.click(button('Insert reference list'));
  expect(send).toHaveBeenLastCalledWith('text','References\nRao (2024). Cities. Mint.\nSen (2020). Trade.');
  type('Author','Das');
  type('Year, or n.d.','20');
  type('Title','Rivers');
  expect(button('Add source').hasAttribute('disabled')).toBe(true);
  type('Year, or n.d.','2021');
  fireEvent.click(button('Add source'));
  expect(setSources.mock.calls[0]?.[0]).toHaveLength(3);
});

test('print preview shows the pages before anything is printed',async()=>{
  ask.mockResolvedValue({result:'ok',png:'iVBOR',page:0,pages:3});
  render(<Editor kind="writer"/>);
  fireEvent.click(tab('File'));
  fireEvent.click(button('Print preview'));
  expect(await screen.findByText('Page 1 of 3')).toBeTruthy();
  fireEvent.click(button('Next page'));
  expect(ask).toHaveBeenLastCalledWith('preview','',1);
  expect(send).not.toHaveBeenCalledWith('print');
});

test('Sheets: Tab keeps the focus on the page and is sent to the engine, Shift+Tab only keeps the focus',()=>{
  render(<Editor kind="sheets"/>);
  const box=screen.getByLabelText('LibreOffice keyboard input');
  expect(fireEvent.keyDown(box,{key:'Tab'})).toBe(false);
  expect(send).toHaveBeenLastCalledWith('key','Tab');
  send.mockClear();
  expect(fireEvent.keyDown(box,{key:'Tab',shiftKey:true})).toBe(false);
  expect(send).not.toHaveBeenCalled();
});

test('Sheets: the name box goes to a cell, and rejects other text',()=>{
  render(<Editor kind="sheets"/>);
  const box=screen.getByLabelText('Name box');
  fireEvent.change(box,{target:{value:'b12:c20'}});
  fireEvent.keyDown(box,{key:'Enter'});
  expect(send).toHaveBeenLastCalledWith('goto','B12:C20');
  send.mockClear();
  fireEvent.change(box,{target:{value:'=1+1'}});
  fireEvent.keyDown(box,{key:'Enter'});
  expect(send).not.toHaveBeenCalled();
});

test('Sheets: rules, lists, filters, charts and pivot tables send positions and checked values',async()=>{
  ask.mockResolvedValue({result:'ok',headings:['Region','Item','Sales']});
  selection={address:'B2:D9'};
  render(<Editor kind="sheets"/>);
  fireEvent.click(tab('Data'));
  fireEvent.click(button('Conditional formatting'));
  type('Value','ten');
  expect(button('Add rule').hasAttribute('disabled')).toBe(true);
  type('Value','10');
  fireEvent.click(button('Add rule'));
  expect(send).toHaveBeenLastCalledWith('rule','10',0);
  fireEvent.click(button('Data validation'));
  type(/Choices, separated/,'Yes, No');
  fireEvent.click(within(dialog('Data validation')).getByRole('button',{name:'Apply'}));
  expect(send).toHaveBeenLastCalledWith('validation','Yes,No',1);
  fireEvent.click(button('Advanced filter'));
  await screen.findByLabelText('Column');
  type('Column','2');
  type('Condition','2');
  type('Value','50');
  fireEvent.click(button('Show matching rows'));
  expect(send).toHaveBeenLastCalledWith('hiderows','D\tgreater\t50');
  fireEvent.click(tab('Insert'));
  fireEvent.click(button('Pivot table'));
  await screen.findByLabelText('Rows');
  type('Columns','2');
  fireEvent.click(button('Create'));
  expect(send).toHaveBeenLastCalledWith('pivot','',0,2,2,0);
  fireEvent.click(button('Chart'));
  type('Type','3');
  type('Title','Sales');
  fireEvent.click(screen.getByLabelText('Values on the chart'));
  fireEvent.click(within(dialog('Chart')).getByRole('button',{name:'Insert'}));
  expect(send).toHaveBeenLastCalledWith('chartof','Sales',3,0,3);
});

test('Sheets: a second view asks for its own part of the worksheet',async()=>{
  ask.mockResolvedValue({result:'ok',png:'iVBOR',headers:{rows:[['0',0],['1',20]],columns:[['A',60]]}});
  render(<Editor kind="sheets"/>);
  fireEvent.click(tab('View'));
  fireEvent.click(button('Split view'));
  expect(await screen.findByText('From row 1, column A')).toBeTruthy();
  fireEvent.click(button('Down'));
  await waitFor(()=>expect(ask).toHaveBeenLastCalledWith('peek','',1,0));
});

const talk={geometry:[16000,9000,0,3,1,9000,0,0,0,0,0,0,0,0,0],effects:[
  {transition:0,animations:0,seconds:0,notes:'',section:'Start',recordings:[]},
  {transition:0,animations:0,seconds:5,notes:'Speak slowly',section:'',recordings:['wav']},
  {transition:0,animations:0,seconds:0,notes:'',section:'',recordings:[]}]};

test('Slides: notes are written when the field is left, and only if they changed',()=>{
  extra=talk;
  render(<Editor kind="slides"/>);
  const notes=screen.getByLabelText('Speaker notes');
  expect((notes as HTMLTextAreaElement).value).toBe('Speak slowly');
  fireEvent.blur(notes);
  expect(send).not.toHaveBeenCalled();
  fireEvent.change(notes,{target:{value:'धीरे बोलें'}});
  fireEvent.blur(notes);
  expect(send.mock.calls).toEqual([['notes','धीरे बोलें']]);
  expect(screen.getByText('Start')).toBeTruthy();
});

test('Slides: the presenter sees notes and time, and a timed slide moves on by itself',()=>{
  vi.useFakeTimers();
  extra=talk;
  render(<Editor kind="slides"/>);
  fireEvent.click(tab('Slide Show'));
  fireEvent.click(button('Presenter view'));
  const show=dialog('Presenter view');
  expect(within(show).getByText('Speak slowly')).toBeTruthy();
  act(()=>{vi.advanceTimersByTime(3000);});
  expect(within(show).getByRole('timer').textContent).toContain('0:03');
  expect(send).not.toHaveBeenCalledWith('part','',2);
  act(()=>{vi.advanceTimersByTime(2000);});
  expect(send).toHaveBeenLastCalledWith('part','',2);
  fireEvent.keyDown(show,{key:'ArrowLeft'});
  expect(send).toHaveBeenLastCalledWith('part','',0);
  fireEvent.keyDown(show,{key:'f'});
  expect(send).toHaveBeenLastCalledWith('fullscreen');
  fireEvent.click(within(show).getByRole('button',{name:'End show'}));
  expect(send.mock.calls.filter(([op])=>op==='fullscreen')).toHaveLength(2);
  vi.useRealTimers();
});

test('Slides: themes, master and the place of an object',async()=>{
  extra={...talk,geometry:[16000,9000,0,3,1,9000,0,0,0,0,2000,2000,1000,1000,0]};
  selection={context:'Draw'};
  ask.mockResolvedValue({result:'ok',place:[2000,2000,1134,567,0]});
  render(<Editor kind="slides"/>);
  fireEvent.click(tab('Design'));
  choose('Themes','Night');
  expect(send).toHaveBeenLastCalledWith('dress','',2,1);
  fireEvent.click(button('Slide master'));
  type('Text at the foot','Q1 review');
  fireEvent.click(button('Apply to all slides'));
  expect(send).toHaveBeenLastCalledWith('master','Q1 review',1);
  fireEvent.click(button('Place, size and turn…'));
  await screen.findByLabelText('Turn (degrees)');
  type('Turn (degrees)','45');
  fireEvent.click(button('Apply'));
  expect(send).toHaveBeenLastCalledWith('place','45',1985,1985,1134,567);
});

test('text from an input method is sent once, when it is finished',()=>{
  const {container}=render(<Editor kind="writer" />);
  const input=container.querySelector('.lok-input') as HTMLTextAreaElement;
  fireEvent.compositionStart(input);
  fireEvent.change(input,{target:{value:'に'}});
  fireEvent.keyDown(input,{key:'Enter',isComposing:true});
  expect(send).not.toHaveBeenCalled();
  input.value='日本';
  fireEvent.compositionEnd(input);
  expect(send).toHaveBeenCalledTimes(1);
  expect(send).toHaveBeenCalledWith('text','日本');
});

test('zoom changes with the buttons of the View tab',()=>{
  render(<Editor kind="sheets" />);
  fireEvent.click(tab('View'));
  fireEvent.click(screen.getAllByRole('button',{name:'Zoom in'})[0] as HTMLElement);
  expect(screen.getAllByText('110%').length).toBeGreaterThan(0);
  fireEvent.click(screen.getAllByRole('button',{name:'Zoom out'})[0] as HTMLElement);
  fireEvent.click(screen.getAllByRole('button',{name:'Zoom out'})[0] as HTMLElement);
  expect(screen.getAllByText('90%').length).toBeGreaterThan(0);
});

test('Slides: pictures of the slides lead to them, and the show follows the keyboard',()=>{
  extra={geometry:[13590,9690,0,3,1,9690,0,0,0,0,0,0,0,0,0],thumbnails:new Map([[0,'aaa'],[1,'bbb'],[2,'ccc']])};
  const {container}=render(<Editor kind="slides" />);
  const list=container.querySelector('.lok-slides') as HTMLElement;
  expect([...list.querySelectorAll('img')].map(image=>image.src.slice(-3))).toEqual(['aaa','bbb','ccc']);
  fireEvent.click(list.querySelectorAll('button')[2] as HTMLElement);
  expect(send).toHaveBeenLastCalledWith('part','',2);
  fireEvent.click(tab('Slide Show'));
  fireEvent.click(button('Present'));
  const show=container.ownerDocument.querySelector('.lok-show') as HTMLElement;
  for (const [key,slide] of [['ArrowRight',2],['ArrowLeft',0],[' ',2],['Home',0],['End',2]] as const) {
    fireEvent.keyDown(show,{key});
    expect(send).toHaveBeenLastCalledWith('part','',slide);
  }
});

test('the wheel moves a worksheet by rows and keeps what was turned while the engine draws',()=>{
  extra={headers:{rows:[['1',17],['2',34],['3',51],['4',68]],columns:[]}};
  const {container,rerender}=render(<Editor kind="sheets"/>);
  const box=container.querySelector('.lok-scroll') as HTMLElement;
  fireEvent.wheel(box,{deltaY:4});
  expect(send).not.toHaveBeenCalled();
  fireEvent.wheel(box,{deltaY:40});
  expect(send).toHaveBeenLastCalledWith('part','',0,0,510,0);
  send.mockClear();
  extra={...extra,busy:true};
  rerender(<Editor kind="sheets"/>);
  fireEvent.wheel(box,{deltaY:40});
  expect(send).not.toHaveBeenCalled();
  extra={...extra,busy:false};
  rerender(<Editor kind="sheets"/>);
  expect(send).toHaveBeenCalledTimes(1);
  // A value that is being typed is not entered by scrolling, and pinching is not scrolling.
  send.mockClear();
  extra={...extra,cell:'12'};
  rerender(<Editor kind="sheets"/>);
  fireEvent.wheel(box,{deltaY:400});
  fireEvent.wheel(box,{deltaY:400,ctrlKey:true});
  expect(send).not.toHaveBeenCalled();
});

test('the wheel turns one page at the edge of the page and stops at the last',()=>{
  extra={geometry:[12240,16408,0,1,0,32816,0,0,0,0,0,0,0,0,0]};
  const {container}=render(<Editor kind="writer"/>);
  const box=container.querySelector('.lok-scroll') as HTMLElement;
  fireEvent.wheel(box,{deltaY:-200});
  expect(send).not.toHaveBeenCalled();
  fireEvent.wheel(box,{deltaY:200});
  fireEvent.wheel(box,{deltaY:200});
  expect(send.mock.calls).toEqual([['part','',1]]);
  cleanup();
  send.mockClear();
  extra={geometry:[12240,16408,16408,1,0,32816,0,0,0,0,0,0,0,0,0]};
  const last=render(<Editor kind="writer"/>);
  fireEvent.wheel(last.container.querySelector('.lok-scroll') as HTMLElement,{deltaY:200});
  expect(send).not.toHaveBeenCalled();
});
