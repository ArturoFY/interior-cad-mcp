const $ = (id) => document.getElementById(id);

let cachedProjects = [];
let cachedComments = [];
let cachedBranding = null;
let cachedAccount = null;
let editingSlug = null;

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

function slugify(s) {
  return String(s || '')
    .toLowerCase()
    .normalize('NFD').replace(/[\u0300-\u036f]/g, '')
    .replace(/[^a-z0-9]+/g, '-')
    .replace(/^-+|-+$/g, '')
    .slice(0, 64);
}

function buildWhatsAppMessage(proj) {
  const url = `${window.location.origin}/p/${proj.slug}`;
  const studio = cachedBranding?.studio_name || 'Nuestro estudio';
  const greeting = proj.client_name ? `Hola ${proj.client_name}` : 'Hola';
  return `${greeting}, te compartimos la presentacion interactiva 3D, renders y planos de "${proj.title}" (${studio}):\n${url}${proj.has_pin ? '\n\n(Recuerda ingresar tu PIN de acceso privado)' : ''}`;
}

function buildWhatsAppUrl(proj) {
  const msg = encodeURIComponent(buildWhatsAppMessage(proj));
  const cleanPhone = String(proj.client_phone || '').replace(/[^0-9]/g, '');
  return cleanPhone ? `https://wa.me/${cleanPhone}?text=${msg}` : `https://wa.me/?text=${msg}`;
}

// =============================================================================
// 1. DAY / NIGHT THEME TOGGLE + DIALOG FALLBACK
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
}

$('btnThemeToggle')?.addEventListener('click', () => applyTheme(getTheme() === 'dark' ? 'light' : 'dark'));
applyTheme(getTheme());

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
// 2. ADMIN NAVIGATION (4 MODULES: PROJECTS, COMMENTS, BRANDING, ACCOUNT)
// =============================================================================

function selectAdminTab(tabName) {
  document.querySelectorAll('[data-admin-tab]').forEach((b) => {
    b.setAttribute('aria-selected', String(b.dataset.adminTab === tabName));
  });
  $('tabProjects').classList.toggle('hidden', tabName !== 'projects');
  $('tabComments').classList.toggle('hidden', tabName !== 'comments');
  $('tabBranding').classList.toggle('hidden', tabName !== 'branding');
  $('tabAccount').classList.toggle('hidden', tabName !== 'account');
}

document.querySelectorAll('[data-admin-tab]').forEach((btn) => {
  btn.addEventListener('click', () => selectAdminTab(btn.dataset.adminTab));
});

function selectPmTab(key) {
  document.querySelectorAll('[data-pm-tab]').forEach((b) => {
    b.setAttribute('aria-selected', String(b.dataset.pmTab === key));
  });
  $('pmTabGeneral').classList.toggle('hidden', key !== 'general');
  $('pmTabRenders').classList.toggle('hidden', key !== 'renders');
  $('pmTabPlans').classList.toggle('hidden', key !== 'plans');
}

document.querySelectorAll('[data-pm-tab]').forEach((btn) => {
  btn.addEventListener('click', () => selectPmTab(btn.dataset.pmTab));
});

// =============================================================================
// 3. BRANDING & DUAL LIVE PREVIEW (DAY + NIGHT)
// =============================================================================

function updateBrandingPreview() {
  const name = $('bName').value.trim() || 'ATELIER 3D STUDIO';
  const tag = $('bTagline').value.trim() || 'Arquitectura & Diseno Interior 3D';
  const acc = $('bAccent').value || '#b57a22';
  $('prevNameLight').textContent = name;
  $('prevTagLight').textContent = tag;
  $('prevNameDark').textContent = name;
  $('prevTagDark').textContent = tag;
  $('prevBtnLight').style.background = acc;
  $('prevBtnLight').style.borderColor = acc;
  $('prevBtnDark').style.background = acc;
  $('prevBtnDark').style.borderColor = acc;
}

