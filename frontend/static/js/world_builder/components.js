        function createSliderPlaceholder(label) {
            return `<div class="wb-placeholder-slider">
                <label><span>${label}</span>
                    <input type="range" min="0" max="100" value="50" disabled />
                </label>
            </div>`;
        }

        function createCheckboxPlaceholder(label) {
            return `<label class="wb-placeholder-checkbox">
                <input type="checkbox" disabled />
                <span>${label}</span>
            </label>`;
        }

        function createSelectPlaceholder(label, options) {
            const opts = (options || []).map(o => `<option>${o}</option>`).join('');
            return `<label class="wb-placeholder-select">
                <span>${label}</span>
                <select disabled>${opts}</select>
            </label>`;
        }

        function createDiscreteSlider(name, currentIndex, disabled) {
            const index = Math.max(0, Math.min(11, Math.round(currentIndex)));
            return `<input type="range" class="wb-table-discrete-input" data-control="${name}" min="0" max="11" step="1" value="${index}" ${disabled ? 'disabled' : ''} /><span class="wb-table-value" data-control="${name}">${factorioIndexToLabel(index)}</span>`;
        }

        function createResourceCheckbox(name, checked, disabled) {
            return `<input type="checkbox" class="wb-table-checkbox" data-control="${name}" ${checked ? 'checked' : ''} ${disabled ? 'disabled' : ''} />`;
        }

        function handleResourceEnableChange(e) {
            const input = e.target;
            const row = input.closest('.wb-table-row');
            if (!row) return;

            const resourceId = row.dataset.resource;
            const enabled = input.checked;
            const sliders = row.querySelectorAll('.wb-table-discrete-input');
            const valueSpans = row.querySelectorAll('.wb-table-value');
            const defaultValues = {frequency: 1, size: 1, richness: 1};

            if (enabled) {
                const prev = wbState.resourcePreviousValues[resourceId] || defaultValues;
                wbState.worldConfig.settings.autoplace_controls[resourceId] = { ...prev };

                sliders.forEach(slider => {
                    slider.disabled = false;
                    const control = slider.dataset.control;
                    const val = prev[control] != null ? prev[control] : defaultValues[control];
                    const index = controlValueToIndex(resourceId, control, val);
                    slider.value = index;
                    const span = slider.parentElement.querySelector(`.wb-table-value[data-control="${control}"]`);
                    if (span) span.textContent = factorioIndexToLabel(index);
                });
            } else {
                const current = wbState.worldConfig.settings.autoplace_controls[resourceId] || defaultValues;
                wbState.resourcePreviousValues[resourceId] = JSON.parse(JSON.stringify({ ...current }));
                wbState.worldConfig.settings.autoplace_controls[resourceId] = {
                    frequency: current.frequency != null ? current.frequency : 1,
                    size: 0,
                    richness: current.richness != null ? current.richness : 1,
                };

                sliders.forEach(slider => {
                    slider.disabled = true;
                    const control = slider.dataset.control;
                    const val = current[control] != null ? current[control] : defaultValues[control];
                    const index = controlValueToIndex(resourceId, control, val);
                    slider.value = index;
                    const span = slider.parentElement.querySelector(`.wb-table-value[data-control="${control}"]`);
                    if (span) span.textContent = factorioIndexToLabel(index);
                });
            }

            markPreviewOutdated();
        }

        function createSection(titleI18n, content) {
            return `<div class="wb-section">
                <h3 class="wb-section-title" data-i18n="${titleI18n}">${titleI18n}</h3>
                <div class="wb-section-body">${content}</div>
            </div>`;
        }

        function createGroup(title, content) {
            return `<div class="wb-group">
                <h4 class="wb-group-title">${title}</h4>
                <div class="wb-group-body">${content}</div>
            </div>`;
        }

        function createResourceRow(name) {
            return `<div class="wb-table-row">
                ${createCheckboxPlaceholder(name)}
                ${createSliderPlaceholder('Frequency')}
                ${createSliderPlaceholder('Size')}
                ${createSliderPlaceholder('Richness')}
            </div>`;
        }

        function createMapTypeSelect() {
            return `<div class="wb-map-type-row">
                <span class="wb-map-type-label" data-i18n="world_builder.terrain.map_type_label">Tipo de Mapa</span>
                <select class="wb-map-type-select">
                    <option value="default" selected data-i18n="world_builder.terrain.map_type.default">Elevação Nauvis (Padrão)</option>
                    <option value="lake" data-i18n="world_builder.terrain.map_type.lake">Elevação de Lagos</option>
                    <option value="island" data-i18n="world_builder.terrain.map_type.island">Elevação da Ilha</option>
                </select>
            </div>`;
        }

        function createTerrainGroup(headerHtml, rowsHtml, groupClass = '') {
            return `<div class="wb-terrain-group ${groupClass}">
                <div class="wb-terrain-table wb-table">
                    <div class="wb-terrain-table-header">${headerHtml}</div>
                    <div class="wb-table-body">${rowsHtml}</div>
                </div>
            </div>`;
        }

        function createTerrainGroupRow(nameI18n, planetHtml, slider1, slider2, dataField) {
            const rowAttrs = dataField ? ` data-field="${dataField}"` : '';
            return `<div class="wb-table-row"${rowAttrs}>
                <div class="wb-terrain-name">
                    <span class="wb-table-label" data-i18n="world_builder.terrain.${nameI18n}">${nameI18n}</span>
                </div>
                <span class="wb-table-planet" title="${planetHtml.name}">${planetHtml.icon}</span>
                <label class="wb-table-slider">${slider1}</label>
                <label class="wb-table-slider">${slider2}</label>
            </div>`;
        }

        function createTerrainSlider(name) {
            return `<input type="range" class="wb-table-discrete-input" data-control="${name}" min="0" max="11" step="1" value="5" disabled />
                    <span class="wb-table-value" data-control="${name}">100%</span>`;
        }

        function createBiasSlider(name) {
            return `<input type="range" class="wb-bias-input" data-control="${name}" min="-0.50" max="0.50" step="0.05" value="0.00" disabled />
                    <span class="wb-bias-value" data-control="${name}">0.00</span>`;
        }

        function createTerrainDivider() {
            return `<div class="wb-terrain-divider"></div>`;
        }

        function createEnemyRowWithCheckbox(name, slider1, slider2) {
            return `<div class="wb-enemy-row">
                ${createCheckboxPlaceholder(name)}
                ${createSliderPlaceholder(slider1)}
                ${createSliderPlaceholder(slider2)}
            </div>`;
        }

        function createEnemyCheckboxRow(name) {
            return `<div class="wb-enemy-row">
                ${createCheckboxPlaceholder(name)}
            </div>`;
        }

        function createEnemySliderRow(label) {
            return `<div class="wb-enemy-slider-row">
                ${createSliderPlaceholder(label)}
            </div>`;
        }

        function createEnemySlidersRow(label1, label2, label3) {
            return `<div class="wb-enemy-row">
                ${createSliderPlaceholder(label1)}
                ${createSliderPlaceholder(label2)}
                ${createSliderPlaceholder(label3)}
            </div>`;
        }

        function createNumericSlider(name, min, max, step, defaultValue, suffix) {
            const value = defaultValue != null ? defaultValue : min;
            const suffixHtml = suffix ? `<span class="wb-numeric-slider-suffix">${suffix}</span>` : '';
            return `<div class="wb-numeric-slider">
                <input type="range" class="wb-numeric-slider-input" data-control="${name}" min="${min}" max="${max}" step="${step}" value="${value}" />
                <div class="wb-numeric-slider-field">
                    <input type="number" class="wb-numeric-slider-value" data-control="${name}" min="${min}" max="${max}" step="${step}" value="${value}" />
                    ${suffixHtml}
                </div>
            </div>`;
        }

        function createAdvancedNumericRow(name, labelI18n, min, max, step, defaultValue, suffix) {
            const value = defaultValue != null ? defaultValue : min;
            const suffixHtml = suffix ? `<span class="wb-advanced-suffix">${suffix}</span>` : '';
            return `<div class="wb-advanced-row">
                <span class="wb-table-label" data-i18n="${labelI18n}">${labelI18n}</span>
                <span class="wb-advanced-spacer"></span>
                <div class="wb-advanced-field">
                    <input type="number" class="wb-advanced-numeric-value" data-control="${name}" min="${min}" max="${max}" step="${step}" value="${value}" />
                    ${suffixHtml}
                </div>
            </div>`;
        }

        function createAdvancedSliderRow(name, labelI18n, min, max, step, defaultValue, suffix) {
            const value = defaultValue != null ? defaultValue : min;
            const suffixHtml = suffix ? `<span class="wb-advanced-suffix">${suffix}</span>` : '';
            return `<div class="wb-advanced-row">
                <span class="wb-table-label" data-i18n="${labelI18n}">${labelI18n}</span>
                <input type="range" class="wb-advanced-slider-input" data-control="${name}" min="${min}" max="${max}" step="${step}" value="${value}" />
                <div class="wb-advanced-field">
                    <input type="number" class="wb-advanced-numeric-value" data-control="${name}" min="${min}" max="${max}" step="${step}" value="${value}" />
                    ${suffixHtml}
                </div>
            </div>`;
        }

        function createAdvancedCheckboxRow(name, labelI18n) {
            return `<div class="wb-advanced-checkbox-row">
                <label class="wb-placeholder-checkbox">
                    <input type="checkbox" class="wb-table-checkbox" data-control="${name}" checked />
                    <span data-i18n="${labelI18n}">${labelI18n}</span>
                </label>
            </div>`;
        }

