"""The tour of every tab of the three editors, shared by the Mac and Ubuntu window checks: (name, action, check)."""

import time
from collections.abc import Callable

JS = """(()=>{
const q=s=>document.querySelector(s);
// The name is a text box in the ribbon and a heading elsewhere.
const title=()=>{const t=q('.editor-name'); return t ? (t.value ?? t.textContent) : '';};
const b=name=>[...document.querySelectorAll('button')].find(t=>
    t.innerText.trim()===name || t.getAttribute("aria-label")===name);
const tab=name=>[...document.querySelectorAll('.rb-tabs [role=tab]')].find(t=>t.innerText.trim()===name);
const fill=(name,v)=>{
    const t=q('[aria-label="'+name+'"]');
    t.focus();
    Object.getOwnPropertyDescriptor(Object.getPrototypeOf(t),'value').set.call(t,v);
    t.dispatchEvent(new Event('input',{bubbles:true}));
};
"""

LIVE = """
const family=()=>{const t=q('[aria-label="Font family"]'); return t.tagName==='BUTTON' ? t.innerText : t.value;};
const entry=()=>q('[aria-label="Cell entry"]');
const navigate=key=>document.activeElement.dispatchEvent(new KeyboardEvent('keydown',{key,bubbles:true}));
const labels=()=>[...document.querySelectorAll('.dashboard-drawer .nav-label')];
const drawerVisible=()=>{
    const drawer=q('.dashboard-drawer[open]');
    return drawer && drawer.getBoundingClientRect().left===0 &&
        document.elementFromPoint(50,100)?.closest('.dashboard-drawer')===drawer;
};
// Save in the Quick Access bar is off while the document works. A draft has no such button.
const busy=()=>!!q('.rb-access [aria-label=Save]')?.disabled;
const ready=()=>!!q('.lok-tile img') && !busy();
// A size given to the window includes its frame on Windows.
const sized=(w,h)=>{
    const frame=window.chrome?.webview ? [24,60] : [0,0];
    return innerWidth<=w && innerWidth>=Math.min(w,screen.width)-frame[0] && innerHeight<=h && innerHeight>=h-frame[1];
};
const key=key=>q('.lok-input').dispatchEvent(new KeyboardEvent('keydown',{key,bubbles:true}));
const choose=(name,v)=>{
    const sel=q('[aria-label="'+name+'"]');
    sel.value=v;
    sel.dispatchEvent(new Event('change',{bubbles:true}));
};
"""


