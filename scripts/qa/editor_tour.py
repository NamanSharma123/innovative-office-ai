"""The tour of every tab of the three editors, shared by the Mac and Ubuntu window checks: (name, action, check)."""

import re
import sys
import time
import zipfile
from collections.abc import Callable
from pathlib import Path

# The size the window gets before these steps.
SIZES = {"small-drawer": (520, 560), "wide-drawer": (1220, 700),
         "small-ribbon": (620, 600), "wide-ribbon": (1220, 700)}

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
const op=name=>q('#rb-panel [data-op="'+name+'"]');
const on=name=>op(name)?.getAttribute('aria-pressed')==='true';
// Opens a tab, then a menu of it, and chooses an entry. `did` says when that is over; the document may still work.
const pick=(page,menu,act)=>{
    window.picked=''; if (page) tab(page).click();
    setTimeout(()=>{ op(menu).click(); setTimeout(()=>{ act(); window.picked=menu; },250); },300);
};
const did=menu=>window.picked===menu && ready();
const ask=(v,action)=>{
    const t=q('.rb-ask input');
    Object.getOwnPropertyDescriptor(HTMLInputElement.prototype,'value').set.call(t,v);
    t.dispatchEvent(new Event('input',{bubbles:true}));
    setTimeout(()=>{ b(action).click(); window.asked=v; },100);
};
const quick=name=>q('.rb-access [aria-label="'+name+'"]');
const tick=name=>[...document.querySelectorAll('dialog[open] label')].find(t=>t.innerText.trim()===name)
    .querySelector('input').click();
