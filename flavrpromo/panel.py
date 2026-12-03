"""
The panel shell every settings page is drawn in (owner 2026-11-21: "update the whole webpage part to
be how Stream Core handles its menus and tabs"). Same idea as Stream Core's admin: a menu down the
left with a few groups, and a row of tabs across the top of the page for the pages of that group.

  Articles   Article editor (flavrpromo/article_editor.py), Line picker (host_picker.py)
  Hosts      Pictures (settings_page.py, pose pools), Host lines (settings_page.py),
             Character cards (card_page.py)
  Calendar   Collabs (collab_page.py: confirm possible collabs, mark one by hand)
  Bot        Settings (settings_page.py: KoboldCpp, hosts on/off), Commands (command_forms.py),
             Backups (backup_page.py: the nightly pack-up, "Pack up now")

``frame`` draws one page in it. Who calls it: settings_page.py (re-exports ``frame``), card_page.py,
article_editor.py, command_forms.py and host_picker.py. A new page = one line in NAV (the label is
what a page passes as its ``heading``) plus its routes. Plain HTML + CSS and one small inline script
(SCRIPT, no library and no build step, so other groups can still run their own copy); every page
works without the script too, it only adds comfort (owner 2026-11-22: live preview, folding cards,
drag to reorder, "add the GUI changes to the other parts of the webpage"):
  * folding: a ``<section>`` that starts with an ``<h2>`` folds when its heading is clicked, and
    ``<details class=card id=...>`` cards remember whether they were open (sessionStorage, per page
    and per ``data-foldkey`` on the page, e.g. the draft);
  * live forms: ``<form data-live>`` saves itself (its normal POST with action=save) when a menu or
    tick box changes, or a moment after typing stops, then swaps the parts of the page marked
    ``data-swap`` (``always``: after every save, e.g. a preview picture; ``rebuild``: only after a menu
    / tick box change, e.g. the list of cards) with the same part of the answer (matched by
    ``data-swap-id``). ``data-nolive`` on an element keeps its fields out of it;
  * drag to reorder: the ``<details id>`` children of a ``data-draglist`` element can be dragged by
    their summary with a mouse, or by holding the ⠿ grip and sliding on a touch screen; the new order goes in the form's hidden ``order`` field (ids, comma separated) and
    is posted with action=order. A ``data-foldall="open"`` / ``"close"`` button opens / folds every card;
  * quick forms: ``<form data-quick>`` is posted in the background when one of its buttons is pressed
    (files too, and at once when a file is chosen in it), then every ``data-swap`` part is swapped with
    the answer's and the answer's "saved" note pops up as a toast, so the page stays where it is
    (settings_page.py's Pictures tab: add / remove / replace a picture);
  * drop zones: a picture file dropped on a ``data-dropzone="<id of a file input>"`` element is put
    in that input and uploaded like a chosen file. ``class=nojs`` hides a control the script makes
    needless (the Upload button next to a file input).
No password, like the rest of port 3871 (home network only; never forward the port).
"""

from __future__ import annotations

import html
from typing import Any, Tuple

# (group, ((url, label), ...)): keep each url in step with that page's add_routes.
NAV: Tuple[Tuple[str, Tuple[Tuple[str, str], ...]], ...] = (
    ("📰 Articles", (("/settings/article", "📰 Article editor"), ("/settings/talls", "🧱 Tall pictures"),
                    ("/hosts/pick", "🎙️ Line picker"))),
    ("🎭 Hosts", (("/settings/pictures", "🖼️ Pictures"), ("/settings/lines", "💬 Host lines"),
                 ("/settings/cards", "🧾 Character cards"))),
    ("🗓️ Calendar", (("/settings/collabs", "🤝 Collabs"),)),          # collab_page.py
    ("⚙️ Bot", (("/settings", "⚙️ Settings"), ("/settings/commands", "⌨️ Commands"),
               ("/settings/backup", "💾 Backups"))),                 # backup_page.py
)
PAGES = tuple(p for _, pages in NAV for p in pages)         # flat list (older callers)