def ribbon_tour() -> list[tuple[str, str, str]]:
    """Every ribbon tab of the three editors, the template gallery and the dark theme, each with a picture."""
    steps = [
        ("home-page", "location.hash='#/home'", "q('h1') && document.querySelectorAll('main button').length>3"),
        ("templates-page", "location.hash='#/templates'",
         "document.querySelectorAll('button[aria-label^=\"Use \"]').length>=33 && "
         "[...document.querySelectorAll('main img')].slice(0,6).every(i=>i.complete&&i.naturalWidth>0)"),
    ]
    tabs = {
        "writer": ("Home", "Insert", "Draw", "Design", "Layout", "References", "Mailings", "Review", "View", "Help"),
        "sheets": ("Home", "Insert", "Draw", "Layout", "Formulas", "Data", "Review", "View", "Help"),
        "slides": ("Home", "Insert", "Draw", "Design", "Transitions", "Animations", "Slide Show", "View", "Help"),
    }
    op = "q('#rb-panel [data-op=\"%s\"]').click()"
    shut = "q('dialog[open]')?.close(); "

    def dialog(tab: str, name: str) -> tuple[str, str, str]:
        action = f"{shut}tab('{tab}').click(); setTimeout(()=>{{{op % name}}},300)"
        return "dialog-" + name, action, "q('dialog[open]')?.getBoundingClientRect().height>100"

    panels = {
        "writer": [
            ("panel-spelling", f"tab('Review').click(); setTimeout(()=>{{{op % 'spelling'}}},300)",
             "q('.ed-panel[aria-label^=Spell]')"),
            ("panel-navigation", "tab('View').click(); setTimeout(()=>b('Navigation').click(),300)",
             "q('.ed-panel[aria-label^=Navig]')"),
            dialog("Insert", "link"), dialog("Insert", "equation"), dialog("File", "preview"),
            ("panels-closed", shut + "b('Navigation')?.click()", "!q('dialog[open]')"),
        ],
        "sheets": [
            ("split-view", "tab('View').click(); setTimeout(()=>b('Split view').click(),300)", "q('.ed-split img')"),
            dialog("Data", "advanced"), dialog("Data", "validation"), dialog("Data", "rule"),
            dialog("Insert", "chart"), dialog("Insert", "pivot"),
            ("panels-closed", shut + "0", "!q('dialog[open]')"),
        ],
        "slides": [
            dialog("Design", "master"), ("panels-closed", shut + "0", "!q('dialog[open]')"),
            ("presenter", f"tab('Slide Show').click(); setTimeout(()=>{{{op % 'presenter'}}},300)",
             "q('.ed-presenter [role=timer]')"),
            ("presenter-closed", "q('dialog[open]').dispatchEvent(new Event('cancel'))", "!q('.ed-presenter')"),
            # One second of silence through the same kind of address that a sound of a slide gets.
            ("sound", "window.heard=0; const w=new Uint8Array(8044), v=new DataView(w.buffer);"
             "[...'RIFF'].forEach((c,i)=>w[i]=c.charCodeAt(0)); v.setUint32(4,8036,true);"
             "[...'WAVEfmt '].forEach((c,i)=>w[8+i]=c.charCodeAt(0)); v.setUint32(16,16,true); v.setUint16(20,1,true);"
             "v.setUint16(22,1,true); v.setUint32(24,8000,true); v.setUint32(28,8000,true); v.setUint16(32,1,true);"
             "v.setUint16(34,8,true); [...'data'].forEach((c,i)=>w[36+i]=c.charCodeAt(0)); v.setUint32(40,8000,true);"
             "w.fill(128,44); const a=new Audio(URL.createObjectURL(new Blob([w],{type:'audio/wav'})));"
             "a.oncanplaythrough=()=>window.heard=a.duration; a.load()", "window.heard===1"),
            ("fullscreen", f"window.tall=innerHeight; {op % 'fullscreen'}",
             "innerHeight>window.tall+50 || (innerHeight===screen.height && innerHeight>window.tall)"),
            ("fullscreen-left", f"setTimeout(()=>{{{op % 'fullscreen'}}},1500)", "innerHeight<=window.tall+2"),
        ],
    }
    for page, names in tabs.items():
        steps.append((page + "-open", f"location.hash='#/{page}'", "ready() && tab('Home')"))
        for name in names:
            steps.append((f"{page}-{name.lower().replace(' ', '-')}", f"tab('{name}').click()",
                          f"tab('{name}').getAttribute('aria-selected')==='true' && ready() && "
                          "q('#rb-panel').querySelectorAll('button,a').length>0 && "
                          "q('#rb-panel').scrollHeight<=q('#rb-panel').clientHeight+1"))
        steps += [(f"{page}-{name}", action, check + " && ready()") for name, action, check in panels[page]]
    return steps + [
        ("settings-dark", "location.hash='#/settings'", "document.querySelectorAll('input[name=theme]').length===3"),
        ("dark", "document.querySelectorAll('input[name=theme]')[2].click()",
         "document.documentElement.dataset.theme==='dark'"),
        ("dark-writer", "location.hash='#/writer'",
         "ready() && tab('Home') && q('#office-quick .rb-quick') && q('#office-share .rb-side')"),
        ("dark-templates", "location.hash='#/templates'",
         "document.querySelectorAll('button[aria-label^=\"Use \"]').length>=33"),
    ]