['bName', 'bTagline', 'bAccent'].forEach((id) => {
  $(id)?.addEventListener('input', updateBrandingPreview);
});

document.querySelectorAll('[data-swatch]').forEach((sw) => {
  sw.addEventListener('click', () => {
    $('bAccent').value = sw.dataset.swatch;
    updateBrandingPreview();
  });
});

function applyBrandingUI(b) {
  if (!b) return;
  cachedBranding = b;
  $('brandName').textContent = b.studio_name || 'ATELIER 3D STUDIO';
  if (b.accent_color) document.documentElement.style.setProperty('--accent', b.accent_color);
  if (b.logo_url) {
    const src = b.logo_url + (b.logo_url.includes('?') ? '&' : '?') + 't=' + Date.now();
    $('brandLogo').src = src;
    $('brandLogo').classList.remove('hidden');
    $('brandMark').classList.add('hidden');
    $('loginLogo').src = src;
    $('prevLogoLight').src = src;
    $('prevLogoDark').src = src;
  }
  $('bName').value = b.studio_name || '';
  $('bTagline').value = b.tagline || '';
  $('bWhatsapp').value = b.whatsapp_number || '';
  $('bAccent').value = b.accent_color || '#b57a22';
  updateBrandingPreview();
}

function applyAccountUI(acc) {
  if (!acc) return;
  cachedAccount = acc;
  $('brandSubAdmin').textContent = `Admin • ${acc.admin_name || 'Administrador'}`;
  $('accName').value = acc.admin_name || 'Administrador';
  $('accEmail').value = acc.admin_email || '';
  $('accVersion').textContent = `v${acc.portal_version || '2.0.0'}`;
  $('accTokenPreview').textContent = acc.publish_token_preview || '••••••••';
  $('accPwStatus').textContent = acc.has_custom_password
    ? 'Personalizada (guardada de forma segura en BD)'
    : 'Inicial (desde configuracion del servidor)';
}

// =============================================================================
// 4. PROJECTS LIST WITH LIGHTWEIGHT PREVIEW + DIRECT WHATSAPP SEND
// =============================================================================

async function patchProject(slug, body) {
  const resp = await fetch(`/api/admin/projects/${encodeURIComponent(slug)}`, {
    method: 'PATCH',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  });
  if (!resp.ok) {
    showToast('Error al actualizar el proyecto.');
    return false;
  }
  showToast('Cambios guardados.');
  await loadOverview();
  return true;
}

async function confirmAndDeleteProject(slug) {
  const dlg = $('confirmDeleteDialog');
  $('cdText').textContent = `Se eliminara permanentemente el proyecto "${slug}" junto con su modelo 3D, renders, planos PDF y comentarios.`;
  dlg.returnValue = '';
  dlg.showModal();
  dlg.addEventListener('close', async () => {
    const val = dlg.returnValue;
    dlg.returnValue = '';
    if (val !== 'confirm') return;
    const resp = await fetch(`/api/admin/projects/${encodeURIComponent(slug)}`, { method: 'DELETE' });
    if (resp.ok) {
      showToast('Proyecto eliminado.');
      loadOverview();
    } else {
      showToast('No se pudo eliminar el proyecto.');
    }
  }, { once: true });
}

