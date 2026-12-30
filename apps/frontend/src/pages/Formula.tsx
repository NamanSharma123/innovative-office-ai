import { useState } from 'react';
import { DESCRIPTIONS, FormulaBuilder } from '../components/formulas';
import { Page } from '../components/ui';

export default function Formula() {
  const [search,setSearch] = useState('');
  const [choice,setChoice] = useState('sum');
  const [message,setMessage] = useState('');
  const matches = Object.entries(DESCRIPTIONS).filter(([id, title]) =>
    (id+' '+title).toLowerCase().includes(search.trim().toLowerCase()));
  async function copy(text:string) {
    try {
      await navigator.clipboard.writeText(text);
      setMessage('Copied to clipboard.');
    } catch {
      setMessage('Select the formula and copy it with your keyboard.');
    }
  }
  return <Page title="Formula Builder" icon="formula" intro="Build and check a spreadsheet formula locally. No model or workbook is needed.">
    <div className="grid gap-4 lg:grid-cols-[16rem_1fr]">
      <section className="panel p-4">
        <label>Find a function<input className="field my-3" type="search" placeholder="SUM, औसत…" value={search}
          onChange={e=>setSearch(e.target.value)}/></label>
        {matches.map(([id,title])=><button key={id} className="button-quiet block w-full text-left"
          onClick={()=>{setChoice(id);setMessage('');}}>{title}</button>)}
        {!matches.length && <p>No matching functions.</p>}
      </section>
      <section className="panel min-w-0 p-5">
        <FormulaBuilder key={choice} initial={choice} expanded onCopy={text=>void copy(text)}/>
        <p role="status">{message}</p>
        <p className="status-note">Example: for totals in B2 through B50, choose Add up, column B and rows 2 to 50.</p>
      </section>
    </div>
  </Page>;
}
