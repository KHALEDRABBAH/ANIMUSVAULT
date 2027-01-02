const BRIDGE_PORTS = Array.from({ length: 12 }, (_, index) => 9898 + index);
const MESSAGE_TIMEOUT_MS = 900;
const NATIVE_HOST_NAME = "com.animusvault.downloader";
const MAX_SNIFFED_PER_TAB = 20;
const tabMedia = new Map(); // tabId -> Map<url, {url, kind, label, size}>

function readSettings() {
    return new Promise((resolve) => {
        chrome.storage.local.get(["udmToken", "interceptionEnabled"], (settings) => {
            resolve({
                token: typeof settings.udmToken === "string" ? settings.udmToken.trim() : "",
                interceptionEnabled: settings.interceptionEnabled !== false,
            });
        });
    });
}

// Bridge protocol v2 (challenge-response): the extension sends only a
// random nonce first. The local service must prove it knows the bridge
// token (HMAC over both nonces) before any payload -- token, cookies or
// URL -- is sent, so probing the port range cannot leak secrets to an
// unrelated local service squatting on one of the ports.
function bytesToHex(bytes) {
    return Array.from(bytes, (b) => b.toString(16).padStart(2, "0")).join("");
}

function randomNonceHex() {
    return bytesToHex(crypto.getRandomValues(new Uint8Array(32)));
}

async function hmacHex(token, message) {
    const key = await crypto.subtle.importKey(
        "raw", new TextEncoder().encode(token),
        { name: "HMAC", hash: "SHA-256" }, false, ["sign"]);
    const signature = await crypto.subtle.sign(
        "HMAC", key, new TextEncoder().encode(message));
    return bytesToHex(new Uint8Array(signature));
}

function timingSafeEqual(a, b) {
    if (typeof a !== "string" || typeof b !== "string" || a.length !== b.length) return false;
    let diff = 0;
    for (let i = 0; i < a.length; i++) diff |= a.charCodeAt(i) ^ b.charCodeAt(i);
    return diff === 0;
}

function connectToPort(port, payload, token) {
    return new Promise((resolve, reject) => {
        let settled = false;
        let opened = false;
        let stage = "hello";
        const clientNonce = randomNonceHex();
        const socket = new WebSocket(`ws://127.0.0.1:${port}`);
        const timer = setTimeout(() => finish(new Error("Connection timed out.")), MESSAGE_TIMEOUT_MS);

        function finish(error, response) {
            if (settled) return;
            settled = true;
            clearTimeout(timer);
            try { socket.close(); } catch (_) { /* The socket may already be closed. */ }
            if (error) reject(error);
            else resolve(response);
        }

        socket.onopen = () => {
            opened = true;
            try {
                // Nonce only: no token, cookies or URL leave the extension
                // until the peer proves it is ANIMUSVAULT.
                socket.send(JSON.stringify({
                    type: "hello", protocol: 2, client_nonce: clientNonce,
                }));
            } catch (error) {
                finish(error);
            }
        };
        socket.onmessage = async (event) => {
            let response;
            try {
                response = JSON.parse(event.data);
            } catch (_) {
                finish(new Error("The app returned an invalid response."));
                return;
            }
            if (stage === "hello") {
                const serverNonce = typeof response.server_nonce === "string"
                    ? response.server_nonce : "";
                if (response.status !== "challenge" || !/^[0-9a-f]{64}$/.test(serverNonce)) {
                    finish(new Error("Local service is not ANIMUSVAULT."));
                    return;
                }
                try {
                    const expected = await hmacHex(token,
                        `animusvault-bridge-v2:server:${clientNonce}:${serverNonce}`);
                    if (!timingSafeEqual(expected, response.proof)) {
                        finish(new Error("Local service could not prove it is ANIMUSVAULT."));
                        return;
                    }
                    const auth = await hmacHex(token,
                        `animusvault-bridge-v2:client:${clientNonce}:${serverNonce}`);
                    stage = "payload";
                    socket.send(JSON.stringify({ ...payload, auth }));
                } catch (error) {
                    finish(error);
                }
                return;
            }
            if (response.status === "ok") finish(null, response);
            else finish(new Error(response.message || "The app rejected the request."));
        };
        socket.onerror = () => finish(new Error(opened
            ? "The app connection failed."
            : "ANIMUSVAULT is not running or its bridge is unavailable."));
        socket.onclose = () => {
            if (!settled) finish(new Error("The app closed the connection before replying."));
        };
    });
}

