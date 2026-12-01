/* Territory geometry lives in map coordinates. Neighbours share the same
   border vertices, including when their territory is hidden by a filter. */
function buildTerritories(groups) {
  const step = 9;
  const unitX = Math.sqrt(3) * step / 2, unitY = step / 2;
  const corners = [[1,-1], [1,1], [0,2], [-1,1], [-1,-1], [0,-2]];
  const cells = new Map();
  // Every cell and adjacent hex corner fits within one row of this width.
  // A numeric key keeps the same insertion order without allocating six strings per cell.
  let leftEdge = Infinity, rightEdge = -Infinity;
  for (const group of groups) {
    if (!group.group) continue;
    const {x, y} = group.hub;
    group.radius ??= Math.max(85, ...group.members.map(n => Math.hypot(n.x - x, n.y - y))) + 75;
    const reach = group.radius * Math.max(1, group.stretch || 1) + 40;
    leftEdge = Math.min(leftEdge, x - reach);
    rightEdge = Math.max(rightEdge, x + reach);
  }
  const stride = Math.ceil((rightEdge - leftEdge) / unitX) + 8;
  for (const group of groups) {
    group.border = new Map();
    if (!group.group) continue;
    const {x, y} = group.hub;
    const radius = group.radius;
    const stretch = group.stretch || 1, tilt = group.tilt || 0;
    const reach = radius * Math.max(1, stretch) + 40;
    const cosTilt = Math.cos(tilt), sinTilt = Math.sin(tilt);
    for (let row = Math.floor((y - reach) / (3 * unitY)); row <= (y + reach) / (3 * unitY); row++) {
      const left = (x - reach) / (2 * unitX) - row / 2;
      const right = (x + reach) / (2 * unitX) - row / 2;
      for (let col = Math.floor(left); col <= right; col++) {
        const i = 2 * col + row, j = 3 * row;
        const px = i * unitX, py = j * unitY;
        const dx = px - x + 17 * Math.sin(py / 48) + 11 * Math.cos((px + py) / 33);
        const dy = py - y + 19 * Math.sin(px / 63) + 9 * Math.sin((px - py) / 29);
        const rx = (dx * cosTilt + dy * sinTilt) / stretch;
        const ry = -dx * sinTilt + dy * cosTilt;
        const score = (rx * rx + ry * ry) / (radius * radius);
        if (score > 1) continue;
        const key = j * stride + i;
        const previous = cells.get(key);
        if (!previous || score < previous.score) cells.set(key, {i, j, group, score});
      }
    }
  }

  for (const {i, j, group} of cells.values()) {
    for (let k = 0; k < corners.length; k++) {
      const [ax, ay] = corners[k], [bx, by] = corners[(k + 1) % 6];
      if (cells.get((j + ay + by) * stride + i + ax + bx)?.group === group) continue;
      const a = (j + ay) * stride + i + ax;
      group.border.set(a, [i + bx, j + by]);
    }
  }
  for (const group of groups) {
    group.area = new Path2D();
    group.extentX = 0;
    group.extentY = 0;
    while (group.border.size) {
      let key = group.border.keys().next().value;
      const ring = [];
      while (group.border.has(key)) {
        const [i, j] = group.border.get(key);
        group.border.delete(key);
        ring.push([i * unitX, j * unitY]);
        group.extentX = Math.max(group.extentX, Math.abs(i * unitX));
        group.extentY = Math.max(group.extentY, Math.abs(j * unitY));
        key = j * stride + i;
      }
      if (ring.length < 3) continue;
      // Two passes round the hex stair-steps without separating shared borders.
      let points = ring;
      for (let pass = 0; pass < 2; pass++) {
        points = points.map(([x, y], i, list) => {
          const prev = list[(i + list.length - 1) % list.length], next = list[(i + 1) % list.length];
          return [(prev[0] + 2*x + next[0]) / 4, (prev[1] + 2*y + next[1]) / 4];
        });
      }
      group.area.moveTo(...points[0]);
      for (const point of points.slice(1)) group.area.lineTo(...point);
      group.area.closePath();
    }
    delete group.border;
  }
}

function paintTerritories(ctx, groups, cameraX, cameraY, scale) {
  ctx.save();
  ctx.translate(cameraX, cameraY);
  ctx.scale(scale, scale);
  ctx.lineJoin = "round";
  for (const group of groups) {
    if (group.visible === false || !group.group) continue;
    const {x, y} = group.hub;
    const hue = group.hue, radius = group.radius;
    const wash = ctx.createRadialGradient(x - radius * .24, y - radius * .38, 0, x, y, radius * 1.1);
    wash.addColorStop(0, `hsla(${hue},57%,48%,.07)`);
    wash.addColorStop(.72, `hsla(${hue},57%,34%,.04)`);
    wash.addColorStop(1, `hsla(${hue},64%,52%,.15)`);
    ctx.fillStyle = wash;
    ctx.fill(group.area);
    ctx.save();
    ctx.clip(group.area);
    ctx.lineWidth = 9 / scale;
    ctx.strokeStyle = `hsla(${hue},68%,69%,.12)`;
    ctx.stroke(group.area);
    ctx.restore();
    ctx.lineWidth = 1.15 / scale;
    ctx.strokeStyle = `hsla(${hue},75%,77%,.74)`;
    ctx.stroke(group.area);
  }
  ctx.restore();
}