"""

# One second of two plain colours, 160 x 120, H.264 in MP4: made for this check with macOS's own encoder.
CLIP = (
    "AAAAHGZ0eXBtcDQyAAAAAWlzb21tcDQxbXA0MgAAAAFtZGF0AAAAAAAAAnsAAAA2BgUtR1ZK3FxMQz+U78URPNFDqAEAAAMAAQMAAAMAAQIA"
    "AE4gCwAAAwAAAwAAAwBGDAORRwGAAAAAiiW4IAEv//+CKKA+OAAejgD4f/4Iop8cAAQEY4AAgHXu++++++/w//wRAgFfHAANxwABAVvqCFU7"
    "rrrrrrrrpggrqCGnrrrrrrrrpggrqCGnrrrrrrrrpggrqCGnrrrrrrrrpggrqCGnrrrrrrrrpggrqCGnrrrrrrrrpggrqCGnrrrrrrrrpggr"
    "wAAAADsh4QQEPiwOmJ4iJ1/qs/EH+b/6rPxB/m8/6rPxB/m8/6rPxB/m8/6rPxB/m8/6rPxB/m8/6rPxB/m8/AAAAC8h4ggO6jeI4ibz/qs/"
    "n4n/VZ/PxP+qz+fif9Vn8/E/6rP5+J/1Wfz8T/qs/n4n4AAAAC8h4wwM7jeI4j/VUfz8R/qqP5+I/1VH8/Ef6qj+fiP9VR/PxH+qo/n4j/VU"
    "fz8R8AAAAC0h5BAbkjeI5/9VZ/Pz/6qz+fn/1Vn8/P/qrP5+f/VWfz8/+qs/n5/9VZ/Pz/AAAAAlIeUUeYRzf6qU/N/qpT83+qlPzf6qU/N/"
    "qpT83+qlPzf6qU/N8AAAACUh5hh5xHL/qpj8v+qmPy/6qY/L/qpj8v+qmPy/6qY/L/qpj8vwAAAAJSHnHHiBHJ/qpz8n+qnPyf6qc/J/qpz8"
    "n+qnPyf6qc/J/qpz8nwAAAAlIeggeJEd/6qIP3/qog/f+qiD9/6qIP3/qog/f+qiD9/6qIP38AAAACUh6SR4oR1/qok/X+qiT9f6qJP1/qok"
    "/X+qiT9f6qJP1/qok/XwAAAC5m1vb3YAAABsbXZoZAAAAADnXkBk515AZAAAAlgAAAJYAAEAAAEAAAAAAAAAAAAAAAABAAAAAAAAAAAAAAAA"
    "AAAAAQAAAAAAAAAAAAAAAAAAQAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAIAAAJydHJhawAAAFx0a2hkAAAAAedeQGTnXkBkAAAA"
    "AQAAAAAAAAJYAAAAAAAAAAAAAAAAAAAAAAABAAAAAAAAAAAAAAAAAAAAAQAAAAAAAAAAAAAAAAAAQAAAAACgAAAAeAAAAAAAJGVkdHMAAAAc"
    "ZWxzdAAAAAAAAAABAAACWAAAAAAAAQAAAAAB6m1kaWEAAAAgbWRoZAAAAADnXkBk515AZAAAAlgAAAJYVcQAAAAAADFoZGxyAAAAAAAAAAB2"
    "aWRlAAAAAAAAAAAAAAAAQ29yZSBNZWRpYSBWaWRlbwAAAAGRbWluZgAAABR2bWhkAAAAAQAAAAAAAAAAAAAAJGRpbmYAAAAcZHJlZgAAAAAA"
    "AAABAAAADHVybCAAAAABAAABUXN0YmwAAACbc3RzZAAAAAAAAAABAAAAi2F2YzEAAAAAAAAAAQAAAAAAAAAAAAAAAAAAAAAAoAB4AEgAAABI"
    "AAAAAAAAAAEAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAY//8AAAAhYXZjQwFCAAv/4QAKJ0IAC6tBgjwjKgEABCjOPIAAAAAK"
    "ZmllbAEAAAAACmNocm0AAAAAABhzdHRzAAAAAAAAAAEAAAAKAAAAPAAAABRzdHNzAAAAAAAAAAEAAAABAAAAFnNkdHAAAAAAIBAQEBAQEBAQ"
    "EAAAABxzdHNjAAAAAAAAAAEAAAABAAAACgAAAAEAAAA8c3RzegAAAAAAAAAAAAAACgAAAMgAAAA/AAAAMwAAADMAAAAxAAAAKQAAACkAAAAp"
    "AAAAKQAAACkAAAAUc3RjbwAAAAAAAAABAAAALA==")
# Played to the end, silent and in a video element because nobody pressed a button: a browser asks for both.
PLAYED = [
    ("sound-played", "window.ended=0; const w=new Uint8Array(4044), v=new DataView(w.buffer);"
     "[...'RIFF'].forEach((c,i)=>w[i]=c.charCodeAt(0)); v.setUint32(4,4036,true);"
     "[...'WAVEfmt '].forEach((c,i)=>w[8+i]=c.charCodeAt(0)); v.setUint32(16,16,true); v.setUint16(20,1,true);"
     "v.setUint16(22,1,true); v.setUint32(24,8000,true); v.setUint32(28,8000,true); v.setUint16(32,1,true);"
     "v.setUint16(34,8,true); [...'data'].forEach((c,i)=>w[36+i]=c.charCodeAt(0)); v.setUint32(40,4000,true);"
     "w.fill(128,44); const a=document.createElement('video');"
     "a.src=URL.createObjectURL(new Blob([w],{type:'audio/wav'}));"
     "a.muted=true; a.onended=()=>window.ended=a.currentTime; a.play()", "window.ended>=0.45"),
    ("video-played", "window.seen=''; const v=document.createElement('video'); v.muted=true;"
     f"v.src=URL.createObjectURL(new Blob([Uint8Array.from(atob('{CLIP}'),c=>c.charCodeAt(0))],{{type:'video/mp4'}}));"
     "const c=document.createElement('canvas'), x=c.getContext('2d',{willReadFrequently:true}); let blue=false;"
     "const look=()=>{if(!v.videoWidth) return; c.width=v.videoWidth; c.height=v.videoHeight; x.drawImage(v,0,0);"
     "const p=x.getImageData(40,60,1,1).data; blue=blue||p[2]>p[0]+60}; document.body.append(v);"
     "const often=setInterval(look,40); v.onended=()=>{look(); clearInterval(often); v.remove();"
     "window.seen=[c.width,c.height,blue].join(' ')}; v.play()", "window.seen==='160 120 true'"),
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
            *([] if sys.platform == "linux" else PLAYED),  # Ubuntu's own packages have no decoder for H.264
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
// Controls that a screen reader could not announce.
const unnamed=()=>[...document.querySelectorAll('a[href],button,input,select,textarea')].filter(t=>t.offsetParent &&
    !(t.getAttribute('aria-label') || t.innerText?.trim() || t.labels?.length || t.title))
    .map(t=>t.outerHTML.slice(0,80));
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
    # The dashboard as a place to start from.
    ("home-again", "location.hash='#/home'", "heading('Home') && b('Add Lock a file with a password to favourites')"),
    ("home-names", "void 0", "unnamed().length===0 || 'error without a name: '+unnamed().slice(0,3).join(' ')"),
    ("home-pictures", "void 0", "document.querySelectorAll('.sidebar a svg').length===16 && "
     "[...document.images].every(i=>/^(data|blob):/.test(i.src) || new URL(i.src).origin===location.origin) && "
     "performance.getEntriesByType('resource').every(r=>/^(data|blob):/.test(r.name) || "
     "new URL(r.name).origin===location.origin)"),
    ("action-star", "b('Add Lock a file with a password to favourites').click()",
     "b('Remove Lock a file with a password from favourites') && "
     "q('.action-line .action-row').innerText.includes('Lock a file')"),
    ("action-go", "q('.action-line .action-row').click()", "heading('Secure Locker')"),
    ("action-kept", "location.hash='#/home'", "heading('Home') && b('Open starter.xlsx') && "
     "q('.action-line .action-row').innerText.includes('Lock a file')"),
    # Only one document of a kind is open, so the saved one is closed and then opened from the dashboard.
    ("budget-shown", "location.hash='#/sheets'", "ready() && title().includes('starter.xlsx')"),
    ("budget-menu", "tab('File').click()", "b('Close document')"),
    ("budget-closed", "b('Close document').click()", "!title().includes('starter.xlsx')"),
    ("home-last", "location.hash='#/home'", "heading('Home') && b('Open starter.xlsx')"),
    ("home-open", "b('Open starter.xlsx').click()", "ready() && tab('Formulas') && title().includes('starter.xlsx')"),
]


def command_steps() -> list[tuple[str, str, str]]:
    """Commands of the ribbon and the title bar, one of each group. `missing` then looks for them in the files."""
    return [
        ("writer-open", "location.hash='#/writer'", "ready() && tab('Home')"),
        ("type", "fill('LibreOffice keyboard input','Office report')", "ready()"),
        ("select", "b('Select all').click()", "ready()"),
        ("style", "b('Heading 1').click()", "ready() && b('Heading 1').getAttribute('aria-pressed')==='true'"),
        ("centre", "op('center').click()", "ready() && on('center')"),
        ("shortcut-italic", "q('.lok-input').dispatchEvent(new KeyboardEvent('keydown',"
         "{key:'i',ctrlKey:true,bubbles:true,cancelable:true}))", "ready() && on('italic')"),
        ("colour", "pick('','color',()=>{window.swatches=document.querySelectorAll('.rb-swatches button').length; "
         "b('Blue').click();})", "did('color') && window.swatches===12"),
        ("font-previews", "op('font').click()", "new Set([...document.querySelectorAll('.rb-drop .rb-item')]"
         ".map(t=>t.style.fontFamily)).size>=5"),
        ("font-previews-closed", "op('font').click()", "!q('.rb-drop')"),
        ("tooltips", "void 0", "[...document.querySelectorAll('#rb-panel button[data-op]')].every(t=>t.title) && "
         "/\\(.*B\\)/.test(b('Bold').title)"),
        ("new-line", "key('End'); key('Enter')", "ready()"),
        ("second", "fill('LibreOffice keyboard input','Second point')", "ready()"),
        ("bullets", "op('bullets').click()", "ready() && on('bullets')"),
        ("search", "b('Find and replace').click()", "b('Replace all')"),
        ("search-nothing", "fill('Find text','Zebra'); setTimeout(()=>b('Find next').click(),150)",
         "ready() && q('.lok-search [role=status]')?.innerText==='Not found'"),
        ("replace", "fill('Find text','Office'); fill('Replacement','Annual'); "
         "setTimeout(()=>{b('Replace all').click();window.replaced=1},150)", "window.replaced && ready()"),
        ("search-closed", "b('Close search').click()", "!b('Replace all')"),
        ("select-again", "b('Select all').click()", "ready() && !op('copy').disabled"),
        ("copy", "op('copy').click()", "ready()"),
        ("to-end", "key('End')", "ready()"),
        ("paste", "op('paste').click()", "ready()"),
        ("viewing", "choose('Editing mode','view')", "q('#rb-panel fieldset').disabled"),
        ("suggesting", "choose('Editing mode','suggest')", "ready() && !q('#rb-panel fieldset').disabled && "
         "q('[aria-label=\"Editing mode\"]').value==='suggest'"),
        ("editing", "choose('Editing mode','edit')", "ready() && q('[aria-label=\"Editing mode\"]').value==='edit'"),
        ("comment", "pick('Review','comment',()=>ask('Please check','Add'))",
         "did('comment') && window.asked==='Please check'"),
        ("landscape", "pick('Layout','orientation',()=>b('Landscape').click())", "did('orientation')"),
        ("shape", "pick('Insert','shapes',()=>b('Rectangle').click())", "did('shapes')"),
        ("leave-shape", "key('Escape')", "ready()"),
        ("pen", "tab('Draw').click(); setTimeout(()=>op('pen').click(),300)", "q('.rb-pen')"),
        # A made-up pointer cannot be captured, so the page's own call is taken away for this one drawing.
        ("stroke", """const t=q('.rb-pen'), r=t.getBoundingClientRect(); t.setPointerCapture=()=>{};
            const go=(type,i)=>t.dispatchEvent(new PointerEvent(type,{bubbles:true,button:0,pointerId:1,
                clientX:r.left+60+i*12,clientY:r.top+60+i*6}));
            ['pointerdown',...Array(8).fill('pointermove'),'pointerup'].forEach((n,i)=>setTimeout(()=>go(n,i),i*40))""",
         "!b('Add drawing').disabled"),
        ("drawing", "b('Add drawing').click()", "ready() && !q('.rb-pen')"),
        # A window that is not in front sends no event when a box loses the keyboard, so the step sends it as well.
        ("name", "fill('Document name','Yearly report'); const t=q('.editor-name'); t.blur(); "
         "t.dispatchEvent(new FocusEvent('focusout',{bubbles:true}))",
         "title()==='Yearly report' && q('.rb-name h1').textContent==='Yearly report'"),
        ("customise", "tab('View').click(); setTimeout(()=>b('Customise').click(),300)",
         "q('dialog[open][aria-label=\"Customise the ribbon\"]')"),
        ("quick-add", "tick('Italic')", "quick('Italic')"),
        ("tab-hidden", "tick('Draw')", "!tab('Draw')"),
        ("customise-reset", "b('Reset').click()", "tab('Draw') && !quick('Italic') && quick('Save')"),
        ("customise-closed", "b('Done').click()", "!q('dialog[open]')"),
        ("quick-undo", "if (quick('Undo').disabled) return 'busy'; window.undone=1; quick('Undo').click()",
         "window.undone && ready() && !quick('Redo').disabled"),
        ("quick-redo", "if (quick('Redo').disabled) return 'busy'; window.redone=1; quick('Redo').click()",
         "window.redone && ready() && quick('Redo').disabled"),
        ("small-ribbon", "tab('Home').click()", "sized(620,600) && b('More ribbon commands')"),
        ("more-commands", "b('More ribbon commands').click()", "b('Earlier ribbon commands')"),
        ("wide-ribbon", "void 0", "sized(1220,700) && ready()"),
        ("share", "q('[data-op=share]').click()", "b('Save a copy…') && b('Print…') && "
         "q('.rb-drop').innerText.includes('Nothing is uploaded')"),
        ("share-pdf", "b('Save as PDF…').click()", "ready() && document.body.innerText.includes('sample.pdf')"),
        ("writer-file", "tab('File').click()", "b('Save as DOCX')"),
        ("writer-saved", "b('Save as DOCX').click()", "title().includes('sample.docx')"),
        ("sheets-open", "location.hash='#/sheets'", "ready() && tab('Formulas')"),
        ("entry", "fill('Cell entry','1234.5')", "entry().value==='1234.5'"),
        ("entry-done", "b('Apply').click()", "ready() && entry().value===''"),
        ("entry-back", "key('ArrowUp')", "ready() && entry().value.includes('1234.5')"),
        ("currency", "tab('Home').click(); setTimeout(()=>{op('currency').click();window.money=1},300)",
         "window.money && ready()"),
        ("wrap", "op('wrap').click()", "ready()"),
        ("row-above", "pick('','addrow',()=>b('Row above').click())", "did('addrow') && entry().value===''"),
        ("row-moved", "key('ArrowDown')", "ready() && entry().value.includes('1234.5')"),
        ("sheets-file", "tab('File').click()", "b('Save as XLSX')"),
        ("sheets-saved", "b('Save as XLSX').click()", "title().includes('sample.xlsx')"),
        ("slides-open", "location.hash='#/slides'", "ready() && tab('Slide Show')"),
        ("slides-shape", "pick('Insert','shapes',()=>b('Star').click())", "did('shapes')"),
        ("slides-file", "tab('File').click()", "b('Save as PPTX')"),
        ("slides-saved", "b('Save as PPTX').click()", "title().includes('sample.pptx')"),
    ]


def missing(folder: Path, stem: str = "sample") -> list[str]:
    """What `command_steps` did that is not in the three saved files."""
    def parts(ending: str, pattern: str) -> str:
        file = folder / (stem + ending)
        if not file.is_file():
            return ""
        with zipfile.ZipFile(file) as archive:
            return "".join(archive.read(name).decode() for name in archive.namelist() if re.fullmatch(pattern, name))

    text, notes = parts(".docx", r"word/document\.xml"), parts(".docx", r"word/comments\.xml")
    plain = re.sub(r"<[^>]+>", "", text)
    sheet, styles = parts(".xlsx", r"xl/worksheets/sheet1\.xml"), parts(".xlsx", r"xl/styles\.xml")
    wanted = {
        "the replaced word": "Annual report" in plain and "Office report" not in plain,
        "the pasted copy": plain.count("Second point") >= 2,
        "the heading style": 'w:pStyle w:val="Heading1"' in text,
        "the centred paragraph": 'w:jc w:val="center"' in text,
        "italic letters": "<w:i/>" in text or '<w:i w:val="true"/>' in text,
        "the blue letters": 'w:color w:val="2048b0"' in text.lower().replace("2048B0", "2048b0"),
        "the list": "<w:numPr>" in text,
        "the comment": "Please check" in re.sub(r"<[^>]+>", "", notes),
        "the landscape page": any(int(wide) > int(high) for wide, high in re.findall(
            r'<w:pgSz w:w="(\d+)" w:h="(\d+)"', text)),
        "the shape and the drawing": len(re.findall(r"<wps:wsp[ >]", text)) >= 2,
        "the number one row lower": re.search(r'<c r="A2"[^>]*>(?:(?!</c>).)*<v>1234\.5</v>', sheet) is not None,
        "the currency format": re.search(r'<numFmt [^>]*formatCode="[^"]*(?:₹|\$|€|£|\[\$)', styles) is not None,
        "the wrapped cell": 'wrapText="true"' in styles or 'wrapText="1"' in styles,
        "the star": 'prst="star5"' in parts(".pptx", r"ppt/slides/slide1\.xml"),
    }
    return [name for name, there in wanted.items() if not there]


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


def more_steps() -> list[tuple[str, str, str]]:
    """What the page must not be able to do in this window, and parts of the screens that no other tour touches."""
    row = "[...document.querySelectorAll('.function-row')].map(t=>t.innerText)"
    text = "document.body.innerText"
    convert = "q('[aria-label=\"Office to PDF\"]"
    told = convert + " [role=status]').innerText"
    rows = "[...document.querySelectorAll('main .long-list > li')]"
    pick = "[...document.querySelectorAll('button')].find(t=>/Choose a PDF file|Add a PDF file/.test(t.innerText))"

    def find(words: str) -> str:
        return ("(t=>{Object.getOwnPropertyDescriptor(HTMLInputElement.prototype,'value').set.call(t,'" + words
                + "'); t.dispatchEvent(new Event('input',{bubbles:true}))})(q('main input[type=search]'))")

    return [
        ("inside-screen", "location.hash='#/home'; window.stays=1",
         "q('h1') && screenX>=-16 && screenY>=-16 && screenX+outerWidth<=screen.width+16 && "
         "screenY+outerHeight<=screen.height+40"),
        # No address here exists; the page's own rules must refuse each before it is looked up.
        ("outside-content", """window.refused=new Set();
            document.addEventListener('securitypolicyviolation',e=>refused.add(e.effectiveDirective));
            new Image().src='https://example.invalid/a.png';
            fetch('https://example.invalid/b').catch(()=>{});
            for(const [kind,name] of [['script','src'],['iframe','src'],['link','href']]){
                const t=document.createElement(kind); if(kind==='link') t.rel='stylesheet';
                t[name]='https://example.invalid/c'; document.head.append(t); setTimeout(()=>t.remove(),1500);}""",
         "['img-src','connect-src','script-src-elem','frame-src','style-src-elem'].every(k=>refused.has(k)) && "
         "'refused: '+[...refused].join(' ')"),
        ("outside-window", "window.other=window.open('https://example.invalid/'); "
         "setTimeout(()=>{window.looked=1},1200)",
         "window.looked && window.stays && (!window.other || window.other.closed) && "
         "q('h1') && location.hash==='#/home'"),
        ("outside-page", "window.looked=0; setTimeout(()=>{window.looked=1},1500); "
         "location.href='https://example.invalid/'", "window.looked && window.stays && q('h1')"),
        ("no-bridge", "void 0", "!Object.keys(window.pywebview?.api ?? {}).length"),
        ("function-search", "location.hash='#/formula'; setTimeout(()=>{" + find("aver") + "},400)",
         f"{row}.length===1 && {row}[0].startsWith('AVERAGE')"),
        ("function-hindi", find("\u0914\u0938\u0924"),
         f"{row}.length===1 && {row}[0].startsWith('AVERAGE')"),
        ("function-none", find("zzz"), f"{text}.includes('No matching functions.')"),
        ("function-example", find(""), f"{row}.length===7 && {text}.includes('Example:')"),
        ("categories", "location.hash='#/templates'; setTimeout(()=>{window.every="
         "document.querySelectorAll('.template-grid')[0].children.length; "
         "document.querySelectorAll('.template-tabs button')[2].click()},500)",
         "(n=>n>0 && n<window.every)(document.querySelectorAll('.template-grid')[0]?.children.length)"),
        ("writer-open", "location.hash='#/writer'", "ready()"),
        # An input method replaces its text while composing. Only the finished word may reach the document.
        ("composing", """const t=q('.lok-input'); t.focus();
            const say=(kind,value)=>{t.value=value; t.dispatchEvent(new InputEvent('input',
                {bubbles:true,isComposing:true,inputType:'insertCompositionText',data:value}));};
            t.dispatchEvent(new CompositionEvent('compositionstart',{bubbles:true}));
            say('input','\u0928'); say('input','\u0928\u092e'); say('input','\u0928\u092e\u0938\u094d\u0924\u0947');
            t.dispatchEvent(new CompositionEvent('compositionend',{bubbles:true,data:t.value}))""",
         "ready() && q('.rb-dot')"),
        ("writer-file", "tab('File').click()", "b('Save as DOCX')"),
        ("writer-saved", "b('Save as DOCX').click()", "title().includes('sample.docx')"),
        ("unsaved", "fill('LibreOffice keyboard input',' X')", "ready() && q('.rb-dot')"),
        # 200 letters at once must become a few requests, not 200 pictures of the page.
        ("burst", """performance.clearResourceTimings(); window.burst=0;
            for(let i=0;i<200;i++) fill('LibreOffice keyboard input','b'); setTimeout(()=>{window.burst=1},4000)""",
         """window.burst && ready() && (()=>{
            if(!location.protocol.startsWith('http')) return 'this window does not report its requests';  // on a Mac
            const n=performance.getEntriesByType('resource').filter(e=>e.name.includes('/live/')).length;
            return (n>0 && n<=12 ? '' : 'error ')+n+' requests for 200 letters'})()"""),
        ("sheet-open", "location.hash='#/sheets'", "ready() && tab('Formulas')"),
        # A worksheet is one picture of what is in view, however many cells it has.
        ("sheet-drawn", "void 0", """(()=>{const n=q('.lok-scroll').querySelectorAll('*').length;
            return document.querySelectorAll('.lok-tile img').length===1 && n<200 &&
                n+' elements for a worksheet'})()"""),
        ("sheet-larger", "b('Zoom in').click()", "q('.lok-scroll').dataset.zoom==='110' && ready()"),
        ("sheet-smaller", "b('Zoom out').click()", "q('.lok-scroll').dataset.zoom==='100' && ready()"),
        ("slides-open", "location.hash='#/slides'", "ready() && b('Duplicate')"),
        ("second-slide", "b('Duplicate').click()",
         "ready() && document.querySelectorAll('.lok-slides button').length===2"),
        # A slide gets its small picture when it is shown.
        ("slide-pictures", "document.querySelectorAll('.lok-slides button')[0].click()", "ready() && "
         "[...document.querySelectorAll('.lok-slides img')].filter(t=>t.naturalWidth>50).length===2"),
        # The screen first checks on this computer that the PDF reader is closed in. That can take some seconds.
        ("pdf-screen", "location.hash='#/pdf'", f"{pick}"),
        ("pdf-open", f"{pick}.click()", "b('Read text with OCR')"),
        # The checks on Windows and Ubuntu send it to a file. A Mac has its own print window, which stays closed here.
        ("pdf-print", "window.seen=0; b('Print').click(); setTimeout(()=>{window.seen=1},3000)",
         f"window.seen && !b('Print').disabled && {text}.includes('The print window is open.')"),
        ("pdf-to-ocr", "b('Read text with OCR').click()",
         f"q('h1').innerText==='Document OCR' && {text}.includes('in.pdf')"),
        ("task-screen", "location.hash='#/pdf'", f"{pick}"),
        ("task-compress", "q('input[value=compress]').click()", "q('input[value=compress]').checked && b('Compress')"),
        ("task-open", f"{pick}.click()", f"{text}.includes('long.pdf') && !b('Compress').disabled"),
        ("task-quality", "q('.panel input[type=checkbox]').click()", "q('.panel input[type=checkbox]').checked"),
        # Every value the bar shows is kept: it must only grow, with steps between its first and its last one.
        ("progress", """window.bar=[]; new MutationObserver(()=>{const t=q('progress.job-progress');
                if(t && bar.at(-1)!==t.value) bar.push(t.value);})
                .observe(q('main'),{subtree:true,childList:true,attributes:true,characterData:true});
            b('Compress').click()""",
         f"""{text}.includes('Saved.') && !q('progress.job-progress') &&
            (bar.length>2 && bar.every((v,i)=>!i||v>bar[i-1]) ? '' : 'error ')+'the bar showed '+bar.join(', ')"""),
        # Three documents are open, and the conversion needs room for one. It says so, and works after one is closed.
        ("convert-full", f"{convert} button').click()", f"{told}.includes('Close another live document')"),
        ("sheet-again", "location.hash='#/sheets'", "ready() && tab('File')"),
        ("sheet-file", "tab('File').click()", "b('Close document')"),
        ("sheet-closed", "b('Close document').click()", "!q('.lok-tile img')"),
        ("convert-screen", "location.hash='#/pdf'", f"{convert} button')"),
        ("convert", f"{convert} button').click()", f"/^Saved made-.*pdf/.test({told})"),
        ("convert-foreign", f"{convert} button').click()", f"{told}.includes('Choose an unchanged file')"),
        ("jobs-first", "location.hash='#/jobs'", f"{rows}.length===50 && b('Newer').disabled && !b('Older').disabled"),
        ("jobs-drawn", "void 0", f"""(()=>{{const n={rows}.filter(t=>t.firstElementChild
                .checkVisibility({{contentVisibilityAuto:true}})).length;
            return n>0 && n<50 && n+' of 50 rows drawn'}})()"""),
        ("jobs-scroll", f"""window.scrolled=''; (async()=>{{const list=[],all={rows};
            for(let i=0;i<100;i++){{const t=performance.now(); all[i%50].scrollIntoView();
                await new Promise(r=>document.hidden?setTimeout(r,0):requestAnimationFrame(()=>setTimeout(r,0)));
                list.push(performance.now()-t);}}
            list.sort((a,b)=>a-b); const p=Math.round(list[94]);
            window.scrolled=(p<=100?'':'error ')+'p95 '+p+' ms for one row further';}})()""", "window.scrolled"),
        ("jobs-second", f"window.was={rows}[0].textContent; b('Older').click()",
         f"{rows}[0].textContent!==was && {rows}.length===50 && {text}.includes('Page 2')"),
        ("jobs-last", "b('Older').click()",
         f"{rows}.length<50 && {rows}.length>0 && {text}.includes('Page 3') && b('Older').disabled"),
        ("jobs-newer", "b('Newer').click()", f"{rows}.length===50 && {text}.includes('Page 2')"),
    ]


def more_files(folder: Path) -> None:
    """The files and the long list that `more_steps` needs, and answers in place of the system's dialogs."""
    from datetime import timedelta

    from django.utils import timezone
    from docx import Document
    from PIL import Image

    from core import document_views
    from jobs.models import Job

    sample_pdf(folder / "in.pdf")
    # Photographs take long enough to compress that the bar can be seen moving.
    noise = [Image.effect_noise((1100, 1100), 60 + number).convert("RGB") for number in range(4)]
    noise[0].save(folder / "long.pdf", save_all=True, append_images=(noise * 15)[1:], quality=95)
    foreign = Document()
    foreign.add_paragraph("Not saved by this application.")
    foreign.save(str(folder / "foreign.docx"))
    start = timezone.now() - timedelta(days=1)
    Job.objects.bulk_create(
        Job(id=f"{number:032x}", kind="database_backup", state="succeeded", progress=100,
            created_at=start - timedelta(minutes=number)) for number in range(125))
    opened, source = iter(("in.pdf", "long.pdf")), iter(("sample.docx", "foreign.docx"))
    made = iter(range(1, 100))
    document_views.set_file_picker(lambda: str(folder / next(opened)))
    document_views.set_signed_picker(lambda _ext, *_: str(folder / next(source)))
    document_views.set_save_picker(
        lambda ext, *_: str(folder / (f"made-{next(made)}.pdf" if ext == ".pdf" else "sample" + ext)))