function renderProjects() {
  const q = ($('projSearch')?.value || '').trim().toLowerCase();
  const st = $('projStatusFilter')?.value || 'all';

  const activeCount = cachedProjects.filter((p) => p.is_active).length;
  const approvedCount = cachedProjects.filter((p) => p.approval_status === 'approved').length;
  const openComments = cachedProjects.reduce((acc, p) => acc + (p.comments_open || 0), 0);

  $('statsGrid').innerHTML = [
    ['Proyectos', cachedProjects.length],
    ['Links Activos', activeCount],
    ['Aprobados', approvedCount],
    ['Comentarios Abiertos', openComments],
  ].map(([k, v]) => `<div class="metric-box"><div class="k">${k}</div><div class="v">${v}</div></div>`).join('');

  const filtered = cachedProjects.filter((p) => {
    const stOk = st === 'all' || p.approval_status === st;
    const hay = `${p.title} ${p.client_name} ${p.slug} ${p.location}`.toLowerCase();
    return stOk && (!q || hay.includes(q));
  });

  if (!filtered.length) {
    $('projectsList').innerHTML = '<div style="color:var(--muted); font-size:13.5px; padding:12px 0;">No hay proyectos aqui todavia. Usa <strong>+ Nuevo Proyecto</strong> o publica desde Antigravity.</div>';
    return;
  }

  $('projectsList').innerHTML = filtered.map((p) => {
    const fullUrl = `${window.location.origin}/p/${p.slug}`;
    const waUrl = buildWhatsAppUrl(p);
    const pillTxt = p.approval_status === 'approved' ? 'Aprobado' : p.approval_status === 'changes_requested' ? 'Pide ajustes' : 'En revision';
    const renders = p.manifest?.renders || [];
    const plans = p.manifest?.plans || [];
    const has3d = Boolean(p.manifest?.model_glb);
    const coverRender = renders.find((r) => r.mode === 'day') || renders[0];
    const thumbHtml = coverRender
      ? `<a class="proj-thumb" href="/p/${encodeURIComponent(p.slug)}" target="_blank" rel="noopener" title="Abrir presentacion">
           <img src="${escapeHtml(coverRender.url)}" alt="${escapeHtml(p.title)}" loading="lazy" />
           ${has3d ? '<span class="proj-thumb-tag">3D</span>' : ''}
         </a>`
      : `<a class="proj-thumb" href="/p/${encodeURIComponent(p.slug)}" target="_blank" rel="noopener">
           <span>${has3d ? 'Modelo 3D' : plans.length ? 'Planos PDF' : 'Sin vista'}</span>
         </a>`;

    return `
      <div class="project-row-card">
        <div class="proj-card-layout">
          ${thumbHtml}
          <div style="min-inline-size:0;">
            <div style="display:flex; flex-wrap:wrap; justify-content:space-between; gap:10px; align-items:flex-start; margin-bottom:10px;">
              <div>
                <div style="display:flex; flex-wrap:wrap; align-items:center; gap:8px;">
                  <strong style="font-size:15.5px;">${escapeHtml(p.title)}</strong>
                  <span class="pill ${p.approval_status}">${pillTxt}</span>
                </div>
                <div style="font-size:12.5px; color:var(--muted); margin-top:4px;">
                  ${escapeHtml(p.client_name || 'Sin cliente')}${p.client_phone ? ' (' + escapeHtml(p.client_phone) + ')' : ''} &bull;
                  <code>/p/${escapeHtml(p.slug)}</code> &bull;
                  ${p.has_pin ? 'Con PIN' : 'Libre'} &bull; ${renders.length} renders &bull; ${plans.length} planos
                </div>
              </div>
              <div class="toolbar-group">
                <a class="btn sm success" href="${escapeHtml(waUrl)}" target="_blank" rel="noopener" title="Enviar enlace al cliente por WhatsApp">Enviar Cliente</a>
                <button type="button" class="btn sm primary" onclick="openProjectManager('${escapeHtml(p.slug)}')">Editar / Pares</button>
                <button type="button" class="btn sm" onclick="copyShareLink('${escapeHtml(fullUrl)}')">Copiar Link</button>
                <a class="btn sm subtle" href="/p/${encodeURIComponent(p.slug)}" target="_blank" rel="noopener">Abrir</a>
                <button type="button" class="btn sm danger" onclick="confirmAndDeleteProject('${escapeHtml(p.slug)}')">Eliminar</button>
              </div>
            </div>
            <div style="display:flex; flex-wrap:wrap; gap:16px; padding-top:9px; border-top:1px solid var(--border);">
              <label class="switch">
                <input type="checkbox" ${p.is_active ? 'checked' : ''} onchange="patchProject('${escapeHtml(p.slug)}', {is_active: this.checked})" />
                <span class="track"></span> Activo
              </label>
              <label class="switch">
                <input type="checkbox" ${p.show_budget ? 'checked' : ''} onchange="patchProject('${escapeHtml(p.slug)}', {show_budget: this.checked})" />
                <span class="track"></span> Presupuesto
              </label>
              <label class="switch">
                <input type="checkbox" ${p.show_melamine ? 'checked' : ''} onchange="patchProject('${escapeHtml(p.slug)}', {show_melamine: this.checked})" />
                <span class="track"></span> Melamina
              </label>
            </div>
          </div>
        </div>
      </div>
    `;
  }).join('');
}

