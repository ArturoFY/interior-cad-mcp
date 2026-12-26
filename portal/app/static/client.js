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

function initThreeViewer(glbUrl, cameras) {
  const wrap = $('viewerWrap');
  const canvas = $('viewerCanvas');
  const renderer = new THREE.WebGLRenderer({ canvas, antialias: true, alpha: true });
  renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2));
  renderer.toneMapping = THREE.ACESFilmicToneMapping;
  renderer.toneMappingExposure = 1.08;
  renderer.shadowMap.enabled = true;
  renderer.shadowMap.type = THREE.PCFSoftShadowMap;

  const scene = new THREE.Scene();
  const pmrem = new THREE.PMREMGenerator(renderer);
  scene.environment = pmrem.fromScene(new RoomEnvironment(), 0.04).texture;

  const camera = new THREE.PerspectiveCamera(50, wrap.clientWidth / wrap.clientHeight, 0.05, 200);
  camera.position.set(5, 4, 6);

  const controls = new OrbitControls(camera, renderer.domElement);
  controls.enableDamping = true;
  controls.dampingFactor = 0.06;
  controls.maxPolarAngle = Math.PI * 0.495;

  // Architectural studio 3-point lighting + subtle floor grid
  const hemi = new THREE.HemisphereLight(0xfffbf4, 0x1e2230, 0.85);
  scene.add(hemi);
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
  let defaultPos = new THREE.Vector3(5, 4, 6);
  let defaultTarget = new THREE.Vector3(0, 1, 0);
  let modelRadius = 4;

  function resize() {
    const w = wrap.clientWidth;
    const h = wrap.clientHeight;
    camera.aspect = w / h;
    camera.updateProjectionMatrix();
    renderer.setSize(w, h, false);
  }
  resize();
  window.addEventListener('resize', resize);

  function setCameraSmooth(eye, target, fov) {
    if (fov) { camera.fov = fov; camera.updateProjectionMatrix(); }
    camera.position.set(eye[0], eye[1], eye[2]);
    controls.target.set(target[0], target[1], target[2]);
    controls.update();
  }

  const loader = new GLTFLoader();
  loader.load(
    glbUrl,
    (gltf) => {
      loadedRoot = gltf.scene;
      scene.add(loadedRoot);
      const box = new THREE.Box3().setFromObject(loadedRoot);
      const center = box.getCenter(new THREE.Vector3());
      const size = box.getSize(new THREE.Vector3());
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

  // Camera buttons for SketchUp saved scenes
  const camBar = $('cameraBar');
  camBar.innerHTML = '';
  (cameras || []).forEach((c) => {
    const b = document.createElement('button');
    b.className = 'btn sm';
    b.textContent = c.name || 'Vista';
    b.onclick = () => setCameraSmooth(c.eye, c.target, c.fov || 55);
    camBar.appendChild(b);
  });

  $('btnResetCam').onclick = () => {
    camera.fov = 50;
    camera.updateProjectionMatrix();
    camera.position.copy(defaultPos);
    controls.target.copy(defaultTarget);
    controls.update();
  };
  $('btnTopCam').onclick = () => {
    camera.fov = 45;
    camera.updateProjectionMatrix();
    camera.position.set(defaultTarget.x, defaultTarget.y + modelRadius * 1.75, defaultTarget.z + 0.01);
    controls.target.copy(defaultTarget);
    controls.update();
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

  function animate() {
    requestAnimationFrame(animate);
    controls.update();
    renderer.render(scene, camera);
  }
  animate();
}

function initCompareSlider(leftRender, rightRender) {
  const box = $('compareBox');
  const topWrap = $('cmpTopWrap');
  const handle = $('cmpHandle');
  $('cmpLeftImg').src = leftRender.url;
  $('cmpRightImg').src = rightRender.url;
  $('cmpLeftTag').textContent = leftRender.label || 'Dia';
  $('cmpRightTag').textContent = rightRender.label || 'Noche';
  box.classList.remove('hidden');
  $('compareControls').classList.remove('hidden');

  let pct = 50;
  function applySplit(p) {
    pct = Math.max(4, Math.min(96, p));
    topWrap.style.width = pct + '%';
    $('cmpLeftImg').style.width = (10000 / pct) + '%';
    handle.style.left = pct + '%';
  }
  applySplit(50);

  let dragging = false;
  function moveFromClientX(cx) {
    const rect = box.getBoundingClientRect();
    applySplit(((cx - rect.left) / rect.width) * 100);
  }
  box.addEventListener('pointerdown', (e) => { dragging = true; moveFromClientX(e.clientX); });
  window.addEventListener('pointermove', (e) => { if (dragging) moveFromClientX(e.clientX); });
  window.addEventListener('pointerup', () => { dragging = false; });
}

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

function escapeHtml(s) {
  return String(s || '').replace(/[&<>"']/g, (m) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[m]));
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

  // 1. 3D Model
  if (m.model_glb) {
    $('sec3d').classList.remove('hidden');
    initThreeViewer(m.model_glb, m.cameras || []);
  }

  // 2. Renders + Day/Night Comparison
  const renders = m.renders || [];
  if (renders.length >= 1) {
    $('secRenders').classList.remove('hidden');
    if (renders.length >= 2) {
      initCompareSlider(renders[0], renders[1]);
    } else {
      $('singleRenderImg').src = renders[0].url;
      $('singleRenderBox').classList.remove('hidden');
    }
    const strip = $('renderThumbs');
    strip.innerHTML = '';
    renders.forEach((r) => {
      const card = document.createElement('div');
      card.className = 'thumb-card';
      card.innerHTML = `<img src="${r.url}" alt="${escapeHtml(r.label)}" /><div class="cap">${escapeHtml(r.label)}</div>`;
      card.onclick = () => window.open(r.url, '_blank');
      strip.appendChild(card);
    });
  }

  // 3. Architectural Plans (PDF)
  const plans = m.plans || [];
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
      btn.textContent = p.label;
      btn.onclick = () => selectPlan(p, btn);
      tabs.appendChild(btn);
      if (idx === 0) selectPlan(p, btn);
    });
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
