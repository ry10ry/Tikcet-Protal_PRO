let total;
const $ = (id) => document.getElementById(id),
  names = "Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split(" "),
  dates = [],
  months = [];
const amt = (r, i) => r?.values[i] ?? null,
  sum = (v) => v.reduce((a, b) => a + b, 0),
  money = (n) =>
    n == null
      ? "—"
      : (n < 0 ? "−" : "") +
        "$" +
        (Math.abs(n) / 100).toLocaleString("en-US", {
          minimumFractionDigits: 2,
          maximumFractionDigits: 2,
        }),
  signed = (n) => (n > 0 ? "+" : "") + money(n),
  tone = (n) => (n > 0 ? "up" : n < 0 ? "down" : "");
let ids = [],
  billed = [];
const env = $("env"),
  codes = ["PRD_EZ", "PRD_IZ", "UAT_EZ", "UAT_IZ", "SIT_EZ", "SIT_IZ"];
const bills = {};
let entries = [],
  active,
  keys = [],
  records = {};
function prepare(payload) {
  ids = [];
  dates.length = months.length = 0;
  env.options.length = 2;
  records = payload.records;
  if (canDelete) showDeleted(payload.deleted);
  keys = [...new Set(codes.flatMap((c) => Object.keys(records[c])))].sort();
  keys.forEach((key, i) => {
    const [y, m] = key.split("-").map(Number);
    dates.push((y - 2026) * 12 + m - 1);
    months.push(names[m - 1] + " " + y);
    ids.push(i);
  });
  entries = payload.notes.map((a) => ({
    ...a,
    month: keys.indexOf(a.month),
    date:
      new Date(a.date).toLocaleString("en-SG", { timeZone: "Asia/Singapore" }) +
      " SGT",
  }));
  for (const code of [...codes, "all"]) {
    const group = code === "all" ? codes : [code];
    if (code !== "all") env.add(new Option(code, code));
    const services = new Set(
      group.flatMap((c) =>
        Object.values(records[c]).flatMap((b) => Object.keys(b.services)),
      ),
    );
    function series(service) {
      return keys.map((k) => {
        const values = group
          .map((c) => records[c][k])
          .filter(Boolean)
          .map((b) =>
            service
              ? Object.hasOwn(b.services, service)
                ? b.services[service]
                : null
              : b.total,
          )
          .filter((x) => x != null);
        return values.length ? sum(values) : null;
      });
    }
    bills[code] = {
      total: { values: series() },
      rows: Array.from(services, (name) => ({ name, values: series(name) })),
    };
  }
}
function switchTo(code) {
  $("noBills").hidden = true;
  env.value = code;
  $("dashboard").hidden = $("filters").hidden = $("count").hidden = !code;
  $("empty").hidden = !!code;
  if (!code) return;
  $("breakdown").hidden = code !== "all";
  total = bills[code].total;
  billed = ids.filter((i) => amt(total, i) != null);
  selected = new Set(billed.filter((i) => selected.has(i)));
  if (!selected.size) selected = new Set(billed.slice(-1));
  $("noBills").hidden = !!selected.size;
  $("dashboard").hidden =
    $("filters").hidden =
    $("count").hidden =
      !selected.size;
  if (!selected.size) return;
  $("query").value = "";
  $("sort").value = "v";
  $("scroll").scrollTop = 0;
  render();
}
env.onchange = () => switchTo(env.value);
$("compare").onclick = () => switchTo("all");
let selected = new Set(),
  draft;
const cal = $("calendar"),
  year = $("year");