SETTINGS = """
const body=txt=>document.body.innerText.includes(txt);
const heading=name=>[...document.querySelectorAll('h1')].some(t=>t.innerText.trim()===name);
const radio=i=>document.querySelectorAll('input[name=theme]')[i];
const field=i=>document.querySelectorAll('label.block select')[i];
const picked=i=>field(i)?.value;
const choice=(i,v)=>{const t=field(i); t.value=v; t.dispatchEvent(new Event('change',{bubbles:true}));};
const theme=t=>document.documentElement.dataset.theme===t && body('This choice is saved.');
"""


def settings_steps() -> list[tuple[str, str, str]]:
    """Themes, diagnostics, a backup, and a sheet and a deck made from templates."""
    return [
    ("home", "location.hash='#/home'", "body('Quick actions') && body('Local service ready')"),
    ("settings", "location.hash='#/settings'", "radio(2) && b('Back up application data')"),
    ("midnight", "radio(2).click()", "theme('dark')"),
    ("white", "radio(1).click()", "theme('light')"),
    ("system", "radio(0).click()", "theme(undefined)"),
    ("diagnostics", "b('Diagnostics').click()", "body('Helper programs running')"),
    ("refresh", "b('Refresh diagnostics').click()", "body('Helper programs running')"),
    ("general", "b('General').click()", "b('Back up application data')"),
    ("backup", "b('Back up application data').click()", "body('Backup started')"),
    ("completed", "location.hash='#/jobs'", "body('Back up application data') && body('Completed')"),
    ("templates", "location.hash='#/templates'", "b('Use Monthly budget') && b('Use Training presentation')"),
    ("filtered", "fill('Search templates','Monthly')",
     "b('Use Monthly budget') && !b('Use Training presentation')"),
    ("starred", "b('Add Monthly budget to favourites').click()", "b('Remove Monthly budget from favourites')"),
    ("unfiltered", "fill('Search templates','')", "b('Use Training presentation')"),
    ("favourites", "b('Favourites').click()", "b('Use Monthly budget') && !b('Use Training presentation')"),
    ("all-again", "b('All').click()", "b('Use Training presentation')"),
    ("new-budget", "b('Use Monthly budget').click()", "ready() && tab('Formulas') && !title().includes('Untitled')"),
    ("budget-file", "tab('File').click()", "b('Save as XLSX')"),
    ("budget-save", "b('Save as XLSX').click()", "title().includes('starter.xlsx')"),
    ("templates-again", "location.hash='#/templates'", "b('Use Training presentation')"),
    ("training", "b('Use Training presentation').click()", "ready() && tab('Slide Show')"),
    ("training-file", "tab('File').click()", "b('Save as PPTX')"),
    ("training-save", "b('Save as PPTX').click()", "title().includes('starter.pptx')"),
    ("autosave-time", "location.hash='#/recovery'", "body('Keep recovery copies')"),
    ("autosave-minute", "choice(0,'60')", "picked(0)==='60'"),
    ("autosave-kept", "location.hash='#/home'", "body('Quick actions')"),
    ("autosave-again", "location.hash='#/recovery'", "body('Keep recovery copies') && picked(0)==='60'"),
    ("keep-longer", "choice(1,'365')", "picked(1)==='365'"),
    ("macro-policy", "location.hash='#/macros'", "body('Macros in your documents are switched off')"),
    # Every other screen, reached as a person reaches it, and what each must offer.
    ("about", "location.hash='#/settings'; setTimeout(()=>b('About').click(),400)",
     "body('Application version') && /\\d+\\.\\d+\\.\\d+/.test(q('main').innerText) && "
     "q('img[alt=\"Innovative AI Solutions logo\"]')?.naturalWidth>0"),
    ("licence", "b('Licensing and updates').click()", "body('Installation ID') && b('Import licence')"),
    ("storage", "b('Storage').click()", "q('[aria-label=\"Storage used\"]')"),
    ("palette", "window.dispatchEvent(new KeyboardEvent('keydown',{key:'k',ctrlKey:true,bubbles:true}))",
     "document.activeElement===q('[aria-label=\"Search commands\"]')"),
    ("palette-search", "fill('Search commands','Lock a file')",
     "document.querySelectorAll('#palette-list [role=option]').length===1"),
    ("palette-go", "q('[aria-label=\"Search commands\"]').dispatchEvent("
     "new KeyboardEvent('keydown',{key:'Enter',bubbles:true}))", "location.hash==='#/locker' && !q('.palette')"),
    ("screen-locker", "void 0", "heading('Secure Locker') && b('Choose a file to lock')"),
    ("screen-pdf", "location.hash='#/pdf'", "heading('PDF Studio') && "
     "document.querySelectorAll('main input[type=radio]').length>=14"),
    ("screen-ocr", "location.hash='#/ocr'", "heading('Document OCR') && !q('main [role=alert]')"),
    ("screen-translator", "location.hash='#/translator'", "heading('Translator') && !q('main [role=alert]')"),
    ("screen-jobs", "location.hash='#/jobs'", "heading('Jobs') && body('Back up application data')"),
    ("screen-recent", "location.hash='#/recent'", "heading('Recent') && b('Pin starter.xlsx')"),
    ("recent-search", "fill('Search recent files','pptx')", "b('Pin starter.pptx') && !b('Pin starter.xlsx')"),
]


