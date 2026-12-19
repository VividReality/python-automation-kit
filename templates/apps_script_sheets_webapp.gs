/**
 * Google Apps Script web app: appends JSON rows to a sheet in the spreadsheet owner's Google account.
 *
 * Setup (inside the Google account that owns the spreadsheet):
 *   1. Open the target spreadsheet > Extensions > Apps Script. Paste this file.
 *   2. Project Settings > Script properties: add SHARED_SECRET = <long random string>.
 *   3. Deploy > New deployment > Web app. Execute as: Me. Who has access: Anyone.
 *      (Access is protected by SHARED_SECRET; the URL alone cannot write.)
 *   4. Put the /exec URL and the secret in the automation's environment settings.
 *
 * Request body: {"secret": "...", "sheet": "Leads", "row": {"column": "value", ...}}
 * Response:     {"ok": true, "row": <row number>} or {"ok": false, "error": "..."}
 */
function doPost(e) {
  var lock = LockService.getScriptLock();
  try {
    var body = JSON.parse(e.postData.contents);
    var expected = PropertiesService.getScriptProperties().getProperty('SHARED_SECRET');
    if (!expected || body.secret !== expected) return json_({ok: false, error: 'unauthorized'});
    if (!body.row || typeof body.row !== 'object') return json_({ok: false, error: 'missing row'});

    lock.waitLock(10000);  // serialise concurrent writes
    var ss = SpreadsheetApp.getActiveSpreadsheet();
    var sheet = ss.getSheetByName(body.sheet || 'Leads') || ss.insertSheet(body.sheet || 'Leads');
    var headers = sheet.getLastRow() > 0 ? sheet.getRange(1, 1, 1, sheet.getLastColumn()).getValues()[0] : [];
    Object.keys(body.row).forEach(function (k) {           // add any new columns
      if (headers.indexOf(k) === -1) { headers.push(k); sheet.getRange(1, headers.length).setValue(k); }
    });
    var values = headers.map(function (h) { return safe_(body.row[h] !== undefined ? body.row[h] : ''); });
    sheet.appendRow(values);
    return json_({ok: true, row: sheet.getLastRow()});
  } catch (err) {
    return json_({ok: false, error: String(err)});
  } finally {
    try { lock.releaseLock(); } catch (ignore) {}
  }
}

// Defence in depth against formula injection: text starting with = + - @ is stored as text.
function safe_(v) {
  return (typeof v === 'string' && /^[=+\-@\t\r]/.test(v)) ? "'" + v : v;
}

function json_(obj) {
  return ContentService.createTextOutput(JSON.stringify(obj)).setMimeType(ContentService.MimeType.JSON);
}