STYLE = (
    ":root{--pink:#f72ca2;--teal:#2ae0d4;--bg:#1b1018;--card:#2a1a28;--line:#3d2a3b}"
    "*{box-sizing:border-box}body{margin:0;font-family:sans-serif;background:var(--bg);color:#eee;display:flex;"
    "min-height:100vh}a{color:var(--teal)}"
    ".side{width:200px;flex:none;background:#150c13;border-right:2px solid var(--line);padding:14px 10px;"
    "position:sticky;top:0;align-self:flex-start;height:100vh}"
    ".side h2{font-size:15px;margin:2px 8px 14px;color:var(--pink)}"
    ".side a{display:block;padding:9px 12px;border-radius:8px;color:#ddd;text-decoration:none;margin-bottom:4px}"
    ".side a:hover{background:var(--card)}.side a.on{background:var(--pink);color:#fff;font-weight:bold}"
    ".main{flex:1;min-width:0;max-width:1150px;padding:16px 22px 40px}"
    ".tabs{display:flex;gap:6px;flex-wrap:wrap;border-bottom:2px solid var(--line);margin-bottom:14px}"
    ".tabs a,.tabs b{padding:8px 14px;border-radius:8px 8px 0 0;text-decoration:none;color:#ccc}"
    ".tabs b{background:var(--card);color:#fff;border-bottom:3px solid var(--teal)}"
    ".tabs a:hover{background:#231521}h1{margin:6px 0 14px;font-size:26px}"
    "section{border-bottom:2px solid var(--line);padding:10px 0 20px}"
    "label{display:block;margin:8px 0}input:not([type=checkbox]):not([type=radio]):not([type=file]),select{width:min(420px,90%)}"
    "input[type=number]{width:90px!important}button{padding:7px 12px;border-radius:8px;border:0;font-weight:bold;"
    "background:var(--pink);color:#fff;cursor:pointer}button.alt{background:#3a2d3a}.help,small{color:#aab;display:block}"
    ".saved,.test{background:var(--teal);color:#000;padding:8px;border-radius:8px;white-space:pre-wrap}"
    ".grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(200px,1fr));gap:12px}"
    ".pic{background:var(--card);border-radius:10px;padding:10px}.pic img,.pic .none{width:100%;height:150px;"
    "object-fit:contain;background:#0e0f14;border-radius:8px;display:flex;align-items:center;justify-content:center}"
    ".pic b{display:block;margin-top:6px}.pic input[type=file]{width:100%;margin:6px 0}"
    "textarea{width:100%;font-size:14px;background:#0e0f14;color:#eee;border:1px solid #555;border-radius:6px}"
    "nav.in{margin:6px 0 10px}pre{white-space:pre-wrap;background:#0e0f14;padding:10px;border-radius:8px;font-size:13px}"
    "@media(max-width:760px){body{display:block}.side{width:auto;height:auto;position:static;display:flex;"
    "flex-wrap:wrap;gap:4px;align-items:center;border-right:0;border-bottom:2px solid var(--line)}"
    ".side h2{margin:0 10px 0 4px}.side a{margin:0}.main{padding:12px}}"
    # the shared look (2026-11-22): dark fields, sections and cards as rounded panels, folding, drag marks
    "input:not([type=checkbox]):not([type=radio]):not([type=file]):not([type=color]),select,textarea{background:#0e0f14;"
    "color:#eee;border:1px solid #4a3547;border-radius:6px;padding:5px 8px;font-size:14px}"
    "input:focus,select:focus,textarea:focus{outline:2px solid var(--teal);outline-offset:1px}"
    "input[type=checkbox],input[type=radio]{accent-color:var(--pink)}button:hover{filter:brightness(1.15)}"
    "button[disabled]{opacity:.35;cursor:default}"
    ".main>section,.main>form>section{background:var(--card);border:1px solid var(--line);border-radius:12px;"
    "padding:4px 16px 14px;margin:12px 0}section>h2{font-size:18px;margin:10px 0 6px}"
    "h2.foldh{cursor:pointer;user-select:none}h2.foldh::before{content:'▾';color:var(--teal);margin-right:8px}"
    "section.folded>h2.foldh::before{content:'▸'}section.folded>:not(h2){display:none}section.folded{padding-bottom:4px}"
    "details.card{background:var(--card);border:1px solid var(--line);border-radius:12px;margin:10px 0}"
    "details.card>summary{list-style:none;cursor:pointer;padding:9px 14px;display:flex;gap:10px;align-items:center;"
    "flex-wrap:wrap;user-select:none}details.card>summary::-webkit-details-marker{display:none}"
    "details.card>summary::before{content:'▸';color:var(--teal)}details.card[open]>summary::before{content:'▾'}"
    "details.card>.inner{padding:4px 14px 12px;border-top:1px solid var(--line)}"
    "summary .what{color:#aab;font-size:14px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;max-width:46%}"
    "summary .acts{margin-left:auto;display:flex;gap:6px;align-items:center}summary .acts button{padding:5px 10px}"
    ".grip{cursor:grab;color:#889;font-size:18px;touch-action:none;padding:4px 6px;margin:-4px -6px}details.dragging{opacity:.4}"
    "details.dropbefore{box-shadow:0 -4px 0 var(--teal)}details.dropafter{box-shadow:0 4px 0 var(--teal)}"
    ".livestatus{color:#aab;font-size:14px;margin-left:8px}input[type=color]{width:44px!important;height:30px;padding:0;"
    "border:0;background:none;vertical-align:middle}button.link{background:none;color:var(--teal);padding:2px 6px;font-weight:normal}"
    ".inline label{display:inline-block;margin:4px 10px 4px 0}.inline select,.inline input{width:auto!important}"
    # quick forms and drop zones (2026-11-22, the Pictures tab): the toast, the "busy" fade, the drop mark;
    # html.js is set by SCRIPT, so .nojs controls stay visible when the script did not run
    ".toast{position:fixed;right:18px;bottom:18px;max-width:min(460px,90vw);background:var(--teal);color:#000;"
    "padding:10px 14px;border-radius:10px;box-shadow:0 6px 20px #000a;z-index:9;white-space:pre-wrap}"
    ".busy{opacity:.5;pointer-events:none}.dropping{outline:3px dashed var(--teal);outline-offset:3px;border-radius:10px}"
    ".js .nojs{display:none}"
)