for (let y = 2026; y <= 2035; y++) year.add(new Option(y, y));
function draw() {
  let y = Number(year.value);
  $("back").disabled = y === 2026;
  $("next").disabled = y === 2035;
  $("months").replaceChildren();
  names.forEach((name, j) => {
    let k = (y - 2026) * 12 + j;
    if (k < 4) return;
    let i = dates.indexOf(k),
      b = document.createElement("button");
    b.textContent = name;
    b.disabled = !billed.includes(i);
    b.setAttribute("aria-pressed", draft.has(i));
    b.onclick = () => {
      if (!draft.delete(i)) draft.add(i);
      draw();
      $("months").children[j - (y === 2026 ? 4 : 0)].focus();
    };
    $("months").append(b);
  });
  $("apply").disabled = !draft.size;
  $("status").textContent = draft.size
    ? draft.size +
      " selected · " +
      ids
        .filter((i) => draft.has(i))
        .map((i) => months[i])
        .join(", ")
    : "Select a billed month to continue.";
}
$("open").onclick = () => {
  draft = new Set(selected);
  year.value = months[Math.max(...draft)].slice(-4);
  draw();
  cal.showModal();
};
$("back").onclick = () => {
  year.selectedIndex--;
  draw();
};
$("next").onclick = () => {
  year.selectedIndex++;
  draw();
};
year.onchange = draw;
$("cancel").onclick = () => cal.close();
cal.onmousedown = (e) => {
  if (e.target === cal && !cal.matches(":hover")) cal.close();
};
$("all").onclick = () => {
  draft = new Set(billed);
  draw();
};
$("clear").onclick = () => {
  draft.clear();
  draw();
};
$("apply").onclick = () => {
  selected = new Set(draft);
  cal.close();
  render();
};
$("reset").onclick = () => {
  selected = new Set(billed.slice(-1));
  render();
};
function render() {
  const sel = ids.filter((i) => selected.has(i)),
    ok = sel.filter((i) => billed.includes(i)),
    end = ok.at(-1),
    prev = ok.at(-2),
    base = amt(total, end),
    vs = months[prev] + " → " + months[end];
  $("chosen").textContent =
    sel.length > 3
      ? sel.length + " months selected"
      : sel.map((i) => months[i]).join("  ·  ");
  $("chosen").title = sel.map((i) => months[i]).join(", ");
  $("count").textContent =
    "Latest bill · " +
    months[billed.at(-1)] +
    "   /   " +
    billed.length +
    " available months";
  function stats(r) {
    let values = ok.map((i) => amt(r, i)).filter((x) => x != null),
      v = amt(r, end),
      p = amt(r, prev),
      d = v == null || p == null ? null : v - p;
    return {
      r,
      v,
      d,
      l: d == null ? null : -d,
      a: values.length ? sum(values) / values.length : null,
      s: v == null || !base ? "—" : ((100 * v) / base).toFixed(2) + "%",
    };
  }
  $("plot").replaceChildren();
  if (env.value === "all") {
    const series = codes
      .map((c) => [
        c,
        ok.map((i) => amt(bills[c].total, i)).filter((v) => v != null),
      ])
      .map(([c, vals]) => [c, vals.length ? sum(vals) : null, vals.length])
      .sort((a, b) => b[1] - a[1]);
    const combined = sum(series.map((a) => a[1]));
    const scale = Math.max(1, ...series.map((a) => Math.abs(a[1])));
    for (const [code, value, count] of series) {
      const b = document.createElement("button");
      b.innerHTML =
        "<b>" +
        code +
        "</b><small>" +
        count +
        "/" +
        ok.length +
        '</small><span><i style="width:' +
        (100 * Math.abs(value)) / scale +
        '%"></i></span><strong>' +
        money(value) +
        "</strong><em>" +
        (combined && count
          ? ((100 * value) / combined).toFixed(1) + "%"
          : "—") +
        "</em>";
      b.onclick = () => switchTo(code);
      $("plot").append(b);
    }
  }
  panels(sel);
  let t = stats(total),
    n = ok.length,
    label = n + " billed month" + (n === 1 ? "" : "s");
  $("cards").innerHTML = [
    [
      "Select Month",
      money(n ? sum(ok.map((i) => amt(total, i))) : null),
      label,
    ],
    ["Average", money(t.a), "Per billed month"],
    ["Latest month", money(base), n ? months[end] : "No bill selected"],
    [
      "Change",
      signed(t.d),
      n > 1
        ? vs +
          (amt(total, prev)
            ? " · " + ((100 * t.d) / amt(total, prev)).toFixed(1) + "%"
            : "")
        : "Select two billed months",
      tone(t.d),
    ],
  ]
    .map(
      ([k, v, l, c]) =>
        "<article>" +
        k +
        '<strong class="' +
        (c || "") +
        '">' +
        v +
        "</strong><small>" +
        l +
        "</small></article>",
    )
    .join("");
  $("legend").textContent = !sel.length
    ? "Select one or more months above."
    : "Average uses recorded months only." +
      (n > 1 ? "　 Change · " + vs : "") +
      (n ? "　 Share · " + months[end] : "");
  for (let id of ["head", "summary", "rows"]) $(id).replaceChildren();
  if (!sel.length) return;
  let tr = $("head").insertRow();
  for (let label of [
    "Service",
    ...sel.map((i) => months[i]),
    "Average",
    "Change",
    "Share",
    "Remarks",
  ]) {
    let th = document.createElement("th");
    th.textContent = label;
    tr.append(th);
  }
  function add(id, x) {
    let row = $(id).insertRow();
    for (let value of [
      id === "summary" ? "Total costs" : x.r.name,
      ...sel.map((i) => money(amt(x.r, i))),
      money(x.a),
      signed(x.d),
      x.s,
    ]) {
      let td = row.insertCell();
      td.textContent = value;
      if (value === "—") td.className = "na";
    }
    row.cells[row.cells.length - 2].classList.add(tone(x.d) || "neutral");
    let cell = row.insertCell();
    if (id === "rows") {
      let service = x.r.name,
        b = document.createElement("button"),
        list = entries.filter(
          (a) =>
            a.service === service &&
            sel.includes(a.month) &&
            (env.value === "all" || a.code === env.value),
        );
      b.textContent = list.length ? "View (" + list.length + ")" : "+ Add";
      b.className = list.length ? "has" : "";
      b.onclick = () => openNotes(service, list.at(-1));
      cell.append(b);
    }
  }
  add("summary", t);
  let k = $("sort").value;
  bills[env.value].rows
    .filter(
      (r) =>
        r.name.toLowerCase().includes($("query").value.toLowerCase().trim()) &&
        sel.some((i) => amt(r, i) != null),
    )
    .map(stats)
    .sort((a, b) => (b[k] ?? -Infinity) - (a[k] ?? -Infinity))
    .forEach((x) => add("rows", x));
  if (!$("rows").rows.length) {
    let td = $("rows").insertRow().insertCell();
    td.colSpan = sel.length + 5;
    td.textContent = "No matching services";
  }
}
$("query").oninput = $("sort").onchange = render;

