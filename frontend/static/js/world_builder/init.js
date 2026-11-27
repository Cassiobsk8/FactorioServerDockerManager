        function initWorldBuilder() {
            if (worldBuilderInitialized) return;
            worldBuilderInitialized = true;

            console.log('[WorldBuilder] Preview cache initialized.');

            populateTabs();
            initWbTabs();
            initNumericSliders();
            initEnemyTabToggles();
            initEnemyTabControls();
            initAdvancedTabControls();
            initMapTypeSelect();

            const worldNameInput = document.getElementById('wb-world-name');
            const seedInput = document.getElementById('wb-seed');
            const generateButton = document.getElementById('wb-generate-seed');
            const planetSelect = document.getElementById('wb-planet');
            const updateButton = document.getElementById('wb-update-preview');
            const createButton = document.getElementById('wb-create-world');

            if (worldNameInput) {
                updateWorldConfig({ world_name: worldNameInput.value });
                worldNameInput.addEventListener('input', () => {
                    updateWorldConfig({ world_name: worldNameInput.value });
                    refreshPreviewStatus();
                });
                worldNameInput.addEventListener('change', () => {
                    updateWorldConfig({ world_name: worldNameInput.value });
                    refreshPreviewStatus();
                });
            }

            if (seedInput) {
                updateWorldConfig({ seed: seedInput.value });
                seedInput.addEventListener('input', () => {
                    updateWorldConfig({ seed: seedInput.value });
                    refreshPreviewStatus();
                });
                seedInput.addEventListener('change', () => {
                    updateWorldConfig({ seed: seedInput.value });
                    refreshPreviewStatus();
                });
            }

            if (generateButton && seedInput) {
                generateButton.addEventListener('click', () => {
                    const newSeed = generateRandomSeed();
                    seedInput.value = newSeed;
                    updateWorldConfig({ seed: newSeed });
                    markPreviewOutdated();
                });
            }

            if (planetSelect) {
                updateWorldConfig({ planet: planetSelect.value });
                planetSelect.addEventListener('change', () => {
                    updateWorldConfig({ planet: planetSelect.value });
                    markPreviewOutdated();
                });
            }

            if (updateButton) {
                updateButton.addEventListener('click', updatePreview);
            }
            if (createButton) {
                createButton.addEventListener('click', createWorld);
            }

            const autoUpdateCheckbox = document.getElementById('wb-auto-update');
            if (autoUpdateCheckbox) {
                autoUpdateCheckbox.checked = wbState.preview.autoUpdate;
                autoUpdateCheckbox.addEventListener('change', (e) => {
                    wbState.preview.autoUpdate = e.target.checked;
                    if (!wbState.preview.autoUpdate) {
                        if (wbState.preview.autoUpdateTimer) {
                            clearTimeout(wbState.preview.autoUpdateTimer);
                            wbState.preview.autoUpdateTimer = null;
                        }
                        wbState.preview.pendingAutoUpdate = false;
                    }
                });
            }

            markPreviewOutdated();

            const previewContainer = document.getElementById('wb-preview-container');
            if (previewContainer) {
                let isDragging = false;
                let dragStartX = 0;
                let dragStartY = 0;
                let scrollStartLeft = 0;
                let scrollStartTop = 0;

                previewContainer.addEventListener('pointerdown', (e) => {
                    if (e.button !== 0) return;
                    isDragging = true;
                    dragStartX = e.clientX;
                    dragStartY = e.clientY;
                    scrollStartLeft = previewContainer.scrollLeft;
                    scrollStartTop = previewContainer.scrollTop;
                    previewContainer.classList.add('dragging');
                    previewContainer.setPointerCapture(e.pointerId);
                    e.preventDefault();
                });

                previewContainer.addEventListener('pointermove', (e) => {
                    if (!isDragging) return;
                    const deltaX = dragStartX - e.clientX;
                    const deltaY = dragStartY - e.clientY;
                    previewContainer.scrollLeft = scrollStartLeft + deltaX;
                    previewContainer.scrollTop = scrollStartTop + deltaY;
                    e.preventDefault();
                });

                previewContainer.addEventListener('pointerup', (e) => {
                    if (!isDragging) return;
                    isDragging = false;
                    previewContainer.classList.remove('dragging');
                    previewContainer.releasePointerCapture(e.pointerId);
                });

                previewContainer.addEventListener('pointercancel', () => {
                    isDragging = false;
                    previewContainer.classList.remove('dragging');
                });
            }

            loadResourceFields();
        }

        if (document.readyState === 'loading') {
            document.addEventListener('DOMContentLoaded', initWorldBuilder);
        } else {
            initWorldBuilder();
        }