function sendViaNativeHost(payload) {
    return new Promise((resolve, reject) => {
        if (!chrome.runtime?.sendNativeMessage) {
            reject(new Error("Native messaging unavailable."));
            return;
        }
        chrome.runtime.sendNativeMessage(NATIVE_HOST_NAME, payload, (response) => {
            const err = chrome.runtime.lastError;
            if (err) {
                reject(new Error(err.message));
                return;
            }
            if (response && response.status === "ok") resolve(response);
            else reject(new Error(response?.message || "Native host rejected the request."));
        });
    });
}

async function sendToApp(payload, token, options = {}) {
    let lastError = null;
    if (token) {
        for (const port of BRIDGE_PORTS) {
            try {
                return await connectToPort(port, payload, token);
            } catch (error) {
                lastError = error;
                if (/unsupported message type|invalid request|oversized|unsupported url scheme/i.test(error.message)) {
                    throw error;
                }
            }
        }
        // A token test must not silently succeed through the native host:
        // that would hide a wrong token typed in the popup.
        if (options.allowNativeFallback === false) {
            throw new Error(lastError?.message || "ANIMUSVAULT bridge could not be reached.");
        }
    }
    // Auto-fallback to Chrome Native Messaging so ANIMUSVAULT can launch automatically
    // even when closed or before a manual bridge token is pasted.
    try {
        return await sendViaNativeHost(payload);
    } catch (_) {
        if (!token) throw new Error("Paste the bridge token from ANIMUSVAULT Settings (or register Native Host).");
        throw new Error(lastError?.message || "ANIMUSVAULT bridge could not be reached.");
    }
}

function cookieHeaderFor(url) {
    return new Promise((resolve) => {
        chrome.cookies.getAll({ url }, (cookies) => {
            if (chrome.runtime.lastError || !Array.isArray(cookies)) {
                resolve("");
                return;
            }
            resolve(cookies.map(({ name, value }) => `${name}=${value}`).join("; "));
        });
    });
}

function chromeDownloadAction(action, downloadId) {
    return new Promise((resolve, reject) => {
        action(downloadId, (result) => {
            const error = chrome.runtime.lastError;
            if (error) reject(new Error(error.message));
            else resolve(result);
        });
    });
}

function notify(title, message, isError = false) {
    if (!chrome.notifications) return;
    chrome.notifications.create({
        type: "basic",
        iconUrl: "icons/icon128.png",
        title,
        message,
        priority: isError ? 1 : 0,
    }, () => void chrome.runtime.lastError);
}

function isHttpUrl(value) {
    try {
        const url = new URL(value);
        return url.protocol === "http:" || url.protocol === "https:";
    } catch (_) {
        return false;
    }
}

function isYouTubeUrl(value) {
    try {
        const url = new URL(value);
        const host = url.hostname.toLowerCase();
        return ["youtube.com", "www.youtube.com", "m.youtube.com", "music.youtube.com"].includes(host)
            && (/^\/watch$/.test(url.pathname) && url.searchParams.has("v")
                || /^\/(shorts|live|embed)\/[^/]+/.test(url.pathname));
    } catch (_) {
        return false;
    }
}

function isSharePointStreamUrl(value) {
    try {
        const url = new URL(value);
        return url.protocol === "https:"
            && url.hostname.toLowerCase().endsWith(".sharepoint.com")
            && url.pathname.toLowerCase().endsWith("/_layouts/15/stream.aspx");
    } catch (_) {
        return false;
    }
}

async function routeSharePointSession() {
    const settings = await readSettings();
    if (!settings.token) throw new Error("Save the bridge token from ANIMUSVAULT Settings first.");

    const tabs = await new Promise((resolve) => {
        chrome.tabs.query({ active: true, currentWindow: true }, resolve);
    });
    const tab = Array.isArray(tabs) ? tabs[0] : null;
    const url = typeof tab?.url === "string" ? tab.url : "";
    if (!isSharePointStreamUrl(url)) {
        throw new Error("Open the SharePoint recording page in this tab first.");
    }

    const cookies = await cookieHeaderFor(url);
    if (!cookies) throw new Error("No SharePoint sign-in cookies were found for this page.");

    return sendToApp({
        type: "sharepoint-session",
        url,
        cookies,
        referer: url,
        userAgent: typeof navigator?.userAgent === "string" ? navigator.userAgent : "",
    }, settings.token);
}