def live_steps() -> list[tuple[str, str, str]]:
    """The three editors as a person uses them, with saving, recovery, the dashboard, zoom and a slide show."""
    steps = [
        ("writer-open", "location.hash='#/writer'", "ready()"),
        ("type", "fill('LibreOffice keyboard input','Office report भारत')", "ready()"),
        ("select", "b('Select all').click()", "ready()"),
        ("bold", "b('Bold').click()", "ready() && b('Bold').getAttribute('aria-pressed')==='true'"),
        ("undo", "if (b('Undo').disabled) return 'busy'; b('Undo').click()",
         "ready() && b('Bold').getAttribute('aria-pressed')==='false'"),
        ("redo", "if (b('Redo').disabled) return 'busy'; b('Redo').click()",
         "ready() && b('Bold').getAttribute('aria-pressed')==='true'"),
        ("font-menu", "q('[aria-label=\"Font family\"]').click()", "b('Times New Roman')"),
        ("font", "b('Times New Roman').click()", "ready() && family().includes('Times New Roman')"),
        ("size", "choose('Font size','22')",
         """ready()&&q('[aria-label="Font size"]').value==='22' && family().includes('Times New Roman')"""),
        ("line", "key('ArrowRight');key('Enter')", "ready()"),
        ("writer", "tab('Insert').click(); setTimeout(()=>{q('#rb-panel [data-op=\"table\"]').click();"
         "setTimeout(()=>b('Insert 3 × 3').click(),200)},300)", "ready() && tab('Table Tools')"),
        ("file", "tab('File').click()", "b('Save as DOCX')"),
        ("docx", "b('Save as DOCX').click()", "title().includes('sample.docx')"),
        ("calc-open", "location.hash='#/sheets'", "tab('Formulas') && ready()"),
        ("find", "b('Find and replace').click()", "b('Replace all')"),
        ("search-term", "fill('Find text','Item')", "q('[aria-label=\"Find text\"]').value==='Item'"),
        ("dismiss", "q('[aria-label=\"Close search\"]').click()", "!b('Replace all')"),
        ("enter", r"fill('Cell entry','Item')", "entry().value==='Item'"),
        ("cell", "b('Apply').click()", "ready()"),
        ("sheets", "fill('LibreOffice keyboard input','12')", "entry().value==='12'"),
        ("apply", "b('Apply').click()", "ready()"),
        ("add-sheet", "b('New worksheet').click()", "b('Add sheet')"),
        ("name-sheet", "fill('Worksheet name','Budget')", "!b('Add sheet').disabled"),
        ("budget", "b('Add sheet').click()", "ready() && b('Budget')?.getAttribute('aria-current')==='page'"),
        ("budget-value", "fill('Cell entry','भारत')", "entry().value==='भारत'"),
        ("commit-budget", "b('Apply').click()", "ready()"),
        ("open-builder", "b('Formula Builder').click()", "q('.sheet-builder[open]')"),
        ("range", "b('Build formula').click()", "q('.formula-result code')?.textContent==='=SUM(B2:B50)'"),
        ("remember", "b('Favorite').click()", "b('Remove favorite')"),
        ("put-formula", "b('Insert into active cell').click()", "ready() && !q('.sheet-builder[open]')"),
        ("sheet-back", "b('Sheet1').click()", "ready() && b('Sheet1')?.getAttribute('aria-current')==='page'"),
        ("sheet-again", "b('Budget').click()", "ready() && b('Budget')?.getAttribute('aria-current')==='page'"),
        ("sheet-value", "key('ArrowUp')", "ready() && entry().value==='भारत'"),
        ("sheet-sum", "key('ArrowDown')", "ready() && entry().value.includes('SUM')"),
        ("sheet-file", "tab('File').click()", "b('Save as XLSX')"),
        ("xlsx", "b('Save as XLSX').click()", "title().includes('sample.xlsx')"),
        ("slides-open", "location.hash='#/slides'", "b('Duplicate') && ready()"),
        ("slides", "b('Duplicate').click()", "ready() && q('.lok-properties').innerText.includes('2 of 2')"),
        ("moved-up", "b('Move up').click()", "ready() && q('.lok-properties').innerText.includes('1 of 2')"),
        ("show-tab", "tab('Slide Show').click()", "b('Present')"),
        ("show", "b('Present').click()", "q('.lok-show[open]')"),
        ("show-key", "q('.lok-show').dispatchEvent(new KeyboardEvent('keydown',{key:'End',bubbles:true}))",
         "ready() && q('.lok-show span').innerText==='2 / 2'"),
        ("show-key-back", "q('.lok-show').dispatchEvent(new KeyboardEvent('keydown',{key:'PageUp',bubbles:true}))",
         "ready() && q('.lok-show span').innerText==='1 / 2'"),
        ("next-slide", "b('Next').click()", "ready() && q('.lok-show span').innerText==='2 / 2'"),
        ("exit-show", "b('End show').click()", "!q('.lok-show')"),
        ("slide-file", "tab('File').click()", "b('Save as PPTX')"),
        ("pptx", "b('Save as PPTX').click()", "title().includes('sample.pptx')"),
        ("export-pdf", "b('Save as PDF').click()", "ready() && document.body.innerText.includes('sample.pdf')"),
        ("tabs-fit", "void 0", "q('.editor-tabs').scrollWidth <= q('.editor-tabs').clientWidth+1"),
        ("back", "location.hash='#/writer'", "ready() && title().includes('sample.docx')"),
        ("history", "location.hash='#/recent'", "b('Pin sample.docx') && b('Pin sample.pdf')"),
        ("pinned", "b('Pin sample.docx').click()", "b('Unpin sample.docx')"),
        ("gallery", "location.hash='#/templates'", """q('[aria-label="Search templates"]')"""),
        ("builder", "location.hash='#/formula'", "b('Build formula') && b('Remove favorite')"),
        ("reuse", "b('Reuse =SUM(B2:B50)').click()", "b('Build formula')"),
        ("clear-ranges", "b('Clear session formulas').click()", "!b('Remove favorite')"),
    ]
    steps[11:11] = [  # after undo, redo, the font and the table
        ("image", "b('Insert image').click()", "ready()"),
        ("toolbar", "tab('Layout').click()",
         "q('.lok-tools').scrollHeight <= q('.lok-tools').clientHeight+1"),
        ("spacing", "tab('Home').click(); setTimeout(()=>{q('#rb-panel [data-op=\"spacing\"]').click();"
         "setTimeout(()=>{b('Double').click();window.spaced=1},200)},300)", "window.spaced && ready()"),
        ("autosaved", "void 0", "ready() && q('.mac-info').innerText.includes('Autosaved')"),
        ("file-tab", "tab('File').click()", "b('Close document')"),
        ("close-live", "b('Close document').click()", "b('Discard changes')"),
        ("close-confirm", "b('Discard changes').click()", "b('Reopen live export')"),
        ("recovery", "location.hash='#/recovery'", "b('Restore live copy') && !b('Restore live copy').disabled"),
        ("restored", "b('Restore live copy').click()", "ready() && q('.mac-info').innerText.includes('Restored')"),
    ]
    steps[1:1] = [
        ("shortcut", """q('.lok-input').dispatchEvent(new KeyboardEvent('keydown',
            {key:'B',bubbles:true,metaKey:true,shiftKey:true,cancelable:true}))""", "q('.dashboard-drawer[open]')"),
        ("active-link", "void 0", """document.activeElement===q('.sidebar a[aria-current="page"]')
            && b('Open dashboard').getAttribute('aria-expanded')==='true'"""),
        ("small-drawer", "void 0", """sized(520,560) && labels().length===16
            && labels().every(el=>el.offsetWidth>10 && getComputedStyle(el).clipPath==='none')
          && b('Pin dashboard').offsetHeight>0&&b('Pin dashboard').getBoundingClientRect().bottom<=innerHeight"""),
        ("last-link", "navigate('End')", "document.activeElement.hash==='#/settings'"),
        ("wrap-down", "navigate('ArrowDown')", "document.activeElement.hash==='#/home'"),
        ("wrap-up", "navigate('ArrowUp')", "document.activeElement.hash==='#/settings'"),
        ("first-link", "navigate('Home')", "document.activeElement.hash==='#/home'"),
        ("wide-drawer", "void 0", "sized(1220,700) && drawerVisible()"),
        ("shortcut-clean", "b('Close dashboard').click()",
         "ready() && !title().includes('•') && !q('.dashboard-drawer[open]')"),
        ("drawer", "b('Open dashboard').click()", "drawerVisible()"),
        ("filter", "fill('Filter dashboard','PDF Studio')",
         "labels().length===1 && labels()[0].innerText==='PDF Studio'"),
        ("filter-clear", "fill('Filter dashboard','')", "labels().length===16"),
        ("pin", "b('Pin dashboard').click()", "b('Hide dashboard')"),
        ("collapse", "b('Collapse the menu').click()", "b('Expand the menu')"),
        ("expand-menu", "b('Expand the menu').click()", "b('Collapse the menu')"),
        ("unpin", "b('Hide dashboard').click()", "b('Open dashboard')"),
        ("context", """q('.lok-tile').dispatchEvent(new MouseEvent('contextmenu',
            {bubbles:true,cancelable:true,clientX:380,clientY:250}))""",
         "q('.lok-context[open]') && document.activeElement===q('.lok-context button')"),
        ("context-close", "q('.lok-context').close()", "!q('.lok-context[open]')"),
        ("autosave-off", "b('AutoSave').click()", "b('AutoSave').getAttribute('aria-checked')==='false'"),
        ("autosave-on", "b('AutoSave').click()", "b('AutoSave').getAttribute('aria-checked')==='true'"),
        ("design", "tab('Design').click()", "b('Heading 1')"),
        ("view-tab", "tab('View').click()", "b('Zoom in')"),
        ("zoom", "b('Zoom in').click()", "q('.lok-scroll').dataset.zoom==='110'"),
        ("reset-zoom", "b('110%').click()", "q('.lok-scroll').dataset.zoom==='100'"),
        ("home-tab", "tab('Home').click()", "b('Bold')"),
        ("fold", "b('Collapse ribbon').click()", "q('#rb-panel').hidden"),
        ("expand", "b('Expand ribbon').click()", "!q('#rb-panel').hidden"),
    ]
    return steps


