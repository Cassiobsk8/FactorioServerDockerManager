        async function fetchCurrentConfigHash() {
            const config = getCurrentConfig();
            try {
                const res = await fetch('/api/world-builder/config-hash', {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify(config),
                });
                if (!res.ok) return null;
                const data = await res.json();
                return data.config_hash || null;
            } catch (err) {
                return null;
            }
        }

        async function refreshPreviewStatus() {
            const configHash = await fetchCurrentConfigHash();
            if (!configHash) {
                setPreviewStatus('error');
                return;
            }

            const createButton = document.getElementById('wb-create-world');

            if (configHash !== wbState.preview.hash) {
                setPreviewStatus('outdated');
                if (createButton) createButton.disabled = true;
            } else {
                setPreviewStatus('ready');
                if (createButton) createButton.disabled = false;
            }
        }

        async function loadWorldBuilderOptions() {
            const planetSelect = document.getElementById('wb-planet');
            if (!planetSelect) return;

            try {
                const cached = AppState.get('worldBuilderOptions');
                const data = cached || await BootstrapCache.get('world-builder-options', async () => {
                    const res = await fetch('/api/world-builder/options?planet=' + encodeURIComponent(planetSelect.value || 'nauvis'));
                    if (!res.ok) throw new Error('options_failed');
                    return res.json();
                });

                const currentValue = planetSelect.value;
                planetSelect.innerHTML = '';
                (data.planets || []).forEach((planet) => {
                    const option = document.createElement('option');
                    option.value = planet;
                    option.textContent = planet;
                    planetSelect.appendChild(option);
                });
                if (currentValue && data.planets.includes(currentValue)) {
                    planetSelect.value = currentValue;
                }
            } catch (err) {
                // ignore
            }
        }

        async function checkWorldBuilderStatus() {
            const banner = document.getElementById('wb-status-banner');
            const updateButton = document.getElementById('wb-update-preview');
            const createButton = document.getElementById('wb-create-world');
            const generateButton = document.getElementById('wb-generate-seed');
            const inputs = document.querySelectorAll('#world-builder-form input, #world-builder-form select');

            try {
                const cached = AppState.get('worldBuilderStatus');
                const data = cached || await BootstrapCache.get('world-builder-status', async () => {
                    const res = await fetch('/api/world-builder/status');
                    if (!res.ok) throw new Error('status_check_failed');
                    return res.json();
                });
                wbState.ui.factorioValid = !!data.valid;

                if (!wbState.ui.factorioValid) {
                    if (banner) {
                        banner.style.display = 'flex';
                        const title = banner.querySelector('[data-i18n="world_builder.status.unavailable"]');
                        const detail = banner.querySelector('[data-i18n="world_builder.status.unavailable_detail"]');
                        if (data.reason === 'not_installed') {
                            if (title) title.textContent = t('world_builder.status.unavailable');
                            if (detail) detail.textContent = t('world_builder.status.not_installed_detail');
                        } else {
                            if (title) title.textContent = t('world_builder.status.unavailable');
                            if (detail) detail.textContent = data.message || t('world_builder.status.unavailable_detail');
                        }
                    }
                    [updateButton, createButton, generateButton].forEach((btn) => {
                        if (btn) btn.disabled = true;
                    });
                    inputs.forEach((input) => {
                        input.disabled = true;
                    });
                } else {
                    if (banner) banner.style.display = 'none';
                    [updateButton, createButton, generateButton].forEach((btn) => {
                        if (btn) btn.disabled = false;
                    });
                    inputs.forEach((input) => {
                        input.disabled = false;
                    });
                }
            } catch (err) {
                wbState.ui.factorioValid = false;
                if (banner) banner.style.display = 'flex';
                [updateButton, createButton, generateButton].forEach((btn) => {
                    if (btn) btn.disabled = true;
                });
                inputs.forEach((input) => {
                    input.disabled = true;
                });
            }
        }

        function setPreviewStatus(status) {
            const badge = document.getElementById('wb-preview-status');
            const container = document.getElementById('wb-preview-container');
            const image = document.getElementById('wb-preview-image');
            const placeholder = container ? container.querySelector('.preview-placeholder') : null;

            if (!badge || !container) return;

            badge.className = 'badge';

            if (status === 'ready') {
                badge.classList.add('badge-active');
                badge.setAttribute('data-i18n', 'world_builder.preview.status.updated');
                badge.textContent = t('world_builder.preview.status.updated');
                container.classList.remove('outdated');
            } else if (status === 'outdated') {
                badge.classList.add('badge-inactive');
                badge.setAttribute('data-i18n', 'world_builder.preview.status.outdated');
                badge.textContent = t('world_builder.preview.status.outdated');
                container.classList.add('outdated');
            } else if (status === 'generating') {
                badge.classList.add('badge-active');
                badge.setAttribute('data-i18n', 'world_builder.preview.status.generating');
                badge.textContent = t('world_builder.preview.status.generating');
                container.classList.remove('outdated');
            } else if (status === 'error') {
                badge.classList.add('badge-inactive');
                badge.setAttribute('data-i18n', 'world_builder.preview.status.error');
                badge.textContent = t('world_builder.preview.status.error');
                container.classList.add('outdated');
            } else {
                badge.classList.add('badge-inactive');
                badge.setAttribute('data-i18n', 'world_builder.preview.status.outdated');
                badge.textContent = t('world_builder.preview.status.outdated');
                container.classList.add('outdated');
            }
        }

        function markPreviewOutdated() {
            wbState.preview.hash = null;
            wbState.preview.config = null;
            setPreviewStatus('outdated');

            const createButton = document.getElementById('wb-create-world');
            if (createButton) {
                createButton.disabled = true;
            }

            if (wbState.preview.autoUpdate) {
                wbState.preview.pendingAutoUpdate = true;
                if (wbState.preview.autoUpdateTimer) {
                    clearTimeout(wbState.preview.autoUpdateTimer);
                }
                wbState.preview.autoUpdateTimer = setTimeout(() => {
                    wbState.preview.autoUpdateTimer = null;
                    if (wbState.preview.pendingAutoUpdate) {
                        wbState.preview.pendingAutoUpdate = false;
                        updatePreview();
                    }
                }, 500);
            }
        }

        async function updatePreview() {
            if (wbState.preview.isLoading) {
                if (wbState.preview.autoUpdate) {
                    wbState.preview.pendingAutoUpdate = true;
                }
                return;
            }

            if (!wbState.worldConfig.world_name) {
                alert(t('error.create_world_failed'));
                return;
            }

            wbState.preview.isLoading = true;
            const updateButton = document.getElementById('wb-update-preview');
            const createButton = document.getElementById('wb-create-world');
            if (updateButton) updateButton.disabled = true;
            if (createButton) createButton.disabled = true;

            setPreviewStatus('generating');

            try {
                const res = await fetch('/api/world-builder/preview', {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify(getCurrentConfig()),
                });

                if (!res.ok) {
                    const err = await res.json().catch(() => ({}));
                    alert(t('world_builder.error.preview_failed') + ': ' + (err.error || err.message || res.statusText));
                    setPreviewStatus('error');
                    return;
                }

                const data = await res.json();
                wbState.preview.hash = data.preview_hash;
                wbState.preview.config = getCurrentConfig();

                console.log('[WorldBuilder] Preview image generated.');

                const image = document.getElementById('wb-preview-image');
                const container = document.getElementById('wb-preview-container');
                const placeholder = container ? container.querySelector('.preview-placeholder') : null;

                if (image && data.preview_url) {
                    image.src = data.preview_url;
                    image.style.display = 'block';
                    image.onload = () => {
                        const scrollContainer = document.getElementById('wb-preview-container');
                        if (scrollContainer) {
                            scrollContainer.scrollLeft = (scrollContainer.scrollWidth - scrollContainer.clientWidth) / 2;
                            scrollContainer.scrollTop = (scrollContainer.scrollHeight - scrollContainer.clientHeight) / 2;
                        }
                    };
                }
                if (placeholder) {
                    placeholder.style.display = 'none';
                }
                setPreviewStatus('ready');
            } catch (err) {
                alert(t('world_builder.error.preview_failed'));
                setPreviewStatus('error');
            } finally {
                wbState.preview.isLoading = false;
                if (updateButton) updateButton.disabled = false;
                if (createButton) createButton.disabled = false;
                if (wbState.preview.pendingAutoUpdate) {
                    wbState.preview.pendingAutoUpdate = false;
                    updatePreview();
                }
            }
        }

        async function createWorld() {
            if (wbState.preview.isLoading) return;

            if (!wbState.worldConfig.world_name) {
                alert(t('error.create_world_failed'));
                return;
            }

            if (!wbState.preview.hash) {
                alert(t('world_builder.error.preview_failed'));
                return;
            }

            const createButton = document.getElementById('wb-create-world');
            if (createButton) createButton.disabled = true;

            try {
                const res = await fetch('/api/world-builder/create', {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({
                        ...getCurrentConfig(),
                        preview_hash: wbState.preview.hash,
                    }),
                });

                if (!res.ok && res.status !== 201) {
                    const err = await res.json().catch(() => ({}));
                    alert(t('world_builder.error.create_failed') + ': ' + (err.error || err.message || res.statusText));
                    return;
                }

                const data = await res.json();
                alert(t('world_builder.create_world') + ': ' + (data.save_file || wbState.worldConfig.world_name));
                markPreviewOutdated();
            } catch (err) {
                alert(t('world_builder.error.create_exception'));
            } finally {
                if (createButton) createButton.disabled = false;
            }
        }

