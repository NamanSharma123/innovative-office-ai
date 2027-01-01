"""The tour of every tab of the three editors, shared by the Mac and Ubuntu window checks: (name, action, check)."""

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
