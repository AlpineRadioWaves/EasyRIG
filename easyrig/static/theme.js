// Before anything is drawn, so that the page does not flash dark first.
try { document.documentElement.classList.toggle("light", localStorage.getItem("easyrig.theme") === "light"); } catch { /* private window */ }
