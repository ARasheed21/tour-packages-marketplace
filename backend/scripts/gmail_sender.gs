/**
 * Sends the API's emails from the Gmail account that owns this script.
 * It lives at script.google.com, not on the server. How to set it up: docs/runbooks/deploy.md.
 */

/** Run this once by hand. It makes a new key and shows it in the execution log. The old key stops working. */
function setup() {
  const key = (Utilities.getUuid() + Utilities.getUuid()).replace(/-/g, '');
  PropertiesService.getScriptProperties().setProperty('KEY', key);
  console.log('EMAIL_SCRIPT_KEY: ' + key);
}

/** Called by the API for each email. A script cannot choose its HTTP status, so "ok" says it. */
function doPost(event) {
  let error = null;
  try {
    const email = JSON.parse(event.postData.contents);
    const key = PropertiesService.getScriptProperties().getProperty('KEY');
    if (!key || email.key !== key) {
      error = 'wrong_key';
    } else if (!/^[^\s,;<>]+@[^\s,;<>]+$/.test(email.to)) {
      error = 'bad_address'; // exactly one
    } else if (MailApp.getRemainingDailyQuota() < 1) {
      error = 'daily_limit';
    } else {
      MailApp.sendEmail({ to: email.to, subject: email.subject, body: email.body, name: email.name });
    }
  } catch (problem) {
    console.error(problem);
    error = 'script_failed';
  }
  return ContentService.createTextOutput(JSON.stringify({ ok: error === null, error: error }))
    .setMimeType(ContentService.MimeType.JSON);
}
