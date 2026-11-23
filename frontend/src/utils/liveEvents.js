// The browser event that says "something new arrived from LAS for this customer". The header's Notification Center icon
// fires it when its check finds an unread message it had not seen (LAS pushes one for every maker or checker action on the
// customer: an invoice issued, a receipt recorded or decided, money allocated), and every open screen refreshes itself
// on it (hooks/useLiveRefresh.js). It lives here, not in api/, so a screen can listen without importing the API module.
export const NOTIFICATION_CENTER_ARRIVED_EVENT = 'notification-center-arrived'

// The unread count the header's notifications icon works out, for the phone's left navigation drawer, which has no icon of its own (the
// Notification Center is an entry in it): the icon fires this with { detail: { count } } whenever the count changes (components/layout).
export const NOTIFICATION_UNREAD_EVENT = 'notification-unread-count'
