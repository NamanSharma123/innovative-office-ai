import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, expect, test, vi } from 'vitest';
import { useDrafts, type Kind } from '../lib/macDrafts';
import { LiveOffice } from './LiveOffice';

const send = vi.fn();
vi.mock('../lib/macLive', () => ({
  useLive: (kind: Kind) => {
    const doc = {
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
