/* Deterministic background tiles, generated only for the current viewport.
   Coordinates are independent of participant pages and no tiles are retained. */
function drawSkyBackground(pen, camera, width, height) {
  function random(x, y, seed) {
    let n = Math.imul(x | 0, 374761393) ^ Math.imul(y | 0, 668265263) ^ Math.imul(seed, 1274126177);
    n = Math.imul(n ^ (n >>> 13), 1274126177);
    return ((n ^ (n >>> 16)) >>> 0) / 4294967296;
  }
  const scale = Math.max(.45, Math.min(1.7, Math.sqrt(camera.k)));
  const tile = 240;
  const left = camera.x * .6 - width / (2 * scale);
  const top = camera.y * .6 - height / (2 * scale);
  const right = left + width / scale, bottom = top + height / scale;
  for (let row = Math.floor(top / tile); row <= Math.floor(bottom / tile); row++) {
    for (let col = Math.floor(left / tile); col <= Math.floor(right / tile); col++) {
      const count = 6 + Math.floor(random(col, row, 1) * 12);
      for (let i = 0; i < count; i++) {
        const x = (col * tile + random(col, row, 3 * i + 2) * tile - left) * scale;
        const y = (row * tile + random(col, row, 3 * i + 3) * tile - top) * scale;
        if (x < -3 || x > width + 3 || y < -3 || y > height + 3) continue;
        const light = random(col, row, 3 * i + 4);
        pen.fillStyle = "rgba(195,211,242," + (.12 + light * .48) + ")";
        pen.beginPath();
        pen.arc(x, y, (.35 + light * light * .8) * scale, 0, 2 * Math.PI);
        pen.fill();
        if (light > .97) {
          pen.fillStyle = "rgba(180,205,255,.07)";
          pen.beginPath(); pen.arc(x, y, 4 * scale, 0, 2 * Math.PI); pen.fill();
        }
      }
    }
  }
}
