'use strict';

const byId = (id) => document.getElementById(id);
const token = document.querySelector('meta[name="local-editor"]').content;
const form = byId('parse-form');
const picture = byId('screenshot');
const dropZone = byId('drop-zone');
const loginHelp = byId('login-help');
const wechatOpen = byId('open-wechat');
const loginRetry = byId('login-retry');
const body = byId('body');
const comments = byId('comments');
const dialog = byId('confirm');
let selectedFile;
let draft;
let draftDirty = false;
let commentInputs = [];
let busy = false;

function selectFile(file) {
  selectedFile = file;
  byId('file-name').textContent = file ? file.name : 'JPG、PNG 或 WebP，最大 24 MB';
}

if (picture && dropZone) {
  picture.addEventListener('change', () => selectFile(picture.files[0]));
  for (const event of ['dragenter', 'dragover']) {
    dropZone.addEventListener(event, (e) => {
      e.preventDefault();
      dropZone.classList.add('dragging');
    });
  }
  dropZone.addEventListener('dragleave', () => dropZone.classList.remove('dragging'));
  dropZone.addEventListener('drop', (e) => {
    e.preventDefault();
    dropZone.classList.remove('dragging');
    const file = e.dataTransfer.files[0];
    if (file) {
      picture.files = e.dataTransfer.files;
      selectFile(file);
    }
  });
}

function message(id, text, error = false) {
  const element = byId(id);
  element.textContent = text;
  element.classList.toggle('error', error);
}

async function request(path, content, headers = {}) {
  const response = await fetch(path, {
    method: 'POST',
    headers: {'X-Local-Editor': token, ...headers},
    body: content,
  });
  const result = await response.json();
  if (!response.ok) {
    const error = new Error(result.error);
    error.status = response.status;
    error.action = result.action;
    throw error;
  }
  return result;
}

function fitCommentFields(fields) {
  for (const field of fields) field.style.height = 'auto';
  const heights = fields.map((field) => field.scrollHeight + field.offsetHeight - field.clientHeight);
  fields.forEach((field, index) => { field.style.height = heights[index] + 'px'; });
}

let commentsWidth;
new ResizeObserver(([entry]) => {
  const width = entry.contentRect.width;
  if (width && width !== commentsWidth) {
    commentsWidth = width;
    fitCommentFields(commentInputs);
  }
}).observe(comments);

function commentRow(comment, reply = false) {
  const row = document.createElement('div');
  row.className = reply ? 'comment-row reply' : 'comment-row';
  const avatar = document.createElement('img');
  avatar.className = 'avatar';
  avatar.src = comment.preview_avatar;
  avatar.alt = '';
  avatar.loading = 'lazy';
  const content = document.createElement('div');
  const meta = document.createElement('div');
  meta.className = 'comment-meta';
  const name = document.createElement('b');
  name.textContent = comment.nick || '未识别昵称';
  meta.append(name);
  for (const value of [comment.is_author ? '作者' : '', comment.loc, comment.time,
                       comment.reply_to ? '回复 ' + comment.reply_to : '',
                       comment.like ? '赞 ' + comment.like : '']) {
    if (value) {
      const label = document.createElement('span');
      label.textContent = value;
      meta.append(label);
    }
  }
  const field = document.createElement('textarea');
  field.value = comment.text || '';
  field.rows = 2;
  field.maxLength = 12000;
  field.setAttribute('aria-label', name.textContent + (reply ? '的回复' : '的留言'));
  field.addEventListener('input', () => fitCommentFields([field]));
  commentInputs.push(field);
  content.append(meta, field);
  row.append(avatar, content);
  return row;
}

function showDraft(result) {
  draft = result;
  draftDirty = false;
  byId('title').value = result.meta.title;
  byId('date').value = result.meta.date;
  byId('ip-location').value = result.meta.ip_location || '';
  const account = byId('account');
  const detected = result.meta.account || result.meta.author || '';
  account.value = ['金渐成','天玑'].includes(detected) ? '金渐成' :
    ['天机奇谈','天玑奇谈','奇谈Sir'].includes(detected) ? '天机奇谈' : '';
  account.disabled = Boolean(account.value);
  body.innerHTML = result.meta.body_html;
  const sourceImage = byId('source-image');
  if (sourceImage) {
    byId('source-link').href = result.source;
    sourceImage.src = result.source;
    sourceImage.parentElement.scrollTop = 0;
  }
  const count = byId('count');
  const check = result.comments.count_check;
  const main = result.comments.items.length;
  const replies = result.comments.items.reduce((total, item) => total + item.replies.length, 0);
  let summary = (result.meta.account || result.meta.author || '公众号未识别') + ' · 主评 ' + main + ' 条 · 回复 ' + replies + ' 条';
  if (check) {
    summary += ' · ' + (check.status === 'matched' ? '留言 ' + check.expected + ' 条，数量校验通过' :
      check.status === 'mismatched' ? '标题 ' + check.expected + ' 条，解析 ' + check.actual + ' 条，待复核' :
      '标题数字未识别，数量未校验');
  }
  count.textContent = summary + (result.comment_warning ? ' · ' + result.comment_warning : '');
  if (loginHelp && result.comment_warning) {
    const link = document.createElement('a');
    link.href = '#login-help';
    link.textContent = '查看登录步骤';
    link.addEventListener('click', () => { loginHelp.open = true; });
    count.append(' ', link);
  }
  count.classList.toggle('warning', Boolean(result.comment_warning || (check && check.status !== 'matched')));
  commentInputs = [];
  const groups = result.comments.items.map((comment) => {
    const group = document.createElement('article');
    group.className = 'comment-group';
    group.append(commentRow(comment), ...comment.replies.map((reply) => commentRow(reply, true)));
    return group;
  });
  comments.replaceChildren(...groups);
  byId('review').hidden = false;
  fitCommentFields(commentInputs);
  byId('archive-preview').hidden = true;
  message('save-status', '');
  byId('review').scrollIntoView({block: 'start', behavior: 'smooth'});
}

