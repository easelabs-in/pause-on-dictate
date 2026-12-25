// Collects the state of every Meet tab and tells pause-on-dictate whether
// someone is talking in any of them: you (mic on) or, if that option is ticked,
// someone else. Closing a tab counts as both stopping.
//
// Two modes, picked from the toolbar button (see popup.html) or pod's top-bar
// icon; the service keeps both, and every browser profile, the same:
//   pause  unmute pauses the music, mute resumes it
//   stop   unmute stops the music and nothing resumes it
// With "others" ticked, someone else speaking counts the same as unmuting.

const HOST = "com.github.soham901.pause_on_dictate";
let queue = Promise.resolve(); // apply updates one at a time

async function getMode() {
  const { mode = "pause" } = await chrome.storage.local.get("mode");
  return mode;
}

async function getOthers() {
  const { others = false } = await chrome.storage.local.get("others");
  return others;
}

function talking(tabs, others) {
  return Object.values(tabs).some((t) => t.mic || (others && t.voice));
}

function send(on, detail, action) {
  const msg = { source: "meet", on, detail };
  if (action) msg.action = action;
  tellHost(msg);
}

function tellHost(msg) {
  chrome.runtime.sendNativeMessage(HOST, msg, (reply) => {
    if (chrome.runtime.lastError || !reply?.ok)
      console.warn("pause-on-dictate:", chrome.runtime.lastError?.message || reply?.error);
  });
}

// Tell the service about the mic, given whether it was on before.
async function apply(wasOn, isOn, detail) {
  if ((await getMode()) === "stop") {
    // Only the moment you unmute matters: stop once, then stay quiet so music
    // you start again yourself keeps playing while you talk.
    if (isOn && !wasOn) send(true, detail, "stop");
    else if (!isOn && wasOn) send(false, detail);
  } else {
    send(isOn, detail);
  }
}

// change is {mic: bool}, {voice: bool} or, for a closed tab, both.
function setTab(tabId, change, detail) {
  queue = queue.then(async () => {
    // Session storage survives the service worker being put to sleep.
    const { tabs = {} } = await chrome.storage.session.get("tabs");
    const others = await getOthers();
    const known = tabId in tabs;
    const wasOn = talking(tabs, others);
    const tab = { ...tabs[tabId], ...change };
    if (tab.mic || tab.voice) tabs[tabId] = tab;
    else delete tabs[tabId];
    await chrome.storage.session.set({ tabs });
    const isOn = talking(tabs, others);
    // A closed tab that never had anyone talking, or a voice that changes
    // nothing: nothing to say.
    if ((detail === undefined && !known) || (!("mic" in change) && wasOn === isOn)) return;
    await apply(wasOn, isOn, detail ?? "Meet tab closed");
  });
}

function showMode(mode) {
  const name = mode === "stop" ? "icon-stop" : "icon";
  chrome.action.setIcon({
    path: Object.fromEntries([16, 32, 48, 128].map((n) => [n, `${name}-${n}.png`])),
  });
  chrome.action.setTitle({
    title: mode === "stop"
      ? "pause-on-dictate: unmuting stops the music"
      : "pause-on-dictate: music pauses while you're unmuted",
  });
}

// Tell the service which mode was picked here.
async function shareMode() {
  tellHost({ type: "mode", mode: await getMode() });
}

// The service's mode, or "ask"/null when it has none yet: then a choice made
// here before it knew about modes is kept.
async function useMode(mode) {
  if (mode === "pause" || mode === "stop") await chrome.storage.local.set({ mode });
  else if ((await getMode()) === "stop") await shareMode();
}

chrome.runtime.onMessage.addListener((msg, sender) => {
  if (msg.modePicked) return void shareMode();
  if (!sender.tab) return;
  if (typeof msg.micOn === "boolean")
    setTab(sender.tab.id, { mic: msg.micOn }, String(msg.detail || ""));
  else if (typeof msg.voice === "boolean")
    setTab(sender.tab.id, { voice: msg.voice },
      msg.voice ? "someone else is speaking" : "others are quiet");
});

chrome.tabs.onRemoved.addListener((tabId) => setTab(tabId, { mic: false, voice: false }));

