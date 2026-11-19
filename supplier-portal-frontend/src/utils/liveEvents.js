// The browser event that says "something new arrived from LAS for this customer". The header's Notification Center icon
// fires it when its check finds an unread message it had not seen (LAS pushes one for every maker or checker action on the
// customer: an invoice issued, a receipt recorded or decided, money allocated), and every open screen refreshes itself
// on it (hooks/useLiveRefresh.js). It lives here, not in api/, so a screen can listen without importing the API module.
export const NOTIFICATION_CENTER_ARRIVED_EVENT = 'notification-center-arrived'