# The comfort script of every page (see the docstring: folding, live forms, drag to reorder). Plain browser
# JavaScript; pages mark what it should act on with classes / data- attributes and work without it.
SCRIPT = r"""
(()=>{
const holder=document.querySelector('[data-foldkey]');
const K='fold:'+location.pathname+':'+(holder?holder.dataset.foldkey:'');
const load=()=>{try{return JSON.parse(sessionStorage.getItem(K)||'{}')}catch(e){return {}}};
const keep=(id,v)=>{try{const m=load();m[id]=v;sessionStorage.setItem(K,JSON.stringify(m))}catch(e){}};
const target=location.hash.slice(1);
function cards(root){                       // details.card: open / closed as last left; the #anchor one opens
  const m=load();
  root.querySelectorAll('details.card[id]').forEach(d=>{
    if(d.id in m)d.open=m[d.id];
    if(target&&target===d.id)d.open=true;
    d.addEventListener('toggle',()=>keep(d.id,d.open));
  });
}
function clearMarks(){document.querySelectorAll('.dropbefore,.dropafter').forEach(x=>x.classList.remove('dropbefore','dropafter'))}
let dragged=null;
function place(list,d){                      // put the dragged card before / after card d (as marked) and post the order
  list.insertBefore(dragged,d.classList.contains('dropafter')?d.nextSibling:d);clearMarks();
  const form=list.closest('form');
  if(form&&form.elements.order){
    form.elements.order.value=[...list.children].filter(x=>x.matches('details[id]')).map(x=>x.id).join(',');
    if(form._send)form._send('order',true);else{const b=document.createElement('input');b.type='hidden';b.name='action';b.value='order';form.appendChild(b);form.submit()}
  }
}
function drags(root){                       // [data-draglist] > details[id]: drag by the summary
  const lists=[...root.querySelectorAll('[data-draglist]')];
  if(root.matches&&root.matches('[data-draglist]'))lists.push(root);
  lists.forEach(list=>{
    [...list.children].filter(d=>d.matches('details[id]')).forEach(d=>{
      const s=d.querySelector(':scope>summary');
      s.draggable=true;
      s.addEventListener('dragstart',e=>{dragged=d;e.dataTransfer.effectAllowed='move';e.dataTransfer.setData('text/plain',d.id);d.classList.add('dragging')});
      s.addEventListener('dragend',()=>{d.classList.remove('dragging');clearMarks();dragged=null});
      d.addEventListener('dragover',e=>{
        if(!dragged||dragged===d||dragged.parentNode!==list)return;
        e.preventDefault();
        const r=d.getBoundingClientRect();clearMarks();
        d.classList.add(e.clientY>r.top+r.height/2?'dropafter':'dropbefore');
      });
      d.addEventListener('drop',e=>{
        if(!dragged||dragged===d||dragged.parentNode!==list)return;
        e.preventDefault();place(list,d);
      });
      // the same by touch (phones, tablets): hold the grip ⠿ and slide; the card under the finger gets the mark
      const grip=s.querySelector('.grip');
      if(grip){
        let over=null;
        grip.addEventListener('touchstart',e=>{dragged=d;over=null;d.classList.add('dragging');e.preventDefault()},{passive:false});
        grip.addEventListener('touchmove',e=>{
          if(dragged!==d)return;
          e.preventDefault();
          const t=e.touches[0],el=document.elementFromPoint(t.clientX,t.clientY);
          const o=el&&el.closest('details[id]');clearMarks();over=null;
          if(!o||o===d||o.parentNode!==list)return;
          const r=o.getBoundingClientRect();
          o.classList.add(t.clientY>r.top+r.height/2?'dropafter':'dropbefore');over=o;
          if(t.clientY<60)window.scrollBy(0,-18);else if(t.clientY>window.innerHeight-60)window.scrollBy(0,18);
        },{passive:false});
        const end=()=>{if(dragged!==d)return;if(over)place(list,over);d.classList.remove('dragging');clearMarks();dragged=null;over=null};
        grip.addEventListener('touchend',end);grip.addEventListener('touchcancel',end);
      }
    });
  });
}
function wire(root){cards(root);drags(root)}
document.querySelectorAll('.main>section,.main>form>section').forEach((s,i)=>{   // sections fold on their h2
  const h=s.querySelector(':scope>h2');
  if(!h)return;
  const id='sec:'+(s.id||i);
  if(load()[id]&&target!==s.id)s.classList.add('folded');
  h.classList.add('foldh');
  h.addEventListener('click',e=>{if(e.target.closest('a,button,input,select'))return;keep(id,s.classList.toggle('folded'))});
});
document.querySelectorAll('form[data-live]').forEach(form=>{                    // forms that save themselves
  let chain=Promise.resolve(),seq=0,timer=0;
  const status=t=>{const s=form.querySelector('.livestatus');if(s)s.textContent=t};
  function send(action,rebuild){             // form.action would be the buttons named "action": read the attribute
    const my=++seq,data=new URLSearchParams(new FormData(form));
    data.set('action',action);status('saving…');
    chain=chain.then(()=>fetch(form.getAttribute('action'),{method:'POST',body:data})).then(r=>{if(!r.ok)throw 0;return r.text()}).then(html=>{
      if(my!==seq)return;                    // a newer change is already on its way
      const doc=new DOMParser().parseFromString(html,'text/html');
      const act=document.activeElement,name=act&&form.contains(act)?act.name:'';
      document.querySelectorAll('[data-swap]').forEach(el=>{
        if(el.dataset.swap==='rebuild'&&!rebuild)return;
        const src=doc.querySelector('[data-swap-id="'+el.dataset.swapId+'"]');
        if(src&&src.innerHTML!==el.innerHTML){el.innerHTML=src.innerHTML;wire(el)}
      });
      const again=name&&form.elements[name];
      if(rebuild&&again&&again.focus&&document.activeElement!==again)again.focus();
      status('saved ✓');
    }).catch(()=>status('could not save; press Save'));
  }
  form._send=send;
  const quick='select,input[type=checkbox],input[type=radio]';
  form.addEventListener('change',e=>{
    const t=e.target;
    if(!t.name||t.closest('[data-nolive]'))return;
    clearTimeout(timer);send('save',t.matches(quick)||t.type==='color');
  });
  form.addEventListener('input',e=>{
    const t=e.target;
    if(!t.name||t.closest('[data-nolive]')||t.matches(quick))return;
    clearTimeout(timer);timer=setTimeout(()=>send('save',false),700);
  });
});
document.documentElement.classList.add('js');   // lets the page hide controls the script makes needless (.nojs)
let toastTimer=0;
function toast(t){                           // a note in the corner that goes away by itself
  let n=document.querySelector('.toast');
  if(!n){n=document.createElement('div');n.className='toast';document.body.appendChild(n)}
  n.textContent=t;n.hidden=false;clearTimeout(toastTimer);toastTimer=setTimeout(()=>{n.hidden=true},5000);
}
function quick(form,submitter){              // form[data-quick]: post in the background (files too), swap, toast
  const data=new FormData(form);
  if(submitter&&submitter.name)data.set(submitter.name,submitter.value);
  const zone=form.closest('[data-swap]')||form;zone.classList.add('busy');
  fetch(form.getAttribute('action'),{method:'POST',body:data}).then(r=>{if(!r.ok)throw 0;return r.text()}).then(html=>{
    const doc=new DOMParser().parseFromString(html,'text/html');
    document.querySelectorAll('[data-swap]').forEach(el=>{
      const src=doc.querySelector('[data-swap-id="'+el.dataset.swapId+'"]');
      if(src&&src.innerHTML!==el.innerHTML){el.innerHTML=src.innerHTML;wire(el)}
    });
    const note=doc.querySelector('.saved');toast(note?note.textContent:'Done.');
  }).catch(()=>toast('That did not work. Reload the page and try again.')).finally(()=>{
    zone.classList.remove('busy');if(form.isConnected)form.reset();
  });
}
document.addEventListener('submit',e=>{
  const f=e.target;
  if(!f.matches||!f.matches('form[data-quick]'))return;
  e.preventDefault();quick(f,e.submitter);
});
document.addEventListener('change',e=>{      // a file chosen in a quick form uploads at once
  const t=e.target;
  if(t.type!=='file'||!t.files.length)return;
  const f=t.closest('form[data-quick]');
  if(f)quick(f,f.querySelector('button[name=action]'));
});
if(document.querySelector('[data-dropzone]')){   // picture files dropped on the page
  const files=e=>e.dataTransfer&&[...e.dataTransfer.types].includes('Files');
  const zoneOf=e=>e.target.closest?e.target.closest('[data-dropzone]'):null;
  const unmark=()=>document.querySelectorAll('.dropping').forEach(x=>x.classList.remove('dropping'));
  document.addEventListener('dragover',e=>{
    if(!files(e))return;
    e.preventDefault();unmark();           // also off a zone, so a missed drop does not open the file instead of the page
    const z=zoneOf(e);
    e.dataTransfer.dropEffect=z?'copy':'none';
    if(z)z.classList.add('dropping');
  });
  document.addEventListener('dragleave',e=>{if(!e.relatedTarget)unmark()});
  document.addEventListener('drop',e=>{
    if(!files(e))return;
    e.preventDefault();unmark();
    const z=zoneOf(e),input=z&&document.getElementById(z.dataset.dropzone);
    if(!input)return;
    const dt=new DataTransfer();
    [...e.dataTransfer.files].slice(0,input.multiple?99:1).forEach(f=>dt.items.add(f));
    input.files=dt.files;input.dispatchEvent(new Event('change',{bubbles:true}));
  });
}
document.querySelectorAll('[data-foldall]').forEach(b=>b.addEventListener('click',e=>{   // "Fold all" / "Open all"
  e.preventDefault();
  document.querySelectorAll('details.card').forEach(d=>{d.open=b.dataset.foldall==='open'});
}));
wire(document);
})();
"""