const palette = [
  "#00877c",
  "#3566ce",
  "#c9790c",
  "#8753bd",
  "#c63b66",
  "#517c34",
];
let muted = new Set();
function panels(sel) {
  const group = env.value === "all" ? codes : [env.value],
    end = sel.at(-1);
  const range =
    sel.length === 1 ? billed.filter((i) => i <= end).slice(-6) : sel;
  $("scope").textContent =
    (sel.length === 1 ? "History through " + months[end] : "Selected months") +
    " · Hover for amounts" +
    (group.length > 1 ? " · Click a name to hide a line" : "");
  $("keys").replaceChildren();
  if (group.length === 1) muted.clear();
  for (let code of group) {
    let b = document.createElement("button");
    b.textContent = code;
    b.style.setProperty("--c", palette[codes.indexOf(code)]);
    b.setAttribute("aria-pressed", !muted.has(code));
    b.onclick = () => {
      if (!muted.delete(code) && group.length - muted.size > 1) muted.add(code);
      panels(sel);
    };
    $("keys").append(b);
  }
  const series = group.filter((c) => !muted.has(c)),
    val = (c, i) =>
      amt(bills[c].total, i) == null ? null : amt(bills[c].total, i) / 100;
  const values = series
    .flatMap((c) => range.map((i) => val(c, i)))
    .filter((x) => x != null);
  const low = Math.min(0, ...values),
    high = Math.max(0, ...values),
    span = high - low || 1;
  const width = Math.max(600, range.length * 100 + 100);
  const x = (j) =>
      range.length === 1 ? 307 : 90 + ((width - 140) * j) / (range.length - 1),
    y = (v) => 186 - ((v - low) * 160) / span;
  let svg =
    '<svg style="min-width:' +
    width +
    'px;max-height:none" viewBox="0 0 ' +
    width +
    ' 225" role="img" aria-label="Monthly charges by environment" font-size="12" fill="#516980">';
  for (let i = 0; i < 5; i++) {
    let v = low + (i * span) / 4,
      z = y(v);
    svg +=
      '<path stroke="#dce6ef" d="M80 ' +
      z +
      "H" +
      (width - 36) +
      '"/><text text-anchor="end" x="74" y="' +
      (z + 4) +
      '">$' +
      new Intl.NumberFormat("en", { notation: "compact" }).format(v) +
      "</text>";
  }
  range.forEach(
    (i, j) =>
      (svg +=
        '<text x="' +
        x(j) +
        '" y="210" text-anchor="middle">' +
        months[i] +
        "</text>"),
  );
  for (let c of series) {
    let color = palette[codes.indexOf(c)];
    range.forEach((i, j) => {
      const v = val(c, i);
      if (v == null) return;
      if (j && val(c, range[j - 1]) != null)
        svg +=
          '<line x1="' +
          x(j - 1) +
          '" y1="' +
          y(val(c, range[j - 1])) +
          '" x2="' +
          x(j) +
          '" y2="' +
          y(v) +
          '" stroke="' +
          color +
          '" stroke-width="3"/>';
      svg +=
        '<circle cx="' +
        x(j) +
        '" cy="' +
        y(v) +
        '" r="4" fill="' +
        color +
        '"/>';
    });
  }
  range.forEach(
    (i, j) =>
      (svg +=
        '<rect x="' +
        (x(j) - 32) +
        '" width="64" height="215" fill="transparent"><title>' +
        months[i] +
        "\n" +
        series.map((c) => c + "  " + money(amt(bills[c].total, i))).join("\n") +
        "</title></rect>"),
  );
  $("chart").innerHTML = svg + "</svg>";
  const available = (c, i) => amt(bills[c].total, i) != null;
  let found = sel.reduce(
    (v, i) => v + codes.filter((c) => available(c, i)).length,
    0,
  );
  $("coverage").textContent = found + " / " + sel.length * 6 + " covered";
  const missing = sel.length * 6 - found;
  $("uploadInfo").textContent = missing
    ? missing + " monthly bills missing. See the table below."
    : "All six environments received.";
  $("source").className = missing && env.value === "all" ? "" : "real";
  $("source").textContent =
    env.value === "all"
      ? missing
        ? "Incomplete billing data · Totals and comparisons include available bills only."
        : "All environments · Complete billing data"
      : env.value + " · costs_" + env.value + ".csv";
  $("matrix").innerHTML =
    "<table><thead><tr><th>Environment</th>" +
    sel.map((i) => "<th>" + months[i] + "</th>").join("") +
    "</tr></thead><tbody>" +
    codes
      .map(
        (c) =>
          '<tr class="' +
          (c === env.value ? "focus" : "") +
          '"><td>' +
          c +
          "</td>" +
          sel
            .map((i) =>
              available(c, i)
                ? "<td class=yes>✓</td>"
                : "<td class=no>Missing</td>",
            )
            .join("") +
          "</tr>",
      )
      .join("") +
    "</tbody></table>";
  if (canDelete) {
    const rows = $("matrix").querySelectorAll("tbody tr");
    codes.forEach((code, index) => {
      sel.forEach((i, column) => {
        const month = keys[i], bill = records[code][month];
        if (!bill) return;
        const button = actionButton("delete", { code, month, ...bill });
        rows[index].cells[column + 1].append(" ", button);
      });
    });
  }
}
function showNotes() {
  const c = $("noteEnv").value,
    i = +$("noteMonth").value;
  const r = bills[c].rows.find((a) => a.name === active);
  const hasCharge = amt(r, i) != null;
  $("costInfo").textContent = hasCharge
    ? "Charge · " + money(amt(r, i))
    : "No recorded charge for this service and month.";
  $("message").disabled = !hasCharge;
  $("history").replaceChildren();
  for (const a of entries
    .filter((a) => a.service === active && a.code === c && a.month === i)
    .reverse()) {
    let box = document.createElement("div"),
      meta = document.createElement("small");
    meta.textContent = a.author + " · " + a.date;
    box.append(meta, document.createTextNode(a.text));
    $("history").append(box);
  }
  if (!$("history").children.length)
    $("history").textContent = "No remarks yet.";
  $("message").value = "";
  $("saveNote").disabled = true;
  $("storage").textContent = "";
}
function openNotes(service, last) {
  active = service;
  $("serviceName").textContent = service.replace("($)", "");
  let e = $("noteEnv"),
    m = $("noteMonth");
  e.replaceChildren();
  m.replaceChildren();
  for (let c of env.value === "all" ? codes : [env.value])
    e.add(new Option(c, c));
  for (let i of ids.filter((i) => selected.has(i)).reverse())
    m.add(new Option(months[i], i));
  if (last) {
    e.value = last.code;
    m.value = last.month;
  } else
    for (const i of ids.filter((i) => selected.has(i)).reverse()) {
      const c = Array.from(e.options).find((opt) =>
        Object.hasOwn(records[opt.value][keys[i]]?.services || {}, service),
      );
      if (c) {
        e.value = c.value;
        m.value = i;
        break;
      }
    }
  showNotes();
  $("notes").showModal();
}
$("noteMonth").onchange = $("noteEnv").onchange = showNotes;
$("message").oninput = () => {
  $("saveNote").disabled = !$("message").value.trim();
};
$("saveNote").onclick = async () => {
  const month = +$("noteMonth").value;
  $("saveNote").disabled = true;
  try {
    const note = await request("remarks", {
      code: $("noteEnv").value,
      month: keys[month],
      service: active,
      text: $("message").value.trim(),
    });
    entries.push({
      ...note,
      month,
      date:
        new Date(note.date).toLocaleString("en-SG", {
          timeZone: "Asia/Singapore",
        }) + " SGT",
    });
    showNotes();
    render();
  } catch (e) {
    $("storage").textContent = e.message;
    $("saveNote").disabled = false;
  }
};
$("closeNote").onclick = () => $("notes").close();
async function request(path, body) {
  const response = await fetch("/api/hosting/" + path, {
    cache: "no-store",
    method: body ? "POST" : "GET",
    headers: {
      "X-Requested-With": "ServiceDesk",
      "Content-Type": "application/json",
    },
    body: body ? JSON.stringify(body) : undefined,
  });
  if (response.status === 401 || response.status === 403) {
    location.replace("/");
    throw Error("Access denied");
  }
  const result = await response.json();
  if (!response.ok)
    throw Error(
      typeof result.detail === "string"
        ? result.detail
        : "Check the CSV format and file size.",
    );
  return result;
}
const review = $("billingReview");

