/**
 * 顶部导航（Day 18）
 * 各页面调用 renderNav("home" | "datasets" | "new-run" ...) 自动插入，避免复制粘贴。
 *
 * 展示站模式（READONLY）：发起评测 / 参数对比 入口点击只给提示，不跳转、不发请求。
 * 后端 /api/runs 同样有 403 拦截，前端这层只是体验。
 */
const READONLY = true;
const READONLY_HINT = "展示环境已锁定，仅展示历史评测结果";

const NAV_ITEMS = [
  { key: "home", href: "/", label: "概览" },
  { key: "datasets", href: "/pages/datasets.html", label: "数据集" },
  { key: "new-run", href: "/pages/new-run.html", label: "发起评测", readonly: true },
  { key: "tasks", href: "/pages/tasks.html", label: "任务列表" },
  { key: "sweep", href: "/pages/sweep.html", label: "参数对比", readonly: true },
  { key: "monitor", href: "/pages/monitor.html", label: "线上监控" },
];

export function toastHint(text = READONLY_HINT) {
  let box = document.getElementById("readonlyHint");
  if (!box) {
    box = document.createElement("div");
    box.id = "readonlyHint";
    box.style.cssText = [
      "position:fixed", "left:50%", "top:76px", "transform:translateX(-50%)",
      "z-index:9999", "background:rgba(23,26,33,.94)", "color:#fff",
      "padding:10px 18px", "border-radius:8px", "font-size:13.5px",
      "box-shadow:0 6px 20px rgba(0,0,0,.25)", "opacity:0",
      "transition:opacity .18s", "pointer-events:none", "max-width:80vw",
    ].join(";");
    document.body.appendChild(box);
  }
  box.textContent = text;
  box.style.opacity = "1";
  clearTimeout(box._t);
  box._t = setTimeout(() => { box.style.opacity = "0"; }, 2200);
}

export function bindLockedLinks(root = document) {
  root.querySelectorAll("a[data-locked]").forEach((a) => {
    a.addEventListener("click", (e) => { e.preventDefault(); toastHint(); });
  });
}

export function renderNav(activeKey) {
  const links = NAV_ITEMS.map((item) => {
    if (READONLY && item.readonly) {
      return `<a href="${item.href}" data-locked="1">${item.label}</a>`;
    }
    return `<a href="${item.href}"${item.key === activeKey ? ' class="active"' : ""}>${item.label}</a>`;
  }).join("");
  document.body.insertAdjacentHTML("afterbegin", `
    <header class="topbar">
      <div class="topbar-inner">
        <a class="brand" href="/">AI 评测<span>平台</span></a>
        <nav class="nav">${links}</nav>
      </div>
    </header>
  `);
  bindLockedLinks();
}

export { READONLY, READONLY_HINT };
