(() => {
  "use strict";

  // Keep each column's translated name with its value when a row stacks on mobile.
  function labelTable(table) {
    const columns = Array.from(table.tHead?.rows[0]?.cells ?? [], (th) =>
      (th.querySelector(".text") || th).textContent.trim()
    );
    table.querySelectorAll("tbody > tr").forEach((row) => {
      Array.from(row.cells).forEach((cell, i) => {
        if (!columns[i]) return;
        cell.dataset.label = columns[i];
        cell.querySelectorAll("input:not([type=hidden]), select").forEach((control) => {
          if (!control.labels?.length && !control.hasAttribute("aria-label")) {
            control.setAttribute("aria-label", columns[i]);
          }
        });
      });
    });
  }
  document.querySelectorAll(":is(.app-routing,.app-auth) #result_list, #bindings-group table, .crm-work table")
    .forEach(labelTable);

  document.addEventListener("formset:added", (event) => {
    const table = event.target.closest("#bindings-group table");
    if (table) labelTable(table);
  });

  // Keep Django's own range selection and select-across semantics.
  const form = document.querySelector("#changelist-form");
  const actions = form?.querySelector(".actions");
  if (actions) {
    const pick = actions.querySelector("select[name=action]");
    const run = actions.querySelector("button[name=index]");
    function syncActions() {
      const checked = form.querySelectorAll(".action-select:checked").length;
      const count = actions.querySelector(".action-counter");
      count.textContent = "已选 " + checked + " / " + count.dataset.actionsIcnt + " 条";
      if (!checked) pick.value = "";
      pick.disabled = !checked;
      run.disabled = !checked || !pick.value;
      const all = form.querySelector("#action-toggle");
      if (all) all.indeterminate = checked > 0 && !all.checked;
    }
    form.addEventListener("change", syncActions);
    actions.addEventListener("click", () => queueMicrotask(syncActions));
    window.addEventListener("pageshow", () => requestAnimationFrame(syncActions));
    syncActions();
  }

  // Only shorten text if it actually overflows at the current column width.
  if ("ResizeObserver" in window) {
    const observer = new ResizeObserver((entries) => {
      for (const {target} of entries) {
        if (!target.parentElement.classList.contains("expanded")) {
          target.nextElementSibling.hidden = target.scrollHeight <= target.clientHeight + 1;
        }
      }
    });
    const fields = ".field-value,.field-note,.field-name,.field-policy,.field-summary,.field-target";
    document.querySelectorAll(":is(.app-routing,.app-auth) #result_list tbody :is(" + fields + ")").forEach((cell) => {
      if (cell.textContent.length < 16) return;
      const wrapper = document.createElement("span");
      wrapper.className = "crm-excerpt";
      const text = document.createElement("span");
      text.append(...cell.childNodes);
      const toggle = document.createElement("button");
      toggle.type = "button";
      toggle.hidden = true;
      function setExpanded(open) {
        wrapper.classList.toggle("expanded", open);
        toggle.textContent = open ? "收起" : "展开";
        toggle.setAttribute("aria-label", toggle.textContent + cell.dataset.label);
        toggle.setAttribute("aria-expanded", String(open));
      }
      setExpanded(false);
      toggle.addEventListener("click", () => setExpanded(!wrapper.classList.contains("expanded")));
      wrapper.append(text, toggle);
      cell.append(wrapper);
      observer.observe(text);
    });
  }

  // Reuse Django's sort links, which already preserve search and multi-column order.
  const head = document.querySelector(":is(.app-routing,.app-auth) #result_list thead tr");
  if (head?.querySelector("th.sortable")) {
    const cell = document.createElement("th");
    cell.className = "crm-sort";
    const menu = document.createElement("details");
    menu.className = "crm-dropdown";
    const summary = document.createElement("summary");
    const options = document.createElement("div");
    options.className = "crm-popover";
    const primary = head.querySelector(".sortpriority") ?
      Array.from(head.querySelectorAll(".sortpriority")).find(n => n.textContent === "1")?.closest("th") :
      head.querySelector("th.sorted");
    summary.textContent = primary ?
      "排序 · " + primary.querySelector(".text").textContent.trim() +
        (primary.classList.contains("ascending") ? " ↑" : " ↓") : "排序";
    head.querySelectorAll("th.sortable").forEach((th) => {
      const link = th.querySelector(".text a").cloneNode(true);
      const label = link.textContent.trim();
      link.textContent = label + (th.classList.contains("ascending") ? " 降序" : " 升序");
      options.append(link);
      const remove = th.querySelector(".sortremove");
      if (remove) {
        const clear = document.createElement("a");
        clear.href = remove.href;
        clear.textContent = "取消按" + label + "排序";
        options.append(clear);
      }
    });
    menu.append(summary, options);
    cell.append(menu);
    head.append(cell);
    const selectAll = head.querySelector("#action-toggle");
    if (selectAll) {
      const label = document.createElement("label");
      label.className = "crm-select-all";
      label.htmlFor = selectAll.id;
      label.textContent = "全选本页";
      selectAll.after(label);
    }
  }

  // Native details remain operable without JS. Only one popover stays open at a time.
  const menus = document.querySelectorAll("details.crm-dropdown");
  menus.forEach((menu) => {
    menu.addEventListener("toggle", () => {
      if (!menu.open) return;
      menus.forEach((other) => { if (other !== menu) other.open = false; });
      const list = menu.querySelector(".crm-popover");
      list.classList.remove("align-end");
      list.style.removeProperty("translate");
      if (list.getBoundingClientRect().right > document.documentElement.clientWidth - 12) {
        list.classList.add("align-end");
      }
      const box = list.getBoundingClientRect();
      const dx = Math.max(10 - box.left, Math.min(0, document.documentElement.clientWidth - 10 - box.right));
      if (dx) list.style.translate = dx + "px";
    });
  });
  function closeOutside(event) {
    menus.forEach((menu) => {
      if (menu.open && !menu.contains(event.target)) menu.open = false;
    });
  }
  document.addEventListener("click", closeOutside);
  document.addEventListener("focusin", closeOutside);
  document.addEventListener("keydown", (event) => {
    if (event.key !== "Escape") return;
    menus.forEach((menu) => {
      if (!menu.open) return;
      menu.open = false;
      menu.querySelector("summary").focus();
    });
  });
})();
