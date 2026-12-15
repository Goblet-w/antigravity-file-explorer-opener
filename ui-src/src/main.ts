import {
  App,
  applyDocumentTheme,
  applyHostStyleVariables,
} from '@modelcontextprotocol/ext-apps';

interface FileItem {
  path: string;
  label?: string;
  note?: string;
  dir?: string;
  isDir?: boolean;
  exists?: boolean;
}

interface ToolPayload {
  mode?: 'inline';
  title?: string;
  items?: FileItem[];
}

interface ActionResult {
  ok?: boolean;
  action?: string;
  path?: string;
  message?: string;
}

interface AppState {
  title: string;
  items: FileItem[];
  loading: boolean;
  toast: { text: string; kind: 'info' | 'warning' | 'error' } | null;
  flashMap: Record<string, string>;
}

const state: AppState = {
  title: '文件快速定位',
  items: [],
  loading: true,
  toast: null,
  flashMap: {},
};

const app = new App({ name: 'File Explorer Opener', version: '1.0.0' }, {});
let toastTimer: number | undefined;

function applyThemeFromContext(ctx: any): void {
  if (!ctx) return;
  if (ctx.theme) {
    applyDocumentTheme(ctx.theme);
  }
  if (ctx.styles && ctx.styles.variables) {
    applyHostStyleVariables(ctx.styles.variables);
  }
}

function showToast(text: string, kind: 'info' | 'warning' | 'error' = 'info'): void {
  state.toast = { text, kind };
  render();
  if (toastTimer !== undefined) {
    window.clearTimeout(toastTimer);
  }
  toastTimer = window.setTimeout(() => {
    state.toast = null;
    render();
  }, 3200);
}

function setFlash(key: string, label: string): void {
  state.flashMap[key] = label;
  render();
  window.setTimeout(() => {
    if (state.flashMap[key] === label) {
      delete state.flashMap[key];
      render();
    }
  }, 1600);
}

function applyPayload(payload: ToolPayload | undefined): void {
  if (!payload || typeof payload !== 'object') return;
  state.loading = false;
  state.title = payload.title || '文件快速定位';
  state.items = Array.isArray(payload.items) ? payload.items : [];
  render();
}

function parseInputPreview(args: Record<string, any> | undefined): void {
  if (!args || typeof args !== 'object') return;
  if (Array.isArray(args.files)) {
    state.title = typeof args.title === 'string' && args.title.trim() ? args.title.trim() : '文件快速定位';
    state.items = args.files
      .map((entry: any) => {
        if (typeof entry === 'string') {
          return { path: entry, label: basename(entry), exists: true } as FileItem;
        }
        if (entry && typeof entry.path === 'string') {
          return {
            path: entry.path,
            label: entry.label || basename(entry.path),
            note: entry.note || '',
            exists: true,
          } as FileItem;
        }
        return null;
      })
      .filter((x): x is FileItem => x !== null);
    state.loading = false;
    render();
  }
}

function basename(p: string): string {
  const parts = p.replace(/\//g, '\\').split('\\').filter(Boolean);
  return parts.length > 0 ? parts[parts.length - 1] : p;
}

function el<K extends keyof HTMLElementTagNameMap>(
  tag: K,
  className?: string,
  text?: string,
): HTMLElementTagNameMap[K] {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined) node.textContent = text;
  return node;
}

function createFolderSvg(className: string): SVGSVGElement {
  const ns = 'http://www.w3.org/2000/svg';
  const svg = document.createElementNS(ns, 'svg');
  svg.setAttribute('viewBox', '0 0 24 24');
  svg.setAttribute('fill', 'currentColor');
  svg.setAttribute('class', className);
  const path = document.createElementNS(ns, 'path');
  path.setAttribute(
    'd',
    'M10 4H4c-1.1 0-2 .9-2 2v12c0 1.1.9 2 2 2h16c1.1 0 2-.9 2-2V8c0-1.1-.9-2-2-2h-8l-2-2z',
  );
  svg.appendChild(path);
  return svg;
}

function createFileSvg(className: string): SVGSVGElement {
  const ns = 'http://www.w3.org/2000/svg';
  const svg = document.createElementNS(ns, 'svg');
  svg.setAttribute('viewBox', '0 0 24 24');
  svg.setAttribute('fill', 'none');
  svg.setAttribute('stroke', 'currentColor');
  svg.setAttribute('stroke-width', '1.8');
  svg.setAttribute('class', className);
  const path = document.createElementNS(ns, 'path');
  path.setAttribute('d', 'M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z');
  const poly = document.createElementNS(ns, 'polyline');
  poly.setAttribute('points', '14 2 14 8 20 8');
  svg.appendChild(path);
  svg.appendChild(poly);
  return svg;
}

async function handleReveal(path: string, flashKey: string, openParent = false): Promise<void> {
  if (!path.trim()) return;
  try {
    const res = await app.callServerTool({
      name: 'app_reveal_in_explorer',
      arguments: { path, openParent },
    });
    const sc = (res && res.structuredContent ? res.structuredContent : {}) as ActionResult;
    if (res && res.isError) {
      showToast(sc.message || '打开文件管理器失败', 'error');
      return;
    }
    setFlash(flashKey, '已打开 ✓');
    if (sc.action === 'parent_fallback' && sc.message) {
      showToast(sc.message, 'warning');
    }
  } catch (err: any) {
    showToast(err && err.message ? err.message : '调用打开工具失败', 'error');
  }
}

