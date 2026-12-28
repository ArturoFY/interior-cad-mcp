import * as THREE from 'three';
import { OrbitControls } from 'three/addons/controls/OrbitControls.js';
import { GLTFLoader } from 'three/addons/loaders/GLTFLoader.js';
import { RoomEnvironment } from 'three/addons/environments/RoomEnvironment.js';

const slug = window.location.pathname.replace(/^\/p\//, '').replace(/\/$/, '');
const $ = (id) => document.getElementById(id);

function showToast(msg) {
  const t = $('toast');
  t.textContent = msg;
  t.classList.remove('hidden');
  clearTimeout(window._toastTimer);
  window._toastTimer = setTimeout(() => t.classList.add('hidden'), 3200);
}

function applyBranding(b) {
  if (!b) return;
  $('brandName').textContent = b.studio_name || 'ATELIER 3D STUDIO';
  $('brandTagline').textContent = b.tagline || '';
  if (b.accent_color) document.documentElement.style.setProperty('--accent', b.accent_color);
  if (b.logo_url) {
    $('brandLogo').src = b.logo_url;
    $('brandLogo').classList.remove('hidden');
    $('brandMark').classList.add('hidden');
  }
  if (b.whatsapp_number) {
    const digits = b.whatsapp_number.replace(/[^0-9]/g, '');
    if (digits) {
      $('waBtn').href = `https://wa.me/${digits}?text=${encodeURIComponent('Hola, estoy revisando mi proyecto 3D: ' + window.location.href)}`;
      $('waBtn').classList.remove('hidden');
    }
  }
}

function renderStatusPill(status) {
  const pill = $('statusPill');
  pill.className = 'pill ' + (status || 'pending');
  pill.textContent =
    status === 'approved' ? 'Propuesta Aprobada' :
    status === 'changes_requested' ? 'Ajustes Solicitados' : 'En Revision';
  pill.classList.remove('hidden');
}

function escapeHtml(s) {
  return String(s || '').replace(/[&<>"']/g, (m) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[m]));
}

// =============================================================================
// 1. THREE.JS INTERACTIVE 3D VIEWER + LIVE SECTION CLIPPING + AUTO-TOUR (v1.3.0)
// =============================================================================

let threeInitialized = false;
let viewerApi = null;
let galleryApi = null;

function initThreeViewer(glbUrl, cameras, sectionPlanes, floors = [], rooms = [], onHotspotClick = null) {
  if (threeInitialized) return viewerApi;
  threeInitialized = true;

  const wrap = $('viewerWrap');
  const canvas = $('viewerCanvas');
  const renderer = new THREE.WebGLRenderer({ canvas, antialias: true, alpha: true, preserveDrawingBuffer: true });
  renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2));
  renderer.toneMapping = THREE.ACESFilmicToneMapping;
  renderer.toneMappingExposure = 1.08;
  renderer.shadowMap.enabled = true;
  renderer.shadowMap.type = THREE.PCFSoftShadowMap;
  renderer.localClippingEnabled = true;

  const scene = new THREE.Scene();
  const pmrem = new THREE.PMREMGenerator(renderer);
  scene.environment = pmrem.fromScene(new RoomEnvironment(), 0.04).texture;

  const camera = new THREE.PerspectiveCamera(50, wrap.clientWidth / wrap.clientHeight, 0.05, 250);
  camera.position.set(5, 4, 6);

  const controls = new OrbitControls(camera, renderer.domElement);
  controls.enableDamping = true;
  controls.dampingFactor = 0.06;
  controls.maxPolarAngle = Math.PI * 0.495;

  // Architectural studio 3-point lighting + subtle floor grid
  scene.add(new THREE.HemisphereLight(0xfffbf4, 0x1e2230, 0.85));
  const key = new THREE.DirectionalLight(0xfff5e4, 1.35);
  key.position.set(8, 12, 8);
  key.castShadow = true;
  scene.add(key);
  const fill = new THREE.DirectionalLight(0xbfd4ff, 0.45);
  fill.position.set(-7, 6, -6);
  scene.add(fill);

  const grid = new THREE.GridHelper(24, 24, 0x3b4252, 0x1c202a);
  grid.position.y = -0.01;
  scene.add(grid);

  let loadedRoot = null;
  let modelBox = new THREE.Box3(new THREE.Vector3(-2, 0, -2), new THREE.Vector3(2, 2.8, 2));
  let defaultPos = new THREE.Vector3(5, 4, 6);
  let defaultTarget = new THREE.Vector3(0, 1, 0);
  let modelRadius = 4;

  // --- Clipping State (THREE.Plane) ---
  let activeSceneClip = null; // { name, plane: THREE.Plane }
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
    const yPct = Number($('clipY').value);
    const zPct = Number($('clipZ').value);
    const xPct = Number($('clipX').value);

    if (yPct < 100) {
      const yCut = modelBox.min.y + (modelBox.max.y - modelBox.min.y) * (yPct / 100) + 0.02;
      sliderPlanes.y.constant = yCut;
      planes.push(sliderPlanes.y);
      badgeParts.push(`Altura ${yPct}%`);
    }
    if (zPct < 100) {
      const zCut = modelBox.min.z + (modelBox.max.z - modelBox.min.z) * (zPct / 100) + 0.02;
      sliderPlanes.z.constant = zCut;
      planes.push(sliderPlanes.z);
      badgeParts.push(`Frontal ${zPct}%`);
    }
    if (xPct < 100) {
      const xCut = modelBox.min.x + (modelBox.max.x - modelBox.min.x) * (xPct / 100) + 0.02;
      sliderPlanes.x.constant = xCut;
      planes.push(sliderPlanes.x);
      badgeParts.push(`Lateral ${xPct}%`);
    }

    renderer.clippingPlanes = planes;
    if (planes.length > 0) {
      $('clipBadgeText').textContent = `Corte activo: ${badgeParts.join(' + ')}`;
      $('clipActiveBadge').classList.remove('hidden');
      $('btnClipToggle').classList.add('active');
    } else {
      $('clipActiveBadge').classList.add('hidden');
      if ($('clipDrawer').classList.contains('hidden')) {
        $('btnClipToggle').classList.remove('active');
      }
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
    $('clipY').value = '100'; $('clipYVal').textContent = '100%';
    $('clipZ').value = '100'; $('clipZVal').textContent = '100%';
    $('clipX').value = '100'; $('clipXVal').textContent = '100%';
    applyClippingPlanes();
  }

  // --- Smooth Camera Flight ---
  let flight = null;

  function flyToCamera(eyeArr, targetArr, fov, durationMs = 850, spObj = undefined) {
    if (spObj !== undefined) setSceneClip(spObj);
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

  // --- Auto-Tour Interactive Player + WebM Video Recorder ---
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
    $('btnTourPlay').innerHTML = tourPlaying ? '&#9208; Pausar' : '&#9654; Recorrido';
  }

  function stopTour(silent = false) {
    if (!tourPlaying) return;
    tourPlaying = false;
    updateTourUI('Recorrido en pausa', parseFloat($('tourFill').style.width) || 0);
    if (!silent) showToast('Recorrido pausado — puedes explorar libremente.');
  }

  function startTour() {
    flight = null;
    tourPlaying = true;
    tourLastTs = performance.now();
    if (camList.length >= 2) {
      updateTourUI(`Escena 1/${camList.length} — ${camList[0].name}`, 0);
    } else {
      updateTourUI('Recorrido orbital 360°', 0);
    }
  }

  $('btnTourPlay').onclick = () => {
    if (tourPlaying) stopTour(true);
    else startTour();
  };

  $('btnTourSpeed').onclick = () => {
    tourSpeedIdx = (tourSpeedIdx + 1) % tourSpeeds.length;
    $('btnTourSpeed').textContent = `${tourSpeeds[tourSpeedIdx]}x`;
  };

  // Auto-pause tour immediately if user touches/drags/zooms canvas
  controls.addEventListener('start', () => {
    flight = null;
    if (tourPlaying) stopTour(false);
  });

  // WebM Video Recorder via MediaRecorder
  let mediaRecorder = null;
  let recordedChunks = [];

  $('btnRecordVideo').onclick = () => {
    if (mediaRecorder && mediaRecorder.state === 'recording') {
      mediaRecorder.stop();
      return;
    }
    if (typeof canvas.captureStream !== 'function' || typeof MediaRecorder === 'undefined') {
      showToast('Tu navegador no soporta grabacion directa de video.');
      return;
    }
    try {
      const stream = canvas.captureStream(30);
      const mime = MediaRecorder.isTypeSupported('video/webm;codecs=vp9')
        ? 'video/webm;codecs=vp9'
        : 'video/webm';
      recordedChunks = [];
      mediaRecorder = new MediaRecorder(stream, { mimeType: mime, videoBitsPerSecond: 4_500_000 });
      mediaRecorder.ondataavailable = (ev) => { if (ev.data && ev.data.size > 0) recordedChunks.push(ev.data); };
      mediaRecorder.onstop = () => {
        $('btnRecordVideo').classList.remove('rec-live');
        $('btnRecordVideo').innerHTML = '&#9210; Grabar Video';
        if (recordedChunks.length) {
          const blob = new Blob(recordedChunks, { type: 'video/webm' });
          const url = URL.createObjectURL(blob);
          const a = document.createElement('a');
          a.href = url;
          a.download = `${slug || 'proyecto'}_recorrido_3d.webm`;
          a.click();
          setTimeout(() => URL.revokeObjectURL(url), 4000);
          showToast('Video WebM descargado correctamente.');
        }
      };
      mediaRecorder.start();
      $('btnRecordVideo').classList.add('rec-live');
      $('btnRecordVideo').innerHTML = '&#9209; Detener Video';
      if (!tourPlaying) startTour();
      showToast('Grabando recorrido 3D... presiona Detener para descargar el video.');
    } catch {
      showToast('No se pudo iniciar la grabacion en este navegador.');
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
    () => {
      $('viewerLoading').textContent = 'No se pudo cargar el archivo 3D (.glb).';
    }
  );

  // Camera buttons for SketchUp saved scenes (automatically sync each scene's SectionPlane!)
  const camBar = $('cameraBar');
  camBar.innerHTML = '';
  camList.forEach((c, idx) => {
    const b = document.createElement('button');
    b.className = 'btn sm';
    const hasCut = Boolean(c.section_plane && c.section_plane.normal);
    b.innerHTML = hasCut ? `&#9986; ${escapeHtml(c.name || 'Corte')}` : escapeHtml(c.name || `Vista ${idx + 1}`);
    b.onclick = () => {
      stopTour(true);
      camBar.querySelectorAll('.btn').forEach((x) => x.classList.remove('active'));
      b.classList.add('active');
      flyToCamera(c.eye, c.target, c.fov || 54, 850, hasCut ? c.section_plane : null);
    };
    camBar.appendChild(b);
  });

  // Named SketchUp SectionPlane presets inside Clipping Drawer
  const presetWrap = $('clipScenePresets');
  presetWrap.innerHTML = '';
  (sectionPlanes || []).forEach((sp) => {
    const pb = document.createElement('button');
    pb.className = 'btn sm';
    pb.textContent = sp.name || sp.symbol || 'Corte';
    pb.onclick = () => setSceneClip(sp);
    presetWrap.appendChild(pb);
  });

  // Clipping drawer UI events
  $('btnClipToggle').onclick = () => {
    const hidden = $('clipDrawer').classList.toggle('hidden');
    if (!hidden) $('btnClipToggle').classList.add('active');
    else if (renderer.clippingPlanes.length === 0) $('btnClipToggle').classList.remove('active');
  };
  $('btnClipClose').onclick = () => {
    $('clipDrawer').classList.add('hidden');
    if (renderer.clippingPlanes.length === 0) $('btnClipToggle').classList.remove('active');
  };
  ['clipY', 'clipZ', 'clipX'].forEach((id) => {
    $(id).addEventListener('input', () => {
      $(`${id}Val`).textContent = `${$(id).value}%`;
      applyClippingPlanes();
    });
  });
  $('btnClipReset').onclick = resetAllClipping;
  $('btnClearClipQuick').onclick = resetAllClipping;

  $('btnResetCam').onclick = () => {
    stopTour(true);
    camBar.querySelectorAll('.btn').forEach((x) => x.classList.remove('active'));
    resetAllClipping();
    flyToCamera([defaultPos.x, defaultPos.y, defaultPos.z], [defaultTarget.x, defaultTarget.y, defaultTarget.z], 50, 750, null);
  };
  $('btnTopCam').onclick = () => {
    stopTour(true);
    camBar.querySelectorAll('.btn').forEach((x) => x.classList.remove('active'));
    flyToCamera([defaultTarget.x, defaultTarget.y + modelRadius * 1.75, defaultTarget.z + 0.01], [defaultTarget.x, defaultTarget.y, defaultTarget.z], 45, 750);
  };
  let wireOn = false;
  $('btnWireframe').onclick = () => {
    wireOn = !wireOn;
    $('btnWireframe').classList.toggle('active', wireOn);
    if (loadedRoot) {
      loadedRoot.traverse((o) => {
        if (o.isMesh && o.material) o.material.wireframe = wireOn;
      });
    }
  };
  $('btnFullscreen').onclick = () => {
    if (!document.fullscreenElement) wrap.requestFullscreen?.();
    else document.exitFullscreen?.();
  };

  // --- Multi-Floor Visibility Filter + 3D Room Hotspots (v1.4.0) ---
  let activeFloorFilter = null; // null = all floors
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
      btn.className = 'hotspot-pin' + (activeRoomName && rm.name === activeRoomName ? ' active' : '');
      btn.innerHTML = `<span class="hotspot-dot"></span><span>${escapeHtml(rm.name)}</span>`;
      btn.onclick = (e) => {
        e.stopPropagation();
        if (typeof onHotspotClick === 'function') onHotspotClick(rm);
      };
      hotspotLayer.appendChild(btn);
      hotspotEntries.push({
        room: rm,
        el: btn,
        vec: new THREE.Vector3(rm.position_3d[0], rm.position_3d[1], rm.position_3d[2]),
      });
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
      const floorMatch = !activeFloorFilter || !entry.room.floor || entry.room.floor.toLowerCase() === activeFloorFilter.toLowerCase();
      if (!floorMatch) {
        entry.el.style.display = 'none';
        return;
      }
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
    // Update camera bar visibility to highlight matching floor scenes
    camBar.querySelectorAll('.btn').forEach((btn, idx) => {
      const c = camList[idx];
      const match = !activeFloorFilter || !c?.floor || c.floor.toLowerCase() === activeFloorFilter.toLowerCase();
      btn.style.display = match ? 'inline-flex' : 'none';
    });

    if (!loadedRoot) return;
    const floorBox = new THREE.Box3();
    let anyVisible = false;
    loadedRoot.traverse((obj) => {
      if (!obj.isMesh) return;
      const objFl = getObjectFloor(obj);
      const show = !activeFloorFilter || objFl.toLowerCase() === activeFloorFilter.toLowerCase();
      obj.visible = show;
      if (show) {
        floorBox.expandByObject(obj);
        anyVisible = true;
      }
    });

    if (anyVisible) {
      const ctr = floorBox.getCenter(new THREE.Vector3());
      const sz = floorBox.getSize(new THREE.Vector3());
      const rad = Math.max(sz.x, sz.y, sz.z, 2.0);
      flyToCamera(
        [ctr.x + rad * 1.05, ctr.y + rad * 0.85, ctr.z + rad * 1.1],
        [ctr.x, ctr.y, ctr.z],
        50,
        750
      );
    }
  }

  function focusRoomIn3D(room) {
    stopTour(true);
    activeRoomName = room ? room.name : null;
    if (room && room.floor && activeFloorFilter && room.floor.toLowerCase() !== activeFloorFilter.toLowerCase()) {
      applyFloorFilter(room.floor);
    }
    if (room && Array.isArray(room.eye) && Array.isArray(room.target)) {
      flyToCamera(room.eye, room.target, room.fov || 54, 850, room.section_plane || null);
    } else if (room && Array.isArray(room.position_3d)) {
      const [px, py, pz] = room.position_3d;
      flyToCamera([px + 2.4, py + 1.6, pz + 2.4], [px, py, pz], 54, 850, room.section_plane || null);
    }
  }

  viewerApi = {
    setFloorFilter: applyFloorFilter,
    focusRoom: focusRoomIn3D,
  };

  function animate(now) {
    requestAnimationFrame(animate);

    // 1. Handle smooth camera flight
    if (flight) {
      const t = Math.min(1, (now - flight.startTime) / flight.duration);
      const e = easeInOutCubic(t);
      camera.position.lerpVectors(flight.fromPos, flight.toPos, e);
      controls.target.lerpVectors(flight.fromTgt, flight.toTgt, e);
      camera.fov = flight.fromFov + (flight.toFov - flight.fromFov) * e;
      camera.updateProjectionMatrix();
      if (t >= 1) flight = null;
    }

    // 2. Handle Auto-Tour playback
    if (tourPlaying) {
      const dt = Math.min(0.1, (now - (tourLastTs || now)) / 1000) * tourSpeeds[tourSpeedIdx];
      tourLastTs = now;
      tourElapsed += dt;

      if (camList.length >= 2) {
        const segTravel = 3.2; // seconds flying between scenes
        const segHold = 1.4;   // seconds dwelling on each scene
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
        }

        if (localT <= segHold) {
          camera.position.set(cA.eye[0], cA.eye[1], cA.eye[2]);
          controls.target.set(cA.target[0], cA.target[1], cA.target[2]);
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
        // 360-degree architectural studio orbit when < 2 saved cameras exist
        const orbitDur = 18.0;
        const ang = ((tourElapsed % orbitDur) / orbitDur) * Math.PI * 2;
        const r = modelRadius * 1.45;
        camera.position.set(
          defaultTarget.x + Math.cos(ang) * r,
          defaultTarget.y + modelRadius * 0.72,
          defaultTarget.z + Math.sin(ang) * r
        );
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
// 2. IN-PLACE DAY <-> NIGHT RENDER GALLERY + FULLSCREEN LIGHTBOX (v1.3.0)
// =============================================================================

let compareSliderBound = false;

function bindCompareSliderOnce() {
  if (compareSliderBound) return;
  compareSliderBound = true;
  const box = $('compareBox');
  const topWrap = $('cmpTopWrap');
  const handle = $('cmpHandle');
  let dragging = false;

  function applySplit(p) {
    const pct = Math.max(4, Math.min(96, p));
    topWrap.style.width = pct + '%';
    $('cmpLeftImg').style.width = (10000 / pct) + '%';
    handle.style.left = pct + '%';
  }
  window._applyCompareSplit = applySplit;

  function moveFromClientX(cx) {
    const rect = box.getBoundingClientRect();
    applySplit(((cx - rect.left) / rect.width) * 100);
  }
  box.addEventListener('pointerdown', (e) => { dragging = true; moveFromClientX(e.clientX); });
  window.addEventListener('pointermove', (e) => { if (dragging) moveFromClientX(e.clientX); });
  window.addEventListener('pointerup', () => { dragging = false; });
}

function classifyRenderMode(r) {
  if (r.mode) return r.mode.toLowerCase();
  const text = `${r.label || ''} ${r.filename || ''}`.toLowerCase();
  if (/noche|night|nocturn|gamer|led|calid|fri[ao]|evening|dark/.test(text)) return 'night';
  if (/d[ií]a|day|natural|sol|ma[ñn]ana|diurn/.test(text)) return 'day';
  return 'other';
}

function inferSceneKey(r, idx) {
  if (r.scene) return r.scene.trim();
  const raw = (r.label || r.filename || `Vista ${idx + 1}`)
    .replace(/\.(png|jpe?g|webp)$/i, '')
    .replace(/[_-]+/g, ' ')
    .replace(/\b(v\d+|final|hd|4k|render|dia|d[ií]a|day|natural|noche|night|nocturna|c[aá]lida|calida|fr[ií]a|fria|gamer|tarde|atardecer|luz|iluminaci[oó]n)\b/gi, '')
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

  // Backwards-compatible convenience: if there are exactly 2 renders with different names and neither grouped, pair them for Day/Night compare
  if (ordered.length === 2 && ordered[0].items.length === 1 && ordered[1].items.length === 1) {
    const a = ordered[0].items[0];
    const b = ordered[1].items[0];
    if ((a._mode === 'day' && b._mode === 'night') || (a._mode === 'night' && b._mode === 'day')) {
      return [{
        title: 'Vista Principal',
        day: a._mode === 'day' ? a : b,
        night: a._mode === 'night' ? a : b,
        items: [a, b],
      }];
    }
  }
  return ordered;
}

function initRenderGallery(renders) {
  if (!renders || !renders.length) return;
  $('secRenders').classList.remove('hidden');
  bindCompareSliderOnce();

  const groups = groupRendersByScene(renders);
  let activeGroupIdx = 0;
  let activeViewMode = 'compare'; // 'compare' | 'single'
  let activeItem = null;

  function renderActiveStage() {
    const grp = groups[activeGroupIdx] || groups[0];
    const leftPair = grp.day || grp.items[0];
    const rightPair = grp.night || (grp.items.length > 1 ? grp.items[1] : null);
    const canCompare = Boolean(leftPair && rightPair && leftPair.url !== rightPair.url);

    if (!activeItem || !grp.items.some((x) => x.url === activeItem.url)) {
      activeItem = leftPair;
    }
    if (activeViewMode === 'compare' && !canCompare) {
      activeViewMode = 'single';
    }

    $('renderStageBar').classList.remove('hidden');
    $('activeSceneTitle').textContent = `${grp.title} (${grp.items.length} ${grp.items.length === 1 ? 'vista' : 'variantes'})`;

    // Mode buttons in header
    $('btnModeCompare').classList.toggle('hidden', !canCompare);
    $('btnModeDay').classList.toggle('hidden', !grp.day);
    $('btnModeNight').classList.toggle('hidden', !grp.night);
    $('btnModeCompare').classList.toggle('active', activeViewMode === 'compare');
    $('btnModeDay').classList.toggle('active', activeViewMode === 'single' && grp.day && activeItem.url === grp.day.url);
    $('btnModeNight').classList.toggle('active', activeViewMode === 'single' && grp.night && activeItem.url === grp.night.url);

    // Extra variant pills when a scene has multiple variants (e.g. Dia, Noche Calida, Noche Fria, Gamer)
    const pillsWrap = $('variantPills');
    pillsWrap.innerHTML = '';
    if (grp.items.length > 1) {
      grp.items.forEach((it) => {
        const pb = document.createElement('button');
        pb.className = 'btn sm' + (activeViewMode === 'single' && activeItem.url === it.url ? ' active' : '');
        pb.textContent = it.label || 'Variante';
        pb.onclick = () => {
          activeViewMode = 'single';
          activeItem = it;
          renderActiveStage();
        };
        pillsWrap.appendChild(pb);
      });
    }

    if (activeViewMode === 'compare' && canCompare) {
      $('singleRenderBox').classList.add('hidden');
      $('compareBox').classList.remove('hidden');
      $('cmpLeftImg').src = leftPair.url;
      $('cmpRightImg').src = rightPair.url;
      $('cmpLeftTag').textContent = leftPair.label || 'Dia';
      $('cmpRightTag').textContent = rightPair.label || 'Noche';
      window._applyCompareSplit?.(50);
    } else {
      $('compareBox').classList.add('hidden');
      $('singleRenderBox').classList.remove('hidden');
      $('singleRenderImg').src = activeItem.url;
      $('singleRenderImg').alt = activeItem.label || 'Render';
    }

    // Highlight active thumbnail card
    $('renderThumbs').querySelectorAll('.thumb-card').forEach((card, i) => {
      card.classList.toggle('active', i === activeGroupIdx);
    });
  }

  $('btnModeCompare').onclick = () => { activeViewMode = 'compare'; renderActiveStage(); };
  $('btnModeDay').onclick = () => {
    const grp = groups[activeGroupIdx];
    if (grp?.day) { activeItem = grp.day; activeViewMode = 'single'; renderActiveStage(); }
  };
  $('btnModeNight').onclick = () => {
    const grp = groups[activeGroupIdx];
    if (grp?.night) { activeItem = grp.night; activeViewMode = 'single'; renderActiveStage(); }
  };

  // Build scene thumbnail strip (clicking swaps main stage IN-PLACE — zero new tabs!)
  const strip = $('renderThumbs');
  strip.innerHTML = '';
  groups.forEach((grp, gIdx) => {
    const cover = grp.day || grp.items[0];
    const card = document.createElement('div');
    card.className = 'thumb-card';
    const hasBoth = Boolean(grp.day && grp.night);
    const badgeHtml = hasBoth
      ? `<span class="thumb-badge">Dia / Noche</span>`
      : grp.items.length > 1
        ? `<span class="thumb-badge">${grp.items.length} vistas</span>`
        : '';
    card.innerHTML = `${badgeHtml}<img src="${cover.url}" alt="${escapeHtml(grp.title)}" /><div class="cap">${escapeHtml(grp.title)}</div>`;
    card.onclick = () => {
      activeGroupIdx = gIdx;
      activeItem = grp.day || grp.items[0];
      activeViewMode = (grp.day && grp.night) || grp.items.length >= 2 ? 'compare' : 'single';
      renderActiveStage();
    };
    strip.appendChild(card);
  });

  // --- Fullscreen Lightbox Modal ---
  let lbFlatIdx = 0;

  function showLightboxAt(idx) {
    lbFlatIdx = (idx + renders.length) % renders.length;
    const item = renders[lbFlatIdx];
    $('lbImg').src = item.url;
    $('lbCaption').textContent = `${item.label || 'Render'}  (${lbFlatIdx + 1}/${renders.length})`;
    $('lbDownload').href = item.url;
    $('lbDownload').download = item.filename || 'render.png';

    // Check if current scene has a Day/Night counterpart for 1-click toggle inside Lightbox
    const grp = groups.find((g) => g.items.some((x) => x._flatIdx === lbFlatIdx));
    const pairBtn = $('lbToggleMode');
    if (grp && grp.day && grp.night) {
      const isNight = grp.night._flatIdx === lbFlatIdx;
      pairBtn.textContent = isNight ? '☀ Ver version Dia' : '☾ Ver version Noche';
      pairBtn.classList.remove('hidden');
      pairBtn.onclick = () => showLightboxAt(isNight ? grp.day._flatIdx : grp.night._flatIdx);
    } else {
      pairBtn.classList.add('hidden');
    }
    $('lightbox').classList.remove('hidden');
  }

  function openCurrentInLightbox() {
    const idx = activeItem && typeof activeItem._flatIdx === 'number' ? activeItem._flatIdx : 0;
    showLightboxAt(idx);
  }

  $('btnOpenLightbox').onclick = openCurrentInLightbox;
  $('singleRenderBox').onclick = openCurrentInLightbox;
  $('lbPrev').onclick = () => showLightboxAt(lbFlatIdx - 1);
  $('lbNext').onclick = () => showLightboxAt(lbFlatIdx + 1);
  $('lbClose').onclick = () => $('lightbox').classList.add('hidden');
  $('lightbox').addEventListener('click', (e) => {
    if (e.target === $('lightbox')) $('lightbox').classList.add('hidden');
  });
  window.addEventListener('keydown', (e) => {
    if ($('lightbox').classList.contains('hidden')) return;
    if (e.key === 'Escape') $('lightbox').classList.add('hidden');
    if (e.key === 'ArrowLeft') showLightboxAt(lbFlatIdx - 1);
    if (e.key === 'ArrowRight') showLightboxAt(lbFlatIdx + 1);
  });

  // Initial stage render
  activeViewMode = groups[0] && ((groups[0].day && groups[0].night) || groups[0].items.length >= 2) ? 'compare' : 'single';
  activeItem = groups[0]?.day || groups[0]?.items[0];
  renderActiveStage();

  galleryApi = {
    filterBy({ floor = null, room = null } = {}) {
      const flNorm = floor ? floor.toLowerCase() : null;
      const rmNorm = room ? room.toLowerCase() : null;
      const cards = $('renderThumbs').querySelectorAll('.thumb-card');
      let firstMatchIdx = -1;
      let matchCount = 0;

      groups.forEach((grp, idx) => {
        const floorOk = !flNorm || grp.items.some((it) => (it.floor || '').toLowerCase() === flNorm);
        const roomOk = !rmNorm || grp.title.toLowerCase().includes(rmNorm) || grp.items.some((it) =>
          (it.room || '').toLowerCase() === rmNorm || (it.scene || '').toLowerCase().includes(rmNorm) || (it.label || '').toLowerCase().includes(rmNorm)
        );
        const matched = floorOk && roomOk;
        if (matched) {
          matchCount += 1;
          if (firstMatchIdx === -1) firstMatchIdx = idx;
        }
        if (cards[idx]) cards[idx].style.display = matched ? '' : 'none';
      });

      // Graceful fallback: if filter matches 0 tagged renders, keep all thumbnails visible
      if (matchCount === 0) {
        cards.forEach((c) => { c.style.display = ''; });
        return;
      }
      if (firstMatchIdx >= 0 && firstMatchIdx !== activeGroupIdx) {
        activeGroupIdx = firstMatchIdx;
        const grp = groups[activeGroupIdx];
        activeItem = grp.day || grp.items[0];
        activeViewMode = (grp.day && grp.night) || grp.items.length >= 2 ? 'compare' : 'single';
        renderActiveStage();
      }
    },
  };
  return galleryApi;
}

// =============================================================================
// 3. COMMENTS, DATA LOADING, SPATIAL EXPLORER, PIN & FEEDBACK
// =============================================================================

function renderComments(comments) {
  const list = $('commentsList');
  if (!comments || !comments.length) {
    list.innerHTML = '<div style="color:var(--muted); font-size:13px;">Aun no hay comentarios en este proyecto.</div>';
    return;
  }
  list.innerHTML = comments.map((c) => `
    <div class="comment-item">
      <div class="comment-meta">
        <span><strong>${escapeHtml(c.author_name)}</strong> &bull; ${escapeHtml(c.section)}</span>
        <span>${c.resolved ? 'Resuelto' : 'Abierto'} &bull; ${escapeHtml(c.created_at)}</span>
      </div>
      <div style="font-size:13px;">${escapeHtml(c.message)}</div>
    </div>
  `).join('');
}

async function loadProject() {
  const resp = await fetch(`/api/p/${encodeURIComponent(slug)}/data`);
  if (!resp.ok) {
    $('errorGate').classList.remove('hidden');
    return;
  }
  const data = await resp.json();
  applyBranding(data.branding);
  document.title = `${data.title} — ${data.branding?.studio_name || 'Studio 3D'}`;

  if (data.locked) {
    $('gateTitle').textContent = data.title || 'Proyecto Privado';
    $('pinGate').classList.remove('hidden');
    return;
  }

  $('pinGate').classList.add('hidden');
  $('showcaseMain').classList.remove('hidden');
  $('projTitle').textContent = data.title;
  $('projMeta').textContent = [data.client_name, data.location, `Actualizado: ${data.updated_at}`].filter(Boolean).join('  •  ');
  if (data.description) {
    $('projDesc').textContent = data.description;
    $('projDesc').classList.remove('hidden');
  }
  renderStatusPill(data.approval_status);
  if (data.client_name && !$('cAuthor').value) $('cAuthor').value = data.client_name;

  const m = data.manifest || {};
  const floors = m.floors || [];
  const rooms = m.rooms || [];

  // Plan tab selector helper (so choosing a Floor can switch PDF plan automatically)
  const planButtons = [];
  const plans = m.plans || [];

  function selectSpatialState(floorName, roomObj = null) {
    // 1. Update Floor buttons UI
    $('floorBtns').querySelectorAll('.btn').forEach((b) => {
      const bf = b.dataset.floor || '';
      b.classList.toggle('active', (floorName || '') === bf);
    });

    // 2. Rebuild Room chips filtered by active floor
    const roomBtns = $('roomBtns');
    roomBtns.innerHTML = '';
    const filteredRooms = floorName
      ? rooms.filter((r) => !r.floor || r.floor.toLowerCase() === floorName.toLowerCase())
      : rooms;
    if (filteredRooms.length > 0) {
      const allBtn = document.createElement('button');
      allBtn.className = 'btn sm' + (!roomObj ? ' active' : '');
      allBtn.textContent = 'Todos los ambientes';
      allBtn.onclick = () => selectSpatialState(floorName, null);
      roomBtns.appendChild(allBtn);

      filteredRooms.forEach((rm) => {
        const rb = document.createElement('button');
        rb.className = 'btn sm' + (roomObj && roomObj.name === rm.name ? ' active' : '');
        rb.textContent = rm.name;
        rb.onclick = () => selectSpatialState(rm.floor || floorName, rm);
        roomBtns.appendChild(rb);
      });
    }

    // 3. Sync 3D Viewer (Floor filter + Room camera flight)
    if (viewerApi) {
      if (roomObj) {
        viewerApi.setFloorFilter(roomObj.floor || floorName || null);
        viewerApi.focusRoom(roomObj);
      } else {
        viewerApi.setFloorFilter(floorName || null);
      }
    }

    // 4. Sync Render Gallery (filter by Floor / Room)
    if (galleryApi) {
      galleryApi.filterBy({ floor: floorName || null, room: roomObj ? (roomObj.render_scene || roomObj.name) : null });
    }

    // 5. Sync PDF Plans tab when a plan matches the chosen floor
    if (floorName && planButtons.length > 0) {
      const matchPlan = planButtons.find((pb) => (pb.plan.floor || '').toLowerCase() === floorName.toLowerCase());
      if (matchPlan) matchPlan.btn.click();
    }
  }

  // 0. Multi-Floor & Multi-Room Spatial Explorer Bar (shown when >1 floor OR >=2 rooms)
  if (floors.length > 1 || rooms.length >= 2) {
    $('spatialNavBar').classList.remove('hidden');
    if (floors.length > 1) {
      $('floorRow').classList.remove('hidden');
      const fWrap = $('floorBtns');
      fWrap.innerHTML = '';
      const allFl = document.createElement('button');
      allFl.className = 'btn sm active';
      allFl.dataset.floor = '';
      allFl.textContent = 'Todos los pisos';
      allFl.onclick = () => selectSpatialState(null, null);
      fWrap.appendChild(allFl);

      floors.forEach((fl) => {
        const fb = document.createElement('button');
        fb.className = 'btn sm';
        fb.dataset.floor = fl.name;
        fb.textContent = fl.name;
        fb.onclick = () => selectSpatialState(fl.name, null);
        fWrap.appendChild(fb);
      });
    }
    if (rooms.length >= 2) {
      $('roomRow').classList.remove('hidden');
    }
  }

  // 1. 3D Model + Multi-Floor + 3D Hotspots + SectionPlanes + Auto-Tour
  if (m.model_glb) {
    $('sec3d').classList.remove('hidden');
    initThreeViewer(m.model_glb, m.cameras || [], m.section_planes || [], floors, rooms, (clickedRoom) => {
      selectSpatialState(clickedRoom.floor || null, clickedRoom);
      showToast(`Ambiente: ${clickedRoom.name}${clickedRoom.floor ? ' — ' + clickedRoom.floor : ''}`);
    });
  }

  // 2. Renders + In-Place Day/Night Comparison & Lightbox
  if ((m.renders || []).length >= 1) {
    initRenderGallery(m.renders);
  }

  // 3. Architectural Plans (PDF)
  if (plans.length >= 1) {
    $('secPlans').classList.remove('hidden');
    const tabs = $('planTabs');
    tabs.innerHTML = '';
    function selectPlan(p, btn) {
      tabs.querySelectorAll('.btn').forEach((b) => b.classList.remove('active'));
      btn.classList.add('active');
      $('pdfFrame').src = p.url;
      $('pdfDownloadBtn').href = p.url;
      $('pdfDownloadBtn').textContent = `Descargar ${p.label}`;
    }
    plans.forEach((p, idx) => {
      const btn = document.createElement('button');
      btn.className = 'btn sm';
      btn.textContent = p.floor ? `${p.label} (${p.floor})` : p.label;
      btn.onclick = () => selectPlan(p, btn);
      tabs.appendChild(btn);
      planButtons.push({ plan: p, btn });
      if (idx === 0) selectPlan(p, btn);
    });
  }

  // Populate initial room chips after viewer/gallery/plans are wired
  if (floors.length > 1 || rooms.length >= 2) {
    selectSpatialState(null, null);
  }

  // 4. Optional Budget (only present when show_budget=true on server!)
  if (data.show_budget && m.budget) {
    $('secBudget').classList.remove('hidden');
    const b = m.budget;
    const sym = b.currency_symbol || 'S/';
    $('budgetTotalPill').textContent = `Total Estimado: ${sym} ${Number(b.grand_total || 0).toLocaleString('es-PE', { minimumFractionDigits: 2 })}`;
    const boq = m.boq_summary || {};
    const metricEntries = [
      boq.floor_area_m2 ? ['Area Piso', `${boq.floor_area_m2} m²`] : null,
      boq.walls_net_paint_area_m2 ? ['Pintura Neta', `${boq.walls_net_paint_area_m2} m²`] : null,
      boq.baseboard_perimeter_ml ? ['Zocalo Neto', `${boq.baseboard_perimeter_ml} ml`] : null,
      ['Costo Directo', `${sym} ${Number(b.direct_cost || 0).toFixed(2)}`],
    ].filter(Boolean);
    $('boqMetrics').innerHTML = metricEntries.map(([k, v]) => `<div class="metric-box"><div class="k">${k}</div><div class="v">${v}</div></div>`).join('');
    $('budgetTbody').innerHTML = (b.line_items || []).map((ln) => `
      <tr>
        <td>${escapeHtml(ln.partida)}</td>
        <td>${escapeHtml(ln.unit)}</td>
        <td class="num">${ln.quantity}</td>
        <td class="num">${sym} ${Number(ln.unit_price).toFixed(2)}</td>
        <td class="num"><strong>${sym} ${Number(ln.subtotal).toFixed(2)}</strong></td>
      </tr>
    `).join('');
  }

  // 5. Optional Melamine Cutlist (only present when show_melamine=true on server!)
  if (data.show_melamine && m.melamine) {
    $('secMelamine').classList.remove('hidden');
    const mel = m.melamine;
    $('melMetrics').innerHTML = [
      ['Planchas 18mm (2.44x1.83m)', mel.sheets_melamina_18mm ?? '-'],
      ['Planchas MDF 3mm', mel.sheets_mdf_3mm ?? '-'],
      ['Tapacanto 2mm (+10%)', `${mel.tapacanto_2mm_buy_ml ?? 0} ml`],
      ['Aprovechamiento', `${mel.average_utilization_pct ?? 0}%`],
    ].map(([k, v]) => `<div class="metric-box"><div class="k">${k}</div><div class="v">${v}</div></div>`).join('');
    if (mel.diagram_url) {
      $('melDiagram').src = mel.diagram_url;
      $('melDiagram').classList.remove('hidden');
    }
  }

  renderComments(data.comments || []);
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
    $('pinError').textContent = 'PIN incorrecto. Intenta nuevamente.';
    return;
  }
  loadProject();
});

async function sendFeedback(approvalStatus = null) {
  const author = $('cAuthor').value.trim() || 'Cliente';
  const section = $('cSection').value;
  const message = $('cMessage').value.trim();
  if (!approvalStatus && !message) return;

  const resp = await fetch(`/api/p/${encodeURIComponent(slug)}/feedback`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ author_name: author, section, message, approval_status: approvalStatus }),
  });
  if (resp.ok) {
    const res = await resp.json();
    $('cMessage').value = '';
    renderStatusPill(res.approval_status);
    showToast(approvalStatus === 'approved' ? 'Propuesta aprobada. Gracias!' : 'Comentario enviado al estudio.');
    loadProject();
  }
}

$('commentForm').addEventListener('submit', (e) => { e.preventDefault(); sendFeedback(null); });
$('btnApprove').addEventListener('click', () => sendFeedback('approved'));
$('btnRequestChanges').addEventListener('click', () => sendFeedback('changes_requested'));

loadProject();
