// UI for the LNG arbitrage globe. The economics live in model.js; this file
// turns the controls into model inputs, runs the model for the scenario and
// for the all-open baseline, and draws the results.
(function () {
  "use strict";

  var REGION_SHORT = { nw_europe: "NWE", japan_korea: "JK", china: "CN", india: "IN" };
  // Arc colour: netback minus best other destination, USD/MMBtu, on a
  // square-root scale so margins of a few tens of cents still show.
  var VS_RANGE = 1.0;
  var RGB = { neg: [64, 120, 196], mid: [112, 118, 126], pos: [236, 152, 52] };

  var D = {};
  var S = {};
  var months = [];
  var globe = null;
  var byId = {};

  function $(id) { return document.getElementById(id); }

  function esc(s) {
    return String(s).replace(/[&<>"]/g, function (c) {
      return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c];
    });
  }

  function fixed(x, d) {
    if (x === null || x === undefined) return "";
    var s = x.toFixed(d);
    return /^-0\.?0*$/.test(s) ? s.slice(1) : s;
  }

  function signed(x, d) {
    var s = fixed(x, d);
    return s && x > 0 && Number(s) !== 0 ? "+" + s : s;
  }

  function money(x) { return "$" + Math.round(x).toLocaleString("en-US"); }

  function shortName(t) { return t.name.split(" (")[0].replace(/ LNG$/, ""); }

  function colorFor(v) {
    var t = Math.max(-1, Math.min(1, v / VS_RANGE));
    var a = RGB.mid, b = t < 0 ? RGB.neg : RGB.pos, k = Math.sqrt(Math.abs(t));
    var c = a.map(function (x, i) { return Math.round(x + (b[i] - x) * k); });
    return "rgb(" + c.join(",") + ")";
  }

  function widthFor(capacity) { return 0.6 + 2.4 * Math.sqrt(capacity / 80); }

  // ------------------------------------------------------------------ data

  function load() {
    var names = ["model", "geometry", "network", "scenarios", "meta", "land"];
    return Promise.all(names.map(function (n) {
      var file = n === "land" ? "data/land.geojson" : "data/" + n + ".json";
      return fetch(file).then(function (r) {
        if (!r.ok) throw new Error(file + ": HTTP " + r.status);
        return r.json();
      });
    })).then(function (parts) {
      names.forEach(function (n, i) { D[n] = parts[i]; });
      // optional live AIS layer, only present after a --with-ais build
      if (!D.meta.ais) return;
      return fetch("data/ais.json").then(function (r) { return r.ok ? r.json() : null; })
        .catch(function () { return null; })
        .then(function (ais) { D.ais = ais; });
    });
  }

  function openControls() {
    var out = {};
    Object.keys(D.model.controls).sort().forEach(function (c) {
      out[c] = { status: "open", delay_days: 0.0, transit_probability: 1.0 };
    });
    return out;
  }

  function copyControls(src) { return JSON.parse(JSON.stringify(src)); }

  function currentMonth() { return months[S.monthIdx]; }

  function inputs(controls) {
    var month = currentMonth();
    var mp = D.model.prices[month];
    var prices = S.priceMode === "manual"
      ? { asia: S.manual.asia, europe: S.manual.europe, henry_hub: mp.henry_hub }
      : mp;
    var logged = D.model.freight[month] || {};
    var charter = { atlantic: S.charter, pacific: S.charter };
    if (S.useLogged) {
      if (logged.atlantic) charter.atlantic = logged.atlantic;
      if (logged.pacific) charter.pacific = logged.pacific;
    }
    var params = Object.assign({}, D.model.params, { boiloff_per_day: S.boiloffPct / 100 });
    return {
      params: params, terminals: D.model.terminals, routes: D.model.routes, pairs: D.model.pairs,
      prices: prices, charter: charter, controls: controls
    };
  }

  // -------------------------------------------------------------- controls

  function buildControls() {
    months = Object.keys(D.model.prices).sort();
    D.model.terminals.forEach(function (t) { byId[t.id] = t; });
    S = {
      monthIdx: months.length - 1,
      priceMode: "proxy",
      manual: { asia: null, europe: null },
      controls: openControls(),
      preset: "baseline",
      charter: D.model.charter_default,
      useLogged: true,
      boiloffPct: D.model.params.boiloff_per_day * 100,
      bestOnly: false
    };

    var month = $("month");
    month.max = months.length - 1;
    month.value = S.monthIdx;
    month.addEventListener("input", function () { S.monthIdx = Number(month.value); update(); });

    document.querySelectorAll('input[name="price-mode"]').forEach(function (el) {
      el.addEventListener("change", function () {
        S.priceMode = el.value;
        if (S.priceMode === "manual" && S.manual.asia === null) {
          var p = D.model.prices[currentMonth()];
          S.manual = { asia: p.asia, europe: p.europe };
          $("manual-asia").value = p.asia.toFixed(2);
          $("manual-europe").value = p.europe.toFixed(2);
        }
        $("manual-inputs").hidden = S.priceMode !== "manual";
        update();
      });
    });
    ["asia", "europe"].forEach(function (k) {
      $("manual-" + k).addEventListener("input", function (e) {
        var v = parseFloat(e.target.value);
        if (!isNaN(v) && v >= 0) { S.manual[k] = v; update(); }
      });
    });

    var preset = $("preset");
    D.model.scenario_order.forEach(function (sid) {
      var opt = document.createElement("option");
      opt.value = sid;
      opt.textContent = D.model.scenarios[sid].label + (D.model.scenarios[sid].replay ? " (replay)" : "");
      preset.appendChild(opt);
    });
    var custom = document.createElement("option");
    custom.value = "custom";
    custom.textContent = "Custom";
    custom.hidden = true;
    preset.appendChild(custom);
    preset.addEventListener("change", function () {
      applyPreset(preset.value);
      history.replaceState(null, "", preset.value === "baseline" ? location.pathname : "#" + preset.value);
    });

    var list = $("controls-list");
    Object.keys(D.model.controls).sort().forEach(function (c) {
      var row = document.createElement("div");
      row.className = "ctl";
      row.innerHTML =
        '<label for="ctl-' + c + '" id="ctl-label-' + c + '">' + esc(D.model.controls[c].label) + "</label>" +
        '<select id="ctl-' + c + '"><option value="open">open</option><option value="restricted">restricted</option><option value="closed">closed</option></select>' +
        '<span class="params" id="ctl-params-' + c + '" hidden>' +
        '+<input type="number" id="ctl-delay-' + c + '" min="0" max="30" step="1"> d/transit, ' +
        '<input type="number" id="ctl-prob-' + c + '" min="0" max="100" step="5">% get through</span>';
      list.appendChild(row);
      $("ctl-" + c).addEventListener("change", function (e) {
        var status = e.target.value;
        var d = D.model.restricted_defaults[c];
        S.controls[c] = status === "restricted"
          ? { status: status, delay_days: d.delay_days, transit_probability: d.transit_probability }
          : { status: status, delay_days: 0.0, transit_probability: status === "closed" ? 0.0 : 1.0 };
        markCustom();
        syncControls();
        update();
      });
      $("ctl-delay-" + c).addEventListener("input", function (e) {
        var v = parseFloat(e.target.value);
        if (!isNaN(v) && v >= 0) { S.controls[c].delay_days = v; markCustom(); update(); }
      });
      $("ctl-prob-" + c).addEventListener("input", function (e) {
        var v = parseFloat(e.target.value);
        if (!isNaN(v) && v >= 0 && v <= 100) { S.controls[c].transit_probability = v / 100; markCustom(); update(); }
      });
    });

    var charter = $("charter");
    charter.value = S.charter;
    charter.addEventListener("input", function () { S.charter = Number(charter.value); update(); });
    $("use-logged").addEventListener("change", function (e) { S.useLogged = e.target.checked; update(); });

    var boiloff = $("boiloff");
    boiloff.value = S.boiloffPct;
    boiloff.addEventListener("input", function () { S.boiloffPct = Number(boiloff.value); update(); });

    $("best-only").addEventListener("change", function (e) { S.bestOnly = e.target.checked; update(); });
  }

  function markCustom() {
    S.preset = "custom";
    $("preset").value = "custom";
    $("preset-note").hidden = true;
  }

  function applyPreset(sid) {
    if (sid === "custom") return;
    var p = D.model.scenarios[sid];
    S.preset = sid;
    S.controls = copyControls(p.controls);
    if (p.month && months.indexOf(p.month) >= 0) {
      S.monthIdx = months.indexOf(p.month);
      $("month").value = S.monthIdx;
    }
    var note = [];
    if (p.start_month) note.push("Window " + p.start_month + " to " + (p.end_month || "open") + ".");
    if (p.note) note.push(p.note);
    if (p.source) note.push("Source: " + p.source);
    $("preset-note").textContent = note.join(" ");
    $("preset-note").hidden = note.length === 0;
    syncControls();
    update();
  }

  function applyHash() {
    var linked = decodeURIComponent(location.hash.slice(1));
    if (!linked || !D.model.scenarios[linked]) return false;
    $("preset").value = linked;
    applyPreset(linked);
    return true;
  }

  function syncControls() {
    Object.keys(S.controls).forEach(function (c) {
      var st = S.controls[c];
      $("ctl-" + c).value = st.status;
      $("ctl-label-" + c).className = st.status === "open" ? "" : "status-" + st.status;
      $("ctl-params-" + c).hidden = st.status !== "restricted";
      if (st.status === "restricted") {
        $("ctl-delay-" + c).value = st.delay_days;
        $("ctl-prob-" + c).value = Math.round(st.transit_probability * 100);
      }
    });
  }

  // ----------------------------------------------------------------- globe

  function initGlobe() {
    if (typeof Globe !== "function") {
      $("error").textContent = "globe.gl did not load from the CDN, so the globe is not shown. The tables still work.";
      $("error").hidden = false;
      return;
    }
    var el = $("globe");
    globe = Globe({ rendererConfig: { antialias: true, preserveDrawingBuffer: true } })(el)
      .width(el.clientWidth)
      .height(el.clientHeight)
      .backgroundColor("#0e1116")
      .showAtmosphere(false)
      .polygonsData(D.land.features)
      .polygonCapColor(function () { return "#232a33"; })
      .polygonSideColor(function () { return "rgba(0,0,0,0)"; })
      .polygonStrokeColor(function () { return "#3a4350"; })
      .polygonAltitude(0.004)
      .polygonCapCurvatureResolution(1.5)
      .pathPoints("pts")
      .pathPointLat(function (p) { return p[1]; })
      .pathPointLng(function (p) { return p[0]; })
      .pathPointAlt(0.006)
      .pathColor("color")
      .pathStroke("width")
      .pathLabel("label")
      .pathTransitionDuration(0)
      .pointLat("lat")
      .pointLng("lon")
      .pointAltitude(0.008)
      .pointRadius(function (t) { return 0.25 + Math.sqrt(t.capacity_mtpa) / 12; })
      .pointColor("color")
      .pointLabel("label")
      .labelLat(function (c) { return c.marker[1]; })
      .labelLng(function (c) { return c.marker[0]; })
      .labelText("label")
      .labelColor("color")
      .labelSize(0.9)
      .labelDotRadius(0.35)
      .labelAltitude(0.009)
      .labelResolution(2)
      .pointOfView({ lat: 22, lng: 45, altitude: 2.3 });
    globe.globeMaterial().color.set("#10151b");
    window.addEventListener("resize", function () {
      globe.width(el.clientWidth).height(el.clientHeight);
    });
  }

  function drawGlobe(scn) {
    if (!globe) return;
    var paths = [];
    D.model.terminals.forEach(function (o) {
      if (o.type !== "export") return;
      var s = scn.origins[o.id];
      if (s.stranded) return;
      Object.keys(s.regions).sort().forEach(function (reg) {
        if (S.bestOnly && reg !== s.best.region) return;
        var r = s.regions[reg];
        var dest = byId[r.dest];
        var extra = "";
        if (r.fallback) {
          extra = "<br>gets through with p = " + fixed(r.transit_probability, 2) +
            ", otherwise via " + esc(D.model.routes[r.fallback].via) + " (expected values)";
        }
        if (r.supply_factor < 1) extra += "<br>supply reaching market: " + Math.round(r.supply_factor * 100) + "%";
        paths.push({
          pts: D.geometry[r.route],
          color: colorFor(r.vs_alternative),
          width: widthFor(o.capacity_mtpa),
          label: "<b>" + esc(shortName(o)) + " to " + esc(D.model.params.regions[reg].label) + "</b> (" + esc(shortName(dest)) + ")" +
            "<br>via " + esc(r.via) + ", " + fixed(r.laden_days, 1) + " laden days" +
            "<br>netback " + fixed(r.netback, 2) + ", vs best other destination " + signed(r.vs_alternative, 2) + extra
        });
      });
    });
    var points = D.model.terminals.map(function (t) {
      var stranded = t.type === "export" && scn.origins[t.id].stranded;
      return Object.assign({}, t, {
        color: stranded ? "#d9534f" : (t.type === "export" ? "#e8ebee" : "#8a949f"),
        label: "<b>" + esc(t.name) + "</b><br>" + esc(t.type) + ", about " + fixed(t.capacity_mtpa, 1) + " mtpa" +
          (stranded ? "<br>stranded: no open route" : "")
      });
    });
    if (D.ais) {
      D.ais.ships.forEach(function (v) {
        points.push({
          lat: v.lat, lon: v.lon, capacity_mtpa: 0.2, color: "#5fb3b3",
          label: esc(v.name || "MMSI " + v.mmsi) + "<br>" + v.length_m + " m, AIS type " + v.type + "<br>" + esc(v.time_utc || "")
        });
      });
    }
    var closedCp = {}, restrictedCp = {};
    Object.keys(S.controls).forEach(function (c) {
      D.model.controls[c].chokepoints.forEach(function (cp) {
        if (S.controls[c].status === "closed") closedCp[cp] = true;
        if (S.controls[c].status === "restricted") restrictedCp[cp] = true;
      });
    });
    var labels = Object.keys(D.model.chokepoints).map(function (cp) {
      var c = D.model.chokepoints[cp];
      return {
        marker: c.marker, label: c.label,
        color: closedCp[cp] ? "#d9534f" : (restrictedCp[cp] ? "#d9a441" : "rgba(200,206,214,0.6)")
      };
    });
    globe.pathsData(paths).pointsData(points).labelsData(labels);
  }

  // ---------------------------------------------------------------- tables

  function drawPriceLine() {
    var month = currentMonth();
    var p = D.model.prices[month];
    var parts = [];
    if (S.priceMode === "manual") {
      parts.push("Manual Asia " + fixed(S.manual.asia, 2), "Europe " + fixed(S.manual.europe, 2));
      parts.push("(proxies this month: " + fixed(p.asia, 2) + ", " + fixed(p.europe, 2) + ")");
    } else {
      parts.push("Asia proxy " + fixed(p.asia, 2), "Europe proxy " + fixed(p.europe, 2),
        "spread " + signed(p.asia - p.europe, 2));
    }
    if (p.henry_hub !== null) parts.push("Henry Hub " + fixed(p.henry_hub, 2));
    if (D.model.jogmec[month] !== undefined) parts.push("JOGMEC spot " + fixed(D.model.jogmec[month], 2));
    $("price-line").textContent = parts.join(" | ") + " USD/MMBtu";
    $("month-out").textContent = month;
    $("charter-out").textContent = money(S.charter) + "/d";
    $("boiloff-out").textContent = S.boiloffPct.toFixed(2) + " %/d";
    var logged = D.model.freight[month];
    $("logged-wrap").hidden = !logged;
    if (logged) {
      $("logged-text").textContent = "Use logged rates for " + month + ": Atlantic " +
        (logged.atlantic ? money(logged.atlantic) : "n/a") + ", Pacific " + (logged.pacific ? money(logged.pacific) : "n/a");
    }
  }

  function cell(text, title, cls) {
    var td = document.createElement("td");
    td.textContent = text;
    if (title) td.title = title;
    if (cls) td.className = cls;
    return td;
  }

  function drawTable(scn, base, cmp) {
    var body = document.querySelector("#origins tbody");
    body.innerHTML = "";
    D.model.terminals.forEach(function (o) {
      if (o.type !== "export") return;
      var s = scn.origins[o.id], b = base.origins[o.id], c = cmp.origins[o.id];
      var tr = document.createElement("tr");
      tr.appendChild(cell(shortName(o), o.name));
      tr.addEventListener("click", function () {
        if (globe) globe.pointOfView({ lat: o.lat, lng: o.lon, altitude: 1.9 }, 700);
      });
      if (s.stranded) {
        var td = cell("Supply knocked out: " + fixed(s.knocked_out_mtpa, 1) + " mtpa, no open route", "", "stranded");
        td.colSpan = 8;
        tr.appendChild(td);
        body.appendChild(tr);
        return;
      }
      var best = s.best;
      var goes = (REGION_SHORT[best.region] || best.region) + " " + best.via + (best.fallback ? "*" : "");
      var goesTitle = D.model.params.regions[best.region].label + " (" + byId[best.dest].name + ")";
      if (best.fallback) goesTitle += ". * expected route: gets through with p = " + fixed(best.transit_probability, 2) +
        ", otherwise " + D.model.routes[best.fallback].via;
      if (s.supply_factor < 1) {
        goes += " " + Math.round(s.supply_factor * 100) + "%";
        goesTitle += ". Only " + Math.round(s.supply_factor * 100) + "% of supply gets out";
      }
      tr.appendChild(cell(goes, goesTitle));
      tr.appendChild(cell(s.best_asia ? fixed(s.best_asia.netback, 2) : "", s.best_asia ? byId[s.best_asia.dest].name + " via " + s.best_asia.via : ""));
      tr.appendChild(cell(s.best_europe ? fixed(s.best_europe.netback, 2) : "", s.best_europe ? byId[s.best_europe.dest].name + " via " + s.best_europe.via : ""));
      tr.appendChild(cell(signed(s.arb, 2) + (c.flipped ? " flip" : ""), c.flipped ? "Sign flipped against all open (" + signed(c.arb_base, 2) + ")" : "", c.flipped ? "flip" : ""));
      tr.appendChild(cell(signed(s.breakeven_spread, 2)));
      tr.appendChild(cell(s.us_arb === null ? "" : signed(s.us_arb, 2), s.fob_cost === null ? "" : "FOB cost " + fixed(s.fob_cost, 2)));
      var d = b.best ? cmp.pairs[o.id + "|" + b.best.dest] : null;
      if (d && !d.stranded) {
        var t = "to " + byId[b.best.dest].name + ": " + d.via_base + (d.via !== d.via_base ? " to " + d.via : "");
        tr.appendChild(cell(signed(d.d_laden_days, 1), t));
        tr.appendChild(cell(signed(d.d_shipping_cost, 2), t));
      } else {
        tr.appendChild(cell(""));
        tr.appendChild(cell(""));
      }
      body.appendChild(tr);
    });
  }

  function drawSummary(cmp) {
    var t = cmp.totals;
    var names = t.arb_flips.map(function (id) { return shortName(byId[id]); });
    var text = "Tonne-mile index " + fixed(t.tonne_mile_index, 1) + " (all open = 100). " +
      "Supply knocked out " + fixed(t.knocked_out_mtpa, 1) + " mtpa. " +
      "Arb sign flips this month: " + (names.length ? names.join(", ") : "none") + ".";
    var replay = (D.scenarios.replays || {})[S.preset];
    if (replay) {
      var rflips = Object.keys(replay.arb_flip_months).sort().map(function (id) {
        return shortName(byId[id]) + " " + replay.arb_flip_months[id].length;
      });
      text += " Replay window " + replay.start_month + " to " + replay.end_month + " (" +
        replay.months_with_prices + " months, each with its own prices, default charter and boil-off): mean tonne-mile index " +
        fixed(replay.mean_tonne_mile_index, 1) + "; arb flips: " + (rflips.length ? rflips.join(", ") + " months" : "none") + ".";
    }
    var report = D.scenarios.scenarios[S.preset];
    if (report && S.preset !== "baseline") {
      var hist = report.arb_flip_months;
      var parts = Object.keys(hist).sort().map(function (id) {
        return shortName(byId[id]) + " " + hist[id].length;
      });
      text += " Over all " + months.length + " months, at default charter and boil-off, this scenario flips: " +
        (parts.length ? parts.join(", ") + " months" : "nothing") + ".";
    }
    $("summary").textContent = text;
  }

  function drawCentrality() {
    var closed = Object.keys(S.controls).filter(function (c) { return S.controls[c].status === "closed"; }).sort();
    var base = D.network.by_closed[""], scn = D.network.by_closed[closed.join("+")];
    var body = document.querySelector("#centrality tbody");
    body.innerHTML = "";
    Object.keys(base.weighted).sort(function (a, b) { return base.weighted[b] - base.weighted[a]; }).forEach(function (cp) {
      var tr = document.createElement("tr");
      tr.appendChild(cell(D.network.chokepoints[cp]));
      tr.appendChild(cell(fixed(base.weighted[cp] * 100, 1) + "%"));
      tr.appendChild(cell(fixed(scn.weighted[cp] * 100, 1) + "%"));
      body.appendChild(tr);
    });
    if (scn.disconnected_flow_share > 0) {
      var tr = document.createElement("tr");
      tr.appendChild(cell("No open route"));
      tr.appendChild(cell("0.0%"));
      tr.appendChild(cell(fixed(scn.disconnected_flow_share * 100, 1) + "%", "", "stranded"));
      body.appendChild(tr);
    }
  }

  function drawMeta() {
    var list = $("sources");
    Object.keys(D.meta.sources).sort().forEach(function (k) {
      var s = D.meta.sources[k];
      var li = document.createElement("li");
      var status = s.status === "live"
        ? "Live download" + (s.retrieved ? ", retrieved " + s.retrieved : "")
        : "Committed snapshot (download unavailable at build time)";
      if (s.last_observation) status += ", last observation " + s.last_observation;
      li.innerHTML = esc(s.description) + ". " + esc(s.publisher) + ". " + esc(s.licence) + ". " +
        '<span class="muted">' + esc(status) + ".</span>";
      list.appendChild(li);
    });
    if (D.ais) {
      var li = document.createElement("li");
      li.textContent = "Live AIS layer (teal dots): " + D.ais.ships.length + " tankers near chokepoints, " +
        D.ais.filter + ", collected over " + D.ais.minutes + " minutes to " + D.ais.collected_at +
        " from aisstream.io. AIS types do not separate LNG carriers from other tankers.";
      list.appendChild(li);
    }
    var body = document.querySelector("#assumptions tbody");
    D.meta.assumptions.forEach(function (a) {
      var tr = document.createElement("tr");
      var v = typeof a.value === "object" ? JSON.stringify(a.value) : String(a.value);
      tr.appendChild(cell(a.name));
      tr.appendChild(cell(v + " " + a.unit));
      tr.appendChild(cell(a.source, "", a.todo ? "todo" : ""));
      body.appendChild(tr);
    });
  }

  function update() {
    drawPriceLine();
    var scn = LNGModel.evaluate(inputs(S.controls));
    var base = LNGModel.evaluate(inputs(openControls()));
    var cmp = LNGModel.compare(base, scn);
    drawGlobe(scn);
    drawTable(scn, base, cmp);
    drawSummary(cmp);
    drawCentrality();
  }

  load().then(function () {
    buildControls();
    syncControls();
    drawMeta();
    initGlobe();
    if (!applyHash()) update();
    window.addEventListener("hashchange", applyHash);
  }).catch(function (err) {
    $("error").textContent = "Could not load site data (" + err.message + "). Build it with `make all` and serve the site folder over HTTP with `make serve`.";
    $("error").hidden = false;
  });
})();
