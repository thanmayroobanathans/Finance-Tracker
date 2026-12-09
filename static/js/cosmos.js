/* A quiet star field. Slow drift, gentle twinkle, pointer parallax. Stops when hidden or when motion is reduced. */
(function () {
  const canvases = document.querySelectorAll('canvas[data-cosmos]');
  if (!canvases.length) return;
  const reduce = matchMedia('(prefers-reduced-motion: reduce)').matches || document.documentElement.classList.contains('reduce-motion');
  canvases.forEach(function (cv) {
    const ctx = cv.getContext('2d');
    const density = parseFloat(cv.dataset.cosmos) || 1;
    let w, h, stars = [], raf, px = 0, py = 0, tx = 0, ty = 0, dpr = Math.min(devicePixelRatio || 1, 2);
    function size() {
      w = cv.clientWidth; h = cv.clientHeight; cv.width = w * dpr; cv.height = h * dpr; ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
      const n = Math.floor((w * h) / 9000 * density);
      stars = Array.from({ length: n }, function () {
        return { x: Math.random() * w, y: Math.random() * h, r: Math.random() * 1.1 + 0.2, z: Math.random() * 0.8 + 0.2, p: Math.random() * 6.28, s: Math.random() * 0.6 + 0.2, gold: Math.random() < 0.22 };
      });
    }
    function draw(t) {
      ctx.clearRect(0, 0, w, h);
      px += (tx - px) * 0.04; py += (ty - py) * 0.04;
      for (const s of stars) {
        const tw = reduce ? 0.7 : 0.55 + 0.45 * Math.sin(t / 1400 * s.s + s.p);
        const x = (s.x + px * s.z * 14 + (reduce ? 0 : t * 0.002 * s.z)) % w;
        const y = s.y + py * s.z * 10;
        ctx.globalAlpha = tw * (0.35 + 0.5 * s.z);
        ctx.fillStyle = s.gold ? '#f0d596' : '#e9ebff';
        ctx.beginPath(); ctx.arc(x < 0 ? x + w : x, y, s.r, 0, 6.283); ctx.fill();
      }
      ctx.globalAlpha = 1;
      if (!reduce) raf = requestAnimationFrame(draw);
    }
    addEventListener('pointermove', function (e) { tx = (e.clientX / innerWidth - 0.5); ty = (e.clientY / innerHeight - 0.5); }, { passive: true });
    addEventListener('resize', size);
    document.addEventListener('visibilitychange', function () { cancelAnimationFrame(raf); if (!document.hidden && !reduce) raf = requestAnimationFrame(draw); });
    size(); draw(0);
  });
})();