// Settings changed mid-call: apply them right away.
chrome.storage.onChanged.addListener((changes, area) => {
  if (area !== "local" || (!changes.mode && !changes.others)) return;
  if (changes.mode) showMode(changes.mode.newValue);
  queue = queue.then(async () => {
    const { tabs = {} } = await chrome.storage.session.get("tabs");
    const others = await getOthers();
    const isOn = talking(tabs, others);
    if (changes.others) {
      const wasOn = talking(tabs, changes.others.oldValue);
      if (wasOn !== isOn) await apply(wasOn, isOn, "setting changed");
    } else if (isOn) {
      const mode = changes.mode.newValue;
      if (mode === "stop") send(true, "mode changed to stop", "stop");
      else send(true, "mode changed to pause");
    }
  });
});

getMode().then(showMode);

// ---------------------------------------------------------------- tabs --
// The browser shows up to the system as one media player that controls only
// one tab, so pausing and resuming several playing tabs that way fails. With
// this connection open, pause-on-dictate asks the extension instead, and it
// pauses and later resumes exactly the media it paused, tab by tab.

// Runs inside a page. Pauses media that is playing sound, except live call
// audio (srcObject streams), and marks it so resume() finds it again.
function pauseInPage() {
  let n = 0;
  for (const el of document.querySelectorAll("video, audio")) {
    if (el.paused || el.muted || el.volume === 0 || el.srcObject) continue;
    el.dataset.pauseOnDictate = "1";
    el.pause();
    n++;
  }
  return n;
}

function resumeInPage(play) {
  let n = 0;
  for (const el of document.querySelectorAll("[data-pause-on-dictate]")) {
    delete el.dataset.pauseOnDictate;
    if (play && el.paused) { el.play().catch(() => {}); n++; }
  }
  return n;
}

async function runInTabs(tabIds, func, args = []) {
  let count = 0;
  const touched = [];
  for (const tabId of tabIds) {
    try {
      const results = await chrome.scripting.executeScript({
        target: { tabId, allFrames: true }, func, args,
      });
      const n = results.reduce((sum, r) => sum + (r.result || 0), 0);
      if (n) { count += n; touched.push(tabId); }
    } catch {} // tab closed, or a page extensions can't touch (chrome://)
  }
  return { count, touched };
}

async function handleCommand(cmd) {
  if (cmd.startsWith("mode ")) {
    await useMode(cmd.slice(5));
    return 0;
  }
  const { pausedTabs = [] } = await chrome.storage.session.get("pausedTabs");
  if (cmd === "pause") {
    const tabs = await chrome.tabs.query({ audible: true });
    const ids = tabs.filter((t) => !t.url?.startsWith("https://meet.google.com/")).map((t) => t.id);
    const { count, touched } = await runInTabs(ids, pauseInPage);
    await chrome.storage.session.set({ pausedTabs: [...new Set([...pausedTabs, ...touched])] });
    return count;
  }
  // resume plays what we paused; forget only drops the marks ("Stop" mode).
  await chrome.storage.session.set({ pausedTabs: [] });
  return (await runInTabs(pausedTabs, resumeInPage, [cmd === "resume"])).count;
}

let port = null;
function connect() {
  if (port) return;
  port = chrome.runtime.connectNative(HOST);
  port.onMessage.addListener((msg) => {
    if (msg.connected) queue = queue.then(() => useMode(msg.mode)).catch(console.warn);
    if (typeof msg.id !== "number") return;
    queue = queue.then(async () => {
      let count = 0;
      try { count = await handleCommand(msg.cmd); } catch (e) { console.warn("pause-on-dictate:", e); }
      port?.postMessage({ id: msg.id, count });
    });
  });
  port.onDisconnect.addListener(() => {
    console.warn("pause-on-dictate: helper disconnected:", chrome.runtime.lastError?.message);
    port = null;
    setTimeout(connect, 30000);
  });
  port.postMessage({ type: "connect", modes: true });
}

// An open connection keeps this service worker running. These listeners
// make the browser start it at launch.
chrome.runtime.onStartup.addListener(connect);
chrome.runtime.onInstalled.addListener(connect);
connect();