function compareAmounts(row, previous, incoming, delta) {
  row.insertCell().textContent = money(previous);
  row.insertCell().textContent = money(incoming);
  const diff = row.insertCell();
  diff.textContent = signed(delta);
  diff.className = tone(delta);
}

function showReview(replacements, newCount) {
  $("reviewList").replaceChildren();
  const canView = !!replacements[0].history;
  $("reviewSummary").textContent =
    "This batch will replace " +
    replacements.length +
    (replacements.length === 1
      ? " monthly bill and add "
      : " monthly bills and add ") +
    newCount +
    (newCount === 1 ? " new bill. " : " new bills. ") +
    "Nothing has been saved yet. " +
    (canView
      ? "Review the service changes before confirming."
      : "View charges permission is required to see previous amounts and service changes.");
  for (const item of replacements) {
    const group = document.createElement("section");
    const title = document.createElement("h3");
    title.textContent = item.code + "  ·  " + item.month;
    group.append(title);
    $("reviewList").append(group);
    if (!item.history) {
      group.append("New total " + money(item.total));
      continue;
    }
    const { previous, delta, services } = item.history;
    const table = document.createElement("table");
    const head = table.createTHead().insertRow();
    for (const label of ["Service", "Previous", "New", "Difference"]) {
      const th = document.createElement("th");
      th.textContent = label;
      head.append(th);
    }
    const body = table.createTBody();
    const totalRow = body.insertRow();
    totalRow.insertCell().textContent = "Monthly total";
    compareAmounts(totalRow, previous, item.total, delta);
    const wrap = document.createElement("div");
    wrap.className = "comparisonTable";
    wrap.append(table);
    group.append(wrap);
    if (!services.length) {
      group.append("Only the billed total changed.");
      continue;
    }
    const toggle = document.createElement("button");
    const details = table.createTBody();
    const expand = (open) => {
      details.hidden = !open;
      toggle.textContent =
        (open ? "Hide details" : "View details") + " (" + services.length + ")";
      toggle.setAttribute("aria-expanded", String(open));
      if (!open || details.rows.length) return;
      for (const line of services) {
        const row = details.insertRow();
        const type =
          line.previous == null
            ? "Added"
            : line.incoming == null
              ? "Removed"
              : "Changed";
        row.insertCell().textContent = line.service + " · " + type;
        compareAmounts(row, line.previous, line.incoming, line.delta);
      }
    };
    expand(replacements.length === 1 && services.length <= 6);
    toggle.onclick = () => expand(details.hidden);
    group.append(toggle);
  }
  review.showModal();
}