$('projSearch')?.addEventListener('input', renderProjects);
$('projStatusFilter')?.addEventListener('change', renderProjects);

function copyShareLink(url) {
  navigator.clipboard.writeText(url).then(() => showToast('Enlace copiado al portapapeles.'));
}

// =============================================================================
// 5. CREATE NEW PROJECT MANUALLY MODAL
// =============================================================================

let cpSlugEditedManually = false;
$('cpSlug')?.addEventListener('input', () => { cpSlugEditedManually = true; });
$('cpName')?.addEventListener('input', () => {
  if (!cpSlugEditedManually) $('cpSlug').value = slugify($('cpName').value);
});

$('btnNewProject')?.addEventListener('click', () => {
  $('createProjectForm').reset();
  $('cpErr').textContent = '';
  cpSlugEditedManually = false;
  $('createProjectModal').showModal();
});
$('btnCpClose')?.addEventListener('click', () => $('createProjectModal').close());
$('btnCpCancel')?.addEventListener('click', () => $('createProjectModal').close());

$('createProjectForm')?.addEventListener('submit', async (e) => {
  e.preventDefault();
  $('cpErr').textContent = '';
  const btn = $('btnCpSubmit');
  btn.disabled = true;
  btn.textContent = 'Subiendo...';

  try {
    const fd = new FormData();
    fd.append('title', $('cpName').value.trim());
    fd.append('slug', $('cpSlug').value.trim());
    fd.append('client_name', $('cpClient').value.trim());
    fd.append('client_phone', $('cpPhone').value.trim());
    fd.append('location', $('cpLocation').value.trim());
    fd.append('access_pin', $('cpPin').value.trim());
    fd.append('description', $('cpDesc').value.trim());

    if ($('cpModel').files[0]) fd.append('model_glb', $('cpModel').files[0]);
    Array.from($('cpRenders').files || []).forEach((f) => fd.append('renders', f));
    Array.from($('cpPlans').files || []).forEach((f) => fd.append('plans', f));

    const resp = await fetch('/api/admin/projects', { method: 'POST', body: fd });
    const data = await resp.json();
    if (!resp.ok) {
      $('cpErr').textContent = data.detail || 'No se pudo crear el proyecto.';
      return;
    }
    $('createProjectModal').close();
    showToast(`Proyecto "${data.slug}" publicado.`);
    await loadOverview();
  } catch {
    $('cpErr').textContent = 'Error de conexion al subir archivos.';
  } finally {
    btn.disabled = false;
    btn.textContent = 'Crear y Publicar Proyecto';
  }
});

// =============================================================================
// 6. PROJECT MANAGER MODAL (GENERAL + RENDERS DAY/NIGHT + 3D MODEL + PDFS)
// =============================================================================

