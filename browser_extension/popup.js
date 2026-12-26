document.addEventListener("DOMContentLoaded", () => {
    const tokenInput = document.getElementById("token");
    const enableInterception = document.getElementById("enableInterception");
    const saveButton = document.getElementById("saveBtn");
    const testButton = document.getElementById("testBtn");
    const sendPageButton = document.getElementById("sendPageBtn");
    const shareSessionButton = document.getElementById("shareSessionBtn");
    const status = document.getElementById("status");

    function setStatus(message, state = "neutral") {
        status.textContent = message;
        status.dataset.state = state;
    }

    function checkConnection(token) {
        testButton.disabled = true;
        setStatus("Checking ANIMUSVAULT…");
        chrome.runtime.sendMessage({ type: "ANIMUSVAULT_TEST_CONNECTION", token }, (response) => {
            const runtimeError = chrome.runtime.lastError;
            testButton.disabled = false;
            if (runtimeError || !response?.ok) {
                setStatus(runtimeError?.message || response?.message || "Could not reach ANIMUSVAULT.", "error");
                return;
            }
            setStatus("Connected. YouTube and Chrome downloads can be routed.", "success");
        });
    }

    chrome.storage.local.get(["udmToken", "interceptionEnabled"], (settings) => {
        if (typeof settings.udmToken === "string") tokenInput.value = settings.udmToken;
        if (settings.interceptionEnabled !== undefined) {
            enableInterception.checked = settings.interceptionEnabled !== false;
        }
        if (tokenInput.value.trim()) checkConnection(tokenInput.value.trim());
        else setStatus("Paste the app token, then test the connection.");
    });

    saveButton.addEventListener("click", () => {
        chrome.storage.local.set({
            udmToken: tokenInput.value.trim(),
            interceptionEnabled: enableInterception.checked,
        }, () => {
            if (chrome.runtime.lastError) {
                setStatus(chrome.runtime.lastError.message, "error");
                return;
            }
            setStatus("Settings saved.", "success");
        });
    });

    testButton.addEventListener("click", () => checkConnection(tokenInput.value.trim()));

    if (sendPageButton) {
        sendPageButton.addEventListener("click", () => {
            sendPageButton.disabled = true;
            setStatus("Sending current page to ANIMUSVAULT…");
            chrome.runtime.sendMessage({ type: "ANIMUSVAULT_SEND_ACTIVE_PAGE" }, (response) => {
                const runtimeError = chrome.runtime.lastError;
                sendPageButton.disabled = false;
                if (runtimeError || !response?.ok) {
                    setStatus(runtimeError?.message || response?.message || "Could not send current page.", "error");
                    return;
                }
                setStatus(response.message || "Page sent to ANIMUSVAULT.", "success");
            });
        });
    }

    shareSessionButton.addEventListener("click", () => {
        shareSessionButton.disabled = true;
        setStatus("Sending the active SharePoint session…");
        chrome.runtime.sendMessage({ type: "ANIMUSVAULT_SHAREPOINT_SESSION" }, (response) => {
            const runtimeError = chrome.runtime.lastError;
            if (runtimeError || !response?.ok) {
                shareSessionButton.disabled = false;
                setStatus(runtimeError?.message || response?.message || "Could not send the SharePoint session.", "error");
                return;
            }
            setStatus(response.message || "Sending the session to ANIMUSVAULT…");
        });
    });

    chrome.runtime.onMessage.addListener((message) => {
        if (message?.type !== "ANIMUSVAULT_SHAREPOINT_SESSION_RESULT") return false;
        shareSessionButton.disabled = false;
        setStatus(message.message || (message.ok
            ? "Session sent. ANIMUSVAULT is checking access…"
            : "Could not send the SharePoint session."), message.ok ? "success" : "error");
        return false;
    });
});