let pending;
function clearPreview() {
  $("feedback").textContent = "";
  pending = null;
  if (review.open) review.close();
  $("reviewList").replaceChildren();
  $("confirmUpload").hidden = true;
  $("changes").replaceChildren();
  $("uploadMessage").textContent = "";
}
$("files").onchange = clearPreview;
$("preview").onclick = async () => {
  clearPreview();
  $("preview").disabled = $("files").disabled = true;
  try {
    const list = Array.from($("files").files);
    if (!list.length || list.length > 6 || list.some((f) => f.size > 1000000))
      throw Error("Select 1–6 CSV files of up to 1 MB each.");
    const files = await Promise.all(
      list.map(async (f) => ({
        name: f.name,
        content: new TextDecoder("utf-8", {
          fatal: true,
          ignoreBOM: true,
        }).decode(await f.arrayBuffer()),
      })),
    );
    const { preview, token } = await request("upload", { files });
    const replacements = preview.filter((item) => item.state === "Replace");
    pending = { files, confirm: token, needsReview: replacements.length > 0 };
    const table = $("changes");
    const tr = table.createTHead().insertRow();
    for (const label of [
      "Environment",
      "Month",
      "Action",
      "CSV total",
      "Lines minus total",
    ]) {
      const th = document.createElement("th");
      th.textContent = label;
      tr.append(th);
    }
    const tbody = table.createTBody();
    let warnings = 0;
    for (const item of preview) {
      const row = tbody.insertRow();
      for (const value of [
        item.code,
        item.month,
        item.state,
        money(item.total),
        money(item.difference),
      ])
        row.insertCell().textContent = value;
      row.dataset.action = item.state;
      // The API returns integer cents. Reconciliation is independent of revision state.
      if (Math.abs(item.difference) > 100) {
        warnings++;
        row.classList.add("warning");
        row.lastElementChild.prepend("Warning · ");
      }
    }
    const changed = preview.some((r) => ["New", "Replace"].includes(r.state));
    $("uploadMessage").textContent = changed
      ? "Review the selected bills before confirming. Only Replace rows update existing months."
      : "No new or changed bills to import.";
    if (preview.some((r) => r.state === "Skipped (deleted)"))
      $("uploadMessage").textContent += " Deleted bills are skipped. Restore them first to allow updates.";
    if (warnings) {
      $("uploadMessage").textContent +=
        " Red rows have a difference greater than $1.00 between the service sum and the CSV total.";
    }
    $("confirmUpload").hidden = !changed;
    $("confirmUpload").textContent = pending.needsReview
      ? "Review changes"
      : "Confirm upload";
    if (pending.needsReview)
      showReview(
        replacements,
        preview.filter((item) => item.state === "New").length,
      );
  } catch (e) {
    $("uploadMessage").textContent = e.message;
  } finally {
    $("preview").disabled = $("files").disabled = false;
  }
};
$("cancelReview").onclick = () => review.close();
$("confirmUpload").onclick = () => {
  if (pending?.needsReview) review.showModal();
  else submitUpload(false);
};
$("confirmReview").onclick = () => {
  review.close();
  submitUpload(true);
};
async function submitUpload(confirmed) {
  if (
    !pending ||
    pending.needsReview !== confirmed ||
    $("confirmUpload").disabled
  )
    return;
  $("confirmUpload").disabled =
    $("preview").disabled =
    $("files").disabled =
      true;
  try {
    const { saved } = await request("upload", {
      files: pending.files,
      confirm: pending.confirm,
      confirm_replacements: confirmed,
    });
    clearPreview();
    location.replace(location.pathname + "?saved=" + saved);
  } catch (e) {
    clearPreview();
    $("uploadMessage").textContent = e.message;
    $("confirmUpload").disabled =
      $("preview").disabled =
      $("files").disabled =
        false;
  }
}
let canDelete = false;
const actionDialog = $("billAction");
$("actionCancel").onclick = () => actionDialog.close();