function openProjectManager(slug) {
  const proj = cachedProjects.find((p) => p.slug === slug);
  if (!proj) return;
  editingSlug = slug;

  $('pmTitle').textContent = proj.title || slug;
  $('pmSlugSub').textContent = `Codigo (slug): ${slug} • ${proj.has_pin ? 'Con PIN' : 'Acceso libre'}`;
  $('pmEditTitle').value = proj.title || '';
  $('pmEditClient').value = proj.client_name || '';
  $('pmEditPhone').value = proj.client_phone || '';
  $('pmEditLocation').value = proj.location || '';
  $('pmEditDesc').value = proj.description || '';
  $('pmEditPin').value = '';
  $('btnSendWaDirect').href = buildWhatsAppUrl(proj);

  $('pmModelStatus').textContent = proj.manifest?.model_glb
    ? 'Modelo 3D activo cargado (.glb). Puedes reemplazarlo subiendo un archivo nuevo:'
    : 'Aun no hay modelo 3D cargado. Sube un archivo .glb para activar el visor interactivo:';

  renderModalRenders(proj);
  renderModalPlans(proj);
  selectPmTab('general');

  const dlg = $('projectModal');
  if (!dlg.open) dlg.showModal();
}

$('btnCopySlug')?.addEventListener('click', () => {
  if (!editingSlug) return;
  navigator.clipboard.writeText(editingSlug).then(() => showToast(`Slug "${editingSlug}" copiado.`));
});

function renderModalRenders(proj) {
  const renders = proj.manifest?.renders || [];
  const wrap = $('pmRendersList');
  if (!renders.length) {
    wrap.innerHTML = '<div style="color:var(--muted); font-size:13px;">Este proyecto aun no tiene renders. Sube imagenes abajo.</div>';
    return;
  }
  wrap.innerHTML = renders.map((r) => `
    <div class="render-editor-row" data-fn="${escapeHtml(r.filename)}">
      <img src="${escapeHtml(r.url)}" alt="${escapeHtml(r.label)}" loading="lazy" />
      <div class="render-editor-fields">
        <div class="field">
          <label>Etiqueta visible</label>
          <input type="text" class="re-label" value="${escapeHtml(r.label || '')}" placeholder="Ej. Escritorio Dia" />
        </div>
        <div class="field">
          <label>Ambiente / Escena (mismo nombre = par)</label>
          <input type="text" class="re-scene" value="${escapeHtml(r.scene || '')}" placeholder="Ej. Vista Escritorio" />
        </div>
        <div class="field">
          <label>Modo</label>
          <select class="re-mode">
            <option value="" ${!r.mode ? 'selected' : ''}>Auto</option>
            <option value="day" ${r.mode === 'day' ? 'selected' : ''}>Dia</option>
            <option value="night" ${r.mode === 'night' ? 'selected' : ''}>Noche</option>
            <option value="other" ${r.mode === 'other' ? 'selected' : ''}>Variante</option>
          </select>
        </div>
        <div class="field">
          <label>Piso / Nivel</label>
          <input type="text" class="re-floor" value="${escapeHtml(r.floor || '')}" placeholder="Ej. Piso 1" />
        </div>
      </div>
      <button type="button" class="btn sm danger" onclick="deleteSingleRender('${escapeHtml(proj.slug)}', '${escapeHtml(r.filename)}')">Quitar</button>
    </div>
  `).join('');
}

function renderModalPlans(proj) {
  const plans = proj.manifest?.plans || [];
  const wrap = $('pmPlansList');
  if (!plans.length) {
    wrap.innerHTML = '<div style="color:var(--muted); font-size:13px;">No hay planos PDF cargados.</div>';
    return;
  }
  wrap.innerHTML = plans.map((p) => `
    <div class="comment-item" style="display:flex; justify-content:space-between; align-items:center; gap:10px;">
      <div>
        <strong>${escapeHtml(p.label || p.filename)}</strong>
        <div style="font-size:11.5px; color:var(--muted);">${escapeHtml(p.filename)}${p.floor ? ' • ' + escapeHtml(p.floor) : ''}</div>
      </div>
      <div class="toolbar-group">
        <a class="btn sm subtle" href="${escapeHtml(p.url)}" target="_blank" rel="noopener">Ver</a>
        <button type="button" class="btn sm danger" onclick="deleteSinglePlan('${escapeHtml(proj.slug)}', '${escapeHtml(p.filename)}')">Quitar</button>
      </div>
    </div>
  `).join('');
}