async function routeYouTubeVideo(request, sender) {
    const settings = await readSettings();
    const url = typeof request.url === "string" ? request.url : "";
    if (!isYouTubeUrl(url)) throw new Error("Open a YouTube video before using this button.");
    if (!settings.token) throw new Error("Paste the bridge token from ANIMUSVAULT Settings in the extension.");

    const cookies = await cookieHeaderFor(url);
    return sendToApp({
        type: "youtube",
        url,
        cookies,
        referer: typeof request.referer === "string" ? request.referer : (sender.tab?.url || url),
        userAgent: typeof request.userAgent === "string" ? request.userAgent : "",
        source: "youtube-page-button",
    }, settings.token);
}

function isSharePointVideoHost(value) {
    try {
        const url = new URL(value);
        if (url.protocol !== "https:") return false;
        const host = url.hostname.toLowerCase();
        return host.endsWith(".sharepoint.com")
            || host.endsWith(".svc.ms")
            || host.endsWith(".microsoftstream.com")
            || host.endsWith(".sharepoint.us")
            || host.endsWith(".sharepoint.de")
            || host.endsWith(".sharepoint.cn");
    } catch (_) {
        return false;
    }
}

async function extractSharePointManifestFromTab(tabId) {
    if (!chrome.scripting || typeof tabId !== "number") return null;
    try {
        const results = await chrome.scripting.executeScript({
            target: { tabId },
            world: "MAIN",
            func: async () => {
                if (typeof window.g_fileInfo === "undefined" || !window.g_fileInfo) return null;
                const transformUrl = window.g_fileInfo[".transformUrl"]
                    || window.g_fileInfo[".providerCdnTransformUrl"];
                if (!transformUrl || typeof transformUrl !== "string") return null;

                let sizeBytes = 0;
                let fileName = typeof window.g_fileInfo.FileLeafRef === "string"
                    ? window.g_fileInfo.FileLeafRef : "";
                try {
                    const urlObj = new URL(transformUrl);
                    const docid = urlObj.searchParams.get("docid");
                    if (docid) {
                        try {
                            let apiUrl = decodeURIComponent(docid);
                            if (apiUrl.includes("?")) apiUrl = apiUrl.split("?")[0];
                            const resp = await fetch(`${apiUrl}?$select=size,name`, {
                                method: "GET",
                                headers: { Accept: "application/json" },
                            });
                            if (resp.ok) {
                                const data = await resp.json();
                                if (Number.isSafeInteger(data.size) && data.size > 0) sizeBytes = data.size;
                                if (typeof data.name === "string" && data.name.trim()) fileName = data.name.trim();
                            }
                        } catch (_) {
                            // Size/name lookup is best-effort.
                        }
                    }

                    urlObj.pathname = urlObj.pathname.replace(/\/transform\/.*$/, "/transform/videomanifest");
                    urlObj.searchParams.set("part", "index");
                    urlObj.searchParams.set("format", "dash");
                    return {
                        manifestUrl: urlObj.toString(),
                        fileName,
                        sizeBytes,
                    };
                } catch (_) {
                    return null;
                }
            },
        });
        const extracted = Array.isArray(results) ? results[0]?.result : null;
        return extracted && extracted.manifestUrl ? extracted : null;
    } catch (_) {
        return null;
    }
}