function actionButton(action, bill) {
  const button = document.createElement("button");
  const label = action === "delete" ? "Delete" : "Restore";
  const title = bill.code + " · " + bill.month + " · " + money(bill.total);
  button.textContent = label;
  button.title = label + " " + title;
  button.className = action;
  button.onclick = () => {
    $("actionTitle").textContent = label + " monthly bill?";
    $("actionBill").textContent = title;
    $("actionEffect").textContent = action === "delete"
      ? "This bill will leave the dashboard. Future uploads will skip it until restored. Other months and environments are unaffected."
      : "The saved amounts and remarks will return to the dashboard.";
    $("actionReason").value = $("actionError").textContent = "";
    $("actionConfirm").textContent = "Confirm " + label;
    $("actionConfirm").className = action;
    $("actionForm").onsubmit = async (event) => {
      event.preventDefault();
      const reason = $("actionReason").value.trim();
      if (!reason) {
        $("actionError").textContent = "Enter a reason.";
        return;
      }
      const { code, month, revision } = bill;
      $("actionConfirm").disabled = $("actionCancel").disabled = true;
      actionDialog.oncancel = (e) => e.preventDefault();
      try {
        await request("bills/" + action, { code, month, revision, reason, confirm: true });
        actionDialog.close();
        clearPreview();
        const current = env.value, chosen = [...selected].map((i) => keys[i]);
        prepare(await request("data"));
        selected = new Set(chosen.map((key) => keys.indexOf(key)));
        switchTo(current);
        $("feedback").textContent = title + " " + action + "d.";
        if ($("auditPanel").open) loadAudit();
      } catch (error) {
        if (actionDialog.open) $("actionError").textContent = error.message;
        else location.reload();
      } finally {
        actionDialog.oncancel = null;
        $("actionConfirm").disabled = $("actionCancel").disabled = false;
      }
    };
    actionDialog.showModal();
  };
  return button;
}