$('btnPmClose').onclick = () => $('projectModal').close();

$('pmGeneralForm').addEventListener('submit', async (e) => {
  e.preventDefault();
  if (!editingSlug) return;
  const body = {
    title: $('pmEditTitle').value.trim(),
    client_name: $('pmEditClient').value.trim(),
    client_phone: $('pmEditPhone').value.trim(),
    location: $('pmEditLocation').value.trim(),
    description: $('pmEditDesc').value.trim(),
  };
  const pinInput = $('pmEditPin').value.trim();
  if (pinInput.toUpperCase() === 'QUITAR') body.access_pin = '';
  else if (pinInput) body.access_pin = pinInput;

  const ok = await patchProject(editingSlug, body);
  if (ok) {
    const updated = cachedProjects.find((p) => p.slug === editingSlug);
    if (updated) openProjectManager(editingSlug);
  }
});

$('btnCopyWaMsg').onclick = () => {
  const proj = cachedProjects.find((p) => p.slug === editingSlug);
  if (!proj) return;
  navigator.clipboard.writeText(buildWhatsAppMessage(proj)).then(() => showToast('Mensaje copiado para WhatsApp.'));
};

$('btnSaveRendersMeta').onclick = async () => {
  if (!editingSlug) return;
  const rows = Array.from($('pmRendersList').querySelectorAll('.render-editor-row'));
  const rendersPayload = rows.map((row) => ({
    filename: row.dataset.fn,
    label: row.querySelector('.re-label').value.trim(),
    scene: row.querySelector('.re-scene').value.trim(),
    mode: row.querySelector('.re-mode').value,
    floor: row.querySelector('.re-floor').value.trim(),
  }));
  const resp = await fetch(`/api/admin/projects/${encodeURIComponent(editingSlug)}/renders`, {
    method: 'PUT',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ renders: rendersPayload }),
  });
  if (resp.ok) {
    showToast('Pares Dia/Noche y escenas guardados.');
    await loadOverview();
    const updated = cachedProjects.find((p) => p.slug === editingSlug);
    if (updated) renderModalRenders(updated);
  } else {
    showToast('Error al guardar metadatos.');
  }
};

$('pmUploadRenderForm').addEventListener('submit', async (e) => {
  e.preventDefault();
  if (!editingSlug) return;
  const files = $('upRenderFiles').files;
  if (!files || !files.length) return;
  const fd = new FormData();
  Array.from(files).forEach((f) => fd.append('files', f));
  fd.append('scene', $('upRenderScene').value.trim());
  fd.append('mode', $('upRenderMode').value);
  const resp = await fetch(`/api/admin/projects/${encodeURIComponent(editingSlug)}/renders`, { method: 'POST', body: fd });
  if (resp.ok) {
    $('upRenderFiles').value = '';
    showToast('Renders subidos correctamente.');
    await loadOverview();
    const updated = cachedProjects.find((p) => p.slug === editingSlug);
    if (updated) renderModalRenders(updated);
  } else {
    showToast('Error al subir renders.');
  }
});

async function deleteSingleRender(slug, filename) {
  const resp = await fetch(`/api/admin/projects/${encodeURIComponent(slug)}/renders/${encodeURIComponent(filename)}`, { method: 'DELETE' });
  if (resp.ok) {
    showToast('Render eliminado.');
    await loadOverview();
    const updated = cachedProjects.find((p) => p.slug === slug);
    if (updated) renderModalRenders(updated);
  }
}

$('pmUploadModelForm').addEventListener('submit', async (e) => {
  e.preventDefault();
  if (!editingSlug || !$('upModelFile').files[0]) return;
  const fd = new FormData();
  fd.append('model_glb', $('upModelFile').files[0]);
  const resp = await fetch(`/api/admin/projects/${encodeURIComponent(editingSlug)}/model`, { method: 'POST', body: fd });
  if (resp.ok) {
    $('upModelFile').value = '';
    showToast('Modelo 3D (.glb) actualizado.');
    await loadOverview();
    const updated = cachedProjects.find((p) => p.slug === editingSlug);
    if (updated) openProjectManager(editingSlug);
  } else {
    showToast('Error al subir el modelo 3D.');
  }
});

