// A refusal the screen shows as "this changed, reload": the record or return moved on since the page was loaded (a stale ETag,
// a closed or withdrawn round, an open change request) or the resubmit left items unanswered. Codes are the backend's error `code`
// on a 409 (api/client.js agreementError puts it on the thrown error as `code`, the HTTP status as `status`).
export const CONFLICT_MESSAGES = {
  STALE_VERSION: 'This record was changed since you opened it. Reload the page to see the latest version.',
  ROUND_CLOSED: 'This correction request is no longer open. Reload the page to see where your application stands.',
  ROUND_OPEN: 'A correction request is already open. Reload the page to see it.',
  CR_OPEN: 'You already have an open change request. Wait for it to be reviewed before sending another.',
  UNANSWERED_ITEMS: 'Some flagged items are not updated or confirmed yet. Update each one, or confirm it is correct as entered, then resubmit.',
}

// The message for a failed call: the known 409 codes above get their own text, anything else keeps the server's own message.
export function conflictMessage(error, fallback) {
  return (error?.status === 409 && CONFLICT_MESSAGES[error.code]) || error?.message || fallback
}
