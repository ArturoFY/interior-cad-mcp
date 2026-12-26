const $ = (id) => document.getElementById(id);

function showToast(msg) {
  const t = $('toast');
  t.textContent = msg;
  t.classList.remove('hidden');
  clearTimeout(window._toastTimer);
  window._toastTimer = setTimeout(() => t.classList.add('hidden'), 3000);
}

function escapeHtml(s) {
  return String(s || '').replace(/[&<>"']/g, (m) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[m]));
}

function applyBrandingUI(b) {
  if (!b) return;
  $('brandName').textContent = b.studio_name || 'ATELIER 3D STUDIO';
  if (b.accent_color) document.documentElement.style.setProperty('--accent', b.accent_color);
  if (b.logo_url) {
    $('brandLogo').src = b.logo_url + '?t=' + Date.now();
    $('brandLogo').classList.remove('hidden');
    $('brandMark').classList.add('hidden');
  }
  $('bName').value = b.studio_name || '';
  $('bTagline').value = b.tagline || '';
  $('bWhatsapp').value = b.whatsapp_number || '';
  $('bAccent').value = b.accent_color || '#d69630';
}

async function patchProject(slug, body) {
  const resp = await fetch(`/api/admin/projects/${encodeURIComponent(slug)}`, {
    method: 'PATCH',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  });
  if (!resp.ok) {
    showToast('Error al actualizar el proyecto.');
    return;
  }
  showToast('Cambios guardados.');
  loadOverview();
}

async function deleteProject(slug) {
  if (!confirm(`Eliminar permanentemente el proyecto "${slug}" y sus archivos?`)) return;
  const resp = await fetch(`/api/admin/projects/${encodeURIComponent(slug)}`, { method: 'DELETE' });
  if (resp.ok) {
    showToast('Proyecto eliminado.');
    loadOverview();
  }
}

async function setPinPrompt(slug, hasPin) {
  const val = prompt(
    hasPin
      ? `Nuevo PIN para "${slug}" (deja vacio para quitar la proteccion por PIN):`
      : `Ingresa un PIN de acceso para "${slug}" (ej. 2026):`
  );
  if (val === null) return;
  await patchProject(slug, { access_pin: val });
}

async function toggleResolveComment(id, resolved) {
  const resp = await fetch(`/api/admin/comments/${id}/resolve?resolved=${resolved ? 'true' : 'false'}`, { method: 'PATCH' });
  if (resp.ok) {
    showToast(resolved ? 'Comentario marcado resuelto.' : 'Comentario reabierto.');
    loadOverview();
  }
}

function renderProjects(projects) {
  const activeCount = projects.filter((p) => p.is_active).length;
  const approvedCount = projects.filter((p) => p.approval_status === 'approved').length;
  const openComments = projects.reduce((acc, p) => acc + (p.comments_open || 0), 0);

  $('statsGrid').innerHTML = [
    ['Total Proyectos', projects.length],
    ['Links Activos', activeCount],
    ['Aprobados', approvedCount],
    ['Comentarios Abiertos', openComments],
  ].map(([k, v]) => `<div class="metric-box"><div class="k">${k}</div><div class="v">${v}</div></div>`).join('');

  if (!projects.length) {
    $('projectsList').innerHTML = '<div style="color:var(--muted); font-size:13px;">Aun no hay proyectos publicados. Usa <code>cad_publish_client_portal</code> en Antigravity para publicar tu primer proyecto 3D.</div>';
    return;
  }

  $('projectsList').innerHTML = projects.map((p) => {
    const fullUrl = `${window.location.origin}/p/${p.slug}`;
    const pillTxt = p.approval_status === 'approved' ? 'Aprobado' : p.approval_status === 'changes_requested' ? 'Pide Cambios' : 'Pendiente';
    return `
      <div class="comment-item" style="padding:16px; margin-bottom:14px;">
        <div style="display:flex; flex-wrap:wrap; justify-content:space-between; gap:10px; align-items:center; margin-bottom:12px;">
          <div>
            <div style="font-weight:700; font-size:15px;">${escapeHtml(p.title)} <span class="pill ${p.approval_status}" style="margin-left:8px;">${pillTxt}</span></div>
            <div style="font-size:12px; color:var(--muted); margin-top:2px;">
              ${escapeHtml(p.client_name || 'Sin cliente')} &bull; <code>/p/${escapeHtml(p.slug)}</code> &bull;
              ${p.has_pin ? 'Con PIN' : 'Sin PIN'} &bull; ${p.comments_open || 0} comentario(s) abierto(s)
            </div>
          </div>
          <div style="display:flex; gap:6px; flex-wrap:wrap;">
            <button class="btn sm" onclick="navigator.clipboard.writeText('${fullUrl}').then(() => showToast('Link copiado!'))">Copiar Link</button>
            <a class="btn sm primary" href="/p/${encodeURIComponent(p.slug)}" target="_blank">Abrir Cliente</a>
            <button class="btn sm" onclick="setPinPrompt('${escapeHtml(p.slug)}', ${p.has_pin ? 'true' : 'false'})">${p.has_pin ? 'Cambiar/Quitar PIN' : 'Poner PIN'}</button>
            <button class="btn sm danger" onclick="deleteProject('${escapeHtml(p.slug)}')">Eliminar</button>
          </div>
        </div>
        <div style="display:flex; flex-wrap:wrap; gap:20px; padding-top:10px; border-top:1px solid var(--border);">
          <label class="switch">
            <input type="checkbox" ${p.is_active ? 'checked' : ''} onchange="patchProject('${escapeHtml(p.slug)}', {is_active: this.checked})" />
            <span class="track"></span> Link Activo
          </label>
          <label class="switch">
            <input type="checkbox" ${p.show_budget ? 'checked' : ''} onchange="patchProject('${escapeHtml(p.slug)}', {show_budget: this.checked})" />
            <span class="track"></span> Mostrar Presupuesto al Cliente
          </label>
          <label class="switch">
            <input type="checkbox" ${p.show_melamine ? 'checked' : ''} onchange="patchProject('${escapeHtml(p.slug)}', {show_melamine: this.checked})" />
            <span class="track"></span> Mostrar Despiece Melamina
          </label>
        </div>
      </div>
    `;
  }).join('');
}

function renderAdminComments(comments) {
  if (!comments.length) {
    $('adminCommentsList').innerHTML = '<div style="color:var(--muted); font-size:13px;">No hay comentarios registrados todavia.</div>';
    return;
  }
  $('adminCommentsList').innerHTML = comments.map((c) => `
    <div class="comment-item">
      <div class="comment-meta">
        <span><strong>${escapeHtml(c.author_name)}</strong> en <code>/p/${escapeHtml(c.project_slug)}</code> (${escapeHtml(c.section)})</span>
        <span>${escapeHtml(c.created_at)}</span>
      </div>
      <div style="font-size:13px; margin:6px 0 10px;">${escapeHtml(c.message)}</div>
      <button class="btn sm ${c.resolved ? '' : 'success'}" onclick="toggleResolveComment(${c.id}, ${c.resolved ? 'false' : 'true'})">
        ${c.resolved ? 'Reabrir' : 'Marcar como Resuelto'}
      </button>
    </div>
  `).join('');
}

async function loadOverview() {
  const resp = await fetch('/api/admin/overview');
  if (resp.status === 401) {
    $('loginGate').classList.remove('hidden');
    $('adminMain').classList.add('hidden');
    $('btnLogout').classList.add('hidden');
    return;
  }
  const data = await resp.json();
  $('loginGate').classList.add('hidden');
  $('adminMain').classList.remove('hidden');
  $('btnLogout').classList.remove('hidden');
  applyBrandingUI(data.branding);
  renderProjects(data.projects || []);
  renderAdminComments(data.comments || []);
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

document.querySelectorAll('.tabs .btn').forEach((btn) => {
  btn.addEventListener('click', () => {
    document.querySelectorAll('.tabs .btn').forEach((b) => b.classList.remove('active'));
    btn.classList.add('active');
    const tab = btn.dataset.tab;
    $('tabProjects').classList.toggle('hidden', tab !== 'projects');
    $('tabComments').classList.toggle('hidden', tab !== 'comments');
    $('tabBranding').classList.toggle('hidden', tab !== 'branding');
  });
});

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
    showToast('Branding actualizado en todo el portal.');
  }
});

$('logoForm').addEventListener('submit', async (e) => {
  e.preventDefault();
  const fd = new FormData();
  fd.append('logo', $('logoFile').files[0]);
  const resp = await fetch('/api/admin/branding/logo', { method: 'POST', body: fd });
  if (resp.ok) {
    applyBrandingUI(await resp.json());
    showToast('Logo del estudio actualizado.');
  } else {
    showToast('Error al subir logo (usa PNG/SVG).');
  }
});

window.patchProject = patchProject;
window.deleteProject = deleteProject;
window.setPinPrompt = setPinPrompt;
window.toggleResolveComment = toggleResolveComment;
window.showToast = showToast;

loadOverview();