$('pmUploadPlanForm').addEventListener('submit', async (e) => {
  e.preventDefault();
  if (!editingSlug) return;
  const files = $('upPlanFiles').files;
  if (!files || !files.length) return;
  const fd = new FormData();
  Array.from(files).forEach((f) => fd.append('files', f));
  fd.append('floor', $('upPlanFloor').value.trim());
  const resp = await fetch(`/api/admin/projects/${encodeURIComponent(editingSlug)}/plans`, { method: 'POST', body: fd });
  if (resp.ok) {
    $('upPlanFiles').value = '';
    showToast('Planos PDF subidos.');
    await loadOverview();
    const updated = cachedProjects.find((p) => p.slug === editingSlug);
    if (updated) renderModalPlans(updated);
  } else {
    showToast('Error al subir planos PDF.');
  }
});

async function deleteSinglePlan(slug, filename) {
  const resp = await fetch(`/api/admin/projects/${encodeURIComponent(slug)}/plans/${encodeURIComponent(filename)}`, { method: 'DELETE' });
  if (resp.ok) {
    showToast('Plano PDF eliminado.');
    await loadOverview();
    const updated = cachedProjects.find((p) => p.slug === slug);
    if (updated) renderModalPlans(updated);
  }
}

// =============================================================================
// 7. ACCOUNT & SECURITY (PROFILE, CHANGE PASSWORD, LOGOUT ALL)
// =============================================================================

$('profileForm')?.addEventListener('submit', async (e) => {
  e.preventDefault();
  const resp = await fetch('/api/admin/account/profile', {
    method: 'PUT',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      admin_name: $('accName').value.trim(),
      admin_email: $('accEmail').value.trim(),
    }),
  });
  if (resp.ok) {
    showToast('Perfil actualizado.');
    loadOverview();
  } else {
    showToast('No se pudo actualizar el perfil.');
  }
});

$('passwordForm')?.addEventListener('submit', async (e) => {
  e.preventDefault();
  const msgEl = $('pwMsg');
  msgEl.textContent = '';
  const cur = $('pwCurrent').value;
  const nw = $('pwNew').value;
  const cf = $('pwConfirm').value;
  if (nw !== cf) {
    msgEl.style.color = 'var(--danger)';
    msgEl.textContent = 'Las nuevas contrasenas no coinciden.';
    return;
  }
  const resp = await fetch('/api/admin/account/password', {
    method: 'PUT',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ current_password: cur, new_password: nw }),
  });
  const data = await resp.json();
  if (!resp.ok) {
    msgEl.style.color = 'var(--danger)';
    msgEl.textContent = data.detail || 'No se pudo cambiar la contrasena.';
    return;
  }
  $('passwordForm').reset();
  msgEl.style.color = 'var(--ok)';
  msgEl.textContent = 'Contrasena actualizada. Tus sesiones anteriores fueron cerradas.';
  showToast('Contrasena actualizada correctamente.');
  loadOverview();
});

$('btnLogoutAll')?.addEventListener('click', async () => {
  await fetch('/api/admin/account/logout-all', { method: 'POST' });
  showToast('Todas las sesiones fueron cerradas.');
  loadOverview();
});

// =============================================================================
// 8. COMMENTS, OVERVIEW & AUTH
// =============================================================================

async function toggleResolveComment(id, resolved) {
  const resp = await fetch(`/api/admin/comments/${id}/resolve?resolved=${resolved ? 'true' : 'false'}`, { method: 'PATCH' });
  if (resp.ok) {
    showToast(resolved ? 'Comentario marcado como resuelto.' : 'Comentario reabierto.');
    loadOverview();
  }
}

