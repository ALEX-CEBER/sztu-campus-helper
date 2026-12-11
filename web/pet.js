/* 深小技 3D 桌宠：Three.js 渲染 + 点击撒娇 + 悬停快捷栏
   模型 ../assets/mascot_3d.glb 不存在或 WebGL 不可用时，自动回退静态立绘，
   交互逻辑照常工作（用整块立绘区域当点击/悬停热区）。 */
(function () {
  const stage = document.getElementById('petStage');
  if (!stage) return;
  const canvas = document.getElementById('petCanvas');
  const fallback = stage.querySelector('.pet-fallback');
  const bubble = document.getElementById('petBubble');
  const bubbleText = bubble ? bubble.querySelector('.pet-bubble-text') : null;
  const dock = document.getElementById('petDock');

  // ---------- 对话文案 ----------
  // 前三下：变着法撒娇问好，报名字「深小技」，问需要什么
  const SHY = [
    '诶诶～你终于点我啦！人家是深小技哦(*/ω＼*) 今天需要我帮你做什么呀？',
    '又来戳我啦～深小技一直在这儿等你呢 (๑>ᴗ<๑) 办事还是看资讯？尽管说～',
    '第三次啦！你这么叫我，人家会害羞的啦～深小技随时待命，有什么需要帮忙的嘛？'
  ];
  // 三下之后：撒娇生气
  const ANGRY = [
    '哼！都点人家三下啦，还戳！深小技要生气气了 (｀・ω・´)',
    '别、别再点了啦～再点我真的不理你了哦！(╯°□°）╯',
    '你！人家说了不要一直戳嘛～生气了！要哄好我才可以继续点哦 (／。＼)',
    '……哼，深小技决定罢工三秒钟！(╬ Ò﹏Ó) 你去点上面的「办事问答」赔罪吧～'
  ];

  let clickCount = 0;
  let bubbleTimer = null;
  let angryIdx = 0;

  function showBubble(text, mood) {
    if (!bubble || !bubbleText) return;
    bubbleText.textContent = text;
    bubble.classList.remove('show', 'shy', 'angry');
    // 触发重排让动画重放
    void bubble.offsetWidth;
    bubble.classList.add('show');
    bubble.classList.add(mood === 'angry' ? 'angry' : 'shy');
    clearTimeout(bubbleTimer);
    bubbleTimer = setTimeout(function () { bubble.classList.remove('show'); }, mood === 'angry' ? 4800 : 4200);
  }

  function onPetClick() {
    clickCount += 1;
    if (clickCount <= 3) {
      showBubble(SHY[clickCount - 1], 'shy');
    } else {
      showBubble(ANGRY[angryIdx % ANGRY.length], 'angry');
      angryIdx += 1;
    }
    // 点击时给形象一个"弹一下"的反馈
    stage.classList.remove('pet-hop');
    void stage.offsetWidth;
    stage.classList.add('pet-hop');
  }

  // ---------- 悬停快捷栏 ----------
  function showDock() { if (dock) dock.classList.add('show'); }
  function hideDock() { if (dock) { dock.classList.remove('show'); } }

  // 悬停进入（含 3D 与回退两种模式），移开且不在 dock 上时收起
  stage.addEventListener('mouseenter', showDock);
  stage.addEventListener('mouseleave', function (e) {
    if (dock && dock.contains(e.relatedTarget)) return;
    hideDock();
  });
  if (dock) {
    dock.addEventListener('mouseenter', showDock);
    dock.addEventListener('mouseleave', hideDock);
  }

  // 触屏：点按形象也能唤出快捷栏一小会
  stage.addEventListener('touchstart', function () {
    showDock();
    clearTimeout(stage._dockTimer);
    stage._dockTimer = setTimeout(hideDock, 3500);
  }, { passive: true });

  // ---------- 回退模式交互（静态立绘热区） ----------
  function bindFallback() {
    if (!fallback) return;
    fallback.addEventListener('click', onPetClick);
  }

  // ---------- 3D 渲染 ----------
  let threeOK = false;
  async function init3D() {
    if (!canvas || !window.WebGLRenderingContext) { bindFallback(); return; }
    let THREE, GLTFLoader;
    try {
      THREE = await import('three');
      ({ GLTFLoader } = await import('three/addons/loaders/GLTFLoader.js'));
    } catch (e) {
      console.warn('[pet] Three.js 加载失败，回退静态立绘', e);
      bindFallback();
      return;
    }

    const w = stage.clientWidth || 460;
    const h = stage.clientHeight || 480;
    let renderer;
    try {
      renderer = new THREE.WebGLRenderer({ canvas: canvas, alpha: true, antialias: true });
    } catch (e) {
      console.warn('[pet] WebGL 初始化失败，回退静态立绘', e);
      bindFallback();
      return;
    }
    renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
    renderer.setSize(w, h, false);
    renderer.outputColorSpace = THREE.SRGBColorSpace;
    renderer.toneMapping = THREE.ACESFilmicToneMapping;
    renderer.toneMappingExposure = 1.15;

    const scene = new THREE.Scene();
    const camera = new THREE.PerspectiveCamera(34, w / h, 0.1, 100);
    camera.position.set(0, 0.1, 4.2);

    scene.add(new THREE.AmbientLight(0xbcd6ff, 2.0));
    const key = new THREE.DirectionalLight(0xffffff, 2.6);
    key.position.set(3, 5, 4);
    scene.add(key);
    const rim = new THREE.DirectionalLight(0x5fe0ff, 2.2);
    rim.position.set(-4, 1, -3);
    scene.add(rim);
    const fill = new THREE.PointLight(0xa97bff, 1.4);
    fill.position.set(2, -2, 2);
    scene.add(fill);

    const loader = new GLTFLoader();
    loader.load('../assets/mascot_3d.glb', function (gltf) {
      const model = gltf.scene;
      // 包围盒 → 归一化；把"居中基准"单独存下来，
      // 供悬浮动画叠加（绝不能让动画直接覆盖 position.y，否则居中偏移丢失、头顶出界）
      const box = new THREE.Box3().setFromObject(model);
      const size = box.getSize(new THREE.Vector3());
      const center = box.getCenter(new THREE.Vector3());
      const maxDim = Math.max(size.x, size.y, size.z) || 1;
      const scale = 2.15 / maxDim;
      const baseY = -center.y * scale;
      model.scale.setScalar(scale);
      model.position.set(-center.x * scale, baseY, -center.z * scale);
      scene.add(model);

      // 依据模型实际宽高 + 相机视野角，算出能完整容纳的相机距离，留 18% 边距。
      // resize 时重算，保证窄屏也不裁。
      const fittedH = size.y * scale;
      const fittedW = size.x * scale;
      function fitCamera() {
        const vFov = THREE.MathUtils.degToRad(camera.fov);
        const hFov = 2 * Math.atan(Math.tan(vFov / 2) * camera.aspect);
        const pad = 1.18;
        const distV = (fittedH / 2 * pad) / Math.tan(vFov / 2);
        const distH = (fittedW / 2 * pad) / Math.tan(hFov / 2);
        camera.position.set(0, 0, Math.max(distV, distH, 3.2));
        camera.lookAt(0, 0, 0);
        camera.updateProjectionMatrix();
      }
      fitCamera();
      threeOK = true;

      // 加载成功：隐藏静态立绘，显示画布
      if (fallback) fallback.style.display = 'none';
      canvas.classList.add('ready');

      // 3D 射线点击检测
      const ray = new THREE.Raycaster();
      const mouse = new THREE.Vector2();
      function pointerToNDC(ev) {
        const r = canvas.getBoundingClientRect();
        mouse.x = ((ev.clientX - r.left) / r.width) * 2 - 1;
        mouse.y = -((ev.clientY - r.top) / r.height) * 2 + 1;
      }
      canvas.addEventListener('click', function (ev) {
        pointerToNDC(ev);
        ray.setFromCamera(mouse, camera);
        const hits = ray.intersectObjects(model.children, true);
        if (hits.length) onPetClick();
      });
      canvas.addEventListener('pointermove', function (ev) {
        pointerToNDC(ev);
        ray.setFromCamera(mouse, camera);
        const hits = ray.intersectObjects(model.children, true);
        stage.style.cursor = hits.length ? 'pointer' : 'default';
      });

      // 轻晃动画：鼠标位置驱动，营造立体感
      let tx = 0, ty = 0;
      stage.addEventListener('pointermove', function (ev) {
        const r = stage.getBoundingClientRect();
        tx = ((ev.clientX - r.left) / r.width - 0.5) * 0.5;
        ty = ((ev.clientY - r.top) / r.height - 0.5) * 0.3;
      });
      stage.addEventListener('pointerleave', function () { tx = 0; ty = 0; });

      const clock = new THREE.Clock();
      (function animate() {
        requestAnimationFrame(animate);
        const t = clock.getElapsedTime();
        model.rotation.y += (tx - model.rotation.y) * 0.06;
        model.rotation.x += (ty - model.rotation.x) * 0.06;
        model.position.y = baseY + Math.sin(t * 1.6) * 0.06; // 悬浮：在居中基准上叠加，避免出界
        renderer.render(scene, camera);
      })();

      // 视口变化时按新宽高比重算取景（外层的 resize 监听器先更新 aspect，这里再据此重算距离）
      window.addEventListener('resize', fitCamera);
    }, undefined, function (err) {
      console.warn('[pet] 3D 模型加载失败，回退静态立绘', err);
      bindFallback();
    });

    // 尺寸自适应
    window.addEventListener('resize', function () {
      const nw = stage.clientWidth || 460, nh = stage.clientHeight || 480;
      camera.aspect = nw / nh;
      camera.updateProjectionMatrix();
      renderer.setSize(nw, nh, false);
    });
  }

  init3D();

  // 兜底：若 3 秒后仍未进入 3D 模式，也把静态立绘的点击打开
  setTimeout(function () { if (!threeOK) bindFallback(); }, 3000);
})();
