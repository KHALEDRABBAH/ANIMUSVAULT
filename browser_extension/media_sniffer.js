(() => {
    const HOST_ID = "animusvault-media-sniffer-pill";
    let dismissed = false;
    let items = [];
    let activeKind = "ALL";
    let regexFilter = "";

    function matchesFilters(item) {
        const kind = String(item.kind || "MEDIA").toUpperCase();
        if (activeKind !== "ALL" && !kind.includes(activeKind)) return false;
        if (regexFilter.trim()) {
            try {
                const re = new RegExp(regexFilter.trim(), "i");
                return re.test(item.url || "") || re.test(item.label || "");
            } catch (_e) {
                return true;
            }
        }
        return true;
    }

    function sendItem(item, btn) {
        btn.disabled = true;
        btn.textContent = "Sending…";
        chrome.runtime.sendMessage({
            type: "ANIMUSVAULT_DOWNLOAD_SNIFFED",
            url: item.url,
            referer: window.location.href,
        }, (resp) => {
            if (chrome.runtime.lastError || !resp?.ok) {
                btn.disabled = false;
                btn.textContent = "Retry";
            } else {
                btn.textContent = "Sent ✓";
            }
        });
    }

    function render(keepOpen = false) {
        const existing = document.getElementById(HOST_ID);
        if (dismissed || !items.length) {
            existing?.remove();
            return;
        }
        if (existing) existing.remove();

        const filtered = items.filter(matchesFilters);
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
                display: none; position: absolute; right: 0; top: 42px; width: 370px;
                max-height: 340px; overflow-y: auto; padding: 10px; border-radius: 10px;
                background: #141519; border: 1px solid #35363d; color: #f3f2ef;
                box-shadow: 0 14px 34px rgba(0,0,0,.6);
            }
            .menu.open { display: block; }
            .tools { display: flex; flex-direction: column; gap: 6px; margin-bottom: 8px; }
            .chips { display: flex; gap: 4px; flex-wrap: wrap; align-items: center; }
            .chip {
                padding: 3px 7px; border-radius: 5px; border: 1px solid #35363d;
                background: #1f2026; color: #c7cad4; font-size: 10px; cursor: pointer;
            }
            .chip.active { background: #a51f2c; border-color: #f05668; color: #fff; }
            .filter {
                width: 100%; box-sizing: border-box; padding: 5px 8px; border-radius: 6px;
                border: 1px solid #35363d; background: #0d0e12; color: #fff; font-size: 11px;
            }
            .row {
                display: flex; align-items: center; justify-content: space-between; gap: 6px;
                padding: 6px 7px; border-radius: 7px; font-size: 11px;
            }
            .row:hover { background: #1f2026; }
            .meta { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; flex: 1; }
            .tag { color: #ef7379; font-weight: 700; margin-right: 6px; text-transform: uppercase; }
            .dl, .cp {
                flex-shrink: 0; padding: 4px 8px; border-radius: 6px; cursor: pointer;
                font: 600 10px "Segoe UI", sans-serif; color: #fff;
            }
            .dl { border: 1px solid #c32c39; background: #a51f2c; }
            .dl:hover { background: #c32c39; }
            .cp { border: 1px solid #3a3d47; background: #22252e; }
            .cp:hover { background: #2e323d; }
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
        menu.className = keepOpen ? "menu open" : "menu";

        // Filter bar (cat-catch inspired: kind chips + regex + Send All)
        const tools = document.createElement("div");
        tools.className = "tools";
        const chips = document.createElement("div");
        chips.className = "chips";
        for (const k of ["ALL", "HLS", "DASH", "VIDEO", "AUDIO"]) {
            const c = document.createElement("button");
            c.type = "button";
            c.className = k === activeKind ? "chip active" : "chip";
            c.textContent = k;
            c.addEventListener("click", (e) => {
                e.stopPropagation();
                activeKind = k;
                render(true);
            });
            chips.appendChild(c);
        }
        const dlAll = document.createElement("button");
        dlAll.type = "button";
        dlAll.className = "dl";
        dlAll.style.marginLeft = "auto";
        dlAll.textContent = `Send All (${filtered.length})`;
        dlAll.addEventListener("click", (e) => {
            e.stopPropagation();
            for (const item of filtered) {
                chrome.runtime.sendMessage({
                    type: "ANIMUSVAULT_DOWNLOAD_SNIFFED",
                    url: item.url,
                    referer: window.location.href,
                });
            }
            dlAll.textContent = "Sent All ✓";
            dlAll.disabled = true;
        });
        chips.appendChild(dlAll);

        const filterInput = document.createElement("input");
        filterInput.className = "filter";
        filterInput.placeholder = "Regex filter (e.g. 1080|m3u8|audio)...";
        filterInput.value = regexFilter;
        filterInput.addEventListener("input", (e) => {
            regexFilter = e.target.value || "";
            render(true);
        });
        tools.append(chips, filterInput);
        menu.appendChild(tools);

        const dlButtons = [];
        for (const item of filtered) {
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

            const cp = document.createElement("button");
            cp.type = "button";
            cp.className = "cp";
            cp.textContent = "Copy";
            cp.addEventListener("click", (e) => {
                e.stopPropagation();
                navigator.clipboard?.writeText(item.url).catch(() => {});
                cp.textContent = "✓";
                setTimeout(() => { cp.textContent = "Copy"; }, 900);
            });

            const dl = document.createElement("button");
            dl.type = "button";
            dl.className = "dl";
            dl.textContent = "Download";
            dl.addEventListener("click", (e) => {
                e.stopPropagation();
                sendItem(item, dl);
            });
            dlButtons.push(dl);
            row.append(meta, cp, dl);
            menu.appendChild(row);
        }

        if (!filtered.length) {
            const empty = document.createElement("div");
            empty.style.cssText = "padding:8px;color:#8b92a3;font-size:11px;text-align:center;";
            empty.textContent = "No sniffed streams match the current filter.";
            menu.appendChild(empty);
        }

        pill.addEventListener("click", () => {
            if (items.length === 1 && activeKind === "ALL" && !regexFilter && dlButtons[0]) {
                dlButtons[0].click();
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
            render(false);
        }
        return false;
    });

    chrome.runtime.sendMessage({ type: "ANIMUSVAULT_GET_TAB_MEDIA" }, (resp) => {
        if (!chrome.runtime.lastError && Array.isArray(resp?.items) && resp.items.length) {
            items = resp.items;
            render(false);
        }
    });
})();
