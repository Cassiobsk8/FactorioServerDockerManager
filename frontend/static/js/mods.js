        // Mods tab > installed mods: built-in content toggles, installed list, updates, upload.
        // The Mod Portal browser (search, install) lives in mods_browse.js.
        (function initMods() {
            const card = document.getElementById('mods-card');
            if (!card) return;
            const list = document.getElementById('mods-list');
            const table = document.getElementById('mods-table');
            const empty = document.getElementById('mods-empty');
            const count = document.getElementById('mods-count');
            const builtinBox = document.getElementById('mods-builtin');
            const message = document.getElementById('mods-message');
            const uploadForm = document.getElementById('mods-upload-form');
            const uploadFile = document.getElementById('mods-upload-file');
            const checkUpdatesButton = document.getElementById('mods-check-updates');
            let updates = {};

            function showMessage(text, isError) {
                message.textContent = text || '';
                message.classList.toggle('is-error', Boolean(isError));
                message.hidden = !text;
            }

            async function failure(res, fallbackKey) {
                const data = await res.json().catch(() => ({}));
                if (data.reason === 'account') return t('mods.error.account');
                return data.error || t(fallbackKey);
            }

            function modPath(name) {
                return `/api/mods/${encodeURIComponent(name)}`;
            }

            function renderBuiltin(builtin) {
                builtinBox.innerHTML = '';
                for (const mod of builtin) {
                    const label = document.createElement('label');
                    label.className = 'checkbox-row';
                    const input = document.createElement('input');
                    input.type = 'checkbox';
                    input.checked = Boolean(mod.enabled);
                    input.disabled = Boolean(mod.required);
                    input.addEventListener('change', () => setEnabled(mod.name, input.checked, input));
                    const text = document.createElement('span');
                    text.textContent = t(`mods.builtin.${mod.name}`);
                    label.append(input, text);
                    builtinBox.appendChild(label);
                }
            }

            function renderMods(mods) {
                list.innerHTML = '';
                count.textContent = String(mods.length);
                empty.hidden = mods.length > 0;
                table.hidden = mods.length === 0;
                for (const mod of mods) {
                    const tr = document.createElement('tr');
                    const update = updates[mod.name];
                    const updateCell = update && update.update_available
                        ? `<button type="button" class="text-button mod-update">${escapeHtml(t('mods.update_to').replace('{version}', update.latest))}</button>`
                        : '';
                    tr.innerHTML = `
                        <td><input type="checkbox" class="mod-enabled" ${mod.enabled ? 'checked' : ''} /></td>
                        <td>
                            <div class="save-main">
                                <span class="save-name">${escapeHtml(mod.title || mod.name)}</span>
                                <span class="save-meta">${escapeHtml(mod.name)}${mod.author ? ` • ${escapeHtml(mod.author)}` : ''}</span>
                            </div>
                        </td>
                        <td>${escapeHtml(mod.version)}</td>
                        <td>
                            <div class="saves-actions">
                                ${updateCell}
                                <button type="button" class="text-button danger-button mod-remove">${escapeHtml(t('mods.remove'))}</button>
                            </div>
                        </td>`;
                    const checkbox = tr.querySelector('.mod-enabled');
                    checkbox.addEventListener('change', () => setEnabled(mod.name, checkbox.checked, checkbox));
                    tr.querySelector('.mod-remove').addEventListener('click', () => removeMod(mod));
                    const updateButton = tr.querySelector('.mod-update');
                    if (updateButton) updateButton.addEventListener('click', () => updateMod(mod, updateButton));
                    list.appendChild(tr);
                }
            }

            async function loadMods() {
                try {
                    const res = await fetch('/api/mods');
                    if (!res.ok) return;
                    const data = await res.json();
                    renderBuiltin(data.builtin || []);
                    renderMods(data.mods || []);
                    document.dispatchEvent(new CustomEvent('mods:loaded', { detail: data }));
                } catch (err) {
                    // keep what is shown
                }
            }
            window.loadMods = loadMods;
            window.describeModInstall = (data) => describeInstall(data);

            async function setEnabled(name, enabled, input) {
                input.disabled = true;
                try {
                    const res = await fetch(`${modPath(name)}/enabled`, {
                        method: 'POST',
                        headers: { 'Content-Type': 'application/json' },
                        body: JSON.stringify({ enabled }),
                    });
                    if (!res.ok) {
                        input.checked = !enabled;
                        showMessage(await failure(res, 'mods.error.generic'), true);
                        return;
                    }
                    showMessage(t('mods.changed_restart'), false);
                } catch (err) {
                    input.checked = !enabled;
                    showMessage(t('mods.error.generic'), true);
                } finally {
                    input.disabled = false;
                }
            }

            async function removeMod(mod) {
                if (!confirm(t('mods.confirm_remove').replace('{name}', mod.title || mod.name))) return;
                try {
                    const res = await fetch(modPath(mod.name), { method: 'DELETE' });
                    if (!res.ok) {
                        showMessage(await failure(res, 'mods.error.generic'), true);
                        return;
                    }
                    showMessage(t('mods.changed_restart'), false);
                    await loadMods();
                } catch (err) {
                    showMessage(t('mods.error.generic'), true);
                }
            }

            function describeInstall(data) {
                // Shared with mods_browse.js.
                // Lists what was downloaded, what was switched on (dependencies, DLC) and warnings.
                const installed = (data.installed || []).map((item) => `${item.name} ${item.version}`);
                const enabled = data.enabled || [];
                const parts = [];
                if (installed.length) parts.push(t('mods.installed').replace('{mods}', installed.join(', ')));
                if (enabled.length) parts.push(t('mods.enabled_deps').replace('{mods}', enabled.join(', ')));
                if (!parts.length) parts.push(t('mods.already_installed'));
                if (data.warnings && data.warnings.length) parts.push(data.warnings.join(' '));
                return parts.join(' ');
            }

            async function install(name, button) {
                if (button) button.disabled = true;
                showMessage(t('mods.installing'), false);
                try {
                    const res = await fetch('/api/mods/install', {
                        method: 'POST',
                        headers: { 'Content-Type': 'application/json' },
                        body: JSON.stringify({ name }),
                    });
                    if (!res.ok) {
                        showMessage(await failure(res, 'mods.error.install'), true);
                        return false;
                    }
                    showMessage(describeInstall(await res.json()), false);
                    await loadMods();
                    return true;
                } catch (err) {
                    showMessage(t('mods.error.install'), true);
                    return false;
                } finally {
                    if (button) button.disabled = false;
                }
            }

            async function updateMod(mod, button) {
                if (await install(mod.name, button)) {
                    delete updates[mod.name];
                    await loadMods();
                }
            }

            uploadForm.addEventListener('submit', async (e) => {
                e.preventDefault();
                if (!uploadFile.files.length) return;
                const body = new FormData();
                body.append('mod_file', uploadFile.files[0]);
                showMessage(t('mods.uploading'), false);
                try {
                    const res = await fetch('/api/mods/upload', { method: 'POST', body });
                    if (!res.ok) {
                        showMessage(await failure(res, 'mods.error.upload'), true);
                        return;
                    }
                    const data = await res.json();
                    showMessage(describeInstall(data), Boolean(data.warnings && data.warnings.length));
                    uploadFile.value = '';
                    await loadMods();
                } catch (err) {
                    showMessage(t('mods.error.upload'), true);
                }
            });

            checkUpdatesButton.addEventListener('click', async () => {
                checkUpdatesButton.disabled = true;
                showMessage(t('mods.checking_updates'), false);
                try {
                    const res = await fetch('/api/mods/updates');
                    if (!res.ok) {
                        showMessage(await failure(res, 'mods.error.generic'), true);
                        return;
                    }
                    const data = await res.json();
                    updates = {};
                    for (const item of data.updates || []) updates[item.name] = item;
                    const available = (data.updates || []).filter((item) => item.update_available).length;
                    const failed = (data.updates || []).filter((item) => item.error).length;
                    let text = available
                        ? t('mods.updates_available').replace('{count}', available)
                        : t('mods.up_to_date');
                    if (failed) text += ` ${t('mods.updates_failed').replace('{count}', failed)}`;
                    showMessage(text, false);
                    await loadMods();
                } catch (err) {
                    showMessage(t('mods.error.generic'), true);
                } finally {
                    checkUpdatesButton.disabled = false;
                }
            });

            loadMods();
        })();