def perf_tour() -> list[tuple[str, str, str]]:
    """Times that a person would notice, taken in the page: from the action to the frame after the change."""
    rules = """
    window.finish=(name,list,limit)=>{list.sort((a,b)=>a-b);
        const at=p=>Math.round(list[Math.min(list.length,Math.ceil(p*list.length))-1]);
        const how=document.hidden?' (screen locked: until layout, not painted)':'';
        window.measured=`${name} n=${list.length} p50=${at(.5)} p95=${at(.95)} max=${at(1)} ms${how}`;
        window.good=at(.95)<=limit;};
    // With the screen locked nothing is painted. Then the time ends when the page is laid out, and the result says so.
    window.frame=()=>new Promise(r=>{ if(!document.hidden) return requestAnimationFrame(()=>setTimeout(r,0));
        document.body.getBoundingClientRect(); const c=new MessageChannel();
        c.port1.onmessage=()=>r(); c.port2.postMessage(0);});
    window.until=async test=>{const end=performance.now()+8000; while(!test()&&performance.now()<end) await frame();};
    window.tile=()=>q('.lok-tile img')?.src||'';
    window.again=async(times,limit,name,act)=>{window.measured='';const list=[];
        for(let i=0;i<times;i++){const was=tile(),t=performance.now();
        act(i); await until(()=>tile()!==was); await frame(); list.push(performance.now()-t);
            await until(ready);} finish(name,list,limit);};
    window.keys=(value,kind='input')=>{const t=q('.lok-input'); t.focus(); t.value=value;
        t.dispatchEvent(new InputEvent(kind,{bubbles:true}));};
    """
    pages = "['templates','recent','formula','pdf','jobs','locker','settings','home']"
    return [
        ("home", "location.hash='#/home'", "q('h1')"),
        ("settled", "setTimeout(()=>{window.settled=1},4000)", "window.settled"),
        ("rules", rules, "window.finish"),
        ("navigation", f"""(async()=>{{const list=[]; for(let i=0;i<5;i++) for(const page of {pages}){{
            const was=q('h1')?.innerText,t=performance.now(); location.hash='#/'+page;
            await until(()=>q('h1')&&q('h1').innerText!==was); await frame();
            const took=performance.now()-t; list.push(took);
            if(took>150) window.slow=(window.slow||'')+' '+page+':'+Math.round(took);}}
            finish('navigation',list,300);}})()""", "window.measured && window.measured+(window.slow||'')"),
        ("writer", "window.measured=''; location.hash='#/writer'", "ready() && tab('Home')"),
        ("typing", "again(40,250,'typing to picture',i=>keys('abcdefghij'[i%10]))", "window.measured"),
        ("long", "window.measured=''; const d=new DataTransfer(); d.setData('text/plain',Array.from({length:900},"
         "(_,i)=>'Line '+i+' of a long synthetic document.').join('\\n')); q('.lok-input').dispatchEvent("
         "new ClipboardEvent('paste',{clipboardData:d,bubbles:true}))", "ready() && !q('[aria-busy=true]')"),
        ("scrolling", "window.measured=''; setTimeout(()=>again(20,400,'next or previous page in 900 lines',i=>"
         "[...document.querySelectorAll('.mac-info button')][i%2].click()),1500)", "window.measured"),
        ("typing-long", "window.measured=''; again(30,250,'typing in 900 lines',i=>keys('klmnopq'[i%7]))",
         "window.measured"),
    ]


def act(js: Callable[[str], str], helpers: str, action: str) -> str:
    """Does one step, once the document is not busy: while it copies itself for recovery its buttons are off, and a
    click then is lost. A draft has no Save button that could come on, so the wait is short."""
    end = time.monotonic() + 5
    busy = "if (q('.rb-access [aria-label=Save]')?.disabled) return 'busy'"
    while time.monotonic() < end:
        said = js(f"{helpers}{busy}; {action}; return 'done'; }})()")
        if said != "busy":
            return said
        time.sleep(0.1)
    return js(f"{helpers}{action}; return 'done'; }})()")
