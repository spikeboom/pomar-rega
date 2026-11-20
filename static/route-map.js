'use strict';
(function () {
  var svgNamespace = 'http://www.w3.org/2000/svg';
  var doseColors = {
    low: '#dccb78', partial_low: '#b4bc66', partial_high: '#7aa568',
    near: '#3d8e83', met: '#3d8e83', excess: '#4b6c9f', no_need: '#bfc3c5'
  };

  function stops(plan) {
    return (plan.completed || []).map(function (record, index) {
      return {
        key: 'done-' + record.record_id, point: record.point, record: record,
        radius: record.config.radius, label: '✓' + (index + 1)
      };
    }).concat(plan.points.map(function (point, index) {
      return {key: point.id, point: point, record: null, radius: plan.config.radius, label: 'P' + (index + 1)};
    }));
  }

  function format(value) {
    return Number(value).toLocaleString('pt-BR', {maximumFractionDigits: 2});
  }

  function describeTree(report) {
    var text = report.number + ' · ' + report.name + ': ' + format(report.applied_l) +
      ' L atribuídos / ' + format(report.required_l) + ' L pendentes';
    if (report.dose_percent != null) text += ' (' + format(report.dose_percent) + '%)';
    var balance = 'Sem dose pendente.';
    if (report.excess_l > 0) balance = format(report.excess_l) + ' L acima da dose prevista.';
    else if (report.remaining_l > 0) balance = 'Faltam ' + format(report.remaining_l) + ' L.';
    return text + '. ' + balance + ' Área molhada: ' + format(report.wet_area_percent) + '%.';
  }

  function draw(svg, plan, options) {
    var width = plan.map.width, height = plan.map.height;
    var activeStop;
    while (svg.firstChild) svg.removeChild(svg.firstChild);
    svg.setAttribute('viewBox', '-0.6 -0.6 ' + (width + 1.2) + ' ' + (height + 1.2));

    function add(type, attributes, value, parent) {
      var node = document.createElementNS(svgNamespace, type);
      Object.keys(attributes).forEach(function (key) {
        node.setAttribute(key, attributes[key]);
      });
      if (value) node.textContent = value;
      (parent || svg).appendChild(node);
      return node;
    }

    function label(x, y, value, size, fill, parent) {
      return add('text', {
        x: x, y: y, 'text-anchor': 'middle', 'font-size': size,
        fill: fill, 'pointer-events': 'none'
      }, value, parent);
    }

    function activate(node, callback) {
      node.addEventListener('click', function () { callback(false); });
      node.addEventListener('keydown', function (event) {
        if (event.key === 'Enter' || event.key === ' ' || event.keyCode === 13 || event.keyCode === 32) {
          event.preventDefault();
          callback(true);
        }
      });
    }

    add('rect', {width: width, height: height, fill: '#fafbf3', stroke: '#6b8758', 'stroke-width': .04});
    var clip = add('clipPath', {id: 'yard-route-clip'});
    var clipped = 'url(#yard-route-clip)';
    add('rect', {width: width, height: height}, null, clip);
    plan.targets.forEach(function (tree) {
      if (tree.enabled) add('circle', {
        'data-tree-area': tree.id, cx: tree.x, cy: tree.y, r: Math.sqrt(tree.area_m2 / Math.PI),
        fill: 'none', stroke: '#99b37d', 'stroke-width': .015, 'pointer-events': 'none', 'clip-path': clipped
      });
    });

    if (options.coverageColor && plan.coverage_cells && plan.coverage_cells.length) {
      var step = plan.validation_cell_size || .1;
      var canvas = document.createElement('canvas');
      canvas.width = Math.ceil(width / step);
      canvas.height = Math.ceil(height / step);
      var context = canvas.getContext('2d');
      plan.coverage_cells.forEach(function (cell) {
        context.fillStyle = options.coverageColor(cell);
        context.fillRect(Math.floor(cell.x / step), Math.floor(cell.y / step), 1, 1);
      });
      var image = add('image', {
        x: 0, y: 0, width: canvas.width * step, height: canvas.height * step,
        style: 'image-rendering:pixelated', 'pointer-events': 'none', 'clip-path': clipped
      });
      image.setAttributeNS('http://www.w3.org/1999/xlink', 'href', canvas.toDataURL());
    }

    var routeStops = stops(plan);
    routeStops.some(function (stop) {
      if (stop.key !== options.selectedStop) return false;
      activeStop = stop;
      add('circle', {
        cx: stop.point.x, cy: stop.point.y, r: stop.radius, fill: 'none',
        stroke: stop.record ? '#527644' : '#147aab', 'stroke-width': .035,
        'pointer-events': 'none', 'clip-path': clipped
      });
      return true;
    });

    var reports = Object.create(null);
    if (plan.mode === 'nine') plan.reports.forEach(function (report) { reports[report.id] = report; });
    plan.map.items.forEach(function (tree) {
      if (tree.type === 'rect') add('rect', {
        x: tree.x - tree.w / 2, y: tree.y - tree.h / 2, width: tree.w, height: tree.h,
        transform: 'rotate(' + tree.rotation + ' ' + tree.x + ' ' + tree.y + ')', fill: '#b9aa88'
      });
      if (tree.type !== 'circle') return;
      var report = reports[tree.id];
      var treeLabel = String(tree.treeNo || '');
      if (!report) {
        var marker = add('circle', {cx: tree.x, cy: tree.y, r: .13, fill: '#507c3d'});
        if (options.mapOnly) add('title', {}, tree.name, marker);
        label(tree.x, tree.y + .28, treeLabel, .19, '#305927');
        return;
      }
      var description = describeTree(report);
      var group = add('g', {
        'data-plant': tree.id, tabindex: 0, role: 'button', 'aria-label': description,
        'aria-pressed': 'false', style: 'cursor:pointer;outline:none'
      });
      if (options.mapOnly) add('title', {}, description, group);
      add('circle', {
        cx: tree.x, cy: tree.y, r: .22, fill: '#fffefa', 'stroke-width': .095,
        stroke: options.coverageColor ? '#507c3d' : doseColors[report.dose_status] || doseColors.no_need
      }, null, group);
      label(tree.x, tree.y + .07, treeLabel, .21, '#263b2f', group).setAttribute('font-weight', 700);
      activate(group, function () { options.selectTree(report); });
      if (options.focusTree) group.addEventListener('focus', function () { options.focusTree(report, group); });
    });

    routeStops.forEach(function (stop) {
      var point = stop.point;
      var selected = stop === activeStop;
      var description = (stop.record ? 'Rega realizada ' : 'Parada pendente ') + stop.label +
        '. ' + point.id + ': ' + format(point.minutes) + ' minutos';
      var dot = add('rect', {
        'data-stop': stop.key, x: point.x - .21, y: point.y - .21, width: .42, height: .42,
        transform: 'rotate(45 ' + point.x + ' ' + point.y + ')',
        fill: selected ? '#e18c32' : stop.record ? '#527644' : '#267da5',
        tabindex: 0, role: 'button', 'aria-label': description, style: 'cursor:pointer;outline:none'
      });
      if (options.mapOnly) dot.setAttribute('aria-pressed', String(selected));
      if (selected && options.focusStop && dot.focus) dot.focus();
      activate(dot, function (keyboard) { options.selectStop(stop.key, keyboard); });
      label(point.x, point.y + .065, stop.label, .16, 'white');
    });

    if (options.mapOnly && activeStop) {
      var point = activeStop.point;
      add('text', {
        id: 'route-map-watering-time', x: Math.max(.35, Math.min(width - .35, point.x)),
        y: Math.max(-.23, point.y - .43), 'text-anchor': 'middle', 'font-size': .36,
        'font-weight': 700, fill: '#263b2f', stroke: '#fffefa', 'stroke-width': .09,
        'paint-order': 'stroke', 'pointer-events': 'none'
      }, format(point.minutes) + ' min');
    }
  }

  window.PomarRouteMap = {draw: draw, stops: stops, doseColors: doseColors, describeTree: describeTree};
})();