async function routeActivePage() {
    const settings = await readSettings();
    if (!settings.token) throw new Error("Save the bridge token from ANIMUSVAULT Settings first.");

    const tabs = await new Promise((resolve) => {
        chrome.tabs.query({ active: true, currentWindow: true }, resolve);
    });
    const tab = Array.isArray(tabs) ? tabs[0] : null;
    const url = typeof tab?.url === "string" ? tab.url : "";
    if (!isHttpUrl(url)) {
        throw new Error("Open an http(s) webpage first.");
    }

    const cookies = await cookieHeaderFor(url);
    const userAgent = typeof navigator?.userAgent === "string" ? navigator.userAgent : "";

    // View-only SharePoint / Microsoft Stream videos expose a DASH videomanifest
    // via window.g_fileInfo. Extract and send it directly to yt-dlp + FFmpeg.
    if (isSharePointVideoHost(url) && typeof tab?.id === "number") {
        const extracted = await extractSharePointManifestFromTab(tab.id);
        if (extracted?.manifestUrl) {
            return sendToApp({
                type: "sharepoint-manifest",
                url: extracted.manifestUrl,
                filename: extracted.fileName || tab.title || "SharePoint Video.mp4",
                totalBytes: Number.isSafeInteger(extracted.sizeBytes) && extracted.sizeBytes > 0
                    ? extracted.sizeBytes : 0,
                cookies,
                referer: url,
                userAgent,
                source: "sharepoint-view-only-dash",
            }, settings.token);
        }
    }

    return sendToApp({
        type: "link",
        url,
        cookies,
        referer: url,
        userAgent,
        source: "popup-page-handoff",
    }, settings.token);
}

async function testConnection(token) {
    const clean = typeof token === "string" ? token.trim() : "";
    return sendToApp({ type: "ping" }, clean,
        clean ? { allowNativeFallback: false } : {});
}

chrome.runtime.onMessage.addListener((request, sender, sendResponse) => {
    if (request?.type === "ANIMUSVAULT_TEST_CONNECTION") {
        testConnection(request.token).then(
            (result) => sendResponse({ ok: true, message: result.message || "Connected to ANIMUSVAULT." }),
            (error) => sendResponse({ ok: false, message: error.message }),
        );
        return true;
    }

    if (request?.type === "ANIMUSVAULT_GET_TAB_MEDIA") {
        const targetTabId = typeof request.tabId === "number" ? request.tabId : sender.tab?.id;
        const map = typeof targetTabId === "number" ? tabMedia.get(targetTabId) : null;
        sendResponse({ ok: true, items: map ? Array.from(map.values()) : [] });
        return false;
    }

    if (request?.type === "ANIMUSVAULT_DOWNLOAD_SNIFFED") {
        (async () => {
            const settings = await readSettings();
            const targetUrl = typeof request.url === "string" ? request.url : "";
            if (!isHttpUrl(targetUrl)) throw new Error("Invalid media URL.");
            const cookies = await cookieHeaderFor(targetUrl);
            return sendToApp({
                type: "link",
                url: targetUrl,
                cookies,
                referer: typeof request.referer === "string" ? request.referer : (sender.tab?.url || ""),
                userAgent: typeof navigator?.userAgent === "string" ? navigator.userAgent : "",
                source: "media-sniffer",
            }, settings.token);
        })().then(
            (result) => sendResponse({ ok: true, message: result.message || "Media queued in ANIMUSVAULT." }),
            (error) => sendResponse({ ok: false, message: error.message }),
        );
        return true;
    }

    if (request?.type === "ANIMUSVAULT_SEND_ACTIVE_PAGE") {
        routeActivePage().then(
            (result) => sendResponse({ ok: true, message: result.message || "Page sent to ANIMUSVAULT." }),
            (error) => sendResponse({ ok: false, message: error.message }),
        );
        return true;
    }

    if (request?.type === "ANIMUSVAULT_YOUTUBE_DOWNLOAD") {
        routeYouTubeVideo(request, sender).then(
            () => sendResponse({ ok: true, message: "Video added to ANIMUSVAULT." }),
            (error) => sendResponse({ ok: false, message: error.message }),
        );
        return true;
    }

    if (request?.type === "ANIMUSVAULT_SHAREPOINT_SESSION") {
        // Reply immediately so the popup's short-lived runtime message channel
        // cannot close while we inspect cookies and contact the desktop bridge.
        sendResponse({ ok: true, pending: true, message: "Sending the SharePoint session…" });
        routeSharePointSession().then(
            (result) => reportSharePointSessionResult(true,
                result.message || "SharePoint session sent to ANIMUSVAULT."),
            (error) => reportSharePointSessionResult(false,
                error?.message || "Could not send the SharePoint session."),
        );
        return false;
    }
    return false;
});

