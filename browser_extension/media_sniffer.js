(() => {
    const HOST_ID = "animusvault-media-sniffer-pill";
    let dismissed = false;
    let items = [];

    function render() {
        const existing = document.getElementById(HOST_ID);
        if (dismissed || !items.length) {
            existing?.remove();
            return;
        }
        if (existing) existing.remove();

        const host = document.createElement("div");
        host.id = HOST_ID;
        host.style.cssText = "position:fixed;top:16px;right:16px;z-index:2147483646;pointer-events:auto;";
        const shadow = host.attachShadow({ mode: "open" });

        const style = document.createElement("style");
        style.textContent = `
            :host { all: initial; font-family: "Segoe UI", Tahoma, sans-serif; }
            .wrap { position: relative; }
            .pill {
                display: inline-flex; align-items: center; gap: 8px;
                height: 36px; padding: 0 12px; border-radius: 9px;
                border: 1px solid rgba(255,255,255,.22); color: #fff;
                background: linear-gradient(135deg, #be2835, #891521);
                box-shadow: 0 10px 26px rgba(0,0,0,.45);
                font: 600 12px/1 "Segoe UI", sans-serif; cursor: pointer;
            }
            .pill:hover { background: linear-gradient(135deg, #d73443, #a11b29); }
            .close {
                margin-left: 4px; background: rgba(0,0,0,.25); border: none; color: #fff;
                width: 20px; height: 20px; border-radius: 50%; cursor: pointer; font-size: 12px;
            }
            .menu {
                display: none; position: absolute; right: 0; top: 42px; width: 320px;
                max-height: 260px; overflow-y: auto; padding: 8px; border-radius: 10px;
                background: #141519; border: 1px solid #35363d; color: #f3f2ef;
                box-shadow: 0 14px 34px rgba(0,0,0,.6);
            }
            .menu.open { display: block; }
            .row {
                display: flex; align-items: center; justify-content: space-between; gap: 8px;
                padding: 7px 8px; border-radius: 7px; font-size: 11px;
            }
            .row:hover { background: #1f2026; }
            .meta { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; flex: 1; }
            .tag { color: #ef7379; font-weight: 700; margin-right: 6px; text-transform: uppercase; }
            .dl {
                flex-shrink: 0; padding: 4px 9px; border-radius: 6px; border: 1px solid #c32c39;
                background: #a51f2c; color: #fff; font: 600 11px "Segoe UI", sans-serif; cursor: pointer;
            }
            .dl:hover { background: #c32c39; }
        `;

        const wrap = document.createElement("div");
        wrap.className = "wrap";

        const pill = document.createElement("button");
        pill.type = "button";
        pill.className = "pill";
        pill.textContent = `↓ ANIMUSVAULT (${items.length})`;

        const closeBtn = document.createElement("button");
        closeBtn.type = "button";
        closeBtn.className = "close";
        closeBtn.textContent = "×";
        closeBtn.title = "Hide";
        closeBtn.addEventListener("click", (e) => {
            e.stopPropagation();
            dismissed = true;
            host.remove();
        });
        pill.appendChild(closeBtn);

        const menu = document.createElement("div");
        menu.className = "menu";

        for (const item of items) {
            const row = document.createElement("div");
            row.className = "row";
            const meta = document.createElement("div");
            meta.className = "meta";
            const tag = document.createElement("span");
            tag.className = "tag";
            tag.textContent = item.kind || "MEDIA";
            meta.appendChild(tag);
            meta.appendChild(document.createTextNode(item.label || item.url));
            meta.title = item.url;

            const dl = document.createElement("button");
            dl.type = "button";
            dl.className = "dl";
            dl.textContent = "Download";
            dl.addEventListener("click", () => {
                dl.disabled = true;
                dl.textContent = "Sending…";
                chrome.runtime.sendMessage({
                    type: "ANIMUSVAULT_DOWNLOAD_SNIFFED",
                    url: item.url,
                    referer: window.location.href,
                }, (resp) => {
                    if (chrome.runtime.lastError || !resp?.ok) {
                        dl.disabled = false;
                        dl.textContent = "Retry";
                    } else {
                        dl.textContent = "Sent ✓";
                    }
                });
            });
            row.append(meta, dl);
            menu.appendChild(row);
        }

        pill.addEventListener("click", () => {
            if (items.length === 1) {
                const onlyBtn = menu.querySelector(".dl");
                onlyBtn?.click();
                menu.classList.add("open");
            } else {
                menu.classList.toggle("open");
            }
        });

        wrap.append(pill, menu);
        shadow.append(style, wrap);
        document.documentElement.appendChild(host);
    }

    chrome.runtime.onMessage.addListener((msg) => {
        if (msg?.type === "ANIMUSVAULT_MEDIA_UPDATED" && Array.isArray(msg.items)) {
            items = msg.items;
            render();
        }
        return false;
    });

    // Pull any streams sniffed before document_idle finished.
    chrome.runtime.sendMessage({ type: "ANIMUSVAULT_GET_TAB_MEDIA" }, (resp) => {
        if (!chrome.runtime.lastError && Array.isArray(resp?.items) && resp.items.length) {
            items = resp.items;
            render();
        }
    });
})();