function showDeleted(items) {
  $("management").hidden = false;
  $("deletedCount").textContent = items.length;
  $("deletedList").replaceChildren();
  for (const item of items) {
    const row = document.createElement("p");
    row.textContent = item.code + " · " + item.month + " · " + money(item.total) + " ";
    row.append(actionButton("restore", item));
    $("deletedList").append(row);
  }
}

async function loadAudit() {
  const list = $("auditList");
  list.textContent = "Loading…";
  try {
    const actions = await request("audit");
    list.textContent = actions.length ? "" : "No deletions or restorations.";
    for (const item of actions) {
      const row = document.createElement("p");
      const when = new Date(item.date).toLocaleString("en-SG", { timeZone: "Asia/Singapore" });
      row.textContent = [when + " SGT", item.name + " (#" + item.actor + ")",
        item.action, item.code, item.month, item.reason].join(" · ");
      list.append(row);
    }
  } catch (error) {
    list.textContent = error.message;
  }
}
$("auditPanel").ontoggle = () => {
  if ($("auditPanel").open) loadAudit();
};

async function init() {
  const response = await fetch("/api/me", { cache: "no-store" });
  if (!response.ok) {
    location.replace("/");
    return;
  }
  const user = await response.json();
  $("author").textContent = "Author · " + user.name;
  $("importer").hidden = !user.hosting.upload;
  $("importer").querySelector("details").open = !user.hosting.view;
  const saved = Number(new URLSearchParams(location.search).get("saved"));
  if (saved) {
    $("feedback").textContent = saved + " monthly bills saved.";
    history.replaceState(null, "", location.pathname);
  }
  canDelete = user.hosting.delete;
  if (user.hosting.view) {
    prepare(await request("data"));
    $("reader").hidden = false;
    switchTo("");
  }
}
window.addEventListener("pageshow", (e) => {
  if (e.persisted) location.reload();
});
init().catch((e) => ($("feedback").textContent = e.message));
