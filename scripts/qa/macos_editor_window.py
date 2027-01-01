"""Synthetic editor interactions in the real Cocoa shell with a temporary data directory."""
import os
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

import AppKit
from PyObjCTools import AppHelper
from webview.platforms import cocoa

from engine import mac_documents
from engine.mac_bundle import bundle_paths
from ioai_launcher import __main__ as launcher
from ioai_launcher import macos

JS = """(()=>{
const q=s=>document.querySelector(s);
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
STEPS = [
    ("open", "location.hash='#/writer'", "b('Draft editor')"),
    ("draft", "b('Draft editor').click()", "q('textarea')"),
    ("writer", r"fill('Document text','Quarterly review\n\nहिन्दी परीक्षण\n\nProject update for December.')",
     "q('textarea').value.includes('हिन्दी')"),
    ("heading", "b('First line as heading').click()", "q('[data-format=heading]')"),
    ("preview", "b('LibreOffice preview').click()", "q('.mac-preview img')?.naturalWidth===960"),
    ("edit", "b('Back to editing').click()", "!q('.mac-preview')"),
    ("side", "b('Live preview').click()", "q('.mac-live')"),
    ("live", "fill('Heading','Quarterly report')", "q('.mac-live img')?.naturalWidth===960"),
    ("grid", "location.hash='#/sheets'", "b('Draft editor')"),
    ("draft-grid", "b('Draft editor').click()", "q('.mac-cells')"),
    ("first", "fill('A1','10')", "q('[aria-label=A1]').value==='10'"),
    ("second", "fill('A2','32')", "q('[aria-label=A2]').value==='32'"),
    ("select", "q('[aria-label=A3]').focus()", "q('.mac-fx strong').innerText==='A3'"),
    ("sheets", "q('[aria-label=A3]').blur(); b('Σ AutoSum').click()", "q('[aria-label=A3]').value==='42'"),
    ("target", "q('[aria-label=A4]').focus()", "q('.mac-fx strong').innerText==='A4'"),
    ("builder", "b('Formula Builder').click()", "q('.mac-builder summary')"),
    ("expand", "q('.mac-builder summary').click()", "q('.mac-builder details').open"),
    ("range", """
        const row=q('.mac-builder .formula-row'), sel=row.querySelector('select');
        sel.value='average';
        sel.dispatchEvent(new Event('change',{bubbles:true}));
        row.querySelectorAll('input').forEach((input,i)=>{
            Object.getOwnPropertyDescriptor(HTMLInputElement.prototype,'value').set.call(input,['A','1','2'][i]);
            input.dispatchEvent(new Event('input',{bubbles:true}));
        });""", "q('.mac-builder select').value==='average'"),
    ("formula", "b('Build formula').click()", "q('.formula-result code')?.textContent==='=AVERAGE(A1:A2)'"),
    ("insert", "b('Insert into active cell').click()", "q('.mac-fx input').value==='=AVERAGE(A1:A2)'"),
    ("calculate", "q('[aria-label=A4]').blur()", "q('[aria-label=A4]').value==='21'"),
    ("average", "b('Formula Builder').click()", "!q('.mac-builder') && q('[aria-label=A4]').value==='21'"),
    ("deck", "location.hash='#/slides'", "b('Draft editor')"),
    ("draft-deck", "b('Draft editor').click()", "q('.mac-slide')"),
    ("title", "fill('Slide title','Quarterly review')", "q('.mac-slide input').value==='Quarterly review'"),
    ("body", "fill('Slide text','हिन्दी परीक्षण')", "q('.mac-slide textarea').value==='हिन्दी परीक्षण'"),
    ("duplicate", "b('Duplicate').click()", "q('[aria-label=\"Slide 2\"]')"),
    ("slides", "fill('Slide title','December highlights')", "q('.mac-slide input').value==='December highlights'"),
    ("undo", "b('Undo').click()", "q('.mac-slide input').value==='Quarterly review'"),
    ("redo", "b('Redo').click()", "q('.mac-slide input').value==='December highlights'"),
    ("return", "location.hash='#/writer'", "b('Draft editor')"),
    ("return-draft", "b('Draft editor').click()", "q('textarea')?.value.includes('हिन्दी')"),
]


SETTINGS = "--settings" in sys.argv
ASSISTANT = "--assistant" in sys.argv
OFFLINE = "--offline" in sys.argv
PERF = "--perf" in sys.argv
NO_FULLSCREEN = "--no-fullscreen" in sys.argv  # macOS refuses it while the screen is locked
RIBBON = "--ribbon" in sys.argv or PERF
LIVE = ("--live" in sys.argv or RIBBON) and not OFFLINE
if LIVE:
    JS += """
    const navigate=key=>document.activeElement.dispatchEvent(new KeyboardEvent('keydown',{key,bubbles:true}));
    const labels=()=>[...document.querySelectorAll('.dashboard-drawer .nav-label')];
    const drawerVisible=()=>{
        const drawer=q('.dashboard-drawer[open]');
        return drawer && drawer.getBoundingClientRect().left===0 &&
            document.elementFromPoint(50,100)?.closest('.dashboard-drawer')===drawer;
    };
    const ready=()=>!!q('.lok-tile img') && !q('[data-op=save]')?.disabled;
    const key=key=>q('.lok-input').dispatchEvent(new KeyboardEvent('keydown',{key,bubbles:true}));
    const choose=(name,v)=>{
        const sel=q('[aria-label="'+name+'"]');
        sel.value=v;
        sel.dispatchEvent(new Event('change',{bubbles:true}));
    };
    """
    STEPS = [
        ("writer-open", "location.hash='#/writer'", "ready()"),
        ("type", "fill('LibreOffice keyboard input','Office report भारत')", "ready()"),
        ("select", "b('Select all').click()", "ready()"),
        ("bold", "b('Bold').click()", "ready() && b('Bold').getAttribute('aria-pressed')==='true'"),
        ("font", "choose('Font family','Arial')", "ready()"),
        ("size", "choose('Font size','22')",
         """ready()&&q('[aria-label="Font size"]').value==='22' && q('[aria-label="Font family"]').value==='Arial'"""),
        ("line", "key('ArrowRight');key('Enter')", "ready()"),
        ("table", "tab('Insert').click()", "b('Insert 3 × 3')"),
        ("writer", "b('Insert 3 × 3').click()", "ready()"),
        ("file", "tab('File').click()", "b('Save as DOCX')"),
        ("docx", "b('Save as DOCX').click()", "q('.editor-name').textContent.includes('sample.docx')"),
        ("calc-open", "location.hash='#/sheets'", "b('Chart') && ready()"),
        ("find", "b('Find and replace').click()", "b('Replace all')"),
        ("search-term", "fill('Find text','Item')", "q('[aria-label=\"Find text\"]').value==='Item'"),
        ("dismiss", "q('[aria-label=\"Close search\"]').click()", "!b('Replace all')"),
        ("enter", r"fill('Cell entry','Item')", "q('.mac-fx input').value==='Item'"),
        ("cell", "b('Apply').click()", "ready()"),
        ("sheets", "fill('LibreOffice keyboard input','12')", "q('.mac-fx input').value==='12'"),
        ("apply", "b('Apply').click()", "ready()"),
        ("add-sheet", "b('New worksheet').click()", "b('Add sheet')"),
        ("name-sheet", "fill('Worksheet name','Budget')", "!b('Add sheet').disabled"),
        ("budget", "b('Add sheet').click()", "ready() && b('Budget')?.getAttribute('aria-current')==='page'"),
        ("budget-value", "fill('Cell entry','भारत')", "q('.mac-fx input').value==='भारत'"),
        ("commit-budget", "b('Apply').click()", "ready()"),
        ("open-builder", "b('Formula Builder').click()", "q('.sheet-builder[open]')"),
        ("range", "b('Build formula').click()", "q('.formula-result code')?.textContent==='=SUM(B2:B50)'"),
        ("remember", "b('Favorite').click()", "b('Remove favorite')"),
        ("put-formula", "b('Insert into active cell').click()", "ready() && !q('.sheet-builder[open]')"),
        ("sheet-back", "b('Sheet1').click()", "ready() && b('Sheet1')?.getAttribute('aria-current')==='page'"),
        ("sheet-again", "b('Budget').click()", "ready() && b('Budget')?.getAttribute('aria-current')==='page'"),
        ("sheet-value", "key('ArrowUp')", "ready() && q('.mac-fx input').value==='भारत'"),
        ("sheet-sum", "key('ArrowDown')", "ready() && q('.mac-fx input').value.includes('SUM')"),
        ("sheet-file", "tab('File').click()", "b('Save as XLSX')"),
        ("xlsx", "b('Save as XLSX').click()", "q('.editor-name').textContent.includes('sample.xlsx')"),
        ("slides-open", "location.hash='#/slides'", "b('Duplicate') && ready()"),
        ("slides", "b('Duplicate').click()", "ready() && q('.lok-properties').innerText.includes('2 of 2')"),
        ("moved-up", "b('Move up').click()", "ready() && q('.lok-properties').innerText.includes('1 of 2')"),
        ("show", "b('Present').click()", "q('.lok-show[open]')"),
        ("next-slide", "b('Next').click()", "ready() && q('.lok-show span').innerText==='2 / 2'"),
        ("exit-show", "b('End show').click()", "!q('.lok-show')"),
        ("slide-file", "tab('File').click()", "b('Save as PPTX')"),
        ("pptx", "b('Save as PPTX').click()", "q('.editor-name').textContent.includes('sample.pptx')"),
        ("export-pdf", "b('Save as PDF').click()", "ready()"),
        ("tabs-fit", "void 0", "q('.editor-tabs').scrollWidth <= q('.editor-tabs').clientWidth+1"),
        ("back", "location.hash='#/writer'", "ready() && q('.editor-name').textContent.includes('sample.docx')"),
        ("history", "location.hash='#/recent'", "b('Pin sample.docx') && b('Pin sample.pdf')"),
        ("pinned", "b('Pin sample.docx').click()", "b('Unpin sample.docx')"),
        ("gallery", "location.hash='#/templates'", """q('[aria-label="Find a sheet or deck"]')"""),
        ("builder", "location.hash='#/formula'", "b('Build formula') && b('Remove favorite')"),
        ("reuse", "b('Reuse =SUM(B2:B50)').click()", "b('Build formula')"),
        ("clear-ranges", "b('Clear session formulas').click()", "!b('Remove favorite')"),
    ]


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
            ("fullscreen", f"window.tall=innerHeight; {op % 'fullscreen'}", "innerHeight>window.tall+50"),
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


def run(root: Path) -> int:
    global JS
    app = Path(os.environ["IOAI_TEST_BUNDLE"]).resolve(strict=True)
    launcher.DEFAULT_UI_DIRECTORY = app / "Contents/Resources/ui"
    mac_documents.paths = lambda: bundle_paths(app)
    if os.environ.get("IOAI_TEST_HELPER"):
        helper = Path(os.environ["IOAI_TEST_HELPER"]).resolve(strict=True)
        mac_documents.paths = lambda: (helper, bundle_paths(app)[1])
        launcher.DEFAULT_UI_DIRECTORY = Path("apps/frontend/dist").resolve()
    if SETTINGS:
        sys.frozen = True
        sys._MEIPASS = str(app / "Contents/Frameworks")
        sys.executable = str(app / "Contents/MacOS/Innovative Office AI")
        JS += """
        const body=txt=>document.body.innerText.includes(txt);
        const radio=i=>document.querySelectorAll('input[name=theme]')[i];
        const theme=t=>document.documentElement.dataset.theme===t && body('This choice is saved.');
        """
        STEPS[:] = [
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
            ("filtered", "fill('Find a sheet or deck','Monthly')",
             "b('Use Monthly budget') && !b('Use Training presentation')"),
            ("new-budget", "b('Use Monthly budget').click()", "q('[aria-label=A1]')?.value==='Category'"),
            ("budget-edit", "fill('B2','123')", "q('[aria-label=B6]')?.value==='123'"),
            ("budget-save", "b('Save as XLSX').click()", "body('Saved starter.xlsx')"),
            ("templates-again", "location.hash='#/templates'", "b('Use Training presentation')"),
            ("training", "b('Use Training presentation').click()", "b('Slide 5')"),
            ("training-edit", "fill('Slide title','Training भारत')", "q('.mac-slide input').value==='Training भारत'"),
            ("training-save", "b('Save as PPTX').click()", "body('Saved starter.pptx')"),
            ("macro-policy", "location.hash='#/macros'", "body('Macros in your documents are switched off')"),
        ]
    elif ASSISTANT:
        from shutil import copytree

        sys.frozen = True
        sys._MEIPASS = str(app / "Contents/Frameworks")
        sys.executable = str(app / "Contents/MacOS/Innovative Office AI")
        models = Path(os.environ["IOAI_TEST_MODELS"]).resolve(strict=True)
        copytree(models.with_name("assistant-models-lite"), root / "assistant-models-lite", symlinks=True)
        (root / "note.txt").write_text("The project code is PINE42.", encoding="utf-8")
        JS += """
        const ask=()=>[...document.querySelectorAll('.ai-tasks label')].find(x=>x.innerText.includes('Ask a document'));
        const model=()=>document.querySelectorAll('.ai-box select')[1];
        const put=(el,v)=>{
            Object.getOwnPropertyDescriptor(Object.getPrototypeOf(el),'value').set.call(el,v);
            el.dispatchEvent(new Event(el.tagName==='SELECT'?'change':'input',{bubbles:true}));
        };
        """
        STEPS[:] = [
            ("local-ai", "location.hash='#/ai'", "b('Attach a TXT file') && ask()"),
            ("question", "ask().click()", "ask().querySelector('input').checked"),
            ("attach", "b('Attach a TXT file').click()", "q('.ai-attachment')?.innerText.includes('note.txt')"),
            ("lite", "put(model(),'lite')", "model().value==='lite'"),
            ("enter", "put(q('.ai-box textarea'),'What is the project code?')", "!b('Send').disabled"),
            ("answer", "b('Send').click()", "q('.ai-history-open') && document.body.innerText.includes('PINE42')"),
            ("clear", "b('New conversation').click()", "!document.body.innerText.includes('PINE42')"),
            ("recall", "q('.ai-history-open').click()", "document.body.innerText.includes('PINE42')"),
        ]
    elif OFFLINE:
        import macos_offline_tools as tools

        sys.frozen = True
        sys._MEIPASS = str(app / "Contents/Frameworks")
        sys.executable = str(app / "Contents/MacOS/Innovative Office AI")
        JS += tools.prepare(root)
        STEPS[:] = tools.STEPS
    elif LIVE:
        from PIL import Image

        sys.frozen = True
        sys._MEIPASS = str(app / "Contents/Frameworks")
        sys.executable = str(app / "Contents/MacOS/Innovative Office AI")
        Image.new("RGB", (120, 80), "#407be2").save(root / "test.png")
        STEPS[9:9] = [
            ("image", "b('Insert image').click()", "ready()"),
            ("toolbar", "tab('Layout').click()",
             "b('Double spacing') && q('.lok-tools').scrollHeight <= q('.lok-tools').clientHeight+1"),
            ("spacing", "b('Double spacing').click()", "ready()"),
            ("autosaved", "void 0", "ready() && q('.mac-info').innerText.includes('Autosaved')"),
            ("file-tab", "tab('File').click()", "b('Close document')"),
            ("close-live", "b('Close document').click()", "b('Discard changes')"),
            ("close-confirm", "b('Discard changes').click()", "b('Reopen live export')"),
            ("recovery", "location.hash='#/recovery'", "b('Restore live copy') && !b('Restore live copy').disabled"),
            ("restored", "b('Restore live copy').click()", "ready() && q('.mac-info').innerText.includes('Restored')"),
        ]
        STEPS[1:1] = [
            ("shortcut", """q('.lok-input').dispatchEvent(new KeyboardEvent('keydown',
                {key:'B',bubbles:true,metaKey:true,shiftKey:true,cancelable:true}))""", "q('.dashboard-drawer[open]')"),
            ("active-link", "void 0", """document.activeElement===q('.sidebar a[aria-current="page"]')
                && b('Open dashboard').getAttribute('aria-expanded')==='true'"""),
            ("small-drawer", "void 0", """innerWidth===520 && innerHeight===560 && labels().length===16
                && labels().every(el=>el.offsetWidth>10 && getComputedStyle(el).clipPath==='none')
              && b('Pin dashboard').offsetHeight>0&&b('Pin dashboard').getBoundingClientRect().bottom<=innerHeight"""),
            ("last-link", "navigate('End')", "document.activeElement.hash==='#/settings'"),
            ("wrap-down", "navigate('ArrowDown')", "document.activeElement.hash==='#/home'"),
            ("wrap-up", "navigate('ArrowUp')", "document.activeElement.hash==='#/settings'"),
            ("first-link", "navigate('Home')", "document.activeElement.hash==='#/home'"),
            ("wide-drawer", "void 0", "innerWidth===1220 && innerHeight===700 && drawerVisible()"),
            ("shortcut-clean", "b('Close dashboard').click()",
             "ready() && !q('.editor-name').innerText.includes('•') && !q('.dashboard-drawer[open]')"),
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
        if RIBBON:
            STEPS[:] = perf_tour() if PERF else [
                step for step in ribbon_tour() if not (NO_FULLSCREEN and "fullscreen" in step[0])]
    else:
        for i in reversed(range(len(STEPS))):
            if STEPS[i][2] == "b('Draft editor')":
                name, action, _ = STEPS[i]
                STEPS[i] = (name, action, "tab('File')")
                STEPS.insert(i+1, (name+"-file", "tab('File').click()", "b('Draft editor')"))
    report = Path("reports/desktop/screens") if LIVE else Path("reports/platform/editor")
    if RIBBON:
        report = Path("reports/desktop/ribbon")
    if OFFLINE:
        report = Path("reports/offline/screens")
    report.mkdir(parents=True, exist_ok=True)
    original = macos._queue_native_application_load
    passed = []

    def load(window: Any) -> None:
        if SETTINGS:
            from core import document_views

            document_views.set_save_picker(lambda ext: str(root / ("starter" + ext)))
        elif ASSISTANT:
            from core import document_views

            document_views.set_text_picker(lambda: str(root / "note.txt"))
        elif OFFLINE:
            tools.pickers(root)
        elif LIVE:
            from core import document_views

            document_views.set_image_picker(lambda: str(root / "test.png"))
            document_views.set_save_picker(lambda ext: str(root / ("sample" + ext)))
        print("QA load requested", flush=True)
        original(window)

        def start() -> None:
            view = cocoa.BrowserView.instances[window.uid].webview
            view.window().setContentSize_((1220, 700 if LIVE else 775))
            if LIVE:
                minimum = view.window().contentMinSize()
                if (minimum.width, minimum.height) != (520, 560):
                    raise AssertionError(f"Unexpected Cocoa content minimum {minimum}")
                print("PASS native minimum", flush=True)
            view.window().setTitle_("Editor checks · Temporary synthetic documents")
            if LIVE or OFFLINE or ASSISTANT or SETTINGS:
                view.window().orderFront_(None)
            else:
                view.window().orderBack_(None)

            def step(index: int) -> None:
                if index == len(STEPS):
                    window.destroy()
                    return
                name, action, check = STEPS[index]
                if name == "small-drawer":
                    view.window().setContentSize_((520, 560))
                elif name == "wide-drawer":
                    view.window().setContentSize_((1220, 700))
                if name in ("small-drawer", "wide-drawer"):
                    print(name, view.bounds().size, flush=True)
                started = time.monotonic()
                deadline = started + 60

                def snapshot(image: Any, error: Any) -> None:
                    if error or image is None:
                        print("Snapshot failed", name, flush=True)
                        window.destroy()
                        return
                    bitmap = AppKit.NSBitmapImageRep.imageRepWithData_(image.TIFFRepresentation())
                    png = bitmap.representationUsingType_properties_(AppKit.NSBitmapImageFileTypePNG, {})
                    (report / (name + ".png")).write_bytes(bytes(png))
                    if name in passed:
                        step(index + 1)
                    else:
                        window.destroy()

                def capture() -> None:
                    view.takeSnapshotWithConfiguration_completionHandler_(None, snapshot)

                def poll() -> None:
                    view.evaluateJavaScript_completionHandler_(
                        JS + "const r=(" + check + "); return typeof r==='string'?r:!!r})()", checked)

                def checked(value: Any, error: Any) -> None:
                    if error or time.monotonic() > deadline:
                        print("FAIL", name, error, flush=True)
                        capture()
                    elif not value:
                        AppHelper.callLater(0.2, poll)
                    else:
                        print("PASS", name, round(time.monotonic() - started, 3),
                              value if isinstance(value, str) else "", flush=True)
                        passed.append(name)
                        if RIBBON or name in (
                            "budget-edit", "training-edit",
                            "home", "white", "midnight", "system", "diagnostics", "completed", "macro-policy",
                            "range", "answer", "recall", "pinned", "gallery", "builder", "pptx",
                            "pdf-preview", "pdf-result", "ocr-text", "hindi", "translated", "unlocked",
                            "small-drawer", "last-link", "wide-drawer", "collapse", "context", "filter",
                            "size", "budget", "sheet-value",
                            "heading", "sheets", "slides-open", "slides", "preview", "live", "average", "writer",
                            "home-tab", "drawer", "image", "toolbar", "show", "search-term", "recovery", "restored",
                        ):
                            AppHelper.callLater(0.4, capture)
                        else:
                            AppHelper.callLater(0.2, step, index + 1)

                view.evaluateJavaScript_completionHandler_(JS + action + "})()", checked)

            step(0)

        def checked_start() -> None:
            try:
                start()
            except Exception:
                import traceback

                traceback.print_exc()
                window.destroy()

        AppHelper.callLater(2, checked_start)

    macos._queue_native_application_load = load
    if LIVE or ASSISTANT:
        import secrets

        import Security as sec

        from engine import assistant_history, mac_checkpoints

        service = "com.innovativeofficeai.test." + secrets.token_hex(16)
        if ASSISTANT:
            assistant_history._MAC_SERVICE = service
        else:
            mac_checkpoints._SERVICE = service
        try:
            result = launcher.main(["--data-dir", str(root)])
        finally:
            sec.SecItemDelete({sec.kSecClass: sec.kSecClassGenericPassword, sec.kSecAttrService: service})
    else:
        result = launcher.main(["--data-dir", str(root)])
    if LIVE and (root / "sample.docx").exists():
        import zipfile

        with zipfile.ZipFile(root / "sample.docx") as doc:
            if (root / "test.png").exists() and not any(n.startswith("word/media/") for n in doc.namelist()):
                print("FAIL inserted image", flush=True)
                return 1
            xml = doc.read("word/document.xml").decode()
            if not all(tag in xml for tag in ("Office report", "भारत", "Arial", '<w:tbl>', 'w:val="44"')):
                print("FAIL saved formatting", flush=True)
                return 1
            print("PASS saved formatting", flush=True)
    if LIVE and not RIBBON and not result and len(passed) == len(STEPS):
        import zipfile

        with zipfile.ZipFile(root / "sample.xlsx") as workbook:
            if (b'Budget' not in workbook.read("xl/workbook.xml")
                    or "भारत" not in workbook.read("xl/sharedStrings.xml").decode()):
                print("FAIL saved worksheets", flush=True)
                return 1
            if not any(b'SUM(B2:B50)' in workbook.read(name)
                       for name in workbook.namelist() if name.startswith("xl/worksheets/")):
                print("FAIL workbook formula", flush=True)
                return 1
            print("PASS saved worksheets and formula", flush=True)
    if OFFLINE and not result and len(passed) == len(STEPS):
        tools.verify(root)
    if SETTINGS and not result and len(passed) == len(STEPS):
        import sqlite3
        import zipfile
        from contextlib import closing

        from core import app_settings

        with zipfile.ZipFile(root / "starter.xlsx") as book:
            first = book.read("xl/worksheets/sheet1.xml")
            if b"SUM(B2:B5)" not in first or b"123" not in first:
                raise AssertionError("Saved budget does not contain the edited value and total formula")
        with zipfile.ZipFile(root / "starter.pptx") as slides:
            title = slides.read("ppt/slides/slide1.xml").decode()
            if "भारत" not in title or "ppt/slides/slide5.xml" not in slides.namelist():
                raise AssertionError("Saved training presentation does not contain edited title and five slides")
        print("PASS budget and training exports", flush=True)
        database, = (root / "backups").glob("app-*.sqlite3")
        with closing(sqlite3.connect(database.as_uri() + "?mode=ro", uri=True)) as connection:
            if connection.execute("PRAGMA integrity_check").fetchone() != ("ok",):
                raise AssertionError("Backup is not intact")
        if app_settings.load(root).theme != "system":
            raise AssertionError("Theme was not retained")
        print("PASS local settings and SQLite backup integrity", flush=True)
    if LIVE and not RIBBON and not result and len(passed) == len(STEPS):
        with zipfile.ZipFile(root / "sample.pptx") as slides:
            if "ppt/slides/slide2.xml" not in slides.namelist():
                return 1
        if not (root / "sample.pdf").read_bytes().startswith(b"%PDF-"):
            return 1
        print("PASS saved presentation and PDF", flush=True)
    if not result and len(passed) == len(STEPS):
        from shutil import copyfile

        for stem in ("sample.docx", "sample.xlsx", "sample.pdf", "sample.pptx",
                     "starter.xlsx", "starter.pptx",
                     "scan.docx", "translation.docx", "turned.pdf", "scan.txt", "translation.txt", "scan.xlsx"):
            if (root / stem).is_file():
                copyfile(root / stem, report.parent / stem)
    return result or int(len(passed) != len(STEPS))


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="office-editor-") as directory:
        sys.exit(run(Path(directory).resolve()))
