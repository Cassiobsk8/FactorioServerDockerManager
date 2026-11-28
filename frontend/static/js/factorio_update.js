        // Dashboard > Version: "Update to X" button and live progress of a Factorio update.
        (function initFactorioUpdate() {
            const button = document.getElementById('factorio-update-button');
            const statusBox = document.getElementById('factorio-update-status');
            if (!button || !statusBox) return;
            let info = null;
            let lastProgress = null;
            let pollTimer = null;

            function showStatus(text, isError) {
                statusBox.textContent = text || '';
                statusBox.classList.toggle('is-error', Boolean(isError));
                statusBox.style.display = text ? '' : 'none';
            }

            function renderButton() {
                const running = info && info.progress && info.progress.status === 'running';
                if (!info || !info.update_available || running) {
                    button.style.display = 'none';
                    return;
                }
                button.textContent = t('update.button').replace('{version}', info.latest);
                button.title = info.major_change ? t('update.major_hint') : '';
                button.classList.toggle('is-major', Boolean(info.major_change));
                button.style.display = '';
            }

            function describeProgress(progress) {
                if (progress.stage === 'download' && progress.total) {
                    const pct = Math.floor((progress.downloaded / progress.total) * 100);
                    return t('update.stage.download_pct').replace('{pct}', pct);
                }
                return t(`update.stage.${progress.stage || 'backup'}`);
            }

            function renderProgress(progress) {
                if (!progress || progress.status === 'idle') return;
                lastProgress = progress;
                const versions = `${progress.from_version || '?'} → ${progress.to_version || '?'}`;
                if (progress.status === 'running') {
                    showStatus(`${t('update.running').replace('{versions}', versions)} ${describeProgress(progress)}`, false);
                } else if (progress.status === 'done') {
                    showStatus(t('update.done').replace('{version}', progress.to_version || ''), false);
                } else if (progress.status === 'error') {
                    showStatus(t('update.failed').replace('{error}', progress.error || ''), true);
                }
            }

            async function poll() {
                clearTimeout(pollTimer);
                try {
                    const res = await fetch('/api/factorio/update/progress');
                    if (!res.ok) return;
                    const progress = await res.json();
                    renderProgress(progress);
                    if (progress.status === 'running') {
                        pollTimer = setTimeout(poll, 1000);
                    } else {
                        // Finished: refresh version, status and the button.
                        AppState.invalidate('runtime');
                        await load(false);
                        if (typeof fetchStatus === 'function') fetchStatus();
                        if (typeof fetchMetrics === 'function') fetchMetrics();
                    }
                } catch (err) {
                    pollTimer = setTimeout(poll, 3000);
                }
            }

            async function load(force) {
                try {
                    const res = await fetch(`/api/factorio/update${force ? '?refresh=1' : ''}`);
                    if (!res.ok) return;
                    info = await res.json();
                    renderButton();
                    if (info.progress && info.progress.status === 'running') {
                        renderProgress(info.progress);
                        poll();
                    }
                } catch (err) {
                    // offline: no button
                }
            }
            window.loadFactorioUpdateInfo = load;
            // Translations arrive after this script runs (and change with the language).
            window.renderFactorioUpdate = function renderFactorioUpdate() {
                renderButton();
                if (lastProgress) renderProgress(lastProgress);
            };

            button.addEventListener('click', async () => {
                if (!info) return;
                let message = t('update.confirm').replace('{from}', info.installed).replace('{to}', info.latest);
                if (info.major_change) message += `\n\n${t('update.confirm_major')}`;
                if (!confirm(message)) return;
                button.disabled = true;
                try {
                    const res = await fetch('/api/factorio/update', {
                        method: 'POST',
                        headers: { 'Content-Type': 'application/json' },
                        body: JSON.stringify({ version: info.latest }),
                    });
                    const data = await res.json().catch(() => ({}));
                    if (!res.ok) {
                        showStatus(t('update.failed').replace('{error}', data.error || ''), true);
                        return;
                    }
                    button.style.display = 'none';
                    renderProgress(data);
                    poll();
                } catch (err) {
                    showStatus(t('update.failed').replace('{error}', ''), true);
                } finally {
                    button.disabled = false;
                }
            });

            load(false);
        })();
