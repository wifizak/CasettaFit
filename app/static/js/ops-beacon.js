/* Casetta Ops page timer, version 1. Copy this file unchanged into each app's static folder.

   It counts the seconds a page is actually on screen and sends them to /_ops/b on the same site,
   where Nginx writes one log line and answers 204. The app never sees the request. It sends the
   page's path (never the query string), the seconds and a random ID for this one page view:
   no cookie, no name, nothing kept in the browser. */
(function () {
  'use strict';
  if (!navigator.sendBeacon || !window.crypto || !crypto.getRandomValues) return;
  var view = Array.from(crypto.getRandomValues(new Uint8Array(8)), function (b) {
    return b.toString(16).padStart(2, '0');
  }).join('');
  var path = location.pathname;
  var shown = document.visibilityState === 'visible' ? performance.now() : null;
  var waiting = 0;

  function send() {
    if (shown !== null) { waiting += performance.now() - shown; shown = null; }
    var seconds = Math.round(waiting / 1000);
    if (seconds < 1) return;
    waiting = 0;
    navigator.sendBeacon('/_ops/b?p=' + encodeURIComponent(path) + '&d=' + seconds + '&v=' + view);
  }
  document.addEventListener('visibilitychange', function () {
    if (document.visibilityState === 'hidden') send();
    else if (shown === null) shown = performance.now();
  });
  window.addEventListener('pagehide', send);
  window.addEventListener('pageshow', function () {
    if (shown === null && document.visibilityState === 'visible') shown = performance.now();
  });
})();
