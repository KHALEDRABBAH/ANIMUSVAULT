(() => {
    const HOST_ID = "animusvault-youtube-download-button";
    let refreshTimer = null;

    function getVideoUrl() {
        const url = new URL(window.location.href);
        const host = url.hostname.toLowerCase();
        if (!["youtube.com", "www.youtube.com", "m.youtube.com", "music.youtube.com"].includes(host)) return "";
        if (url.pathname === "/watch" && url.searchParams.has("v")) return url.href;
        if (/^\/(shorts|live)\/[^/]+/.test(url.pathname)) return url.href;
        return "";
    }

    function findPlayer() {
        return document.querySelector("#movie_player")
            || document.querySelector("ytd-player #player")
            || document.querySelector("ytd-watch-flexy #player");
    }

    function setButtonState(button, label, state) {
        button.textContent = label;
        button.dataset.state = state;
        button.disabled = state === "sending" || state === "success";
    }

    function addButton() {
        const videoUrl = getVideoUrl();
        const existing = document.getElementById(HOST_ID);
        if (!videoUrl) {
            existing?.remove();
            return;
        }

        const player = findPlayer();
        if (!player) return;
        if (existing?.isConnected && existing.dataset.videoUrl === videoUrl && existing.parentElement === player) return;
        existing?.remove();

        const host = document.createElement("div");
        host.id = HOST_ID;
        host.dataset.videoUrl = videoUrl;
        host.style.cssText = "position:absolute;top:56px;right:14px;z-index:9999;pointer-events:auto;";

        const shadow = host.attachShadow({ mode: "open" });
        const style = document.createElement("style");
        style.textContent = `
            :host { all: initial; }
            button {
                display: inline-flex; align-items: center; justify-content: center; gap: 8px;
                min-height: 40px; padding: 0 15px; border: 1px solid rgba(255,255,255,.22);
                border-radius: 9px; color: #fff; background: linear-gradient(135deg, #be2835, #8f1724);
                box-shadow: 0 8px 24px rgba(0,0,0,.42), inset 0 1px 0 rgba(255,255,255,.14);
                font: 600 13px/1.2 "Segoe UI", Tahoma, sans-serif; letter-spacing: .1px;
                cursor: pointer; direction: rtl; transition: background .16s ease, transform .16s ease, opacity .16s ease;
                backdrop-filter: blur(8px);
            }
            button:hover:not(:disabled) { background: linear-gradient(135deg, #dc3947, #a91d2a); transform: translateY(-1px); }
            button:focus-visible { outline: 2px solid #fff; outline-offset: 3px; }
            button:disabled { cursor: default; opacity: .92; }
            button[data-state="error"] { background: #303036; }
            .arrow { font: 700 17px/1 Arial, sans-serif; }
        `;

        const button = document.createElement("button");
        button.type = "button";
        button.setAttribute("aria-label", "تحميل فيديو يوتيوب إلى ANIMUSVAULT");
        button.title = "تحميل هذا الفيديو باستخدام ANIMUSVAULT";
        button.innerHTML = '<span class="arrow" aria-hidden="true">↓</span><span>تحميل الفيديو</span>';
        button.dataset.state = "idle";
        button.addEventListener("click", (event) => {
            event.preventDefault();
            event.stopPropagation();
            setButtonState(button, "جارٍ الإرسال…", "sending");
            chrome.runtime.sendMessage({
                type: "ANIMUSVAULT_YOUTUBE_DOWNLOAD",
                url: window.location.href,
                referer: window.location.href,
                userAgent: navigator.userAgent,
            }, (response) => {
                const runtimeError = chrome.runtime.lastError;
                if (runtimeError || !response?.ok) {
                    const message = runtimeError?.message || response?.message || "تعذر الاتصال بالبرنامج.";
                    setButtonState(button, "تعذر الإرسال", "error");
                    button.title = message;
                    window.setTimeout(() => {
                        if (button.isConnected && button.dataset.state === "error") {
                            setButtonState(button, "↓  تحميل الفيديو", "idle");
                        }
                    }, 4500);
                    return;
                }
                setButtonState(button, "تمت الإضافة ✓", "success");
                button.title = "تمت إضافة الفيديو إلى قائمة ANIMUSVAULT";
            });
        });

        shadow.append(style, button);
        player.appendChild(host);
    }

    function scheduleRefresh() {
        window.clearTimeout(refreshTimer);
        refreshTimer = window.setTimeout(addButton, 250);
    }

    window.addEventListener("yt-navigate-finish", scheduleRefresh);
    window.addEventListener("yt-page-data-updated", scheduleRefresh);
    window.addEventListener("popstate", scheduleRefresh);
    document.addEventListener("DOMContentLoaded", scheduleRefresh, { once: true });

    const observer = new MutationObserver(() => {
        if (getVideoUrl() && !document.getElementById(HOST_ID)) scheduleRefresh();
    });
    observer.observe(document.documentElement, { childList: true, subtree: true });
    scheduleRefresh();
})();
