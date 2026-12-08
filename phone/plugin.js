import { createGMPlugin } from './vendor/gm-plugin-web-sdk.esm.js';
import { categories as baseCategories, recipes as baseRecipes } from './recipes.mjs';
import { addedRecipes, addedVariants } from './recipes-expanded.mjs';
import { encodeRecipe, syncRecipe } from './protocol.mjs';

const categories = [...baseCategories, '甜点', '饮品'];
const recipes = [
  ...baseRecipes.map((recipe) => ({
    ...recipe,
    versions: [...recipe.versions, ...(addedVariants[recipe.name] ?? [])],
  })),
  ...addedRecipes,
];
const pageSize = 36;
const searchText = (value) => value.normalize('NFKC').toLowerCase();
const gm = createGMPlugin({ timeoutMs: 8000 });
const $ = (id) => document.getElementById(id);
const idleText = '同步后，镜腿单击下一步、双击上一步、长按控制计时。';
const prepared = new Map();
const searchable = recipes.map((recipe) => ({
  recipe,
  name: searchText(recipe.name),
  names: searchText([recipe.name, recipe.aliases].join(' ')),
  versions: recipe.versions.map(({ label, ingredients }) => searchText([label, ...ingredients].join(' '))),
}));
let category = '全部';
let matches = [];
let shown = 0;
let selected;
let variantIndex = 0;
let origin;
let catalogScroll = 0;
let pending;
let sending = false;

function element(tag, text, className) {
  const node = document.createElement(tag);
  if (text !== undefined) node.textContent = text;
  if (className) node.className = className;
  return node;
}

function showMore() {
  const start = shown;
  const rows = matches.slice(start, start + pageSize).map(({ recipe, variant }) => {
    const row = element('li');
    const button = element('button');
    button.type = 'button';
    const tile = element('span', recipe.category, 'tile');
    tile.dataset.type = recipe.category;
    const arrow = element('span', '›', 'arrow');
    arrow.setAttribute('aria-hidden', 'true');
    const caption = element('span');
    const subtitle = recipe.versions.length > 1
      ? recipe.versions.length + ' 种做法'
      : recipe.versions[0].label;
    caption.append(element('strong', recipe.name), element('small', subtitle));
    button.append(tile, caption, arrow);
    button.onclick = () => showRecipe(recipe, button, variant);
    row.append(button);
    return row;
  });
  $('recipes').append(...rows);
  shown += rows.length;
  // Keep keyboard navigation at the start of the page just added.
  if (document.activeElement === $('more')) rows[0]?.firstElementChild.focus();
  $('more').hidden = shown === matches.length;
  $('result-count').textContent = matches.length
    ? '显示 ' + shown + ' / ' + matches.length + ' 道菜'
    : '没有找到菜谱。换个食材试试，或切回「全部」。';
}

function renderCatalog() {
  for (const button of $('categories').children) {
    button.setAttribute('aria-pressed', String(button.textContent === category));
  }
  const query = searchText($('search').value.trim());
  const terms = query.split(/\s+/).filter(Boolean);
  matches = [];
  for (const { recipe, name, names, versions } of searchable) {
    if (category !== '全部' && recipe.category !== category) continue;
    const variant = versions.findIndex((text) =>
      terms.every((term) => names.includes(term) || text.includes(term)));
    if (variant < 0) continue;
    const rank = !query || name === query ? 0 : name.startsWith(query) ? 1 :
      terms.every((term) => names.includes(term)) ? 2 : 3;
    matches.push({ recipe, variant, rank });
  }
  matches.sort((a, b) => a.rank - b.rank);
  $('recipes').replaceChildren();
  shown = 0;
  showMore();
}

function showRecipe(recipe, button, initialVariant) {
  selected = recipe;
  variantIndex = initialVariant;
  pending = undefined;
  origin = button;
  catalogScroll = window.scrollY;
  $('catalog').hidden = true;
  $('detail').hidden = false;
  $('dish-name').textContent = recipe.name;
  $('dish-category').textContent = recipe.category;
  $('version-field').hidden = recipe.versions.length === 1;
  $('versions').replaceChildren(...recipe.versions.map(({ label }, index) => new Option(label, String(index))));
  $('versions').selectedIndex = variantIndex;
  renderVariant();
  window.scrollTo(0, 0);
  $('dish-name').focus({ preventScroll: true });
}

function setStatus(message = idleText, error = false) {
  $('status').textContent = message;
  $('status').dataset.error = String(error);
  $('send').textContent = sending ? '正在同步…' : error && pending ? '重新同步' : '开始做菜';
  for (const id of ['send', 'versions', 'back', 'nod']) $(id).disabled = sending;
}

