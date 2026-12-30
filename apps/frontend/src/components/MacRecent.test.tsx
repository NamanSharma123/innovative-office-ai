import { act, cleanup, fireEvent, render, renderHook, screen } from '@testing-library/react';
import { afterEach, expect, test, vi } from 'vitest';

import { run, useDrafts } from '../lib/macDrafts';
import { MacRecent } from './MacOffice';

afterEach(()=>{cleanup();vi.unstubAllGlobals();});

test('filtering recent exports retains the original index for Forget',async()=>{
  const names = ['पत्र.docx', 'Budget.xlsx'];
  vi.stubGlobal('fetch',vi.fn(async()=>new Response(JSON.stringify({result:'saved',name:names.shift(),png:'image'}))));
  const {result} = renderHook(useDrafts);
  await act(async()=>{
    await run(result.current.current('writer'),'save');
    await run(result.current.current('sheets'),'save');
  });
  render(<MacRecent/>);
  const input = screen.getByLabelText('Search recent exports');
  fireEvent.change(input,{target:{value:'पत्र'}});
  expect(screen.queryByText('Budget.xlsx')).toBeNull();
  fireEvent.click(screen.getByText('Forget'));
  expect(screen.getByText('No matching exports.')).toBeTruthy();
  fireEvent.change(input,{target:{value:''}});
  expect(screen.getByText('Budget.xlsx')).toBeTruthy();
  expect(screen.queryByText('पत्र.docx')).toBeNull();
});