function reportSharePointSessionResult(ok, message) {
    const result = {
        type: "ANIMUSVAULT_SHAREPOINT_SESSION_RESULT",
        ok: Boolean(ok),
        message: String(message || ""),
    };
    try {
        chrome.runtime.sendMessage(result, () => void chrome.runtime.lastError);
    } catch (_) {
        // The popup may have closed; a notification still reports completion.
    }
    notify("ANIMUSVAULT", result.message, !result.ok);
}

const processingDownloads = new Set();

chrome.downloads.onCreated.addListener(async (downloadItem) => {
    if (!downloadItem || !isHttpUrl(downloadItem.url) || processingDownloads.has(downloadItem.id)) return;

    const settings = await readSettings();
    if (!settings.interceptionEnabled || !settings.token) return;

    processingDownloads.add(downloadItem.id);
    let paused = false;
    try {
        // Pause first so Chrome does not finish a large file while the local app
        // is being contacted. If the bridge is down, resume the original item.
        await chromeDownloadAction(chrome.downloads.pause.bind(chrome.downloads), downloadItem.id);
        paused = true;

        const url = downloadItem.finalUrl || downloadItem.url;
        const cookies = await cookieHeaderFor(url);
        await sendToApp({
            type: "download",
            url,
            filename: downloadItem.filename || "",
            mimeType: downloadItem.mime || "",
            totalBytes: Number.isSafeInteger(downloadItem.totalBytes) && downloadItem.totalBytes > 0
                ? downloadItem.totalBytes : 0,
            cookies,
            referer: downloadItem.referrer || "",
            userAgent: navigator.userAgent,
            source: "chrome-download",
        }, settings.token);

        try {
            await chromeDownloadAction(chrome.downloads.cancel.bind(chrome.downloads), downloadItem.id);
            chrome.downloads.erase({ id: downloadItem.id }, () => void chrome.runtime.lastError);
            paused = false;
            notify("ANIMUSVAULT", "تمت إضافة التنزيل إلى البرنامج.");
        } catch (error) {
            // The handoff was acknowledged. If Chrome could not cancel its copy,
            // resume it rather than leaving the browser's download stuck.
            try { await chromeDownloadAction(chrome.downloads.resume.bind(chrome.downloads), downloadItem.id); } catch (_) { /* Already complete or removed. */ }
            paused = false;
            notify("ANIMUSVAULT", "وصل الرابط للبرنامج، لكن Chrome أكمل نسخته أيضًا.", true);
        }
    } catch (error) {
        if (paused) {
            try { await chromeDownloadAction(chrome.downloads.resume.bind(chrome.downloads), downloadItem.id); } catch (_) { /* The item may already be complete. */ }
        }
        notify("ANIMUSVAULT", `تعذر تمرير التنزيل؛ سيكمل Chrome التحميل. ${error.message}`, true);
        console.warn("ANIMUSVAULT browser handoff failed:", error.message);
    } finally {
        processingDownloads.delete(downloadItem.id);
    }
});

// ----------------------------------------------------------------------
// IDM-Style Universal Media Sniffer (HLS / DASH / MP4 / WebM / Audio)
// ----------------------------------------------------------------------
function classifySniffedMedia(url, contentType, contentLength) {
    if (!isHttpUrl(url)) return null;
    const lowUrl = url.toLowerCase();
    // Skip tiny HLS/DASH chunk segments so only master/playlist/full media appear
    if (/\.(ts|m4s|vtt|srt|jpg|jpeg|png|gif|webp|css|js)(\?|$)/i.test(lowUrl)) return null;
    const ct = (contentType || "").split(";")[0].trim().toLowerCase();
    const isManifest = ct.includes("mpegurl") || ct.includes("dash+xml")
        || /\.m3u8(\?|$)/i.test(lowUrl) || /\.mpd(\?|$)/i.test(lowUrl);
    const isVideo = ct.startsWith("video/") || /\.(mp4|webm|mkv|mov)(\?|$)/i.test(lowUrl);
    const isAudio = ct.startsWith("audio/") || /\.(mp3|m4a|flac|ogg|opus)(\?|$)/i.test(lowUrl);
    if (!isManifest && !isVideo && !isAudio) return null;
    if (!isManifest && contentLength > 0 && contentLength < 64 * 1024) return null;

    let label = "";
    try {
        const parsed = new URL(url);
        const tail = decodeURIComponent(parsed.pathname.split("/").pop() || "");
        label = tail || parsed.hostname;
    } catch (_) {
        label = url.slice(0, 60);
    }
    const sizeText = contentLength > 0 ? ` · ${(contentLength / (1024 * 1024)).toFixed(1)} MB` : "";
    const kind = isManifest ? (lowUrl.includes(".mpd") || ct.includes("dash") ? "DASH" : "HLS")
        : (isVideo ? "VIDEO" : "AUDIO");
    return { url, kind, label: `${label}${sizeText}`, size: contentLength };
}