function renderVariant() {
  const version = selected.versions[variantIndex];
  const summary = [version.portions, version.steps.length + ' 步'].filter(Boolean);
  if (selected.versions.length === 1) summary.unshift(version.label);
  $('variant-summary').textContent = summary.join(' · ');
  let checked = prepared.get(version);
  if (!checked) {
    checked = new Set();
    prepared.set(version, checked);
  }
  const updatePrep = () => {
    $('prep-count').textContent = '已备 ' + checked.size + ' / ' + version.ingredients.length;
  };
  $('ingredients').replaceChildren(...version.ingredients.map((item, index) => {
    const row = element('li');
    const label = element('label');
    const checkbox = element('input');
    checkbox.type = 'checkbox';
    checkbox.checked = checked.has(index);
    checkbox.onchange = () => {
      if (checkbox.checked) checked.add(index);
      else checked.delete(index);
      updatePrep();
    };
    label.append(checkbox, element('span', item));
    row.append(label);
    return row;
  }));
  updatePrep();
  $('steps').replaceChildren(...version.steps.map(({ title, body, seconds }, index) => {
    const row = element('li');
    const number = element('span', String(index + 1), 'step-number');
    number.setAttribute('aria-hidden', 'true');
    const copy = element('div');
    copy.append(element('strong', title), element('p', body));
    if (seconds > 0) {
      const minutes = Math.floor(seconds / 60);
      const rest = seconds % 60;
      const duration = (minutes ? minutes + ' 分钟' : '') + (minutes && rest ? ' ' : '') + (rest ? rest + ' 秒' : '');
      copy.append(element('span', '参考计时 · ' + duration, 'timer-note'));
    }
    row.append(number, copy);
    return row;
  }));
  const { source } = version;
  $('source').textContent = source.name + ' ↗';
  $('source').href = source.url;
  $('source').title = source.title ?? '';
  $('source-author').textContent = source.attribution ?? '';
  $('source-history').hidden = !source.history;
  $('source-history').href = source.history ?? source.url;
  $('source-license').hidden = !source.license;
  $('source-license').href = source.license ?? source.url;
  $('source-license').textContent = source.licenseName ?? '';
  $('source-collection').hidden = !source.collection;
  $('source-collection').href = source.collection ?? source.url;
  $('source-changes').textContent = source.changes ?? '';
  setStatus();
}

function syncError(error) {
  switch (error?.code) {
    case 'ACK_TIMEOUT': return '眼镜还没确认。打开眼镜上的做饭模式，连上后重新同步。';
    case 'RECIPE_REJECTED': return '眼镜未能读取菜谱。请检查手机和眼镜端是否来自同一个安装包。';
    case 'PERMISSION_DENIED': return '请在 MemoMind 中允许此插件与眼镜通信，再重新同步。';
    case 'NOT_SUPPORTED': return '当前宿主不支持同步。请用支持配对插件的 MemoMind 或 Desktop Studio 打开。';
    default: return '同步未成功。请确认 MemoMind 已连接眼镜，且做饭模式已打开，再试一次。';
  }
}

async function send() {
  if (!selected || sending) return;
  const version = selected.versions[variantIndex];
  const nod = $('nod').checked;
  sending = true;
  setStatus('正在等待眼镜确认菜谱…');
  let message;
  let error = false;
  try {
    await gm.ready();
    if (!pending) {
      const nonce = crypto.getRandomValues(new Uint32Array(1))[0] || 1;
      const packet = encodeRecipe(selected.name, version.steps, nonce, nod);
      pending = { nonce, packet };
    }
    const ack = await syncRecipe(gm, pending.packet, pending.nonce);
    pending = undefined;
    message = nod && !ack.nod
      ? '已同步。当前眼镜的点头翻页不可用，可以用镜腿按键。'
      : '已同步到眼镜，可以锁屏做菜。' + (ack.nod ? ' 点头或单击看下一步。' : ' 单击看下一步。');
  } catch (cause) {
    error = true;
    message = syncError(cause);
  } finally {
    sending = false;
    setStatus(message, error);
  }
}

$('totals').textContent = recipes.length + ' 道菜 · ' +
  recipes.reduce((count, recipe) => count + recipe.versions.length, 0) + ' 种做法';
$('categories').replaceChildren(...['全部', ...categories].map((value) => {
  const button = element('button', value);
  button.type = 'button';
  button.onclick = () => {
    category = value;
    renderCatalog();
  };
  return button;
}));
$('search').addEventListener('input', (event) => {
  if (!event.isComposing) renderCatalog();
});
$('search').addEventListener('compositionend', renderCatalog);
$('more').onclick = showMore;
$('back').onclick = () => {
  $('detail').hidden = true;
  $('catalog').hidden = false;
  selected = undefined;
  pending = undefined;
  window.scrollTo(0, catalogScroll);
  origin.focus({ preventScroll: true });
};
$('versions').onchange = () => {
  variantIndex = Number($('versions').value);
  pending = undefined;
  renderVariant();
};
$('nod').onchange = () => { pending = undefined; setStatus(); };
$('send').onclick = send;
window.addEventListener('pagehide', (event) => {
  if (!event.persisted) gm.close();
});
renderCatalog();
void gm.ready().catch(() => {});
