        // Saves tab > Backups list, and Server Settings > Advanced > Scheduled backups.
        (function initBackups() {
            const list = document.getElementById('backups-list');
            const table = document.getElementById('backups-table');
            const empty = document.getElementById('backups-empty');
            const count = document.getElementById('backups-count');
            const message = document.getElementById('backups-message');
            const createButton = document.getElementById('backups-create');

            function locale() {
                return currentLang === 'zh_CN' ? 'zh-CN' : currentLang.replace('_', '-');
            }

            function showMessage(text, isError) {
                if (!message) return;
                message.textContent = text;
                message.classList.toggle('is-error', Boolean(isError));
                message.hidden = !text;
            }

            async function errorText(res, fallbackKey) {
                const data = await res.json().catch(() => ({}));
                return data.error || t(fallbackKey);
            }

            function render(backups) {
                if (!list) return;
                list.innerHTML = '';
                if (count) count.textContent = t('backups.count').replace('{count}', backups.length);
                if (empty) empty.hidden = backups.length > 0;
                if (table) table.hidden = backups.length === 0;
                for (const backup of backups) {
                    const tr = document.createElement('tr');
                    const id = encodeURIComponent(backup.id);
                    const created = backup.created_at ? new Date(backup.created_at).toLocaleString(locale()) : '--';
                    tr.innerHTML = `
                        <td>${escapeHtml(created)}</td>
                        <td>${escapeHtml(backup.save_name || '--')}</td>
                        <td><span class="badge backup-kind backup-kind-${escapeAttr(backup.kind)}">${escapeHtml(t(`backups.kind.${backup.kind}`))}</span></td>
                        <td>${escapeHtml(formatMB((backup.size || 0) / (1024 * 1024)))}</td>
                        <td>
                            <div class="saves-actions">
                                <button type="button" class="text-button backup-restore">${escapeHtml(t('backups.restore'))}</button>
                                <a class="text-button" href="/api/backups/${id}/download" download>${escapeHtml(t('backups.download'))}</a>
                                <button type="button" class="text-button danger-button backup-delete">${escapeHtml(t('backups.delete'))}</button>
                            </div>
                        </td>`;
                    tr.querySelector('.backup-restore').addEventListener('click', () => restoreBackup(backup));
                    tr.querySelector('.backup-delete').addEventListener('click', () => deleteBackup(backup));
                    list.appendChild(tr);
                }
            }

            async function loadBackups() {
                try {
                    const res = await fetch('/api/backups');
                    if (!res.ok) return;
                    const data = await res.json();
                    render(data.backups || []);
                    fillSchedule(data.schedule || {});
                } catch (err) {
                    // keep the last rendered list
                }
            }
            window.loadBackups = loadBackups;

            async function createBackup() {
                if (createButton) createButton.disabled = true;
                showMessage(t('backups.creating'), false);
                try {
                    const res = await fetch('/api/backups', {
                        method: 'POST',
                        headers: { 'Content-Type': 'application/json' },
                        body: '{}',
                    });
                    if (!res.ok) {
                        showMessage(await errorText(res, 'backups.error.create'), true);
                        return;
                    }
                    showMessage(t('backups.created'), false);
                    await loadBackups();
                } catch (err) {
                    showMessage(t('backups.error.create'), true);
                } finally {
                    if (createButton) createButton.disabled = false;
                }
            }

            async function restoreBackup(backup) {
                if (!confirm(t('backups.confirm_restore').replace('{save}', backup.save_name || ''))) return;
                showMessage(t('backups.restoring'), false);
                try {
                    const res = await fetch(`/api/backups/${encodeURIComponent(backup.id)}/restore`, { method: 'POST' });
                    if (!res.ok) {
                        showMessage(await errorText(res, 'backups.error.restore'), true);
                        return;
                    }
                    const data = await res.json();
                    showMessage(t(data.restarted ? 'backups.restored_restarted' : 'backups.restored'), false);
                    AppState.invalidate('saves');
                    if (typeof loadSaves === 'function') loadSaves();
                    await loadBackups();
                } catch (err) {
                    showMessage(t('backups.error.restore'), true);
                }
            }

            async function deleteBackup(backup) {
                if (!confirm(t('backups.confirm_delete'))) return;
                try {
                    const res = await fetch(`/api/backups/${encodeURIComponent(backup.id)}`, { method: 'DELETE' });
                    if (!res.ok) {
                        showMessage(await errorText(res, 'backups.error.delete'), true);
                        return;
                    }
                    showMessage('', false);
                    await loadBackups();
                } catch (err) {
                    showMessage(t('backups.error.delete'), true);
                }
            }

            // ---- schedule card ----
            const scheduleForm = document.getElementById('backup-schedule-form');
            const scheduleEnabled = document.getElementById('backup-schedule-enabled');
            const scheduleInterval = document.getElementById('backup-schedule-interval');
            const scheduleKeep = document.getElementById('backup-schedule-keep');
            const scheduleStatus = document.getElementById('backup-schedule-status');

            function fillSchedule(schedule) {
                if (!scheduleForm) return;
                scheduleEnabled.checked = Boolean(schedule.enabled);
                scheduleInterval.value = schedule.interval_hours ?? 6;
                scheduleKeep.value = schedule.keep ?? 10;
            }

            function showScheduleStatus(key, ok) {
                if (!scheduleStatus) return;
                scheduleStatus.textContent = t(key);
                scheduleStatus.className = `badge ${ok ? 'badge-online' : 'badge-offline'}`;
                scheduleStatus.style.display = '';
            }

            if (scheduleForm) {
                scheduleForm.addEventListener('submit', async (e) => {
                    e.preventDefault();
                    try {
                        const res = await fetch('/api/backups/schedule', {
                            method: 'POST',
                            headers: { 'Content-Type': 'application/json' },
                            body: JSON.stringify({
                                enabled: scheduleEnabled.checked,
                                interval_hours: Number(scheduleInterval.value),
                                keep: Number(scheduleKeep.value),
                            }),
                        });
                        if (!res.ok) {
                            showScheduleStatus('backups.schedule.save_failed', false);
                            return;
                        }
                        fillSchedule(await res.json());
                        showScheduleStatus('backups.schedule.saved', true);
                    } catch (err) {
                        showScheduleStatus('backups.schedule.save_failed', false);
                    }
                });
            }

            if (createButton) createButton.addEventListener('click', createBackup);
            loadBackups();
        })();
