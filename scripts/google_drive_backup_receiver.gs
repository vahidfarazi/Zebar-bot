/**
 * Google Apps Script receiver for Azarakhsh PostgreSQL backups.
 *
 * Set these Script Properties before deploying:
 *   BACKUP_FOLDER_ID     = the ID of a private Google Drive folder
 *   BACKUP_WEBHOOK_TOKEN = a long random secret shared with GitHub Actions
 *
 * Deploy as a Web app:
 *   Execute as: Me
 *   Who has access: Anyone
 *
 * The endpoint is publicly reachable, but accepts uploads only with the
 * secret token. Never put the token in a URL or commit it to source control.
 */

function doPost(e) {
  try {
    const props = PropertiesService.getScriptProperties();
    const expectedToken = props.getProperty("BACKUP_WEBHOOK_TOKEN");
    const folderId = props.getProperty("BACKUP_FOLDER_ID");

    if (!expectedToken || !folderId) {
      return jsonResponse_({ ok: false, error: "Receiver is not configured" });
    }

    if (!e || !e.postData || !e.postData.contents) {
      return jsonResponse_({ ok: false, error: "Empty request" });
    }

    const payload = JSON.parse(e.postData.contents);
    if (!payload.token || payload.token !== expectedToken) {
      return jsonResponse_({ ok: false, error: "Unauthorized" });
    }

    const filename = String(payload.filename || "");
    const validName = /^azarakhsh-postgresql-\\d{4}-\\d{2}-\\d{2}T\\d{2}-\\d{2}-\\d{2}Z\\.dump\\.enc$/;
    if (!validName.test(filename)) {
      return jsonResponse_({ ok: false, error: "Invalid backup filename" });
    }

    const encoded = String(payload.content_base64 || "");
    if (!encoded || encoded.length > 45 * 1024 * 1024) {
      return jsonResponse_({ ok: false, error: "Backup payload is empty or too large (limit approximately 33 MB)" });
    }

    const folder = DriveApp.getFolderById(folderId);

    // Make retries safe: do not create a second file with the same timestamp.
    const existing = folder.getFilesByName(filename);
    if (existing.hasNext()) {
      return jsonResponse_({ ok: true, filename: filename, alreadyExisted: true, deleted: 0 });
    }

    const bytes = Utilities.base64Decode(encoded);
    const blob = Utilities.newBlob(bytes, "application/octet-stream", filename);
    const created = folder.createFile(blob);

    // Retain the most recent 30 days of Azarakhsh backups only.
    const cutoff = new Date(Date.now() - 30 * 24 * 60 * 60 * 1000);
    const files = folder.getFiles();
    let deleted = 0;

    while (files.hasNext()) {
      const file = files.next();
      if (
        file.getId() !== created.getId() &&
        file.getName().indexOf("azarakhsh-postgresql-") === 0 &&
        file.getDateCreated() < cutoff
      ) {
        file.setTrashed(true);
        deleted++;
      }
    }

    return jsonResponse_({
      ok: true,
      filename: filename,
      fileId: created.getId(),
      deleted: deleted
    });
  } catch (err) {
    return jsonResponse_({ ok: false, error: String(err && err.message ? err.message : err) });
  }
}

function jsonResponse_(data) {
  return ContentService
    .createTextOutput(JSON.stringify(data))
    .setMimeType(ContentService.MimeType.JSON);
}
