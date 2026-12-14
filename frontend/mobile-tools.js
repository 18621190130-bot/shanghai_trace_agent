const mobile = matchMedia('(max-width:760px), (max-width:1024px) and (pointer:coarse)');
let openPanel;
let cleanup;

export function bindDeveloperTools(root, state, mine) {
  cleanup?.();
  const header = root.querySelector('.header-right');
  if (!header) return;
  const zh = state.lang === 'zh';
  const title = zh ? '开发者工具' : 'Developer Tools';
  const debug = root.querySelector('.mine-debug');
  const task = debug && mine.task;
  const scope = state.screen + '/' + (task?.id || '') + '/' + (task?.mine_status || '');
  if (openPanel?.scope !== scope) openPanel = null;

  const gear = document.createElement('button');
  gear.className = 'tools-trigger';
  gear.type = 'button';
  gear.setAttribute('aria-label', title);
  gear.setAttribute('aria-haspopup', 'dialog');
  gear.innerHTML = '<svg viewBox="0 0 24 24" width="23" height="23" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linejoin="round" aria-hidden="true"><path d="M10 2h4l.7 2.8 2 .9 2.5-1.3 2.1 3.5-2 2.1v4l2 2.1-2.1 3.5-2.5-1.3-2 .9L14 22h-4l-.7-2.8-2-.9-2.5 1.3-2.1-3.5 2-2.1v-4l-2-2.1 2.1-3.5 2.5 1.3 2-.9Z"/><circle cx="12" cy="12" r="3.5"/></svg>';
  (root.querySelector('.on-foot .mine-map-shell') || header).append(gear);

  const dialog = document.createElement('dialog');
  dialog.className = 'mobile-tools';
  dialog.setAttribute('aria-labelledby', 'tools-title');
  dialog.innerHTML = `<header><h2 id="tools-title">${title}</h2><button type="button" aria-label="${zh?'关闭':'Close'}">×</button></header><div class="tools-body"></div>`;
  root.append(dialog);
  const body = dialog.querySelector('.tools-body');
  const originals = debug ? [...debug.children] : [];

  function group(key, label, controls) {
    const items = controls.filter(Boolean);
    if (!items.length) return;
    const section = document.createElement('details');
    const summary = document.createElement('summary');
    summary.textContent = label;
    section.open = openPanel.sections[key] ?? !body.children.length;
    section.ontoggle = () => {
      if (dialog.open) openPanel.sections[key] = section.open;
    };
    section.append(summary, ...items);
    body.append(section);
  }

  function show() {
    if (!mobile.matches || dialog.open) return;
    openPanel ??= {scope, sections:{}, scroll:0};
    if (task) {
      const action = name => debug.querySelector('[data-mine="'+name+'"]');
      const walking = task.mine_status === 'walking';
      const simulated = !!task.simulation_of;
      if (state.screen === 'route') {
        if (!walking && !simulated) {
          const arrive = document.createElement('button');
          arrive.className = 'button primary';
          arrive.textContent = zh ? '模拟到达起点' : 'Simulate arrival at start';
          arrive.dataset.mine = 'simulate-arrival';
          mine.bindAction(arrive);
          group('start',zh?'前往起点':'Smart Start',[arrive]);
        }
        group('walk', zh?'漫游模拟':'Walk simulation',[
          action('simulation'), walking && debug.querySelector('#mine-simulator'),
          walking && debug.querySelector('#mine-click-mode')?.parentElement, action('real')
        ]);
        if (walking && simulated && !task.branch) {
          const version = task.versions.find(v=>v.id===task.active_version);
          const jumps = version.stops.map(({node_id,direction},index)=>{
            const node = task.nodes[node_id];
            const point = node.spatial[node.kind==='segment' && direction==='reverse'?'exit':'entry'];
            const button = document.createElement('button');
            button.className = 'button secondary';
            button.textContent = (index+1)+' · '+node.name;
            button.disabled = !point || node.status!=='verified';
            button.onclick = () => {
              close();
              mine.pickSimulationPoint(point);
            };
            return button;
          });
          group('jump',zh?'模拟定位到节点':'Jump to stop',jumps);
        }
        if (walking) group('discover',zh?'沿途发现':'Discovery',[
          action('compare-warm'),action('compare-cold'),action('discovery-debug')
        ]);
      }
      group('evidence',zh?'路线核验':'Route checks',[
        action('debug'), state.screen==='preview' && action('verify'),debug.querySelector('pre')
      ]);
    } else {
      const link = document.createElement('a');
      link.href = '#route';
      link.textContent = zh?'前往当前漫游':'Open Your Walk';
      const info = document.createElement('p');
      info.textContent = zh?'在路线预览中检查证据，进入漫游后可模拟定位和步行。':'Review evidence in Route Preview or simulate a walk in Your Walk.';
      group('walk',zh?'漫游调试':'Walk testing',[info,link]);
    }
    dialog.showModal();
    body.scrollTop = openPanel.scroll;
  }

  const restore = () => {
    if (debug) debug.replaceChildren(...originals);
    body.replaceChildren();
  };
  const close = () => {
    openPanel = null;
    dialog.close();
    restore();
  };
  gear.onclick = show;
  dialog.querySelector('header button').onclick = close;
  dialog.oncancel = close;
  dialog.onclick = event => {
    if (event.target === dialog || event.target.closest('a, [data-mine="real"], [data-mine="simulation"], [data-mine="simulate-arrival"]')) close();
  };
  body.onscroll = () => { if (dialog.open) openPanel.scroll = body.scrollTop; };
  mobile.addEventListener('change', close);
  cleanup = () => {
    mobile.removeEventListener('change', close);
    if (dialog.open) { dialog.close(); restore(); }
    gear.remove();
    dialog.remove();
  };
  if (openPanel) show();
}
