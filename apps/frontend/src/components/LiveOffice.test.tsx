import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, expect, test, vi } from 'vitest';
import { useDrafts, type Kind } from '../lib/macDrafts';
import { LiveOffice } from './LiveOffice';

const send = vi.fn();
vi.mock('../lib/macLive', () => ({
  useLive: (kind: Kind) => {
    const doc = {
      selection:{bold:'true',italic:'false',cell:'Sample'}, sheets:['Sheet1','Budget'],
      id:'test', name:'Untitled', kind, send, busy:false, dirty:false, autosave:true,
      png:'iVBOR', geometry:[13590,9690,0,1,0,9690,0,0,0,0,0,0,0,0,0],
      cell:'', headers:{rows:[],columns:[]}, thumbnails:new Map(),
    };
    return {doc,documents:[doc]};
  },
}));

function Editor({kind}:{kind:Kind}) {
  return <LiveOffice tab={useDrafts().current(kind)} draft={()=>{}} />;
}
afterEach(()=>{ cleanup(); send.mockClear(); });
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
  fireEvent.change(screen.getByRole('combobox',{name:'Page setup'}),{target:{value:'21000,29700'}});
  expect(send).toHaveBeenLastCalledWith('paper','',21000,29700);
});

test('Sheets exposes data actions and refuses formula replacement text',()=>{
  render(<Editor kind="sheets"/>);
  fireEvent.click(tab('Data'));
  fireEvent.click(button('Chart'));
  expect(send).toHaveBeenCalledWith('chart');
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
