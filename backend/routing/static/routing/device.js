(() => {
  "use strict";
  document.querySelectorAll(".crm-copy-bar [data-copy]").forEach((button) => {
    const field = document.getElementById(button.dataset.copy);
    const status = button.parentElement.querySelector('[role="status"]');
    button.addEventListener("click", async () => {
      try {
        await navigator.clipboard.writeText(field.value);
        status.textContent = "已复制到剪贴板";
      } catch {
        field.focus();
        field.select();
        status.textContent = "已选中内容，请手动复制";
      }
    });
  });
})();