def sample_pdf(path: Path) -> None:
    """One small page, wider than high, with a black bar over its left half."""
    from pypdf import PdfWriter
    from pypdf.generic import DecodedStreamObject, NameObject

    writer, stream = PdfWriter(), DecodedStreamObject()
    stream.set_data(b"0 g 0 50 150 100 re f")
    page = writer.add_blank_page(300, 200)
    page[NameObject("/Contents")] = writer._add_object(stream)
    writer.write(path)


def bar_missing(paper: Path) -> list[str]:
    """What is wrong with the printed page of `sample_pdf`: dark on its left, white on its right, and not turned."""
    import pypdfium2

    if not paper.is_file():
        return ["the PDF was not printed"]
    document = pypdfium2.PdfDocument(paper.read_bytes())
    try:
        page = document[0].render(scale=1).to_pil().convert("L")
        dark = page.point(lambda value: 255 if value < 100 else 0).getbbox()
        if len(document) != 1 or not dark:
            return [f"the printed PDF has {len(document)} pages and dark parts {dark}"]
        # The bar is 150 by 100 of a page of 300 by 200: half as wide and half as high as the page.
        wide, high = dark[2] - dark[0], dark[3] - dark[1]
        good = page.width > page.height and 1.3 < wide / high < 1.7 and dark[2] < page.width * 0.6
        return [] if good else [f"the printed bar {dark} on a page of {page.size}"]
    finally:
        document.close()