function setBusy(value) {
  busy = value;
  byId('parse').disabled = value;
  byId('review-save').disabled = value;
  if (loginRetry) loginRetry.disabled = value;
}

byId('review').addEventListener('input', () => { draftDirty = true; });
loginRetry?.addEventListener('click', () => form.requestSubmit());
wechatOpen?.addEventListener('click', async () => {
  wechatOpen.disabled = true;
  message('wechat-open-status', '正在打开微信…');
  try {
    const result = await request('/api/open-wechat', '{}', {'Content-Type': 'application/json'});
    message('wechat-open-status', result.message);
  } catch (error) {
    message('wechat-open-status', error.message, true);
  } finally {
    wechatOpen.disabled = false;
  }
});

form.addEventListener('submit', async (event) => {
  event.preventDefault();
  if (busy) return;
  if (picture && !selectedFile) {
    message('status', '请先选择留言区长截图', true);
    return;
  }
  if (draftDirty && !window.confirm('重新读取将替换当前编辑区。继续？')) return;
  setBusy(true);
  if (loginHelp) loginHelp.hidden = true;
  message('status', picture ? '正在读取正文、识别留言。长截图可能需要几十秒。' : '正在抓取正文和留言…');
  try {
    const url = new URL(byId('url').value).href;
    const result = picture ? await request('/api/parse', selectedFile, {
      'Content-Type': 'application/octet-stream',
      'X-Article-URL': url,
      'X-Image-Modified': String(selectedFile.lastModified),
    }) : await request('/api/parse', JSON.stringify({url}), {
      'Content-Type': 'application/json',
    });
    showDraft(result);
    if (loginHelp) {
      loginHelp.hidden = !result.comment_warning;
      loginHelp.open = Boolean(result.comment_warning);
      byId('parse').textContent = '重新抓取';
    }
    message('status', result.comment_warning || (result.missing_body ?
      '微信正文未取到，可以手动补填。' : (picture ? '解析完成' : '抓取完成')));
  } catch (error) {
    message('status', error.message, true);
    if (loginHelp && error.status === 422) {
      loginHelp.hidden = false;
      loginHelp.open = true;
      byId('parse').textContent = '重新抓取';
    }
  } finally {
    setBusy(false);
  }
});

body.addEventListener('click', (event) => {
  if (event.target.closest('a')) event.preventDefault();
});
body.addEventListener('dragover', (event) => event.preventDefault());
body.addEventListener('drop', (event) => event.preventDefault());
body.addEventListener('paste', (event) => {
  event.preventDefault();
  const selection = window.getSelection();
  if (!selection.rangeCount) return;
  const range = selection.getRangeAt(0);
  const fragment = document.createDocumentFragment();
  const lines = event.clipboardData.getData('text/plain').split(/\r\n|\r|\n/);
  lines.forEach((line, index) => {
    if (index) fragment.append(document.createElement('br'));
    fragment.append(document.createTextNode(line));
  });
  const last = fragment.lastChild;
  range.deleteContents();
  range.insertNode(fragment);
  range.setStartAfter(last);
  range.collapse(true);
  selection.removeAllRanges();
  selection.addRange(range);
});

function confirmAction(title, detail) {
  byId('confirm-title').textContent = title;
  byId('confirm-detail').textContent = detail;
  dialog.returnValue = '';
  dialog.showModal();
  return new Promise((resolve) => {
    dialog.addEventListener('close', () => resolve(dialog.returnValue === 'save'), {once: true});
  });
}

byId('review-save').addEventListener('click', async () => {
  if (busy || !draft) return;
  const title = byId('title').value.trim();
  const date = byId('date').value;
  if (!byId('account').value) {
    message('save-status', '公众号未识别，请先选择公众号', true);
    return;
  }
  if (!title || !date) {
    message('save-status', '请填写文章标题和发布日期', true);
    return;
  }
  const check = draft.comments.count_check;
  const warning = draft.comments.comment_error ? ' 留言获取失败，已有归档将受到保护。' : draft.comment_warning ? ' 留言未核实，本次只保存已取得的内容。' :
    (check && check.status !== 'matched' ? ' 留言数量仍待核对。' : '');
  if (!await confirmAction('保存到本地归档？', date + ' · ' + title + warning + (draft.comments.time_warning ? ' ' + draft.comments.time_warning : ''))) return;
  const payload = {id: draft.id, title, date, account: byId('account').value, ip_location: byId('ip-location').value.trim(), body: body.innerHTML,
                   comments: commentInputs.map((input) => input.value), confirmed: true};
  setBusy(true);
  message('save-status', '正在保存…');
  try {
    let result;
    while (true) {
      try {
        result = await request('/api/archive', JSON.stringify(payload), {'Content-Type': 'application/json'});
        break;
      } catch (error) {
        if (error.status !== 409) throw error;
        const action = error.action === 'accept_ip_change' ? 'accept_ip_change' : 'replace';
        if (payload[action]) throw error;
        if (!await confirmAction('归档异常，请确认', error.message)) {
          message('save-status', '已取消归档');
          return;
        }
        payload[action] = true;
      }
    }
    const preview = byId('archive-preview');
    preview.href = result.preview;
    preview.hidden = false;
    message('save-status', '已归档 · ' + result.html.split('/').pop());
  } catch (error) {
    message('save-status', error.message, true);
  } finally {
    setBusy(false);
  }
});
