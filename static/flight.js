// A plan view of a glider, drawn in the coordinates of its drafting grid.
function drawGlider(canvas) {
  const box = canvas.getBoundingClientRect();
  if (!box.width || !box.height) return;
  const ratio = Math.min(window.devicePixelRatio || 1, 2);
  canvas.width = Math.round(box.width * ratio);
  canvas.height = Math.round(box.height * ratio);
  const ctx = canvas.getContext("2d");
  if (!ctx) return;
  ctx.scale(ratio, ratio);
  const {width, height} = box;
  const scale = Math.min(width / 420, height / 230);
  ctx.translate(width * 0.54, height * 0.51);
  ctx.scale(scale, scale);
  ctx.rotate(-0.34);
  function line(points, ink) {
    ctx.beginPath();
    points.forEach(([x, y], index) => index ? ctx.lineTo(x, y) : ctx.moveTo(x, y));
    ctx.strokeStyle = ink;
    ctx.stroke();
  }
  const fine = "rgba(237,202,174,.45)";
  const bright = "rgba(255,224,195,.88)";
  ctx.lineWidth = 0.9;
  ctx.setLineDash([5, 5]);
  line([[-240, 0], [240, 0]], fine);
  line([[0, -150], [0, 150]], fine);
  ctx.beginPath();
  ctx.arc(0, 0, 106, 0, Math.PI * 2);
  ctx.strokeStyle = "rgba(237,202,174,.25)";
  ctx.stroke();
  ctx.setLineDash([]);
  for (const sign of [1, -1]) {
    ctx.save();
    ctx.scale(sign, 1);
    ctx.beginPath();
    ctx.moveTo(5, -26);
    ctx.lineTo(112, -16);
    ctx.lineTo(174, 0);
    ctx.quadraticCurveTo(182, 3, 180, 11);
    ctx.lineTo(110, 5);
    ctx.lineTo(6, 1);
    ctx.closePath();
    ctx.fillStyle = "#764453";
    ctx.fill();
    ctx.strokeStyle = bright;
    ctx.stroke();
    line([[8, -17], [112, -8], [180, 6]], fine);
    line([[57, 3], [59, -3], [111, 1], [171, 8]], fine);
    for (let x = 22; x <= 110; x += 14) {
      line([[x, -25 + x * .079], [x - 2, 1 + x * .033]], fine);
    }
    for (let x = 121; x <= 164; x += 12) {
      line([[x, -15 + (x - 112) * .25], [x - 2, 5 + (x - 110) * .08]], fine);
    }
    ctx.beginPath();
    ctx.moveTo(2, 65); ctx.lineTo(44, 76); ctx.lineTo(47, 84);
    ctx.lineTo(2, 78); ctx.closePath(); ctx.fill(); ctx.stroke();
    line([[2, 72], [45, 80]], fine);
    ctx.restore();
  }
  ctx.beginPath();
  ctx.moveTo(0, -89);
  ctx.bezierCurveTo(10, -79, 10, -46, 6, -16);
  ctx.bezierCurveTo(4, 15, 3, 68, 1, 93);
  ctx.quadraticCurveTo(0, 97, -1, 93);
  ctx.bezierCurveTo(-3, 68, -4, 15, -6, -16);
  ctx.bezierCurveTo(-10, -46, -10, -79, 0, -89);
  ctx.fillStyle = "#794958"; ctx.fill(); ctx.strokeStyle = bright; ctx.stroke();
  ctx.beginPath(); ctx.ellipse(0, -54, 4.8, 18, 0, 0, Math.PI * 2); ctx.stroke();
  line([[0, 48], [0, 88]], bright);
}
document.querySelectorAll(".flight").forEach(canvas => {
  drawGlider(canvas);
  new ResizeObserver(() => drawGlider(canvas)).observe(canvas);
});