def more_missing(folder: Path) -> list[str]:
    """The composed word must be in the saved document once, without what was typed on the way to it."""
    words = zipfile.ZipFile(folder / "sample.docx").read("word/document.xml").decode()
    found = "".join(re.findall(r"<w:t[^>]*>([^<]*)</w:t>", words))
    word = "\u0928\u092e\u0938\u094d\u0924\u0947"
    problems = [] if found.count("\u0928") == found.count(word) == 1 else [f"the composed word: {found!r}"]
    import pypdfium2

    for name, pages in (("made-1.pdf", 60), ("made-2.pdf", 1)):  # the smaller copy, and the Word document as a PDF
        if not (folder / name).is_file():
            problems.append(f"{name} was not written")
            continue
        made = pypdfium2.PdfDocument((folder / name).read_bytes())
        try:
            darkest = made[0].render(scale=1).to_pil().convert("L").getextrema()[0]
            if len(made) != pages or darkest > 120:
                problems.append(f"{name}: {len(made)} pages, darkest {darkest}")
        finally:
            made.close()
    return problems


def perf_tour() -> list[tuple[str, str, str]]:
    """Times that a person would notice, taken in the page: from the action to the frame after the change."""
    rules = """
    window.finish=(name,list,limit)=>{list.sort((a,b)=>a-b);
        const at=p=>Math.round(list[Math.min(list.length,Math.ceil(p*list.length))-1]);
        const how=document.hidden?' (screen locked: until layout, not painted)':'';
        // "error" makes the step fail. What the editor says then tells why a document never appeared.
        window.measured=(at(.95)<=limit ? "" : "error ")+`${name} n=${list.length} p50=${at(.5)} `+
            `p95=${at(.95)} max=${at(1)} ms${how}`+
            (at(.95)<=limit ? "" : ` OVER THE LIMIT of ${limit} ms, the editor says: ${
                document.querySelector('.mac-info [role=status]')?.innerText ?? 'nothing'}`);};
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
            await until(()=>q('h1')&&q('h1').innerText!==was); const shown=performance.now(); await frame();
            const took=performance.now()-t; list.push(took);
            const late=performance.getEntriesByType('resource')
                .filter(e=>e.startTime>t && e.name.endsWith('.js')).length;
            if(took>150) window.slow=(window.slow||'')+
                ` ${{i}}/${{page}}:${{Math.round(shown-t)}}+${{Math.round(took-shown+t)}}`+
                (late ? ` (${{late}} scripts)` : '');}}
            finish('navigation',list,300);}})()""", "window.measured && window.measured+(window.slow||'')"),
        ("writer-ready", opening("writer", "References"), "window.measured"),
        ("writer", "window.measured=''; tab('Home').click()", "ready() && tab('Home')"),
        ("typing", "again(40,250,'typing to picture',i=>keys('abcdefghij'[i%10]))", "window.measured"),
        ("long", "window.measured=''; const d=new DataTransfer(); d.setData('text/plain',Array.from({length:900},"
         "(_,i)=>'Line '+i+' of a long synthetic document.').join('\\n')); q('.lok-input').dispatchEvent("
         "new ClipboardEvent('paste',{clipboardData:d,bubbles:true}))", "ready() && !q('[aria-busy=true]')"),
        ("scrolling", "window.measured=''; setTimeout(()=>again(20,400,'next or previous page in 900 lines',i=>"
         "[...document.querySelectorAll('.mac-info button')][i%2].click()),1500)", "window.measured"),
        ("typing-long", "window.measured=''; again(30,250,'typing in 900 lines',i=>keys('klmnopq'[i%7]))",
         "window.measured"),
        ("ribbon-tabs", """window.measured=''; (async()=>{const list=[];
            const names=['Insert','Layout','Review','View','Home'];
            for(let i=0;i<25;i++){const name=names[i%5],t=performance.now(); tab(name).click();
                await until(()=>q('#rb-panel')?.getAttribute('aria-label')===name); await frame();
                list.push(performance.now()-t);} finish('ribbon tab',list,200);})()""", "window.measured"),
        ("save-first", "tab('File').click(); setTimeout(()=>b('Save as DOCX').click(),300)",
         "ready() && title().includes('sample.docx') && !q('.rb-dot')"),
        ("saving", """window.measured=''; (async()=>{const list=[]; for(let i=0;i<5;i++){keys('x');
                await until(()=>q('.rb-dot')&&ready()); const t=performance.now();
                q('.rb-access [aria-label=Save]').click();
                await until(()=>!q('.rb-dot')&&ready()); await frame(); list.push(performance.now()-t);}
            finish('saving 900 lines',list,3000);})()""", "window.measured"),
        ("close-file", "tab('File').click()", "b('Close document')"),
        ("closed", "b('Close document').click()", "!title().includes('sample.docx')"),
        ("recent", "location.hash='#/recent'", "b('Open sample.docx')"),
        ("opening", """window.measured=''; (async()=>{const t=performance.now(); b('Open sample.docx').click();
            await until(()=>q('.rb-side[data-module=writer]')&&title().includes('sample.docx')&&ready()&&tile());
            await frame(); finish('opening a saved file of 900 lines',[performance.now()-t],4000);})()""",
         "window.measured"),
        ("sheets-ready", opening("sheets", "Formulas"), "window.measured"),
        ("slides-ready", opening("slides", "Transitions"), "window.measured"),
        ("documents", """window.measured=''; (async()=>{const list=[]; for(let i=0;i<15;i++){
                const [page,name]=[['writer','References'],['sheets','Formulas'],['slides','Transitions']][i%3];
                const t=performance.now(); location.hash='#/'+page; await until(()=>tab(name)&&ready()); await frame();
                list.push(performance.now()-t);} finish('change to another open document',list,1000);})()""",
         "window.measured"),
    ]


