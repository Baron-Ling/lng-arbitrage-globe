// Netback model. Port of lngglobe/model.py and the compare() step of
// lngglobe/scenarios.py, kept in the same order of operations so the parity
// test (tests/test_parity.py) can hold both to 1e-6. See model.py for the
// equations. All $/MMBtu figures are per MMBtu loaded (FOB basis).
(function (root) {
  "use strict";

  var HOURS_PER_DAY = 24.0;
  var BLENDED = ["nm", "laden_days", "round_trip_days", "delivered_ratio", "canal_usd",
    "voyage_usd", "shipping_cost", "regas_cost", "netback"];
  var PAIR_FIELDS = ["laden_days", "round_trip_days", "shipping_cost", "netback"];

  function sortedKeys(obj) { return Object.keys(obj).sort(); }

  function assign(target) {
    for (var i = 1; i < arguments.length; i++) {
      var src = arguments[i];
      for (var k in src) if (Object.prototype.hasOwnProperty.call(src, k)) target[k] = src[k];
    }
    return target;
  }

  function candidates(pairBlocked, closed) {
    var ids = {};
    Object.keys(pairBlocked).forEach(function (key) {
      var rid = pairBlocked[key];
      var blocked = key ? key.split("+") : [];
      var ok = closed.every(function (c) { return blocked.indexOf(c) >= 0; });
      if (ok && rid !== null) ids[rid] = true;
    });
    return Object.keys(ids).sort();
  }

  function voyage(route, params, controls) {
    var delay = 0.0;
    route.controls.forEach(function (c) {
      if (controls[c].status === "restricted") delay += controls[c].delay_days;
    });
    var laden = route.nm / (params.speed_laden_knots * HOURS_PER_DAY) + delay;
    var ballast = route.nm / (params.speed_ballast_knots * HOURS_PER_DAY) + delay;
    return [laden, laden + ballast + params.port_days];
  }

  function routeCost(route, price, regas, charterRate, params, controls) {
    var v = voyage(route, params, controls);
    var ladenDays = v[0], roundTripDays = v[1];
    var ratio = 1.0 - params.boiloff_per_day * ladenDays;
    var canal = 0.0;
    sortedKeys(params.canal_fees).forEach(function (canalId) {
      if (route.chokepoints.indexOf(canalId) >= 0) {
        var fee = params.canal_fees[canalId];
        canal += fee.laden + fee.ballast;
      }
    });
    var voyageUsd = charterRate * roundTripDays + canal + params.port_costs_usd;
    var shipping = voyageUsd / params.loaded_mmbtu + price * (1.0 - ratio);
    var regasCost = regas * ratio;
    return {
      nm: route.nm,
      laden_days: ladenDays,
      round_trip_days: roundTripDays,
      delivered_ratio: ratio,
      canal_usd: canal,
      voyage_usd: voyageUsd,
      shipping_cost: shipping,
      regas_cost: regasCost,
      netback: price - shipping - regasCost
    };
  }

  function blend(primary, fallback, p) {
    var out = {};
    BLENDED.forEach(function (k) { out[k] = p * primary[k] + (1.0 - p) * fallback[k]; });
    return out;
  }

  function destinationPrice(region, prices) {
    return prices[region.price_index] + region.basis;
  }

  function evaluatePair(pairBlocked, origin, dest, inp) {
    var params = inp.params, controls = inp.controls, routes = inp.routes;
    var closed = sortedKeys(controls).filter(function (c) { return controls[c].status === "closed"; });
    var restricted = {};
    Object.keys(controls).forEach(function (c) { if (controls[c].status === "restricted") restricted[c] = true; });
    var cands = candidates(pairBlocked, closed);
    if (cands.length === 0) return { stranded: true, supply_factor: 0.0 };
    var region = params.regions[dest.region];
    var price = destinationPrice(region, inp.prices);
    var rate = inp.charter[origin.basin];
    var base = {};
    cands.forEach(function (rid) {
      base[rid] = routeCost(routes[rid], price, region.regas, rate, params, controls);
    });

    var fallback = null;
    cands.forEach(function (rid) {
      var sure = !routes[rid].controls.some(function (c) { return restricted[c]; });
      if (sure && (fallback === null || base[rid].netback > base[fallback].netback)) fallback = rid;
    });

    var best = null;
    cands.forEach(function (rid) {
      var p = 1.0;
      routes[rid].controls.forEach(function (c) {
        if (restricted[c]) p *= controls[c].transit_probability;
      });
      var opt;
      if (p >= 1.0) opt = assign({}, base[rid], { supply_factor: 1.0, fallback: null });
      else if (fallback !== null) opt = assign(blend(base[rid], base[fallback], p), { supply_factor: 1.0, fallback: fallback });
      else opt = assign({}, base[rid], { supply_factor: p, fallback: null });
      assign(opt, { route: rid, via: routes[rid].via, transit_probability: p, stranded: false });
      if (best === null || opt.netback > best.netback) best = opt;
    });
    best.price = price;
    return best;
  }

  function evaluate(inp) {
    var params = inp.params, prices = inp.prices;
    var exports = inp.terminals.filter(function (t) { return t.type === "export"; });
    var imports = inp.terminals.filter(function (t) { return t.type === "import"; });
    var importCap = 0;
    imports.forEach(function (d) { importCap += d.capacity_mtpa; });

    var pairs = {}, origins = {};
    var tonneMiles = 0.0, knockedOut = 0.0;
    exports.forEach(function (o) {
      var byRegion = {};
      imports.forEach(function (d) {
        var key = o.id + "|" + d.id;
        var res = evaluatePair(inp.pairs[key], o, d, inp);
        pairs[key] = res;
        if (res.stranded) return;
        tonneMiles += o.capacity_mtpa * d.capacity_mtpa / importCap * res.nm * res.supply_factor;
        var cur = byRegion[d.region];
        if (cur === undefined || res.netback > cur.netback) byRegion[d.region] = assign({}, res, { dest: d.id });
      });
      var regionIds = sortedKeys(byRegion);
      var summary = { id: o.id, stranded: regionIds.length === 0, regions: {} };
      var bestByIndex = {};
      regionIds.forEach(function (reg) {
        var r = byRegion[reg];
        var idx = params.regions[reg].price_index;
        if (!(idx in bestByIndex) || r.netback > bestByIndex[idx].netback) bestByIndex[idx] = assign({}, r, { region: reg });
      });
      regionIds.forEach(function (reg) {
        var others = regionIds.filter(function (x) { return x !== reg; }).map(function (x) { return byRegion[x].netback; });
        var vs = others.length ? byRegion[reg].netback - Math.max.apply(null, others) : 0.0;
        summary.regions[reg] = assign({}, byRegion[reg], { vs_alternative: vs });
      });
      var best = null;
      regionIds.forEach(function (reg) {
        if (best === null || byRegion[reg].netback > best.netback) best = assign({}, byRegion[reg], { region: reg });
      });
      summary.best = best;
      var supply = best ? best.supply_factor : 0.0;
      summary.supply_factor = supply;
      summary.knocked_out_mtpa = o.capacity_mtpa * (1.0 - supply);
      knockedOut += summary.knocked_out_mtpa;

      var asia = bestByIndex.asia || null, europe = bestByIndex.europe || null;
      summary.best_asia = asia;
      summary.best_europe = europe;
      if (asia && europe) {
        var arb = asia.netback - europe.netback;
        summary.arb = arb;
        summary.breakeven_spread = prices.asia - prices.europe - arb / asia.delivered_ratio;
      } else {
        summary.arb = null;
        summary.breakeven_spread = null;
      }
      if (params.fob_cost_regions.indexOf(o.region) >= 0 && prices.henry_hub !== null && prices.henry_hub !== undefined) {
        var fob = params.hh_multiplier * prices.henry_hub + params.liquefaction_fee;
        summary.fob_cost = fob;
        summary.us_arb = best ? best.netback - fob : null;
      } else {
        summary.fob_cost = null;
        summary.us_arb = null;
      }
      origins[o.id] = summary;
    });
    return { pairs: pairs, origins: origins, totals: { tonne_miles: tonneMiles, knocked_out_mtpa: knockedOut } };
  }

  function sign(x) { return (x === null || x === 0) ? 0 : (x > 0 ? 1 : -1); }

  function compare(base, scn) {
    var pairs = {}, origins = {};
    Object.keys(base.pairs).forEach(function (key) {
      var b = base.pairs[key], s = scn.pairs[key];
      if (s.stranded) { pairs[key] = { stranded: true, via_base: b.via }; return; }
      var d = {};
      PAIR_FIELDS.forEach(function (f) { d["d_" + f] = s[f] - b[f]; });
      assign(d, { stranded: false, via_base: b.via, via: s.via,
        supply_factor: s.supply_factor, transit_probability: s.transit_probability });
      pairs[key] = d;
    });
    Object.keys(base.origins).forEach(function (oid) {
      var b = base.origins[oid], s = scn.origins[oid];
      origins[oid] = {
        arb_base: b.arb, arb: s.arb,
        flipped: sign(b.arb) !== sign(s.arb) && s.arb !== null && b.arb !== null,
        best_base: b.best ? b.best.region : null,
        best: s.best ? s.best.region : null,
        stranded: s.stranded,
        supply_factor: s.supply_factor,
        knocked_out_mtpa: s.knocked_out_mtpa
      };
    });
    var flips = Object.keys(origins).filter(function (o) { return origins[o].flipped; }).sort();
    return {
      pairs: pairs, origins: origins,
      totals: {
        tonne_mile_index: 100.0 * scn.totals.tonne_miles / base.totals.tonne_miles,
        knocked_out_mtpa: scn.totals.knocked_out_mtpa,
        arb_flips: flips
      }
    };
  }

  root.LNGModel = { evaluate: evaluate, compare: compare, candidates: candidates };
})(typeof globalThis !== "undefined" ? globalThis : this);
