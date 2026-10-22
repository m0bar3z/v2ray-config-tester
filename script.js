(function () {
  "use strict";

  var form = document.getElementById("form");
  var uriField = document.getElementById("uri");
  var urlField = document.getElementById("url");
  var timeoutField = document.getElementById("timeout");
  var exitIpField = document.getElementById("exitip");
  var submit = document.getElementById("submit");
  var result = document.getElementById("result");
  var badge = document.getElementById("badge");
  var message = document.getElementById("message");
  var details = document.getElementById("details");
  var logWrap = document.getElementById("logwrap");
  var log = document.getElementById("log");
  var bulkBox = document.getElementById("bulk");
  var bulkBadge = document.getElementById("bulk-badge");
  var bulkSummary = document.getElementById("bulk-summary");
  var bulkCounter = document.getElementById("bulk-counter");
  var bulkRows = document.getElementById("bulk-rows");
  var bulkBar = document.getElementById("bulk-bar");
  var bulkProgress = document.getElementById("bulk-progress");
  var bulkEmpty = document.getElementById("bulk-empty");
  var copyWorking = document.getElementById("copy-working");
  var exportBtn = document.getElementById("export");
  var pasteBtn = document.getElementById("paste");
  var lastRows = [];
  var bulkTotal = 0;
  var bulkSkipped = 0;
  var bulkWorking = 0;

  var STAGE_LABEL = {
    parse: "bad config",
    config: "invalid",
    start: "failed",
    connect: "unreachable",
    request: "failed",
    done: "working",
    input: "invalid",
    busy: "busy",
    setup: "setup",
    error: "offline"
  };

  // Longest a test may take before the browser gives up: the server caps a
  // single run well below this, so exceeding it means the request was lost.
  var REQUEST_TIMEOUT_MS = 90000;

  function isFileProtocol() {
    return window.location.protocol === "file:";
  }

  function getJSON(path) {
    return fetch(path, {
      headers: { "Accept": "application/json" },
      cache: "no-store"
    }).then(function (response) {
      return response.json();
    });
  }

  function postJSON(path, body, timeoutMs) {
    var controller = new AbortController();
    var limit = timeoutMs || REQUEST_TIMEOUT_MS;
    var timer = setTimeout(function () { controller.abort(); }, limit);
    return fetch(path, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
      signal: controller.signal,
      cache: "no-store"
    }).then(function (response) {
      return response.text().then(function (text) {
        try {
          return JSON.parse(text);
        } catch (err) {
          throw new Error("HTTP " + response.status + ": server did not return JSON");
        }
      });
    }).then(function (data) {
      clearTimeout(timer);
      return data;
    }, function (err) {
      clearTimeout(timer);
      throw err;
    });
  }

  async function postBulk(body) {
    var controller = new AbortController();
    var timer = setTimeout(function () { controller.abort(); }, 600000);
    var reader;
    var completed = false;
    try {
      var response = await fetch("/api/bulk", {
        method: "POST",
        headers: { "Content-Type": "application/json", "Accept": "application/x-ndjson" },
        body: JSON.stringify(assign(body, { stream: true })),
        signal: controller.signal,
        cache: "no-store"
      });
      if (!response.ok || !/application\/x-ndjson/i.test(response.headers.get("Content-Type") || "")) {
        var error = await response.json();
        throw new Error(error.message || "bulk run failed");
      }
      reader = response.body.getReader();
      var decoder = new TextDecoder();
      var pending = "";
      function receive(line) {
        if (!line.trim()) return;
        var event = JSON.parse(line);
        if (event.type === "error") throw new Error(event.message || "bulk run failed");
        handleBulkEvent(event);
        if (event.type === "done") completed = true;
      }
      while (true) {
        var chunk = await reader.read();
        pending += chunk.done ? decoder.decode() : decoder.decode(chunk.value, { stream: true });
        var newline;
        while ((newline = pending.indexOf("\n")) !== -1) {
          receive(pending.slice(0, newline));
          pending = pending.slice(newline + 1);
        }
        if (chunk.done) break;
      }
      if (pending.trim()) receive(pending);
      if (!completed) throw new Error("The connection ended before all configs finished. Completed results are kept below.");
    } catch (error) {
      if (error.name === "AbortError") {
        throw new Error("The bulk run reached the 10-minute timeout. Completed results are kept below.");
      }
      throw error;
    } finally {
      clearTimeout(timer);
      if (!completed) controller.abort();
      if (reader) reader.releaseLock();
    }
  }

  function connectionHelp(error) {
    if (isFileProtocol()) {
      return "This page was opened as a file, so it cannot reach the server. " +
        "Run 'python3 server.py' in the project folder, then open " +
        "http://127.0.0.1:8000 instead of double-clicking index.html.";
    }
    var aborted = error && (error.name === "AbortError" ||
      /abort|timeout/i.test(error.message || ""));
    if (aborted) {
      return "The request took longer than " + (REQUEST_TIMEOUT_MS / 1000) +
        "s and was cancelled. The server may have stopped mid-test - " +
        "check the terminal running it.";
    }
    if (error && /Failed to fetch|NetworkError|load failed/i.test(error.message || "")) {
      return "No response from " + location.host + ". The server is probably not " +
        "running - start it with 'python3 server.py', or restart it if it just crashed.";
    }
    return "Could not reach the server: " + ((error && error.message) || "unknown error");
  }

  function ms(value) {
    return value == null ? "-" : Math.round(value * 1000) + " ms";
  }

  function kib(value) {
    if (value == null) return "-";
    if (value < 1024) return value + " B";
    return (value / 1024).toFixed(1) + " KB";
  }

  function addRow(label, value) {
    if (value == null || value === "") return;
    var dt = document.createElement("dt");
    var dd = document.createElement("dd");
    dt.textContent = label;
    dd.textContent = value;
    details.appendChild(dt);
    details.appendChild(dd);
  }

  function show(data) {
    details.textContent = "";
    result.classList.remove("hidden");

    var ok = data.ok === true;
    badge.className = "badge " + (ok ? "ok" : "bad");
    badge.textContent = ok ? "working" : STAGE_LABEL[data.stage] || "failed";
    message.textContent = data.message || (ok ? "config is usable" : "test failed");

    var server = data.address ? data.address + (data.port ? ":" + data.port : "") : "-";
    addRow("scheme", data.scheme);
    addRow("server", server);
    if (data.remark) addRow("name", data.remark);
    addRow("tested", data.url);
    if (data.http_code) addRow("status", "HTTP " + data.http_code);
    addRow("total time", ms(data.time_total));
    addRow("tls handshake", ms(data.time_appconnect));
    addRow("downloaded", kib(data.size_download));
    if (data.exit_ip) addRow("exit ip", data.exit_ip + (data.exit_country ? " (" + data.exit_country + ")" : ""));

    var lines = data.log && data.log.length ? data.log : [];
    if (lines.length) {
      log.textContent = lines.join("\n");
      logWrap.classList.remove("hidden");
      logWrap.open = true;
    } else {
      logWrap.classList.add("hidden");
    }

    if (ok && data.time_total != null) {
      var rating = data.time_total < 1 ? "fast" : data.time_total < 3 ? "ok" : "slow";
      if (rating === "slow") {
        badge.className = "badge warn";
        badge.textContent = "slow";
      }
    }
  }

  function setBusy(busy, label) {
    submit.disabled = busy;
    submit.textContent = label || (busy ? "testing..." : "test config");
  }

  // Subscriptions have no visible URI scheme until the server decodes them.
  function countLinks(text) {
    var matches = String(text).match(/[a-z0-9+.-]+:\/\/[^\s"']+/gi);
    return matches ? matches.length : 0;
  }

  form.addEventListener("submit", function (event) {
    event.preventDefault();
    var text = uriField.value.trim();
    if (!text) {
      uriField.focus();
      return;
    }

    if (isFileProtocol()) {
      show({ ok: false, stage: "error", message: connectionHelp(null) });
      return;
    }

    var many = countLinks(text) !== 1;
    var shared = {
      url: urlField.value.trim(),
      timeout: parseInt(timeoutField.value, 10),
      exit_ip: exitIpField.checked
    };

    setBusy(true, many ? "testing all…" : null);
    result.classList.add("hidden");

    if (many) {
      var pending = countLinks(text);
      lastRows = [];
      bulkTotal = pending;
      bulkSkipped = 0;
      bulkWorking = 0;
      bulkBox.classList.remove("hidden");
      bulkRows.textContent = "";
      bulkEmpty.classList.add("hidden");
      bulkBadge.className = "badge";
      bulkBadge.textContent = "running";
      bulkSummary.textContent = pending ? "testing " + pending + " configs…" : "reading subscription…";
      bulkCounter.textContent = "0 / " + (pending || "…") + " tested";
      bulkProgress.classList.remove("running");
      bulkBar.style.width = "0%";
      copyWorking.disabled = true;
      exportBtn.disabled = true;
    } else {
      bulkBox.classList.add("hidden");
    }

    var request = many
      ? postBulk(assign({ text: text }, shared))
      : postJSON("/api/test", assign({ uri: text }, shared));

    request
      .then(function (data) {
        if (many) return;
        if (data && data.message) {
          show(data);
        } else {
          show({ ok: false, stage: "error", message: "the server sent an unexpected reply" });
        }
      })
      .catch(function (error) {
        if (many) {
          bulkBadge.className = "badge bad";
          bulkBadge.textContent = "interrupted";
          bulkSummary.textContent = error.message + (lastRows.length ? " · " + lastRows.length + " results kept" : "");
        } else {
          show({ ok: false, stage: "error", message: connectionHelp(error) });
        }
      })
      .then(function () {
        setBusy(false);
      });
  });

  pasteBtn.addEventListener("click", function () {
    if (!navigator.clipboard || !navigator.clipboard.readText) {
      uriField.focus();
      return;
    }
    navigator.clipboard.readText().then(function (text) {
      if (!text) {
        uriField.focus();
        return;
      }
      var existing = uriField.value.trim();
      uriField.value = existing ? existing + "\n" + text.trim() : text.trim();
      uriField.focus();
    }).catch(function () {
      // Clipboard read needs a permission the browser may withhold; the
      // textarea is right there, so just focus it.
      uriField.focus();
    });
  });

  copyWorking.addEventListener("click", function () {
    var working = lastRows.filter(function (row) { return row.ok; }).map(function (row) {
      return row.uri;
    });
    // Blank line between configs so the list stays readable when pasted into
    // a file; the parser skips blank lines, so this round-trips cleanly.
    copyText(working.join("\n\n"), working.length + " working config(s) copied");
  });

  exportBtn.addEventListener("click", function () {
    if (!lastRows.length) return;
    var lines = lastRows.map(function (row) {
      return [
        row.ok ? "OK" : "FAIL",
        row.time_total != null ? row.time_total + "s" : "-",
        row.http_code || "-",
        row.exit_ip || "-",
        row.remark || row.address || "",
        row.message,
        row.uri
      ].join("\t");
    });
    copyText(lines.join("\n"), "results copied as TSV");
  });

  function copyText(text, note) {
    if (!text) {
      bulkSummary.textContent = "nothing to copy";
      return;
    }
    var done = function () {
      bulkSummary.textContent = note;
    };
    if (navigator.clipboard && navigator.clipboard.writeText) {
      navigator.clipboard.writeText(text).then(done).catch(function () {
        legacyCopy(text, done);
      });
    } else {
      legacyCopy(text, done);
    }
  }

  function legacyCopy(text, done) {
    var area = document.createElement("textarea");
    area.value = text;
    area.style.position = "fixed";
    area.style.opacity = "0";
    document.body.appendChild(area);
    area.select();
    try {
      document.execCommand("copy");
      done();
    } catch (err) {
      bulkSummary.textContent = "copy failed - select the text manually";
    }
    document.body.removeChild(area);
  }

  function assign(target) {
    for (var i = 1; i < arguments.length; i++) {
      var source = arguments[i];
      for (var key in source) {
        if (Object.prototype.hasOwnProperty.call(source, key)) target[key] = source[key];
      }
    }
    return target;
  }

  function compareRows(a, b) {
    if (a.ok !== b.ok) return a.ok ? -1 : 1;
    if (!a.ok) return String(a.remark || a.uri).localeCompare(String(b.remark || b.uri));
    return (a.time_total == null ? Infinity : a.time_total) -
      (b.time_total == null ? Infinity : b.time_total);
  }

  function handleBulkEvent(event) {
    if (event.type === "start") {
      bulkTotal = event.total;
      bulkSkipped = event.skipped;
    } else if (event.type === "result") {
      var row = event.result;
      // Insert only the new row; keep existing rows usable while probes run.
      var low = 0;
      var high = lastRows.length;
      while (low < high) {
        var mid = (low + high) >>> 1;
        if (compareRows(row, lastRows[mid]) < 0) high = mid;
        else low = mid + 1;
      }
      bulkRows.insertBefore(createBulkRow(row), bulkRows.children[low] || null);
      lastRows.splice(low, 0, row);
      if (row.ok) bulkWorking += 1;
    }
    var finished = event.type === "done";
    var fastest = bulkWorking ? lastRows[0] : null;
    bulkCounter.textContent = lastRows.length + " / " + bulkTotal + " tested";
    bulkBadge.className = "badge" + (bulkWorking ? " ok" : finished ? " bad" : "");
    bulkBadge.textContent = finished ? (bulkWorking ? "working" : "none") : "running";
    bulkSummary.textContent = lastRows.length + " / " + bulkTotal + " tested · " + bulkWorking + " working" +
      (fastest && fastest.time_total != null ? " · fastest " + fastest.time_total + "s" : "") +
      (bulkSkipped ? " · " + bulkSkipped + " line(s) skipped, not share links" : "");
    bulkBar.style.width = (bulkTotal ? lastRows.length / bulkTotal * 100 : 0) + "%";
    copyWorking.disabled = !bulkWorking;
    exportBtn.disabled = !lastRows.length;
    bulkEmpty.classList.toggle("hidden", !finished || bulkWorking > 0);
  }

  function createBulkRow(row) {
      var tr = document.createElement("tr");

      var status = document.createElement("td");
      var tag = document.createElement("span");
      tag.className = "badge " + (row.ok ? "ok" : "bad");
      tag.textContent = row.ok ? (STAGE_LABEL[row.stage] === "working" ? "working" : "ok") : (STAGE_LABEL[row.stage] || "failed");
      status.appendChild(tag);
      tr.appendChild(status);

      var name = document.createElement("td");
      var label = document.createElement("span");
      label.className = "name";
      label.textContent = row.remark || "(unnamed)";
      label.title = row.remark || row.uri;
      name.appendChild(label);
      var why = document.createElement("p");
      why.className = "why";
      why.textContent = row.message;
      name.appendChild(why);
      tr.appendChild(name);

      var server = document.createElement("td");
      server.className = "mono";
      server.textContent = (row.address || "?") + (row.port ? ":" + row.port : "");
      tr.appendChild(server);

      var time = document.createElement("td");
      time.className = "c-num mono";
      time.textContent = row.time_total != null ? row.time_total + "s" : "-";
      tr.appendChild(time);

      var code = document.createElement("td");
      code.className = "c-num mono";
      code.textContent = row.http_code || "-";
      tr.appendChild(code);

      var exit = document.createElement("td");
      exit.className = "mono";
      exit.textContent = row.exit_ip || "-";
      tr.appendChild(exit);

      return tr;
  }

  Array.prototype.forEach.call(document.querySelectorAll(".presets button"), function (button) {
    button.addEventListener("click", function () {
      urlField.value = button.getAttribute("data-url");
      urlField.focus();
    });
  });

  function checkHealth() {
    return getJSON("/api/health").then(function (data) {
      if (data && data.xray === false) {
        var hint = document.getElementById("uri-hint");
        hint.textContent = "xray core is not installed - run ./setup.sh in the project folder";
        hint.style.color = "#f2545b";
      }
      return data;
    });
  }

  checkHealth().catch(function () {
    if (isFileProtocol()) return;
    var hint = document.getElementById("uri-hint");
    hint.textContent = "server not reachable on " + location.host +
      " - start it with: python3 server.py";
    hint.style.color = "#f2545b";
  });
})();