async function handleCopy(text: string, flashKey: string): Promise<void> {
  if (!text) return;
  try {
    const res = await app.callServerTool({
      name: 'app_copy_path',
      arguments: { text },
    });
    const sc = (res && res.structuredContent ? res.structuredContent : {}) as ActionResult;
    if (res && res.isError) {
      showToast(sc.message || '复制失败', 'error');
      return;
    }
    setFlash(flashKey, '已复制 ✓');
  } catch (err: any) {
    showToast(err && err.message ? err.message : '复制失败', 'error');
  }
}

function renderFileList(items: FileItem[]): HTMLElement {
  if (items.length === 0) {
    return el('div', 'empty-state', '暂无可展示的文件路径。');
  }

  const list = el('div', 'file-list');
  items.forEach((item, idx) => {
    const row = el('div', 'file-row');

    const info = el('div', 'file-info');
    info.appendChild(
      item.isDir ? createFolderSvg('item-icon dir') : createFileSvg('item-icon'),
    );

    const textCol = el('div', 'file-text');
    const titleLine = el('div', 'file-title-line');
    titleLine.appendChild(el('span', 'file-name', item.label || basename(item.path)));

    if (item.note) {
      titleLine.appendChild(el('span', 'note-pill', item.note));
    }
    if (item.exists === false) {
      titleLine.appendChild(el('span', 'missing-pill', '文件不存在，将打开所在目录'));
    }

    const pathEl = el('div', 'file-path', item.path);
    pathEl.title = item.path;

    textCol.appendChild(titleLine);
    textCol.appendChild(pathEl);
    info.appendChild(textCol);

    const actions = el('div', 'file-actions');
    const revealKey = `reveal:${idx}`;
    const copyKey = `copy:${idx}`;

    const revealBtn = el(
      'button',
      `btn btn-sm btn-primary${state.flashMap[revealKey] ? ' btn-success' : ''}`,
      state.flashMap[revealKey] || 'Show in File Explorer',
    );
    revealBtn.type = 'button';
    revealBtn.addEventListener('click', () => {
      void handleReveal(item.path, revealKey, false);
    });

    const copyBtn = el(
      'button',
      `btn btn-sm${state.flashMap[copyKey] ? ' btn-success' : ''}`,
      state.flashMap[copyKey] || '复制路径',
    );
    copyBtn.type = 'button';
    copyBtn.addEventListener('click', () => {
      void handleCopy(item.path, copyKey);
    });

    actions.appendChild(revealBtn);
    actions.appendChild(copyBtn);

    row.appendChild(info);
    row.appendChild(actions);
    list.appendChild(row);
  });

  return list;
}

function getCommonFolder(items: FileItem[]): string | null {
  if (items.length === 0) return null;
  const dirs = new Set<string>();
  for (const item of items) {
    if (item.dir) {
      dirs.add(item.dir.toLowerCase());
    }
  }
  if (dirs.size === 1 && items[0].dir) {
    return items[0].dir;
  }
  return null;
}

function render(): void {
  const root = document.getElementById('app');
  if (!root) return;
  root.replaceChildren();

  if (state.loading) {
    root.appendChild(el('div', 'empty-state', '正在加载文件列表...'));
    return;
  }

  const header = el('div', 'header-row');
  const titleWrap = el('div', 'title-wrap');
  titleWrap.appendChild(createFolderSvg('title-icon'));
  titleWrap.appendChild(el('span', 'title-text', state.title));
  titleWrap.appendChild(el('span', 'badge', `${state.items.length} 项`));
  header.appendChild(titleWrap);

  const commonDir = getCommonFolder(state.items);
  if (commonDir && state.items.length > 1) {
    const dirBtn = el(
      'button',
      `btn btn-sm${state.flashMap['inline:dir'] ? ' btn-success' : ''}`,
      state.flashMap['inline:dir'] || '打开所在目录',
    );
    dirBtn.type = 'button';
    dirBtn.addEventListener('click', () => {
      void handleReveal(commonDir, 'inline:dir', true);
    });
    header.appendChild(dirBtn);
  }

  root.appendChild(header);
  if (state.toast) {
    root.appendChild(el('div', `toast ${state.toast.kind}`, state.toast.text));
  }
  root.appendChild(renderFileList(state.items));
}

async function init(): Promise<void> {
  app.ontoolinput = ({ arguments: args }: any) => {
    parseInputPreview(args);
  };
  app.ontoolresult = (result: any) => {
    if (result && result.structuredContent) {
      applyPayload(result.structuredContent as ToolPayload);
    } else {
      state.loading = false;
      render();
    }
  };
  app.onhostcontextchanged = (ctx: any) => {
    applyThemeFromContext(ctx);
  };

  await app.connect();
  applyThemeFromContext(app.getHostContext());
  render();
}

void init();
