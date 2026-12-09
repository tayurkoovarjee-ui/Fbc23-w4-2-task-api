// Sends the filter form by itself when a choice changes, so the page needs no Apply button.
// A search box sends when you press Enter or click away. Without this file the form still works
// with its Apply button (see the <noscript> in index.html).
document.querySelectorAll("form[data-auto-submit]").forEach(function (form) {
  form.addEventListener("change", function () {
    form.submit();
  });
});