function updateTabBadge(tabId, count) {
    if (!chrome.action?.setBadgeText) return;
    chrome.action.setBadgeText({ tabId, text: count > 0 ? String(count) : "" }, () => void chrome.runtime.lastError);
    if (count > 0 && chrome.action.setBadgeBackgroundColor) {
        chrome.action.setBadgeBackgroundColor({ tabId, color: "#A51F2C" }, () => void chrome.runtime.lastError);
    }
}

if (chrome.webRequest?.onHeadersReceived) {
    chrome.webRequest.onHeadersReceived.addListener((details) => {
        if (details.tabId < 0 || details.statusCode >= 400) return;
        let ct = "";
        let cl = 0;
        for (const hdr of (details.responseHeaders || [])) {
            const name = (hdr.name || "").toLowerCase();
            if (name === "content-type") ct = hdr.value || "";
            else if (name === "content-length") cl = parseInt(hdr.value || "0", 10) || 0;
        }
        const entry = classifySniffedMedia(details.url, ct, cl);
        if (!entry) return;

        let bucket = tabMedia.get(details.tabId);
        if (!bucket) {
            bucket = new Map();
            tabMedia.set(details.tabId, bucket);
        }
        if (bucket.has(entry.url) || bucket.size >= MAX_SNIFFED_PER_TAB) return;
        bucket.set(entry.url, entry);

        const list = Array.from(bucket.values());
        updateTabBadge(details.tabId, list.length);
        chrome.tabs.sendMessage(details.tabId, {
            type: "ANIMUSVAULT_MEDIA_UPDATED",
            items: list,
        }, () => void chrome.runtime.lastError);
    }, { urls: ["http://*/*", "https://*/*"] }, ["responseHeaders"]);
}

chrome.tabs?.onRemoved?.addListener((tabId) => tabMedia.delete(tabId));
chrome.tabs?.onUpdated?.addListener((tabId, changeInfo) => {
    if (changeInfo.status === "loading" && changeInfo.url) {
        tabMedia.delete(tabId);
        updateTabBadge(tabId, 0);
    }
});

// Browser Integration 2.0: least-privilege context menu for links/media.
const CONTEXT_MENU_ID = "animusvault-download-selection";
if (chrome.runtime?.onInstalled && chrome.contextMenus) {
    chrome.runtime.onInstalled.addListener(() => {
        chrome.contextMenus.removeAll(() => {
            chrome.contextMenus.create({
                id: CONTEXT_MENU_ID,
                title: "Download with ANIMUSVAULT",
                contexts: ["link", "video", "audio", "image"],
            }, () => void chrome.runtime.lastError);
        });
    });
}

if (chrome.contextMenus?.onClicked) {
    chrome.contextMenus.onClicked.addListener(async (info) => {
        if (info.menuItemId !== CONTEXT_MENU_ID) return;
        const targetUrl = info.linkUrl || info.srcUrl || "";
        if (!isHttpUrl(targetUrl)) {
            notify("ANIMUSVAULT", "Only HTTP/HTTPS links can be sent from the context menu.", true);
            return;
        }
        try {
            const settings = await readSettings();
            const cookies = await cookieHeaderFor(targetUrl);
            await sendToApp({
                type: "link",
                url: targetUrl,
                headers: cookies ? { Cookie: cookies } : {},
            }, settings.token);
            notify("ANIMUSVAULT", "Queued download from context menu.");
        } catch (error) {
            notify("ANIMUSVAULT", error.message || "Could not send link to ANIMUSVAULT.", true);
        }
    });
}