function renderAdminComments() {
  const mode = $('commentFilter')?.value || 'all';
  const list = cachedComments.filter((c) => mode === 'all' || (mode === 'open' ? !c.resolved : Boolean(c.resolved)));
  if (!list.length) {
    $('adminCommentsList').innerHTML = '<div style="color:var(--muted); font-size:13.5px;">No hay comentarios en esta vista.</div>';
    return;
  }
  $('adminCommentsList').innerHTML = list.map((c) => `
    <div class="comment-item">
      <div class="comment-meta">
        <span><strong>${escapeHtml(c.author_name)}</strong> en <code>/p/${escapeHtml(c.project_slug)}</code> (${escapeHtml(c.section)})</span>
        <span>${escapeHtml(c.created_at)}</span>
      </div>
      <div style="font-size:13.5px; margin:6px 0 10px;">${escapeHtml(c.message)}</div>
      <button type="button" class="btn sm ${c.resolved ? 'subtle' : 'success'}" onclick="toggleResolveComment(${c.id}, ${c.resolved ? 'false' : 'true'})">
        ${c.resolved ? 'Reabrir' : 'Marcar como Resuelto'}
      </button>
    </div>
  `).join('');
}

$('commentFilter')?.addEventListener('change', renderAdminComments);

async function loadOverview() {
  const resp = await fetch('/api/admin/overview');
  if (resp.status === 401) {
    $('loginGate').classList.remove('hidden');
    $('adminMain').classList.add('hidden');
    $('adminMobileNav').classList.add('hidden');
    $('btnLogout').classList.add('hidden');
    return;
  }
  const data = await resp.json();
  $('loginGate').classList.add('hidden');
  $('adminMain').classList.remove('hidden');
  $('adminMobileNav').classList.remove('hidden');
  $('btnLogout').classList.remove('hidden');

  cachedProjects = data.projects || [];
  cachedComments = data.comments || [];
  applyBrandingUI(data.branding);
  applyAccountUI(data.account);
  renderProjects();
  renderAdminComments();
}

$('loginForm').addEventListener('submit', async (e) => {
  e.preventDefault();
  $('loginErr').textContent = '';
  const resp = await fetch('/api/admin/login', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ password: $('adminPass').value }),
  });
  if (!resp.ok) {
    $('loginErr').textContent = 'Contrasena incorrecta.';
    return;
  }
  $('adminPass').value = '';
  loadOverview();
});

$('btnLogout').addEventListener('click', async () => {
  await fetch('/api/admin/logout', { method: 'POST' });
  loadOverview();
});

$('btnRefresh').addEventListener('click', loadOverview);

$('brandingForm').addEventListener('submit', async (e) => {
  e.preventDefault();
  const resp = await fetch('/api/admin/branding', {
    method: 'PUT',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      studio_name: $('bName').value,
      tagline: $('bTagline').value,
      whatsapp_number: $('bWhatsapp').value,
      accent_color: $('bAccent').value,
    }),
  });
  if (resp.ok) {
    applyBrandingUI(await resp.json());
    showToast('Identidad actualizada en todo el portal.');
  }
});

$('logoForm').addEventListener('submit', async (e) => {
  e.preventDefault();
  const fd = new FormData();
  fd.append('logo', $('logoFile').files[0]);
  const resp = await fetch('/api/admin/branding/logo', { method: 'POST', body: fd });
  if (resp.ok) {
    applyBrandingUI(await resp.json());
    showToast('Logo actualizado.');
  } else {
    showToast('Error al subir logo (usa PNG/SVG/WEBP).');
  }
});

window.patchProject = patchProject;
window.confirmAndDeleteProject = confirmAndDeleteProject;
window.openProjectManager = openProjectManager;
window.copyShareLink = copyShareLink;
window.deleteSingleRender = deleteSingleRender;
window.deleteSinglePlan = deleteSinglePlan;
window.toggleResolveComment = toggleResolveComment;

loadOverview();