def start_steps(last: bool) -> list[tuple[str, str, str]]:
    """From the launch to a usable dashboard. The last launch also rests, and visits every screen again and again."""
    steps = [("dashboard", "void 0", "body('Quick actions') && body('Local service ready')")]
    pages = "['templates','recent','formula','pdf','ocr','translator','jobs','locker','recovery','settings','home']"

    def rounds(name: str, times: int, pages: str = pages) -> tuple[str, str, str]:
        return name, f"""window.rounds=''; (async()=>{{for(let i=0;i<{times};i++) for(const page of {pages}){{
            location.hash='#/'+page; await new Promise(r=>setTimeout(r,50));}} window.rounds='{name}';}})()""", (
            f"window.rounds==='{name}'")

    if not last:
        return steps
    steps += [("settled", "setTimeout(()=>{window.settled=1},8000)", "window.settled"),
              # The dashboard comes first; the code of the other screens is fetched after it is shown.
              ("deferred", "void 0", """(()=>{
                if(!location.protocol.startsWith('http')) return 'this window reports no times';  // on a Mac
                const late=performance.getEntriesByType('resource')
                    .filter(e=>/\\/assets\\/(Office|PdfStudio|OcrStudio|Translator|Settings)-.*[.]js$/.test(e.name));
                const shown=performance.getEntriesByName('first-contentful-paint')[0]?.startTime ?? 1000;
                const names=new Set(late.map(e=>e.name)), first=Math.round(Math.min(...late.map(e=>e.startTime)));
                return (names.size===5 && first>shown ? '' : 'error ')+
                    `${names.size} of 5 screens fetched from ${first} ms on, first picture at ${Math.round(shown)} ms`
                })()"""),
              rounds("round-first", 10), rounds("round-middle", 30), rounds("round-last", 30)]
    if sys.platform == "win32":
        # After the measurement: which part of it makes the page's process grow? Each lasts about as long as 15 rounds.
        steps += [("only-waiting", "window.waited=''; setTimeout(()=>{window.waited=1},9000)", "window.waited"),
                  rounds("only-still-screens", 80, "['formula','settings']"),
                  rounds("only-templates", 80, "['templates','formula']"),
                  rounds("only-lists", 27, "['recent','jobs','locker','recovery','pdf','ocr']")]
    return steps + [("engine-opened", "location.hash='#/writer'", "ready() && tab('File')"),
                    ("engine-file", "tab('File').click()", "b('Close document')"),
                    ("engine-closed", "b('Close document').click()", "!q('.lok-tile img')")]


def opening(page: str, name: str) -> str:
    """One new document: from the click until its first picture is there."""
    return (f"window.measured=''; (async()=>{{const t=performance.now(); location.hash='#/{page}'; "
            f"await until(()=>tab('{name}')&&ready()); await frame(); "
            f"finish('new document in {page}',[performance.now()-t],8000);}})()")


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
