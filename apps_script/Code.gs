/**
 * CoFound Lab — Google Sheets backend for the Project Room agent.
 *
 * Setup (once):
 *  1. Open the Google Sheet → Extensions → Apps Script, paste this file.
 *  2. Project Settings → Script Properties → add SHARED_SECRET (a long random string).
 *  3. Run setup() once and allow the permissions (Sheets + send email as you).
 *  4. Deploy → New deployment → Web app → Execute as: Me, Who has access: Anyone.
 *     Copy the /exec URL. Keep the URL and the secret out of GitHub.
 */

const HEADERS = {
  Profiles: ['id', 'name', 'email', 'role', 'skills', 'looking_for', 'goal', 'hours', 'city', 'languages', 'bio', 'interests', 'created_at', 'user_id', 'side', 'university', 'linkedin', 'idea'],
  Users: ['id', 'name', 'email', 'pass_hash', 'salt', 'created_at'],
  Matches: ['id', 'from_name', 'to_name', 'status', 'created_at'],
  Messages: ['id', 'match_id', 'author', 'text', 'created_at'],
  Proposals: ['id', 'match_id', 'plan', 'confirmed_by', 'status', 'created_at'],
  Sprints: ['id', 'name', 'goal', 'start_date', 'end_date', 'stress_date', 'stress_moment', 'members', 'created_at', 'template'],
  Tasks: ['id', 'sprint_id', 'title', 'owner', 'status', 'due_date', 'instruction', 'created_at', 'done_at'],
  Chat: ['id', 'sprint_id', 'author', 'text', 'created_at'],
  Reviews: ['id', 'sprint_id', 'reviewer', 'reviewee', 'q1_delivery', 'q2_deadlines', 'q3_change', 'q4_conflict', 'q5_communication', 'q6_skills_fit', 'q7_continue', 'q8_text', 'created_at'],
  Comments: ['id', 'review_id', 'author', 'text', 'created_at'],
  Log: ['time', 'action', 'detail'],
};
// Reviews are stored unchanged: no update or delete through the API.
const IMMUTABLE = ['Reviews'];
const MAX_EMAILS_PER_DAY = 20;

function setup() {
  const ss = SpreadsheetApp.getActiveSpreadsheet();
  Object.keys(HEADERS).forEach(function (name) {
    let sh = ss.getSheetByName(name);
    if (!sh) sh = ss.insertSheet(name);
    sh.getRange(1, 1, 1, HEADERS[name].length).setValues([HEADERS[name]]).setFontWeight('bold');
    sh.setFrozenRows(1);
    sh.getRange('A:Z').setNumberFormat('@'); // keep dates and ids as plain text
  });
  MailApp.getRemainingDailyQuota(); // triggers the email permission prompt
  Logger.log('Setup done');
}

function doGet() {
  return json_({ ok: true, result: 'CoFound Lab API is running. Use POST.' });
}

function doPost(e) {
  try {
    const req = JSON.parse((e && e.postData && e.postData.contents) || '{}');
    const secret = PropertiesService.getScriptProperties().getProperty('SHARED_SECRET');
    if (!secret || req.secret !== secret) return json_({ ok: false, error: 'unauthorized' });

    switch (req.action) {
      case 'list':   return json_({ ok: true, result: list_(sheet_(req.sheet)) });
      case 'append': return withLock_(function () { return append_(sheet_(req.sheet), req.row); });
      case 'update': mutable_(req.sheet); return withLock_(function () { return update_(sheet_(req.sheet), req.id, req.fields); });
      case 'delete': mutable_(req.sheet); return withLock_(function () { return delete_(sheet_(req.sheet), req.id); });
      case 'email':  return withLock_(function () { return email_(req); });
      default:       return json_({ ok: false, error: 'unknown action: ' + req.action });
    }
  } catch (err) {
    return json_({ ok: false, error: String(err) });
  }
}

// ---------- helpers ----------
function mutable_(name) {
  if (IMMUTABLE.indexOf(name) >= 0) throw new Error(name + ' cannot be changed');
}

function sheet_(name) {
  if (!HEADERS[name]) throw new Error('unknown sheet: ' + name);
  const sh = SpreadsheetApp.getActiveSpreadsheet().getSheetByName(name);
  if (!sh) throw new Error('sheet missing, run setup(): ' + name);
  return sh;
}

function list_(sh) {
  const values = sh.getDataRange().getDisplayValues();
  const head = values.shift();
  return values.filter(function (r) { return r[0] !== ''; }).map(function (r) {
    const o = {};
    head.forEach(function (h, i) { o[h] = r[i]; });
    return o;
  });
}

function append_(sh, row) {
  if (!row || typeof row !== 'object') throw new Error('row is required');
  const head = HEADERS[sh.getName()];
  if (head[0] === 'id' && !row.id) throw new Error('id is required');
  sh.appendRow(head.map(function (h) { return row[h] === undefined ? '' : String(row[h]); }));
  return json_({ ok: true, result: row });
}

function findRow_(sh, id) {
  const ids = sh.getRange(1, 1, sh.getLastRow(), 1).getDisplayValues();
  for (let i = 1; i < ids.length; i++) if (ids[i][0] === id) return i + 1;
  throw new Error(id + ' not found');
}

function update_(sh, id, fields) {
  const head = HEADERS[sh.getName()];
  const r = findRow_(sh, id);
  Object.keys(fields || {}).forEach(function (k) {
    const c = head.indexOf(k);
    if (c < 1) throw new Error('field not editable: ' + k);
    sh.getRange(r, c + 1).setValue(String(fields[k]));
  });
  const row = {};
  const vals = sh.getRange(r, 1, 1, head.length).getDisplayValues()[0];
  head.forEach(function (h, i) { row[h] = vals[i]; });
  log_('update', id + ' ' + JSON.stringify(fields));
  return json_({ ok: true, result: row });
}

function delete_(sh, id) {
  sh.deleteRow(findRow_(sh, id));
  log_('delete', sh.getName() + ' ' + id);
  return json_({ ok: true, result: { deleted: id } });
}

function email_(req) {
  const to = String(req.to || '').trim();
  if (!/^[^@\s]+@[^@\s]+\.[^@\s]+$/.test(to)) throw new Error('invalid email');
  if (!req.subject || !req.body) throw new Error('subject and body are required');
  const today = Utilities.formatDate(new Date(), 'Asia/Tbilisi', 'yyyy-MM-dd');
  const sentToday = list_(sheet_('Log')).filter(function (r) {
    return r.action === 'email' && String(r.time).indexOf(today) === 0;
  }).length;
  if (sentToday >= MAX_EMAILS_PER_DAY) throw new Error('daily email limit reached');
  MailApp.sendEmail({ to: to, subject: String(req.subject).slice(0, 200),
                      body: String(req.body).slice(0, 5000), name: 'CoFound Lab' });
  log_('email', to + ' | ' + req.subject);
  return json_({ ok: true, result: { sent: true, to: to } });
}

function log_(action, detail) {
  const time = Utilities.formatDate(new Date(), 'Asia/Tbilisi', "yyyy-MM-dd'T'HH:mm:ss");
  sheet_('Log').appendRow([time, action, detail]);
}

function withLock_(fn) {
  const lock = LockService.getScriptLock();
  lock.waitLock(20000);
  try { return fn(); } finally { lock.releaseLock(); }
}

function json_(obj) {
  return ContentService.createTextOutput(JSON.stringify(obj)).setMimeType(ContentService.MimeType.JSON);
}
