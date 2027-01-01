import { cleanup, render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, expect, test, vi } from 'vitest';
import Formula from './Formula';

afterEach(()=>{cleanup();vi.unstubAllGlobals();});

test('invalid Excel bounds stay local and only successful ranges enter the session list', async()=>{
  const user = userEvent.setup();
  const fetch = vi.fn(async()=>new Response(JSON.stringify({
    formula:'=SUM(B2:B50)',explanation:'Total',result:null,sample_rows:0,
  })));
  vi.stubGlobal('fetch',fetch);
  render(<Formula/>);
  const col=screen.getByLabelText('of column');
  await user.clear(col);
  await user.type(col,'XFE');
  const build=screen.getByRole('button',{name:'Build formula'});
  await user.click(build);
  expect(fetch).not.toHaveBeenCalled();
  await user.clear(col);
  await user.type(col,'B');
  await user.click(build);
  await user.click(await screen.findByText('Favorite'));
  expect(screen.getByText('Favorite formulas')).toBeTruthy();
  await user.selectOptions(screen.getByLabelText('Category'),'Counting');
  await user.click(screen.getByText('COUNT · संख्याओं की गिनती'));
  const reuse=screen.getAllByText('Reuse =SUM(B2:B50)')[0];
  if (!reuse) throw Error('Missing session range');
  await user.click(reuse);
  expect((screen.getByLabelText('Calculate') as HTMLSelectElement).value).toBe('sum');
  await user.click(screen.getByText('Clear session formulas'));
  expect(screen.queryByText('Recent formulas')).toBeNull();
});

test('a typed range fills the boxes, a wrong one is reported, and the formula can be copied', async()=>{
  const user = userEvent.setup();
  const fetch = vi.fn(async()=>new Response(JSON.stringify({
    formula:'=SUM(D3:D9)',explanation:'Total',result:null,sample_rows:0,
  })));
  vi.stubGlobal('fetch',fetch);
  render(<Formula/>);
  const range=screen.getByLabelText('Cell range') as HTMLInputElement;
  const build=screen.getByRole('button',{name:'Build formula'}) as HTMLButtonElement;
  expect(screen.getByLabelText('What each part means').textContent).toContain('Argument separator');
  await user.clear(range);
  await user.type(range,'d3:e9');
  expect(screen.getByText('Write the range in one column, such as B2:B50.')).toBeTruthy();
  expect(build.disabled).toBe(true);
  await user.clear(range);
  await user.type(range,'d3:d9');
  expect((screen.getByLabelText('of column') as HTMLInputElement).value).toBe('D');
  expect((screen.getByLabelText('from row') as HTMLInputElement).value).toBe('3');
  expect((screen.getByLabelText('to row') as HTMLInputElement).value).toBe('9');
  await user.click(build);
  await user.click(await screen.findByText('Copy formula'));
  expect(await navigator.clipboard.readText()).toBe('=SUM(D3:D9)');
  expect(screen.getByText('Copied to clipboard.')).toBeTruthy();
});