def _e(s: Any) -> str:
    return html.escape(str(s if s is not None else ""))


def frame(title: str, heading: str, body: str, saved: str = "", style: str = "", tab: str = "") -> str:
    """A whole page in the panel: the menu of groups on the left, the tabs of ``heading``'s group on
    top (``heading`` = a label from NAV; an unknown one gets no tab row), then the page ``body``.
    ``saved``: the note shown after a save. ``style``: extra CSS for that page. ``tab``: for a page that
    isn't in NAV itself, the NAV label it belongs under (the tall picture builder under "Tall pictures"):
    that group's tabs show, with the tab as a link back."""
    group = next((g for g, pages in NAV if any(n == (tab or heading) for _, n in pages)), "")
    side = "".join(f'<a href="{pages[0][0]}"{" class=on" if g == group else ""}>{_e(g)}</a>' for g, pages in NAV)
    pages = next((pg for g, pg in NAV if g == group), ())
    tabs = ""
    if len(pages) > 1:
        tabs = "<div class=tabs>" + "".join(f"<b>{_e(n)}</b>" if n == heading else f'<a href="{u}">{_e(n)}</a>'
                                            for u, n in pages) + "</div>"
    note = f'<p class=saved>{_e(saved)}</p>' if saved else ""
    return ("<!doctype html><html><head><meta charset=utf-8><meta name=viewport content='width=device-width'>"
            f"<title>{_e(title)}</title><style>{STYLE}{style}</style></head><body>"
            f"<div class=side><h2>FlaVR Promo</h2>{side}</div>"
            f"<div class=main>{tabs}<h1>{_e(heading)}</h1>{note}{body}</div><script>{SCRIPT}</script></body></html>")
