/**
 * Personal Google Drive upload bridge for Family Expense Tracker.
 *
 * Why: Google Service Accounts have 0 GB storage quota on consumer @gmail.com Drive folders.
 * Deploying this tiny script as a Web App ("Execute as: Me", "Who has access: Anyone")
 * lets your Cloud Run backend archive every receipt directly into your Drive folder
 * using your personal Google One quota with zero expiring OAuth tokens.
 *
 * Setup (1 minute):
 * 1. Open https://script.google.com -> New project -> paste this file.
 * 2. Project Settings -> Script Properties -> add key `UPLOAD_SECRET` (any long random string).
 * 3. Deploy -> New deployment -> Web app -> Execute as: Me -> Who has access: Anyone -> Deploy.
 * 4. Copy the Web app URL (https://script.google.com/macros/s/.../exec) and set
 *    DRIVE_WEBHOOK_URL and DRIVE_WEBHOOK_SECRET on Cloud Run (`expense-api`).
 */

const DEFAULT_FOLDER_ID = '10V0M8YQNXXWFig6sdBzDKF9y0pyKPRK-';

function doPost(e) {
  try {
    const body = JSON.parse((e.postData && e.postData.contents) || '{}');
    const expectedSecret = PropertiesService.getScriptProperties().getProperty('UPLOAD_SECRET') || '';
    if (!expectedSecret || body.secret !== expectedSecret) {
      return jsonResponse({ error: 'unauthorized' });
    }

    const folderId = body.folder_id || DEFAULT_FOLDER_ID;
    const fileName = body.file_name || ('receipt-' + Date.now());
    const mimeType = body.mime_type || 'application/octet-stream';
    const bytes = Utilities.base64Decode(body.content_base64 || '');
    const blob = Utilities.newBlob(bytes, mimeType, fileName);

    const folder = DriveApp.getFolderById(folderId);
    const file = folder.createFile(blob);

    return jsonResponse({
      file_id: file.getId(),
      web_view_link: file.getUrl(),
      name: file.getName(),
    });
  } catch (err) {
    return jsonResponse({ error: String(err) });
  }
}

function jsonResponse(obj) {
  return ContentService
    .createTextOutput(JSON.stringify(obj))
    .setMimeType(ContentService.MimeType.JSON);
}
