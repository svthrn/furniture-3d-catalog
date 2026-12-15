(() => {
    const viewer = document.querySelector('#primary-viewer');
    const status = document.querySelector('#viewer-status');
    const toggle = document.querySelector('#dimensions');
    const rotation = document.querySelector('#rotation');
    const summary = document.querySelector('#dimension-values');
    const lights = document.querySelectorAll('[data-light]');
    const axes = ['x', 'y', 'z'];
    const labels = ['Ширина', 'Высота', 'Глубина'];
    const groups = axes.map(axis => document.querySelector('#measure-' + axis));
    const frame = viewer.parentElement;
    let measuring = false;
    let scheduled = false;

    const timeout = setTimeout(() => {
        status.textContent = 'Просмотр загружается дольше обычного. Проверьте подключение к каталогу.';
    }, 15000);
    function showStatus(message) {
        clearTimeout(timeout);
        status.hidden = !message;
        status.textContent = message;
    }

    // Each bit selects the low or high end of an axis of the model's bounding box.
    function prepareMeasurements() {
        const size = viewer.getDimensions();
        const center = viewer.getBoundingBoxCenter();
        if (size.x > size.y * 1.7) {
            const ratio = viewer.clientWidth / viewer.clientHeight;
            const radius = Math.max(87, Math.min(106, 130 - 28 * ratio));
            viewer.cameraOrbit = '26deg 69deg ' + radius + '%';
            viewer.jumpCameraToGoal();
        }
        const cm = new Intl.NumberFormat('ru-RU', {maximumFractionDigits: 1});
        summary.replaceChildren();
        axes.forEach((axis, i) => {
            const value = cm.format(100 * size[axis]) + ' см';
            const label = document.createElement('span');
            label.textContent = labels[i] + ' ' + value;
            summary.append(label);
            groups[i].querySelector('text').textContent = value;
        });
        for (let i = 0; i < 8; i++) {
            const corner = document.createElement('span');
            corner.slot = 'hotspot-corner-' + i;
            corner.dataset.position = axes.map((axis, bit) =>
                (center[axis] + (i & (1 << bit) ? .5 : -.5) * size[axis]) + 'm'
            ).join(' ');
            corner.hidden = true;
            viewer.append(corner);
        }
    }

    function fade(value) {
        const t = Math.min(1, Math.max(0, value));
        return t * t * (3 - 2 * t);
    }

    // Project the two parallel base edges. Fade through an end-on view instead
    // of moving a label across the whole screen when its near edge changes.
    function baseEdge(points, mask) {
        const other = mask === 1 ? 4 : 1;
        const first = [points[0], points[mask]];
        const second = [points[other], points[mask | other]];
        const dx = (first[1].x - first[0].x + second[1].x - second[0].x) / 2;
        const dy = (first[1].y - first[0].y + second[1].y - second[0].y) / 2;
        const projection = dx / Math.max(1, Math.hypot(dx, dy));
        const [a, b] = (mask === 1 ? dx > 0 : dx < 0) ? second : first;
        return [a, b, fade((Math.abs(projection) - .08) / .62)];
    }

    // Blend nearby corners to keep the height guide on the left silhouette.
    function heightEdge(points) {
        const left = Math.min(...points.map(p => p.x));
        let bottom = 0, top = 0, total = 0;
        for (const i of [0, 1, 4, 5]) {
            const weight = Math.exp((left - Math.min(points[i].x, points[i+2].x)) / 22);
            bottom += points[i].y * weight;
            top += points[i+2].y * weight;
            total += weight;
        }
        return [{x: left, y: bottom / total}, {x: left, y: top / total}, 1];
    }

    function draw() {
        scheduled = false;
        if (!measuring) return;
        if (viewer.autoRotate && viewer.modelIsVisible) update();
        const corners = Array.from({length: 8}, (_, i) =>
            viewer.queryHotspot('hotspot-corner-' + i)?.canvasPosition);
        if (corners.some(point => !point)) return;
        const width = viewer.clientWidth, height = viewer.clientHeight;
        const guides = [baseEdge(corners, 1), heightEdge(corners), baseEdge(corners, 4)];
        const occupied = [];
        groups.forEach((group, axis) => {
            const [a, b, strength] = guides[axis];
            const dx = b.x - a.x, dy = b.y - a.y;
            const length = Math.max(1, Math.hypot(dx, dy));
            const side = (axis === 1 ? dy : dx) < 0 ? -1 : 1;
            const nx = -side * dy / length, ny = side * dx / length;
            const x = (a.x + b.x) / 2 + nx * 15, y = (a.y + b.y) / 2 + ny * 15;
            const tx = Math.max(33, Math.min(width - 33, x));
            const ty = Math.max(15, Math.min(height - 15, y));
            let alpha = strength * fade((length - 16) / 40);
            alpha *= fade((50 - Math.hypot(tx-x,ty-y)) / 25);
            for (const [u, v, opacity] of occupied) {
                const distance = Math.hypot((tx-u)/65,(ty-v)/28);
                alpha *= 1 - opacity * (1 - fade((distance - 1) / .4));
            }
            occupied.push([tx,ty,alpha]);
            group.setAttribute('visibility', 'visible');
            group.setAttribute('opacity', alpha);
            const point = (p, d) => (p.x + nx * d) + ' ' + (p.y + ny * d);
            const tick = p => 'M' + point(p, 11) + 'L' + point(p, 19);
            group.querySelector('path').setAttribute('d',
                'M' + point(a,15) + 'L' + point(b,15) + tick(a) + tick(b));
            group.querySelectorAll('rect,text').forEach(node =>
                node.setAttribute('transform', 'translate(' + tx + ' ' + ty + ')'));
        });
    }
    function update() {
        if (!scheduled && measuring) {
            scheduled = true;
            requestAnimationFrame(draw);
        }
    }
    toggle.addEventListener('click', () => {
        measuring = !measuring;
        toggle.setAttribute('aria-pressed', String(measuring));
        summary.hidden = !measuring;
        if (measuring) update();
        else groups.forEach(group => group.setAttribute('visibility', 'hidden'));
    });
    rotation.addEventListener('click', () => {
        viewer.autoRotate = !viewer.autoRotate;
        rotation.setAttribute('aria-pressed', String(viewer.autoRotate));
        update();
    });
    viewer.addEventListener('model-visibility', update);
    viewer.addEventListener('camera-change', update);
    new ResizeObserver(update).observe(frame);
    const presets = {
        studio: ['neutral', 1, '#f4f5f7'],
        daylight: ['/static/img/light-daylight.hdr', 1.12, '#f1f3f2'],
        warm: ['/static/img/light-warm.hdr', 1.09, '#f5efe7']
    };
    lights.forEach(button => button.addEventListener('click', () => {
        const [environment, exposure, background] = presets[button.dataset.light];
        viewer.environmentImage = environment;
        viewer.exposure = exposure;
        frame.style.backgroundColor = background;
        lights.forEach(option => option.setAttribute('aria-pressed', String(option === button)));
    }));
    function ready() {
        if (!toggle.disabled) return;
        showStatus('');
        prepareMeasurements();
        toggle.disabled = false;
        rotation.disabled = false;
        lights.forEach(button => button.disabled = false);
    }
    viewer.addEventListener('load', ready);
    viewer.addEventListener('error', () =>
        showStatus('Не удалось показать 3D-модель. Проверьте поддержку WebGL или откройте страницу в другом браузере.'));
    window.addEventListener('load', () => {
        if (!customElements.get('model-viewer')) showStatus('Не загрузился компонент 3D-просмотра. Обновите страницу.');
        else if (viewer.loaded) ready();
    });
})();
