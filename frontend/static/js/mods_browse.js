        // Mods tab > Mod Portal browser: most downloaded, trending, newest, recently updated, search.
        // The catalogue is cached by the backend; the first load can take a few seconds.
        (function initModBrowserModule() {
            const card = document.getElementById('mods-browse-card');
            if (!card) return;
            const list = document.getElementById('mods-browse-list');
            const details = document.getElementById('mods-browse-details');
            const message = document.getElementById('mods-browse-message');
            const totalEl = document.getElementById('mods-browse-total');
            const versionEl = document.getElementById('mods-browse-version');
            const searchInput = document.getElementById('mods-browse-search');
            const refreshButton = document.getElementById('mods-browse-refresh');
            const prevButton = document.getElementById('mods-browse-prev');
            const nextButton = document.getElementById('mods-browse-next');
            const pageEl = document.getElementById('mods-browse-page');
            const accountHint = document.getElementById('mods-browse-account-hint');
            const sortButtons = card.querySelectorAll('.mods-sort-button');

            const state = { sort: 'downloads', query: '', page: 1, pageCount: 1, initialized: false, accountConfigured: true, requestId: 0 };
            let searchTimer = null;

            function locale() {
                return currentLang === 'zh_CN' ? 'zh-CN' : currentLang.replace('_', '-');
            }

            function formatNumber(value) {
                return Number(value || 0).toLocaleString(locale());
            }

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

            function actionHtml(mod) {
                if (mod.installed_version) {
                    const badge = `<span class="badge badge-active">${escapeHtml(t('mods.browse.installed').replace('{version}', mod.installed_version))}</span>`;
                    if (!mod.update_available) return badge;
                    return `${badge}<button type="button" class="text-button mods-browse-install">${escapeHtml(t('mods.update_to').replace('{version}', mod.latest_version))}</button>`;
                }
                const disabled = state.accountConfigured ? '' : `disabled title="${escapeAttr(t('mods.account_required'))}"`;
                return `<button type="button" class="mods-browse-install" ${disabled}>${escapeHtml(t('mods.install'))}</button>`;
            }

            function renderList(data) {
                list.innerHTML = '';
                if (!data.results.length) {
                    const li = document.createElement('li');
                    li.className = 'mods-browse-empty';
                    li.textContent = t('mods.browse.no_results');
                    list.appendChild(li);
                }
                for (const mod of data.results) {
                    const li = document.createElement('li');
                    li.className = 'mods-browse-item';
                    li.tabIndex = 0;
                    const meta = [
                        mod.owner ? t('mods.browse.by').replace('{owner}', mod.owner) : '',
                        t('mods.browse.downloads').replace('{count}', formatNumber(mod.downloads_count)),
                        mod.latest_version ? `v${mod.latest_version}` : '',
                        mod.category ? mod.category : '',
                    ].filter(Boolean);
                    li.innerHTML = `
                        <div class="mods-browse-main">
                            <span class="mods-browse-title">${escapeHtml(mod.title || mod.name)}</span>
                            <span class="mods-browse-meta">${meta.map(escapeHtml).join(' • ')}</span>
                            <span class="mods-browse-summary">${escapeHtml(mod.summary || '')}</span>
                        </div>
                        <div class="mods-browse-actions">${actionHtml(mod)}</div>`;
                    li.addEventListener('click', (e) => {
                        if (e.target.closest('button')) return;
                        showDetails(mod.name);
                    });
                    li.addEventListener('keydown', (e) => {
                        if (e.key === 'Enter') showDetails(mod.name);
                    });
                    const button = li.querySelector('.mods-browse-install');
                    if (button) button.addEventListener('click', () => install(mod.name, button));
                    list.appendChild(li);
                }
                state.pageCount = data.page_count || 1;
                pageEl.textContent = t('mods.browse.page').replace('{page}', data.page).replace('{count}', state.pageCount);
                prevButton.disabled = data.page <= 1;
                nextButton.disabled = data.page >= state.pageCount;
                totalEl.textContent = t('mods.browse.total').replace('{count}', formatNumber(data.total));
                versionEl.textContent = data.factorio_version
                    ? t('mods.browse.for_version').replace('{version}', data.factorio_version)
                    : t('mods.browse.any_version');
                if (data.stale) showMessage(t('mods.browse.stale'), true);
            }

            async function load() {
                const requestId = ++state.requestId;
                const params = new URLSearchParams({ sort: state.sort, page: String(state.page), page_size: '24' });
                if (state.query) params.set('q', state.query);
                showMessage(t('mods.browse.loading'), false);
                try {
                    const res = await fetch(`/api/mods/portal?${params}`);
                    if (requestId !== state.requestId) return; // a newer search/sort won
                    if (!res.ok) {
                        showMessage(await failure(res, 'mods.browse.error'), true);
                        return;
                    }
                    const data = await res.json();
                    if (requestId !== state.requestId) return;
                    showMessage('', false);
                    renderList(data);
                    list.scrollTop = 0;
                } catch (err) {
                    if (requestId === state.requestId) showMessage(t('mods.browse.error'), true);
                }
            }

            async function showDetails(name) {
                details.hidden = false;
                details.innerHTML = `<p class="mods-hint">${escapeHtml(t('mods.browse.loading_details'))}</p>`;
                try {
                    const res = await fetch(`/api/mods/portal/${encodeURIComponent(name)}`);
                    if (!res.ok) {
                        details.innerHTML = `<p class="mods-message is-error">${escapeHtml(await failure(res, 'mods.browse.error'))}</p>`;
                        return;
                    }
                    const mod = await res.json();
                    const release = mod.compatible_release;
                    const deps = mod.dependencies.length
                        ? `<ul class="mods-browse-deps">${mod.dependencies
                              .map((dep) => `<li>${escapeHtml(dep.name)}${dep.version ? ` ${escapeHtml(dep.op || '')} ${escapeHtml(dep.version)}` : ''} <span class="badge">${escapeHtml(t(`mods.dependency.${dep.kind}`))}</span></li>`)
                              .join('')}</ul>`
                        : `<p class="mods-hint">${escapeHtml(t('mods.browse.no_dependencies'))}</p>`;
                    const action = mod.installed_version
                        ? `<span class="badge badge-active">${escapeHtml(t('mods.browse.installed').replace('{version}', mod.installed_version))}</span>`
                        : release
                            ? `<button type="button" class="mods-browse-install" ${state.accountConfigured ? '' : 'disabled'}>${escapeHtml(t('mods.install'))}</button>`
                            : `<p class="mods-message is-error">${escapeHtml(t('mods.browse.incompatible'))}</p>`;
                    details.innerHTML = `
                        <div class="mods-browse-details-header">
                            ${mod.thumbnail_url ? `<img src="${escapeAttr(mod.thumbnail_url)}" alt="" class="mods-browse-thumb" loading="lazy" referrerpolicy="no-referrer" />` : ''}
                            <div>
                                <h3>${escapeHtml(mod.title)}</h3>
                                <p class="mods-browse-meta">${escapeHtml(mod.name)}${mod.owner ? ` • ${escapeHtml(t('mods.browse.by').replace('{owner}', mod.owner))}` : ''}</p>
                                <p class="mods-browse-meta">${escapeHtml(t('mods.browse.downloads').replace('{count}', formatNumber(mod.downloads_count)))}${release ? ` • v${escapeHtml(release.version)} (Factorio ${escapeHtml(release.factorio_version || '?')})` : ''}</p>
                            </div>
                            <button type="button" class="text-button mods-browse-close" aria-label="${escapeAttr(t('mods.browse.close'))}">✕</button>
                        </div>
                        <div class="mods-browse-details-actions">
                            ${action}
                            <a class="text-button" href="${escapeAttr(mod.portal_url)}" target="_blank" rel="noopener noreferrer">${escapeHtml(t('mods.browse.open_portal'))}</a>
                        </div>
                        <h4>${escapeHtml(t('mods.browse.dependencies'))}</h4>
                        ${deps}
                        <h4>${escapeHtml(t('mods.browse.description'))}</h4>
                        <p class="mods-browse-description">${escapeHtml(mod.description || mod.summary || '')}</p>`;
                    details.querySelector('.mods-browse-close').addEventListener('click', () => {
                        details.hidden = true;
                        details.innerHTML = '';
                    });
                    const button = details.querySelector('.mods-browse-install');
                    if (button) button.addEventListener('click', () => install(mod.name, button));
                } catch (err) {
                    details.innerHTML = `<p class="mods-message is-error">${escapeHtml(t('mods.browse.error'))}</p>`;
                }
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
                        if (button) button.disabled = false;
                        return;
                    }
                    const data = await res.json();
                    const hasWarnings = Boolean(data.warnings && data.warnings.length);
                    const text = window.describeModInstall ? window.describeModInstall(data) : t('mods.changed_restart');
                    if (window.loadMods) await window.loadMods();
                    await load(); // refreshes the "Installed" badges (and clears the message line)
                    showMessage(text, hasWarnings);
                    if (!details.hidden) showDetails(name);
                } catch (err) {
                    showMessage(t('mods.error.install'), true);
                    if (button) button.disabled = false;
                }
            }

            sortButtons.forEach((button) => {
                button.addEventListener('click', () => {
                    sortButtons.forEach((other) => other.classList.toggle('active', other === button));
                    state.sort = button.dataset.sort;
                    state.page = 1;
                    load();
                });
            });

            searchInput.addEventListener('input', () => {
                clearTimeout(searchTimer);
                searchTimer = setTimeout(() => {
                    state.query = searchInput.value.trim();
                    state.page = 1;
                    load();
                }, 400);
            });

            prevButton.addEventListener('click', () => {
                if (state.page > 1) {
                    state.page -= 1;
                    load();
                }
            });
            nextButton.addEventListener('click', () => {
                if (state.page < state.pageCount) {
                    state.page += 1;
                    load();
                }
            });

            refreshButton.addEventListener('click', async () => {
                refreshButton.disabled = true;
                showMessage(t('mods.browse.loading'), false);
                try {
                    const res = await fetch('/api/mods/portal/refresh', { method: 'POST' });
                    if (!res.ok) {
                        showMessage(await failure(res, 'mods.browse.error'), true);
                        return;
                    }
                    await load();
                } catch (err) {
                    showMessage(t('mods.browse.error'), true);
                } finally {
                    refreshButton.disabled = false;
                }
            });

            // mods.js tells us whether the Factorio account is set (needed to download).
            document.addEventListener('mods:loaded', (event) => {
                state.accountConfigured = Boolean(event.detail && event.detail.account_configured);
                accountHint.hidden = state.accountConfigured;
                list.querySelectorAll('.mods-browse-install').forEach((button) => {
                    button.disabled = !state.accountConfigured;
                    button.title = state.accountConfigured ? '' : t('mods.account_required');
                });
            });

            // Called when the Mods tab opens: the catalogue is fetched only on first use.
            window.initModBrowser = function initModBrowser() {
                if (state.initialized) return;
                state.initialized = true;
                load();
            };
            window.reloadModBrowser = function reloadModBrowser() {
                if (state.initialized) load();
            };
        })();
