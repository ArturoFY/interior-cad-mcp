import * as THREE from 'three';
import { OrbitControls } from 'three/addons/controls/OrbitControls.js';
import { GLTFLoader } from 'three/addons/loaders/GLTFLoader.js';

const $ = (id) => document.getElementById(id);
const slug = decodeURIComponent(window.location.pathname.replace(/^\/p\//, '').replace(/\/+$/, ''));

let projectData = null;
let viewerApi = null;
let galleryApi = null;
let plansApi = null;
let activeMainView = null;

function showToast(msg) {
  const t = $('toast');
  t.textContent = msg;
  t.classList.remove('hidden');
  clearTimeout(window._toastTimer);
  window._toastTimer = setTimeout(() => t.classList.add('hidden'), 3200);
}

function escapeHtml(s) {
  return String(s || '').replace(/[&<>"']/g, (m) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[m]));
}

// =============================================================================
// 0. DAY / NIGHT THEME CONTROLLER (Day Mode Default + 3D Studio Sync)
// =============================================================================

function getTheme() {
  return document.documentElement.dataset.theme === 'dark' ? 'dark' : 'light';
}

function applyTheme(theme) {
  const next = theme === 'dark' ? 'dark' : 'light';
  document.documentElement.dataset.theme = next;
  try { localStorage.setItem('icp_theme', next); } catch {}
  $('icoSun')?.classList.toggle('hidden', next === 'dark');
  $('icoMoon')?.classList.toggle('hidden', next !== 'dark');
  viewerApi?.setTheme?.(next);
}

$('btnThemeToggle')?.addEventListener('click', () => {
  applyTheme(getTheme() === 'dark' ? 'light' : 'dark');
});
applyTheme(getTheme());

// Native <dialog closedby="any"> fallback for browsers without closedBy
if (!('closedBy' in HTMLDialogElement.prototype)) {
  const outside = (e, dlg) => {
    const r = dlg.getBoundingClientRect();
    return e.clientX < r.left || e.clientX > r.right || e.clientY < r.top || e.clientY > r.bottom;
  };
  document.querySelectorAll('dialog[closedby="any"]').forEach((dlg) => {
    let downOut = false;
    dlg.addEventListener('pointerdown', (e) => { downOut = outside(e, dlg); });
    dlg.addEventListener('pointerup', (e) => { if (downOut && outside(e, dlg)) dlg.close(); });
  });
}

// =============================================================================
// 1. TABBED WORKSPACE NAVIGATION (DESKTOP TABS + MOBILE FIXED BOTTOM BAR)
// =============================================================================

const VIEW_MAP = {
  '3d': { panel: 'view3d', desktop: 'navTab3d', mobile: 'mobTab3d' },
  renders: { panel: 'viewRenders', desktop: 'navTabRenders', mobile: 'mobTabRenders' },
  plans: { panel: 'viewPlans', desktop: 'navTabPlans', mobile: 'mobTabPlans' },
  costs: { panel: 'viewCosts', desktop: 'navTabCosts', mobile: 'mobTabCosts' },
  feedback: { panel: 'viewFeedback', desktop: 'navTabFeedback', mobile: 'mobTabFeedback' },
};

function selectMainView(viewKey) {
  if (!VIEW_MAP[viewKey]) return;
  activeMainView = viewKey;
  Object.entries(VIEW_MAP).forEach(([key, ids]) => {
    const active = key === viewKey;
    $(ids.panel)?.classList.toggle('hidden', !active);
    $(ids.desktop)?.setAttribute('aria-selected', String(active));
    $(ids.mobile)?.setAttribute('aria-selected', String(active));
  });
  if (viewKey === '3d') {
    requestAnimationFrame(() => viewerApi?.resize?.());
  } else if (viewKey === 'renders') {
    requestAnimationFrame(() => window._refreshCompareSplit?.());
  }
}

document.querySelectorAll('[data-view]').forEach((btn) => {
  btn.addEventListener('click', () => selectMainView(btn.dataset.view));
});
$('btnQuickApproveTab')?.addEventListener('click', () => selectMainView('feedback'));

// 3D Control Dock sub-tabs
const DOCK_MAP = {
  scenes: 'dockScenes',
  spatial: 'dockSpatial',
  cuts: 'dockCuts',
  tour: 'dockTour',
};

function selectDockTab(dockKey) {
  if (!DOCK_MAP[dockKey]) return;
  document.querySelectorAll('.dock-tab').forEach((t) => {
    t.setAttribute('aria-selected', String(t.dataset.dock === dockKey));
  });
  Object.entries(DOCK_MAP).forEach(([k, panelId]) => {
    $(panelId)?.classList.toggle('hidden', k !== dockKey);
  });
}

document.querySelectorAll('.dock-tab').forEach((btn) => {
  btn.addEventListener('click', () => selectDockTab(btn.dataset.dock));
});

// =============================================================================
// 2. BRANDING & STATUS
// =============================================================================

function applyBranding(b) {
  if (!b) return;
  if (b.studio_name) $('brandName').textContent = b.studio_name;
  if (typeof b.tagline === 'string') $('brandTagline').textContent = b.tagline;
  if (b.accent_color) {
    document.documentElement.style.setProperty('--accent', b.accent_color);
  }
  if (b.logo_url && $('brandLogo')) {
    $('brandLogo').src = b.logo_url;
  }
  if (b.whatsapp_number) {
    const clean = b.whatsapp_number.replace(/[^0-9]/g, '');
    if (clean) {
      $('waBtn').href = `https://wa.me/${clean}?text=${encodeURIComponent('Hola, tengo una consulta sobre mi proyecto 3D: ' + (projectData?.title || slug))}`;
      $('waBtn').classList.remove('hidden');
    }
  }
}

function updateStatusPill(status) {
  const pill = $('statusPill');
  pill.classList.remove('hidden', 'pending', 'approved', 'changes_requested');
  if (status === 'approved') {
    pill.classList.add('approved');
    pill.textContent = 'Aprobado';
  } else if (status === 'changes_requested') {
    pill.classList.add('changes_requested');
    pill.textContent = 'Ajustes solicitados';
  } else {
    pill.classList.add('pending');
    pill.textContent = 'En revision';
  }
}

// =============================================================================
// 3. THREE.JS 3D VIEWER (UNCLUTTERED + 3-AXIS BIDIRECTIONAL CUTS + AUTO-TOUR)
// =============================================================================

function init3DViewer(glbUrl, cameras = [], sectionPlanes = [], rooms = [], onHotspotClick = null) {
  const canvas = $('viewerCanvas');
  const wrap = $('viewerWrap');

  const renderer = new THREE.WebGLRenderer({ canvas, antialias: true, alpha: true, preserveDrawingBuffer: true });
  renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
  renderer.outputColorSpace = THREE.SRGBColorSpace;
  renderer.toneMapping = THREE.ACESFilmicToneMapping;
  renderer.toneMappingExposure = 1.08;
  renderer.localClippingEnabled = true;

  const scene = new THREE.Scene();
  const camera = new THREE.PerspectiveCamera(48, 16 / 9, 0.05, 500);
  const controls = new OrbitControls(camera, canvas);
  controls.enableDamping = true;
  controls.dampingFactor = 0.07;
  controls.maxPolarAngle = Math.PI * 0.495;

  const hemi = new THREE.HemisphereLight(0xfffcf5, 0x7d8594, 1.2);
  scene.add(hemi);
  const key = new THREE.DirectionalLight(0xfff6e8, 1.35);
  key.position.set(8, 14, 10);
  scene.add(key);
  const fill = new THREE.DirectionalLight(0xcfe0ff, 0.5);
  fill.position.set(-7, 6, -6);
  scene.add(fill);

  let grid = new THREE.GridHelper(24, 24, 0xc7c4bc, 0xe4e2dc);
  grid.position.y = -0.01;
  scene.add(grid);

  function sync3DTheme(theme) {
    scene.remove(grid);
    if (theme === 'dark') {
      grid = new THREE.GridHelper(24, 24, 0x3b4252, 0x1d222d);
      hemi.intensity = 1.05;
      key.intensity = 1.25;
    } else {
      grid = new THREE.GridHelper(24, 24, 0xc5c1b8, 0xe5e2da);
      hemi.intensity = 1.3;
      key.intensity = 1.4;
    }
    grid.position.y = -0.01;
    scene.add(grid);
  }
  sync3DTheme(getTheme());

  let loadedRoot = null;
  let modelBox = new THREE.Box3(new THREE.Vector3(-2, 0, -2), new THREE.Vector3(2, 2.8, 2));
  let defaultPos = new THREE.Vector3(5, 4, 6);
  let defaultTarget = new THREE.Vector3(0, 1, 0);
  let modelRadius = 4;

  // --- 3-Axis Bidirectional Clipping State (6 faces: Z-height, Y-depth, X-lateral + Invert!) ---
  let activeSceneClip = null;
  const clipSign = { y: -1, z: -1, x: -1 }; // -1 cuts from max side, +1 cuts from min side (inverted!)
  const sliderPlanes = {
    y: new THREE.Plane(new THREE.Vector3(0, -1, 0), 100),
    z: new THREE.Plane(new THREE.Vector3(0, 0, -1), 100),
    x: new THREE.Plane(new THREE.Vector3(-1, 0, 0), 100),
  };

  function applyClippingPlanes() {
    const planes = [];
    const badgeParts = [];
    if (activeSceneClip) {
      planes.push(activeSceneClip.plane);
      badgeParts.push(activeSceneClip.name);
    }

    const specs = [
      { key: 'y', inputId: 'clipY', valId: 'clipYVal', label: 'Z Altura', min: modelBox.min.y, max: modelBox.max.y, vec: (s) => [0, s, 0] },
      { key: 'z', inputId: 'clipZ', valId: 'clipZVal', label: 'Y Prof.', min: modelBox.min.z, max: modelBox.max.z, vec: (s) => [0, 0, s] },
      { key: 'x', inputId: 'clipX', valId: 'clipXVal', label: 'X Lat.', min: modelBox.min.x, max: modelBox.max.x, vec: (s) => [s, 0, 0] },
    ];

    specs.forEach((sp) => {
      const pct = Number($(sp.inputId).value);
      $(sp.valId).textContent = `${pct}%`;
      if (pct < 100) {
        const sign = clipSign[sp.key];
        const v = sp.vec(sign);
        sliderPlanes[sp.key].normal.set(v[0], v[1], v[2]);
        if (sign < 0) {
          // Keep coords <= cutVal: normal·P + constant >= 0 => -coord + cutVal >= 0
          const cutVal = sp.min + (sp.max - sp.min) * (pct / 100) + 0.02;
          sliderPlanes[sp.key].constant = cutVal;
        } else {
          // Inverted! Keep coords >= cutVal: +coord - cutVal >= 0
          const cutVal = sp.max - (sp.max - sp.min) * (pct / 100) - 0.02;
          sliderPlanes[sp.key].constant = -cutVal;
        }
        planes.push(sliderPlanes[sp.key]);
        badgeParts.push(`${sp.label} ${pct}%${sign > 0 ? ' (inv)' : ''}`);
      }
    });

    renderer.clippingPlanes = planes;
    if (planes.length > 0) {
      $('clipBadgeText').textContent = `Corte: ${badgeParts.join(' + ')}`;
      $('clipActiveBadge').classList.remove('hidden');
    } else {
      $('clipActiveBadge').classList.add('hidden');
    }
  }

  function setSceneClip(spObj) {
    if (!spObj || !spObj.normal || spObj.normal.length !== 3) {
      activeSceneClip = null;
    } else {
      const n = new THREE.Vector3(spObj.normal[0], spObj.normal[1], spObj.normal[2]).normalize();
      activeSceneClip = {
        name: spObj.name || spObj.symbol || 'Corte SketchUp',
        plane: new THREE.Plane(n, Number(spObj.constant || 0)),
      };
    }
    applyClippingPlanes();
  }

  function resetAllClipping() {
    activeSceneClip = null;
    clipSign.y = -1; clipSign.z = -1; clipSign.x = -1;
    $('btnFlipY').classList.remove('active');
    $('btnFlipZ').classList.remove('active');
    $('btnFlipX').classList.remove('active');
    $('clipY').value = '100';
    $('clipZ').value = '100';
    $('clipX').value = '100';
    applyClippingPlanes();
  }

  // Flip buttons for all 3 axes
  [
    ['y', 'btnFlipY', 'clipY'],
    ['z', 'btnFlipZ', 'clipZ'],
    ['x', 'btnFlipX', 'clipX'],
  ].forEach(([axis, btnId, sliderId]) => {
    $(btnId).onclick = () => {
      clipSign[axis] = -clipSign[axis];
      $(btnId).classList.toggle('active', clipSign[axis] > 0);
      if (Number($(sliderId).value) === 100) $(sliderId).value = '65';
      applyClippingPlanes();
    };
  });

  ['clipY', 'clipZ', 'clipX'].forEach((id) => {
    $(id).addEventListener('input', applyClippingPlanes);
  });

  // Quick 1-click architectural cut presets
  $('btnPresetNoRoof').onclick = () => { resetAllClipping(); $('clipY').value = '82'; applyClippingPlanes(); };
  $('btnPresetFront').onclick = () => { resetAllClipping(); $('clipZ').value = '62'; applyClippingPlanes(); };
  $('btnPresetSide').onclick = () => { resetAllClipping(); $('clipX').value = '62'; applyClippingPlanes(); };
  $('btnClipReset').onclick = resetAllClipping;
  $('btnClearClipQuick').onclick = resetAllClipping;

  // --- Smooth Camera Flight ---
  let flight = null;
  function flyToCamera(eyeArr, targetArr, fov, durationMs = 800, spObj = undefined, badgeLabel = null) {
    if (spObj !== undefined) setSceneClip(spObj);
    if (badgeLabel) $('viewerSceneBadge').textContent = badgeLabel;
    flight = {
      startTime: performance.now(),
      duration: Math.max(150, durationMs),
      fromPos: camera.position.clone(),
      toPos: new THREE.Vector3(eyeArr[0], eyeArr[1], eyeArr[2]),
      fromTgt: controls.target.clone(),
      toTgt: new THREE.Vector3(targetArr[0], targetArr[1], targetArr[2]),
      fromFov: camera.fov,
      toFov: fov || 52,
    };
  }

  function easeInOutCubic(t) {
    return t < 0.5 ? 4 * t * t * t : 1 - Math.pow(-2 * t + 2, 3) / 2;
  }

  // --- Auto-Tour + WebM Video Recorder ---
  const camList = Array.isArray(cameras) ? cameras : [];
  const tourSpeeds = [0.5, 1, 2];
  let tourSpeedIdx = 1;
  let tourPlaying = false;
  let tourElapsed = 0;
  let tourLastTs = 0;
  let tourActiveStep = -1;

  function updateTourUI(labelText, pct) {
    $('tourLabel').textContent = labelText;
    $('tourFill').style.width = `${Math.max(0, Math.min(100, pct))}%`;
    $('btnTourPlay').innerHTML = tourPlaying ? '&#9208; Pausar' : '&#9654; Iniciar Recorrido';
  }

  function stopTour(silent = false) {
    if (!tourPlaying) return;
    tourPlaying = false;
    updateTourUI('Recorrido en pausa', parseFloat($('tourFill').style.width) || 0);
    if (!silent) showToast('Recorrido pausado.');
  }

  function startTour() {
    flight = null;
    tourPlaying = true;
    tourLastTs = performance.now();
    updateTourUI(camList.length >= 2 ? `Escena 1/${camList.length} — ${camList[0].name}` : 'Recorrido orbital 360°', 0);
  }

  $('btnTourPlay').onclick = () => (tourPlaying ? stopTour(true) : startTour());
  $('btnTourSpeed').onclick = () => {
    tourSpeedIdx = (tourSpeedIdx + 1) % tourSpeeds.length;
    $('btnTourSpeed').textContent = `${tourSpeeds[tourSpeedIdx]}x`;
  };
  controls.addEventListener('start', () => { flight = null; if (tourPlaying) stopTour(false); });

  let mediaRecorder = null;
  let recordedChunks = [];
  $('btnRecordVideo').onclick = () => {
    if (mediaRecorder && mediaRecorder.state === 'recording') {
      mediaRecorder.stop();
      return;
    }
    if (typeof canvas.captureStream !== 'function' || typeof MediaRecorder === 'undefined') {
      showToast('Tu navegador no soporta grabacion de video WebM.');
      return;
    }
    try {
      const stream = canvas.captureStream(30);
      const mime = MediaRecorder.isTypeSupported('video/webm;codecs=vp9') ? 'video/webm;codecs=vp9' : 'video/webm';
      recordedChunks = [];
      mediaRecorder = new MediaRecorder(stream, { mimeType: mime, videoBitsPerSecond: 4_500_000 });
      mediaRecorder.ondataavailable = (ev) => { if (ev.data && ev.data.size > 0) recordedChunks.push(ev.data); };
      mediaRecorder.onstop = () => {
        $('btnRecordVideo').classList.remove('rec-live');
        $('btnRecordVideo').textContent = 'Grabar Video';
        if (recordedChunks.length) {
          const blob = new Blob(recordedChunks, { type: 'video/webm' });
          const url = URL.createObjectURL(blob);
          const a = document.createElement('a');
          a.href = url;
          a.download = `${slug || 'proyecto'}_recorrido_3d.webm`;
          a.click();
          setTimeout(() => URL.revokeObjectURL(url), 4000);
          showToast('Video WebM descargado.');
        }
      };
      mediaRecorder.start();
      $('btnRecordVideo').classList.add('rec-live');
      $('btnRecordVideo').textContent = 'Detener Video';
      if (!tourPlaying) startTour();
      showToast('Grabando recorrido 3D...');
    } catch {
      showToast('No se pudo iniciar la grabacion.');
    }
  };

  function resize() {
    const w = wrap.clientWidth;
    const h = wrap.clientHeight;
    if (!w || !h) return;
    camera.aspect = w / h;
    camera.updateProjectionMatrix();
    renderer.setSize(w, h, false);
  }
  resize();
  window.addEventListener('resize', resize);
  const ro = new ResizeObserver(resize);
  ro.observe(wrap);

  const loader = new GLTFLoader();
  loader.load(
    glbUrl,
    (gltf) => {
      loadedRoot = gltf.scene;
      scene.add(loadedRoot);
      modelBox = new THREE.Box3().setFromObject(loadedRoot);
      const center = modelBox.getCenter(new THREE.Vector3());
      const size = modelBox.getSize(new THREE.Vector3());
      modelRadius = Math.max(size.x, size.y, size.z, 2.0);
      defaultTarget.copy(center);
      defaultPos.set(center.x + modelRadius * 1.1, center.y + modelRadius * 0.85, center.z + modelRadius * 1.15);
      camera.position.copy(defaultPos);
      controls.target.copy(defaultTarget);
      controls.update();
      $('viewerLoading').classList.add('hidden');
    },
    undefined,
    () => { $('viewerLoading').textContent = 'No se pudo cargar el modelo 3D.'; }
  );

  // Single-row horizontal camera strip inside Dock -> Escenas
  const camBar = $('cameraBar');
  camBar.innerHTML = '';
  const generalBtn = document.createElement('button');
  generalBtn.type = 'button';
  generalBtn.className = 'btn sm active';
  generalBtn.textContent = 'Vista general';
  generalBtn.onclick = () => {
    stopTour(true);
    camBar.querySelectorAll('.btn').forEach((x) => x.classList.remove('active'));
    generalBtn.classList.add('active');
    resetAllClipping();
    flyToCamera([defaultPos.x, defaultPos.y, defaultPos.z], [defaultTarget.x, defaultTarget.y, defaultTarget.z], 48, 700, null, 'Vista general');
  };
  camBar.appendChild(generalBtn);

  camList.forEach((c, idx) => {
    const b = document.createElement('button');
    b.type = 'button';
    b.className = 'btn sm';
    b.dataset.camIdx = String(idx);
    const hasCut = Boolean(c.section_plane && c.section_plane.normal);
    b.textContent = hasCut ? `Corte: ${c.name || idx + 1}` : (c.name || `Escena ${idx + 1}`);
    b.onclick = () => {
      stopTour(true);
      camBar.querySelectorAll('.btn').forEach((x) => x.classList.remove('active'));
      b.classList.add('active');
      flyToCamera(c.eye, c.target, c.fov || 54, 800, hasCut ? c.section_plane : null, c.name || `Escena ${idx + 1}`);
    };
    camBar.appendChild(b);
  });

  // Named SketchUp SectionPlane presets inside Cortes 3D dock
  const presetWrap = $('clipScenePresets');
  presetWrap.innerHTML = '';
  (sectionPlanes || []).forEach((sp) => {
    const pb = document.createElement('button');
    pb.type = 'button';
    pb.className = 'btn sm subtle';
    pb.textContent = sp.name || sp.symbol || 'Corte SKP';
    pb.onclick = () => setSceneClip(sp);
    presetWrap.appendChild(pb);
  });

  $('btnResetCam').onclick = () => generalBtn.click();
  $('btnTopCam').onclick = () => {
    stopTour(true);
    camBar.querySelectorAll('.btn').forEach((x) => x.classList.remove('active'));
    flyToCamera([defaultTarget.x, defaultTarget.y + modelRadius * 1.75, defaultTarget.z + 0.01], [defaultTarget.x, defaultTarget.y, defaultTarget.z], 45, 700, undefined, 'Planta cenital');
  };
  let wireOn = false;
  $('btnWireframe').onclick = () => {
    wireOn = !wireOn;
    $('btnWireframe').classList.toggle('active', wireOn);
    loadedRoot?.traverse((o) => { if (o.isMesh && o.material) o.material.wireframe = wireOn; });
  };
  $('btnFullscreen').onclick = () => {
    if (!document.fullscreenElement) wrap.requestFullscreen?.();
    else document.exitFullscreen?.();
  };

  // --- Multi-Floor + 3D Hotspots ---
  let activeFloorFilter = null;
  let activeRoomName = null;
  let hotspotsVisible = true;
  const hotspotLayer = $('hotspotLayer');
  const hotspotEntries = [];
  const _projVec = new THREE.Vector3();

  function getObjectFloor(obj) {
    if (obj.userData && obj.userData.floor) return String(obj.userData.floor).trim();
    if (obj.name && obj.name.includes('|')) return obj.name.split('|')[0].trim();
    if (obj.parent && obj.parent !== loadedRoot) return getObjectFloor(obj.parent);
    return 'Piso 1';
  }

  function rebuildHotspots() {
    hotspotLayer.innerHTML = '';
    hotspotEntries.length = 0;
    const validRooms = (rooms || []).filter((r) => Array.isArray(r.position_3d) && r.position_3d.length === 3);
    if (validRooms.length > 0) {
      $('btnHotspotsToggle').classList.remove('hidden');
      $('btnHotspotsToggle').classList.toggle('active', hotspotsVisible);
    }
    validRooms.forEach((rm) => {
      const btn = document.createElement('button');
      btn.type = 'button';
      btn.className = 'hotspot-pin' + (activeRoomName === rm.name ? ' active' : '');
      btn.innerHTML = `<span class="hotspot-dot"></span><span>${escapeHtml(rm.name)}</span>`;
      btn.onclick = (e) => { e.stopPropagation(); onHotspotClick?.(rm); };
      hotspotLayer.appendChild(btn);
      hotspotEntries.push({ room: rm, el: btn, vec: new THREE.Vector3(...rm.position_3d) });
    });
  }
  rebuildHotspots();

  $('btnHotspotsToggle').onclick = () => {
    hotspotsVisible = !hotspotsVisible;
    $('btnHotspotsToggle').classList.toggle('active', hotspotsVisible);
    hotspotLayer.classList.toggle('hidden', !hotspotsVisible);
  };

  function updateHotspotPositions() {
    if (!hotspotsVisible || !hotspotEntries.length) return;
    const w = wrap.clientWidth;
    const h = wrap.clientHeight;
    if (!w || !h) return;
    hotspotEntries.forEach((entry) => {
      const floorOk = !activeFloorFilter || !entry.room.floor || entry.room.floor.toLowerCase() === activeFloorFilter.toLowerCase();
      if (!floorOk) { entry.el.style.display = 'none'; return; }
      _projVec.copy(entry.vec).project(camera);
      if (_projVec.z > 1 || _projVec.x < -1.05 || _projVec.x > 1.05 || _projVec.y < -1.05 || _projVec.y > 1.05) {
        entry.el.style.display = 'none';
        return;
      }
      entry.el.style.display = 'inline-flex';
      entry.el.style.left = `${((_projVec.x + 1) * 0.5) * w}px`;
      entry.el.style.top = `${((-_projVec.y + 1) * 0.5) * h}px`;
      entry.el.classList.toggle('active', Boolean(activeRoomName && entry.room.name === activeRoomName));
    });
  }

  function applyFloorFilter(floorName) {
    activeFloorFilter = floorName || null;
    camBar.querySelectorAll('[data-cam-idx]').forEach((btn) => {
      const c = camList[Number(btn.dataset.camIdx)];
      const match = !activeFloorFilter || !c?.floor || c.floor.toLowerCase() === activeFloorFilter.toLowerCase();
      btn.style.display = match ? 'inline-flex' : 'none';
    });
    if (!loadedRoot) return;
    const floorBox = new THREE.Box3();
    let anyVis = false;
    loadedRoot.traverse((obj) => {
      if (!obj.isMesh) return;
      const show = !activeFloorFilter || getObjectFloor(obj).toLowerCase() === activeFloorFilter.toLowerCase();
      obj.visible = show;
      if (show) { floorBox.expandByObject(obj); anyVis = true; }
    });
    if (anyVis) {
      const ctr = floorBox.getCenter(new THREE.Vector3());
      const sz = floorBox.getSize(new THREE.Vector3());
      const rad = Math.max(sz.x, sz.y, sz.z, 2.0);
      flyToCamera([ctr.x + rad * 1.05, ctr.y + rad * 0.85, ctr.z + rad * 1.1], [ctr.x, ctr.y, ctr.z], 50, 700, undefined, activeFloorFilter || 'Vista general');
    }
  }

  function focusRoomIn3D(room) {
    stopTour(true);
    activeRoomName = room ? room.name : null;
    if (room?.floor && activeFloorFilter && room.floor.toLowerCase() !== activeFloorFilter.toLowerCase()) {
      applyFloorFilter(room.floor);
    }
    if (room && Array.isArray(room.eye) && Array.isArray(room.target)) {
      flyToCamera(room.eye, room.target, room.fov || 54, 800, room.section_plane || null, room.name);
    } else if (room && Array.isArray(room.position_3d)) {
      const [px, py, pz] = room.position_3d;
      flyToCamera([px + 2.4, py + 1.6, pz + 2.4], [px, py, pz], 54, 800, room.section_plane || null, room.name);
    }
  }

  viewerApi = {
    setFloorFilter: applyFloorFilter,
    focusRoom: focusRoomIn3D,
    setTheme: sync3DTheme,
    resize,
  };

  function animate(now) {
    requestAnimationFrame(animate);
    if (flight) {
      const t = Math.min(1, (now - flight.startTime) / flight.duration);
      const e = easeInOutCubic(t);
      camera.position.lerpVectors(flight.fromPos, flight.toPos, e);
      controls.target.lerpVectors(flight.fromTgt, flight.toTgt, e);
      camera.fov = flight.fromFov + (flight.toFov - flight.fromFov) * e;
      camera.updateProjectionMatrix();
      if (t >= 1) flight = null;
    }
    if (tourPlaying) {
      const dt = Math.min(0.1, (now - (tourLastTs || now)) / 1000) * tourSpeeds[tourSpeedIdx];
      tourLastTs = now;
      tourElapsed += dt;
      if (camList.length >= 2) {
        const segTravel = 3.2;
        const segHold = 1.4;
        const segTotal = segTravel + segHold;
        const totalDur = camList.length * segTotal;
        const loopT = tourElapsed % totalDur;
        const idx = Math.floor(loopT / segTotal);
        const nextIdx = (idx + 1) % camList.length;
        const localT = loopT - idx * segTotal;
        const cA = camList[idx];
        const cB = camList[nextIdx];
        if (idx !== tourActiveStep) {
          tourActiveStep = idx;
          setSceneClip(cA.section_plane || null);
          $('viewerSceneBadge').textContent = cA.name || `Escena ${idx + 1}`;
        }
        if (localT <= segHold) {
          camera.position.set(...cA.eye);
          controls.target.set(...cA.target);
          camera.fov = cA.fov || 54;
          camera.updateProjectionMatrix();
        } else {
          const u = easeInOutCubic((localT - segHold) / segTravel);
          camera.position.set(
            cA.eye[0] + (cB.eye[0] - cA.eye[0]) * u,
            cA.eye[1] + (cB.eye[1] - cA.eye[1]) * u,
            cA.eye[2] + (cB.eye[2] - cA.eye[2]) * u
          );
          controls.target.set(
            cA.target[0] + (cB.target[0] - cA.target[0]) * u,
            cA.target[1] + (cB.target[1] - cA.target[1]) * u,
            cA.target[2] + (cB.target[2] - cA.target[2]) * u
          );
          camera.fov = (cA.fov || 54) + ((cB.fov || 54) - (cA.fov || 54)) * u;
          camera.updateProjectionMatrix();
        }
        updateTourUI(`Escena ${idx + 1}/${camList.length} — ${cA.name}`, (loopT / totalDur) * 100);
      } else {
        const orbitDur = 18.0;
        const ang = ((tourElapsed % orbitDur) / orbitDur) * Math.PI * 2;
        const r = modelRadius * 1.45;
        camera.position.set(defaultTarget.x + Math.cos(ang) * r, defaultTarget.y + modelRadius * 0.72, defaultTarget.z + Math.sin(ang) * r);
        controls.target.copy(defaultTarget);
        updateTourUI('Recorrido orbital 360°', ((tourElapsed % orbitDur) / orbitDur) * 100);
      }
    }
    controls.update();
    renderer.render(scene, camera);
    updateHotspotPositions();
  }
  requestAnimationFrame(animate);
  return viewerApi;
}

// =============================================================================
// 4. RENDERS GALLERY + GUARANTEED DAY/NIGHT COMPARISON SLIDER + FREE PAIR PICKERS
// =============================================================================

let compareSliderBound = false;
let currentSplitPct = 50;

function bindCompareSliderOnce() {
  if (compareSliderBound) return;
  compareSliderBound = true;
  const box = $('compareBox');
  const topWrap = $('cmpTopWrap');
  const handle = $('cmpHandle');
  let dragging = false;

  function applySplit(p) {
    currentSplitPct = Math.max(4, Math.min(96, p));
    topWrap.style.width = `${currentSplitPct}%`;
    $('cmpLeftImg').style.width = `${10000 / currentSplitPct}%`;
    handle.style.left = `${currentSplitPct}%`;
  }
  window._applyCompareSplit = applySplit;
  window._refreshCompareSplit = () => applySplit(currentSplitPct);

  function moveFromClientX(cx) {
    const rect = box.getBoundingClientRect();
    if (!rect.width) return;
    applySplit(((cx - rect.left) / rect.width) * 100);
  }
  box.addEventListener('pointerdown', (e) => {
    dragging = true;
    box.setPointerCapture?.(e.pointerId);
    moveFromClientX(e.clientX);
  });
  box.addEventListener('pointermove', (e) => { if (dragging) moveFromClientX(e.clientX); });
  box.addEventListener('pointerup', () => { dragging = false; });
  box.addEventListener('pointercancel', () => { dragging = false; });
}

function classifyRenderMode(r) {
  if (r.mode) return r.mode.toLowerCase();
  const text = `${r.label || ''} ${r.filename || ''}`.toLowerCase();
  if (/noche|night|nocturn|gamer|rgb|led|calid|fri[ao]|evening|dark|atardecer/.test(text)) return 'night';
  if (/d[ií]a|day|natural|sol|ma[ñn]ana|diurn|luz/.test(text)) return 'day';
  return 'other';
}

function inferSceneKey(r, idx) {
  if (r.scene) return r.scene.trim();
  const raw = (r.label || r.filename || `Vista ${idx + 1}`)
    .replace(/\.(png|jpe?g|webp)$/i, '')
    .replace(/[_-]+/g, ' ')
    .replace(/\b(v\d+|final|hd|4k|render|dia|d[ií]a|day|natural|noche|night|nocturna|c[aá]lida|calida|fr[ií]a|fria|gamer|rgb|tarde|atardecer|luz|iluminaci[oó]n|madera|clara|oscura|variante)\b/gi, '')
    .replace(/\s+/g, ' ')
    .trim();
  return raw || `Vista ${idx + 1}`;
}

function groupRendersByScene(renders) {
  const map = new Map();
  const ordered = [];
  renders.forEach((r, idx) => {
    const mode = classifyRenderMode(r);
    const keyRaw = inferSceneKey(r, idx);
    const keyNorm = keyRaw.toLowerCase();
    if (!map.has(keyNorm)) {
      const grp = { title: keyRaw, day: null, night: null, items: [] };
      map.set(keyNorm, grp);
      ordered.push(grp);
    }
    const grp = map.get(keyNorm);
    const item = { ...r, _mode: mode, _flatIdx: idx };
    grp.items.push(item);
    if (mode === 'day' && !grp.day) grp.day = item;
    else if (mode === 'night' && !grp.night) grp.night = item;
  });
  return ordered;
}

function initRenderGallery(renders) {
  if (!renders || !renders.length) return;
  $('navTabRenders').classList.remove('hidden');
  $('mobTabRenders').classList.remove('hidden');
  $('cntRenders').textContent = String(renders.length);
  bindCompareSliderOnce();

  const flatItems = renders.map((r, idx) => ({ ...r, _mode: classifyRenderMode(r), _flatIdx: idx }));
  const groups = groupRendersByScene(renders);

  let activeGroupIdx = 0;
  let activeViewMode = flatItems.length >= 2 ? 'compare' : 'single';
  let activeItem = groups[0]?.day || flatItems[0];
  let cmpLeftIdx = 0;
  let cmpRightIdx = flatItems.length > 1 ? 1 : 0;

  // Populate free Left / Right pickers so the user can ALWAYS compare ANY two renders (e.g. Day vs Night)!
  const selL = $('selCompareLeft');
  const selR = $('selCompareRight');
  selL.innerHTML = '';
  selR.innerHTML = '';
  flatItems.forEach((it, idx) => {
    const tag = it._mode === 'day' ? ' [Dia]' : it._mode === 'night' ? ' [Noche]' : '';
    const txt = `${it.label || `Render ${idx + 1}`}${tag}`;
    const o1 = new Option(txt, String(idx));
    const o2 = new Option(txt, String(idx));
    selL.add(o1);
    selR.add(o2);
  });

  function pickDefaultPairForGroup(grp) {
    if (grp && grp.day && grp.night) {
      cmpLeftIdx = grp.day._flatIdx;
      cmpRightIdx = grp.night._flatIdx;
      return;
    }
    if (grp && grp.items.length >= 2) {
      cmpLeftIdx = grp.items[0]._flatIdx;
      cmpRightIdx = grp.items[1]._flatIdx;
      return;
    }
    // Fallback across project: pair current render with the first render of opposite Day/Night mode!
    const anchor = grp?.items?.[0] || flatItems[0];
    cmpLeftIdx = anchor._flatIdx;
    const opp = flatItems.find((x) => x._flatIdx !== anchor._flatIdx && ((anchor._mode === 'day' && x._mode === 'night') || (anchor._mode === 'night' && x._mode === 'day')))
      || flatItems.find((x) => x._flatIdx !== anchor._flatIdx);
    cmpRightIdx = opp ? opp._flatIdx : anchor._flatIdx;
  }
  pickDefaultPairForGroup(groups[0]);

  function renderActiveStage() {
    const grp = groups[activeGroupIdx] || groups[0];
    const canCompare = flatItems.length >= 2;
    if (!activeItem) activeItem = grp.day || grp.items[0];
    if (activeViewMode === 'compare' && !canCompare) activeViewMode = 'single';

    $('activeSceneTitle').textContent = `${grp.title} — ${grp.items.length} ${grp.items.length === 1 ? 'imagen' : 'variantes'}`;

    $('btnModeCompare').classList.toggle('hidden', !canCompare);
    $('btnModeDay').classList.toggle('hidden', !grp.day);
    $('btnModeNight').classList.toggle('hidden', !grp.night);
    $('btnCompareFullscreen')?.classList.toggle('hidden', !(activeViewMode === 'compare' && canCompare));
    $('btnModeCompare').classList.toggle('active', activeViewMode === 'compare');
    $('btnModeDay').classList.toggle('active', activeViewMode === 'single' && grp.day && activeItem.url === grp.day.url);
    $('btnModeNight').classList.toggle('active', activeViewMode === 'single' && grp.night && activeItem.url === grp.night.url);

    // Show free Left/Right comparison pickers when comparing, plus variant pills for current scene
    const showPickers = activeViewMode === 'compare' && canCompare;
    $('comparePickers').classList.toggle('hidden', !showPickers);
    selL.value = String(cmpLeftIdx);
    selR.value = String(cmpRightIdx);

    const pillsWrap = $('variantPills');
    pillsWrap.innerHTML = '';
    if (grp.items.length > 1) {
      grp.items.forEach((it) => {
        const pb = document.createElement('button');
        pb.type = 'button';
        pb.className = 'btn sm subtle' + (activeViewMode === 'single' && activeItem.url === it.url ? ' active' : '');
        pb.textContent = it.label || 'Variante';
        pb.onclick = () => {
          activeViewMode = 'single';
          activeItem = it;
          renderActiveStage();
        };
        pillsWrap.appendChild(pb);
      });
    }
    $('compareToolbar').classList.toggle('hidden', !showPickers && grp.items.length <= 1);

    if (activeViewMode === 'compare' && canCompare) {
      const leftItem = flatItems[cmpLeftIdx] || flatItems[0];
      const rightItem = flatItems[cmpRightIdx] || flatItems[1] || flatItems[0];
      $('singleRenderBox').classList.add('hidden');
      $('compareBox').classList.remove('hidden');
      $('cmpLeftImg').src = leftItem.url;
      $('cmpRightImg').src = rightItem.url;
      $('cmpLeftTag').textContent = leftItem.label || 'Dia';
      $('cmpRightTag').textContent = rightItem.label || 'Noche';
      window._applyCompareSplit?.(50);
    } else {
      $('compareBox').classList.add('hidden');
      $('singleRenderBox').classList.remove('hidden');
      $('singleRenderImg').src = activeItem.url;
      $('singleRenderImg').alt = activeItem.label || 'Render';
    }

    $('renderThumbs').querySelectorAll('.thumb-card').forEach((card, i) => {
      card.classList.toggle('active', i === activeGroupIdx);
    });
  }

  selL.addEventListener('change', () => {
    cmpLeftIdx = Number(selL.value);
    activeViewMode = 'compare';
    renderActiveStage();
  });
  selR.addEventListener('change', () => {
    cmpRightIdx = Number(selR.value);
    activeViewMode = 'compare';
    renderActiveStage();
  });

  $('btnModeCompare').onclick = () => { activeViewMode = 'compare'; renderActiveStage(); };
  $('btnModeDay').onclick = () => {
    const grp = groups[activeGroupIdx];
    if (grp?.day) { activeItem = grp.day; activeViewMode = 'single'; renderActiveStage(); }
  };
  $('btnModeNight').onclick = () => {
    const grp = groups[activeGroupIdx];
    if (grp?.night) { activeItem = grp.night; activeViewMode = 'single'; renderActiveStage(); }
  };

  $('btnCompareFullscreen')?.addEventListener('click', () => {
    const box = $('compareBox');
    if (!box) return;
    if (!document.fullscreenElement) box.requestFullscreen?.().catch(() => {});
    else document.exitFullscreen?.();
  });
  document.addEventListener('fullscreenchange', () => {
    requestAnimationFrame(() => window._refreshCompareSplit?.());
  });

  // Thumbnail strip by scene/room
  const strip = $('renderThumbs');
  strip.innerHTML = '';
  groups.forEach((grp, gIdx) => {
    const cover = grp.day || grp.items[0];
    const card = document.createElement('div');
    card.className = 'thumb-card';
    const badge = grp.day && grp.night
      ? '<span class="thumb-badge">Dia / Noche</span>'
      : grp.items.length > 1
        ? `<span class="thumb-badge">${grp.items.length} vistas</span>`
        : '';
    card.innerHTML = `${badge}<img src="${cover.url}" alt="${escapeHtml(grp.title)}" loading="lazy" /><div class="cap">${escapeHtml(grp.title)}</div>`;
    card.onclick = () => {
      activeGroupIdx = gIdx;
      activeItem = grp.day || grp.items[0];
      pickDefaultPairForGroup(grp);
      activeViewMode = (grp.day && grp.night) || grp.items.length >= 2 ? 'compare' : 'single';
      renderActiveStage();
    };
    strip.appendChild(card);
  });

  // Native <dialog> Full-Viewport Lightbox
  const dlg = $('lightboxDialog');
  let lbFlatIdx = 0;

  function showLightboxAt(idx) {
    lbFlatIdx = (idx + flatItems.length) % flatItems.length;
    const item = flatItems[lbFlatIdx];
    $('lbImg').src = item.url;
    $('lbCaption').textContent = `${item.label || 'Render'} (${lbFlatIdx + 1}/${flatItems.length})`;
    $('lbDownload').href = item.url;
    $('lbDownload').download = item.filename || 'render.png';

    const grp = groups.find((g) => g.items.some((x) => x._flatIdx === lbFlatIdx));
    const pairBtn = $('lbToggleMode');
    if (grp && grp.day && grp.night) {
      const isNight = grp.night._flatIdx === lbFlatIdx;
      pairBtn.textContent = isNight ? 'Ver Dia' : 'Ver Noche';
      pairBtn.classList.remove('hidden');
      pairBtn.onclick = () => showLightboxAt(isNight ? grp.day._flatIdx : grp.night._flatIdx);
    } else {
      pairBtn.classList.add('hidden');
    }
    if (!dlg.open) dlg.showModal();
  }

  // Optional Full-Bleed Architectural Cover Banner -> click opens fullscreen lightbox
  const heroCover = $('heroCover');
  const firstCover = groups[0]?.day || groups[0]?.items?.[0];
  if (heroCover && firstCover) {
    $('heroCoverImg').src = firstCover.url;
    $('heroCoverImg').alt = firstCover.label || 'Portada del proyecto';
    $('heroCoverCaption').textContent = firstCover.label || groups[0].title || 'Vista principal';
    heroCover.classList.remove('hidden');
    const openCover = () => showLightboxAt(firstCover._flatIdx || 0);
    heroCover.onclick = openCover;
    heroCover.onkeydown = (e) => {
      if (e.key === 'Enter' || e.key === ' ') {
        e.preventDefault();
        openCover();
      }
    };
  }

  $('btnOpenLightbox').onclick = () => showLightboxAt(activeViewMode === 'compare' ? cmpLeftIdx : (activeItem?._flatIdx || 0));
  $('singleRenderBox').onclick = () => showLightboxAt(activeItem?._flatIdx || 0);
  $('lbPrev').onclick = () => showLightboxAt(lbFlatIdx - 1);
  $('lbNext').onclick = () => showLightboxAt(lbFlatIdx + 1);
  $('lbClose').onclick = () => dlg.close();
  dlg.addEventListener('keydown', (e) => {
    if (e.key === 'ArrowLeft') showLightboxAt(lbFlatIdx - 1);
    if (e.key === 'ArrowRight') showLightboxAt(lbFlatIdx + 1);
  });

  renderActiveStage();

  galleryApi = {
    filterBy({ floor = null, room = null } = {}) {
      const flNorm = floor ? floor.toLowerCase() : null;
      const rmNorm = room ? room.toLowerCase() : null;
      const cards = $('renderThumbs').querySelectorAll('.thumb-card');
      let firstMatch = -1;
      let matchCount = 0;
      groups.forEach((grp, idx) => {
        const floorOk = !flNorm || grp.items.some((it) => (it.floor || '').toLowerCase() === flNorm);
        const roomOk = !rmNorm || grp.title.toLowerCase().includes(rmNorm) || grp.items.some((it) =>
          (it.room || '').toLowerCase() === rmNorm || (it.scene || '').toLowerCase().includes(rmNorm) || (it.label || '').toLowerCase().includes(rmNorm)
        );
        const ok = floorOk && roomOk;
        if (ok) { matchCount += 1; if (firstMatch === -1) firstMatch = idx; }
        if (cards[idx]) cards[idx].style.display = ok ? '' : 'none';
      });
      if (matchCount === 0) {
        cards.forEach((c) => { c.style.display = ''; });
      } else if (firstMatch >= 0 && firstMatch !== activeGroupIdx) {
        activeGroupIdx = firstMatch;
        pickDefaultPairForGroup(groups[firstMatch]);
        activeItem = groups[firstMatch].day || groups[firstMatch].items[0];
        renderActiveStage();
      }
    },
  };
}

// =============================================================================
// 5. PLANS, BUDGET, MELAMINE, SPATIAL EXPLORER & FEEDBACK
// =============================================================================

function initPlans(plans) {
  if (!plans || !plans.length) return;
  $('navTabPlans').classList.remove('hidden');
  $('mobTabPlans').classList.remove('hidden');
  $('cntPlans').textContent = String(plans.length);

  $('btnPdfFullscreen')?.addEventListener('click', () => {
    const stage = $('pdfStage');
    if (!stage) return;
    if (!document.fullscreenElement) stage.requestFullscreen?.().catch(() => {});
    else document.exitFullscreen?.();
  });

  const tabs = $('planTabs');
  tabs.innerHTML = '';

  function openPlan(idx) {
    const p = plans[idx];
    if (!p) return;
    $('pdfFrame').src = p.url;
    $('pdfDownloadBtn').href = p.url;
    $('pdfDownloadBtn').download = p.filename || 'plano.pdf';
    $('pdfOpenNewBtn').href = p.url;
    $('pdfMobileBtn').href = p.url;
    tabs.querySelectorAll('.btn').forEach((b, i) => b.classList.toggle('active', i === idx));
  }

  plans.forEach((p, idx) => {
    const b = document.createElement('button');
    b.type = 'button';
    b.className = 'btn sm';
    b.textContent = p.label || `Lamina ${idx + 1}`;
    b.onclick = () => openPlan(idx);
    tabs.appendChild(b);
  });
  openPlan(0);

  plansApi = {
    filterByFloor(floorName) {
      const flNorm = floorName ? floorName.toLowerCase() : null;
      const btns = tabs.querySelectorAll('.btn');
      let firstIdx = -1;
      let matched = 0;
      plans.forEach((p, idx) => {
        const ok = !flNorm || !p.floor || p.floor.toLowerCase() === flNorm;
        if (ok) { matched += 1; if (firstIdx === -1) firstIdx = idx; }
        if (btns[idx]) btns[idx].style.display = ok ? '' : 'none';
      });
      if (matched === 0) btns.forEach((b) => { b.style.display = ''; });
      else if (firstIdx >= 0) openPlan(firstIdx);
    },
  };
}

function initBudgetAndMelamine(manifest) {
  let hasCosts = false;
  if (manifest.budget) {
    hasCosts = true;
    $('secBudget').classList.remove('hidden');
    const sym = manifest.budget.currency_symbol || 'S/';
    $('budgetTotalPill').textContent = `Total: ${sym} ${Number(manifest.budget.grand_total || 0).toFixed(2)}`;
    const boq = manifest.boq_summary || {};
    const metrics = [];
    if (boq.floor_area_m2) metrics.push(['Area Piso', `${Number(boq.floor_area_m2).toFixed(2)} m²`]);
    if (boq.walls_net_paint_area_m2) metrics.push(['Muros Pintura', `${Number(boq.walls_net_paint_area_m2).toFixed(2)} m²`]);
    if (boq.baseboard_perimeter_ml) metrics.push(['Zocalo', `${Number(boq.baseboard_perimeter_ml).toFixed(2)} ml`]);
    if (manifest.budget.subtotal) metrics.push(['Subtotal', `${sym} ${Number(manifest.budget.subtotal).toFixed(2)}`]);
    $('boqMetrics').innerHTML = metrics.map(([k, v]) => `<div class="metric-box"><div class="k">${k}</div><div class="v">${v}</div></div>`).join('');
    $('budgetTbody').innerHTML = (manifest.budget.line_items || []).map((it) => `
      <tr>
        <td>${escapeHtml(it.item)}</td>
        <td>${escapeHtml(it.unit)}</td>
        <td class="num">${Number(it.quantity).toFixed(2)}</td>
        <td class="num">${sym} ${Number(it.unit_price).toFixed(2)}</td>
        <td class="num"><strong>${sym} ${Number(it.subtotal).toFixed(2)}</strong></td>
      </tr>
    `).join('');
  }
  if (manifest.melamine) {
    hasCosts = true;
    $('secMelamine').classList.remove('hidden');
    const m = manifest.melamine;
    const stats = [
      ['Planchas 18 mm', `${m.sheets_melamina_18mm || 0} und`],
      ['Aprovechamiento', `${m.sheet_utilization_pct || 0}%`],
      ['Tapacanto 2 mm', `${m.edge_band_2mm_ml || 0} ml`],
      ['Piezas Totales', `${m.total_pieces || 0}`],
    ];
    $('melMetrics').innerHTML = stats.map(([k, v]) => `<div class="metric-box"><div class="k">${k}</div><div class="v">${v}</div></div>`).join('');
    if (m.diagram_url) {
      $('melDiagram').src = m.diagram_url;
      $('melDiagram').classList.remove('hidden');
    }
  }
  if (hasCosts) {
    $('navTabCosts').classList.remove('hidden');
    $('mobTabCosts').classList.remove('hidden');
  }
}

function initSpatialExplorer(floors = [], rooms = []) {
  const hasFloors = Array.isArray(floors) && floors.length > 1;
  const hasRooms = Array.isArray(rooms) && rooms.length > 0;
  if (!hasFloors && !hasRooms) return;

  $('dockTabSpatial').classList.remove('hidden');
  let selectedFloor = null;
  let selectedRoom = null;

  function renderFloorBtns() {
    if (!hasFloors) return;
    $('floorRow').classList.remove('hidden');
    const wrap = $('floorBtns');
    wrap.innerHTML = '';
    const mk = (label, val) => {
      const b = document.createElement('button');
      b.type = 'button';
      b.className = 'btn sm' + (selectedFloor === val ? ' active' : '');
      b.textContent = label;
      b.onclick = () => {
        selectedFloor = val;
        selectedRoom = null;
        renderFloorBtns();
        renderRoomBtns();
        viewerApi?.setFloorFilter?.(val);
        galleryApi?.filterBy?.({ floor: val, room: null });
        plansApi?.filterByFloor?.(val);
      };
      return b;
    };
    wrap.appendChild(mk('Todos los niveles', null));
    floors.forEach((f) => wrap.appendChild(mk(f, f)));
  }

  function renderRoomBtns() {
    if (!hasRooms) return;
    $('roomRow').classList.remove('hidden');
    const wrap = $('roomBtns');
    wrap.innerHTML = '';
    const filtered = selectedFloor ? rooms.filter((r) => !r.floor || r.floor.toLowerCase() === selectedFloor.toLowerCase()) : rooms;
    const allBtn = document.createElement('button');
    allBtn.type = 'button';
    allBtn.className = 'btn sm' + (!selectedRoom ? ' active' : '');
    allBtn.textContent = 'Todos';
    allBtn.onclick = () => {
      selectedRoom = null;
      renderRoomBtns();
      viewerApi?.setFloorFilter?.(selectedFloor);
      galleryApi?.filterBy?.({ floor: selectedFloor, room: null });
    };
    wrap.appendChild(allBtn);
    filtered.forEach((rm) => {
      const b = document.createElement('button');
      b.type = 'button';
      b.className = 'btn sm' + (selectedRoom && selectedRoom.name === rm.name ? ' active' : '');
      b.textContent = rm.name;
      b.onclick = () => selectRoom(rm);
      wrap.appendChild(b);
    });
  }

  function selectRoom(rm) {
    selectedRoom = rm;
    if (rm.floor && hasFloors && selectedFloor && rm.floor.toLowerCase() !== selectedFloor.toLowerCase()) {
      selectedFloor = rm.floor;
      renderFloorBtns();
    }
    renderRoomBtns();
    viewerApi?.focusRoom?.(rm);
    galleryApi?.filterBy?.({ floor: selectedFloor || rm.floor || null, room: rm.render_scene || rm.name });
    showToast(`Ambiente: ${rm.name}`);
  }

  renderFloorBtns();
  renderRoomBtns();
  window._selectSpatialRoom = selectRoom;
}

function renderComments(comments) {
  $('cntComments').textContent = String((comments || []).length);
  const el = $('commentsList');
  if (!comments || !comments.length) {
    el.innerHTML = '<div style="color:var(--muted); font-size:13px;">Aun no hay comentarios. Escribe aqui tus observaciones para el estudio.</div>';
    return;
  }
  el.innerHTML = comments.map((c) => `
    <div class="comment-item">
      <div class="comment-meta">
        <span><strong>${escapeHtml(c.author_name)}</strong> &bull; ${escapeHtml(c.section)}</span>
        <span>${escapeHtml(c.created_at)}${c.resolved ? ' &bull; Resuelto' : ''}</span>
      </div>
      <div style="font-size:13.5px;">${escapeHtml(c.message)}</div>
    </div>
  `).join('');
}

// =============================================================================
// 6. LOAD PROJECT & INITIALIZE WORKSPACE
// =============================================================================

async function loadProject() {
  try {
    const prefetched = window.__projDataPromise;
    window.__projDataPromise = null;
    const resp = prefetched
      ? await prefetched
      : await fetch(`/api/p/${encodeURIComponent(slug)}/data`);
    $('loadingGate')?.classList.add('hidden');
    if (resp.status === 404) {
      $('errorGate').classList.remove('hidden');
      return;
    }
    const data = await resp.json();
    applyBranding(data.branding);

    if (data.locked) {
      $('gateTitle').textContent = data.title || 'Proyecto Protegido';
      $('pinGate').classList.remove('hidden');
      return;
    }

    projectData = data;
    $('pinGate').classList.add('hidden');
    $('errorGate').classList.add('hidden');
    $('showcaseMain').classList.remove('hidden');
    $('mobileBottomNav').classList.remove('hidden');

    document.title = `${data.title} — ${data.branding?.studio_name || 'Portal 3D'}`;
    $('projTitle').textContent = data.title;
    const metaParts = [];
    if (data.client_name) metaParts.push(`Cliente: ${data.client_name}`);
    if (data.location) metaParts.push(data.location);
    if (data.updated_at) metaParts.push(`Actualizado: ${data.updated_at.slice(0, 10)}`);
    $('projMeta').textContent = metaParts.join('  |  ');
    if (data.description) {
      $('projDesc').textContent = data.description;
      $('projDesc').classList.remove('hidden');
    }
    updateStatusPill(data.approval_status);
    applyBranding(data.branding);

    const m = data.manifest || {};
    const has3d = Boolean(m.model_glb);
    const hasRenders = Boolean(m.renders && m.renders.length);
    const hasPlans = Boolean(m.plans && m.plans.length);

    if (has3d) {
      $('navTab3d').classList.remove('hidden');
      $('mobTab3d').classList.remove('hidden');
      init3DViewer(m.model_glb, m.cameras || [], m.section_planes || [], m.rooms || [], (rm) => window._selectSpatialRoom?.(rm));
    }
    if (hasRenders) initRenderGallery(m.renders);
    if (hasPlans) initPlans(m.plans);
    initBudgetAndMelamine(m);
    initSpatialExplorer(m.floors || [], m.rooms || []);
    renderComments(data.comments || []);

    // Open the richest available primary tab cleanly!
    const defaultView = has3d ? '3d' : hasRenders ? 'renders' : hasPlans ? 'plans' : 'feedback';
    selectMainView(defaultView);
  } catch {
    $('loadingGate')?.classList.add('hidden');
    $('errorGate').classList.remove('hidden');
  }
}

$('pinForm').addEventListener('submit', async (e) => {
  e.preventDefault();
  $('pinError').textContent = '';
  const resp = await fetch(`/api/p/${encodeURIComponent(slug)}/unlock`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ pin: $('pinInput').value }),
  });
  if (!resp.ok) {
    $('pinError').textContent = 'PIN incorrecto. Verifica con el estudio.';
    return;
  }
  loadProject();
});

$('commentForm').addEventListener('submit', async (e) => {
  e.preventDefault();
  const resp = await fetch(`/api/p/${encodeURIComponent(slug)}/feedback`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      author_name: $('cAuthor').value,
      section: $('cSection').value,
      message: $('cMessage').value,
    }),
  });
  if (resp.ok) {
    const out = await resp.json();
    $('cMessage').value = '';
    if (out.comment) {
      projectData.comments = [out.comment, ...(projectData.comments || [])];
      renderComments(projectData.comments);
    }
    showToast('Comentario enviado al estudio.');
  } else {
    showToast('No se pudo enviar el comentario.');
  }
});

async function submitApproval(status) {
  const author = $('cAuthor').value.trim() || projectData?.client_name || 'Cliente';
  const note = $('cMessage').value.trim();
  const resp = await fetch(`/api/p/${encodeURIComponent(slug)}/feedback`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      author_name: author,
      section: 'General',
      message: note || (status === 'approved' ? 'Propuesta aprobada por el cliente.' : 'El cliente solicito ajustes.'),
      approval_status: status,
    }),
  });
  if (resp.ok) {
    const out = await resp.json();
    updateStatusPill(out.approval_status || status);
    $('cMessage').value = '';
    if (out.comment) {
      projectData.comments = [out.comment, ...(projectData.comments || [])];
      renderComments(projectData.comments);
    }
    showToast(status === 'approved' ? 'Propuesta aprobada. Gracias!' : 'Solicitud de ajustes enviada.');
  } else {
    showToast('No se pudo registrar la aprobacion.');
  }
}

$('btnApprove').onclick = () => submitApproval('approved');
$('btnRequestChanges').onclick = () => submitApproval('changes_requested');

loadProject();
