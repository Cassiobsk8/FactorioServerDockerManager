        async function loadResourceFields() {
            if (wbState.resourceFields.length > 0 && wbState.terrainFeatureFields.length > 0) return;

            try {
                const res = await fetch('/api/world-builder/config-engine?source_file=map-gen-settings.json');
                if (!res.ok) {
                    renderResourcesError(t('world_builder.error.resource_load_failed'));
                    return;
                }
                const data = await res.json();

                const autoplaceFields = (data.fields || []).filter(f => {
                    const id = f.id || '';
                    const isAutoplaceControl = id.startsWith('autoplace_controls.');
                    const byOriginalType = f.original_type === 'AutoplaceControl';
                    const byFormType = f.type === 'AutoplaceControl' || (f.type === 'group' && byOriginalType);
                    return isAutoplaceControl || byFormType;
                });
                const fields = autoplaceFields.filter(f => {
                    const category = f.category || '';
                    const isResource = category === 'Resources';
                    return isResource;
                });

                const terrainFeatureIds = [
                    'water',
                    'trees',
                    'rocks',
                    'starting_area_moisture',
                    'vulcanus_volcanism',
                    'gleba_water',
                    'gleba_plants',
                    'fulgora_islands',
                ];
                const terrainFieldsById = new Map(autoplaceFields.map(field => [
                    field.id.replace('autoplace_controls.', ''),
                    field,
                ]));
                const terrainFields = terrainFeatureIds
                    .map(id => terrainFieldsById.get(id))
                    .filter(Boolean);

                const cliffIds = [
                    'nauvis_cliff',
                    'gleba_cliff',
                    'fulgora_cliff',
                ];
                const cliffFieldsById = new Map(autoplaceFields.map(field => [
                    field.id.replace('autoplace_controls.', ''),
                    field,
                ]));
                const cliffFields = cliffIds
                    .map(id => cliffFieldsById.get(id))
                    .filter(Boolean);

                fields.sort((a, b) => {
                    const orderA = a.order || '';
                    const orderB = b.order || '';
                    if (orderA !== orderB) return orderA < orderB ? -1 : orderA > orderB ? 1 : 0;
                    const labelA = (a.label || a.id || '').toLowerCase();
                    const labelB = (b.label || b.id || '').toLowerCase();
                    return labelA < labelB ? -1 : labelA > labelB ? 1 : 0;
                });

                if (!fields.length) {
                    renderResourcesError(t('world_builder.error.resource_not_found'));
                    console.warn('[WorldBuilder] Resource fields not found in config-engine payload', data);
                    return;
                }

                wbState.resourceFields = fields;
                wbState.terrainFeatureFields = terrainFields;
                wbState.cliffFields = cliffFields;

                if (!wbState.worldConfig.settings) {
                    wbState.worldConfig.settings = {};
                }
                if (!wbState.worldConfig.settings.autoplace_controls) {
                    wbState.worldConfig.settings.autoplace_controls = {};
                }

                renderResources(fields);
                renderTerrainFeatures(terrainFields);
                renderCliffs(cliffFields);
                renderMoistureTerrain();
            } catch (err) {
                renderResourcesError(t('world_builder.error.resources_loading_failed'));
                console.warn('[WorldBuilder] Error loading resource fields:', err);
            }
        }

        function renderResourcesError(message) {
            const panel = document.getElementById('wb-tab-resources');
            if (!panel) return;
            const table = panel.querySelector('.wb-table');
            const body = table ? table.querySelector('.wb-table-body') : null;
            if (!body) return;
            body.innerHTML = `<div class="wb-table-error">${message}</div>`;
        }

        function renderResources(fields) {
            const panel = document.getElementById('wb-tab-resources');
            if (!panel || !fields.length) return;

            const body = panel.querySelector('.wb-table-body');
            if (!body) return;

            body.innerHTML = fields.map(field => {
                const resourceId = field.id.replace('autoplace_controls.', '');
                const planetDisplay = getPlanetDisplay(field);
                const rawDefaults = field.default || {};
                const controlDefaults = (rawDefaults && typeof rawDefaults === 'object' && !Array.isArray(rawDefaults))
                    ? rawDefaults
                    : {frequency: 1, size: 1, richness: 1};
                const current = (wbState.worldConfig.settings && wbState.worldConfig.settings.autoplace_controls && wbState.worldConfig.settings.autoplace_controls[resourceId]) || controlDefaults;

                const isDisabled = isAutoplaceControlDisabled(current, ['frequency', 'size', 'richness']);
                const displayValues = (isDisabled && wbState.resourcePreviousValues[resourceId])
                    ? wbState.resourcePreviousValues[resourceId]
                    : current;
                const effective = displayValues || controlDefaults;

                const freq = (effective && effective.frequency != null) ? effective.frequency : controlDefaults.frequency;
                const size = (effective && effective.size != null) ? effective.size : controlDefaults.size;
                const richness = (effective && effective.richness != null) ? effective.richness : controlDefaults.richness;

                const canBeDisabled = field.can_be_disabled !== false;

                const i18nKey = `world_builder.resource.${resourceId.replace(/-/g, '_')}`;

                return `<div class="wb-table-row" data-resource="${resourceId}">
                    <label class="wb-table-checkbox-wrapper">
                        ${canBeDisabled ? `<input type="checkbox" class="wb-table-checkbox" data-control="enabled" ${isDisabled ? '' : 'checked'} />` : ''}
                    </label>
                    <span class="wb-table-label" data-i18n="${i18nKey}">${field.label || resourceId}</span>
                    <span class="wb-table-planet" title="${planetDisplay.name}">${planetDisplay.icon}</span>
                    <label class="wb-table-slider">
                        ${createDiscreteSlider('frequency', factorioValueToIndex(freq), isDisabled)}
                    </label>
                    <label class="wb-table-slider">
                        ${createDiscreteSlider('size', factorioValueToIndex(size), isDisabled)}
                    </label>
                    <label class="wb-table-slider">
                        ${createDiscreteSlider('richness', factorioValueToIndex(richness), isDisabled)}
                    </label>
                </div>`;
            }).join('');

            body.querySelectorAll('.wb-table-discrete-input').forEach(input => {
                input.addEventListener('input', handleResourceChange);
                input.addEventListener('change', handleResourceChange);
            });

            body.querySelectorAll('.wb-table-checkbox').forEach(input => {
                input.addEventListener('change', handleResourceEnableChange);
            });
        }

        function renderTerrainFeatures(fields) {
            const panel = document.getElementById('wb-tab-terrain');
            if (!panel || !fields.length) return;

            const body = panel.querySelector('.wb-terrain-features .wb-table-body');
            if (!body) return;

            body.innerHTML = fields.map(field => {
                const resourceId = field.id.replace('autoplace_controls.', '');
                const planetDisplay = getPlanetDisplay(field);
                const rawDefaults = field.default || {};
                const controlDefaults = (rawDefaults && typeof rawDefaults === 'object' && !Array.isArray(rawDefaults))
                    ? rawDefaults
                    : {frequency: 1, size: 1};
                const current = (wbState.worldConfig.settings && wbState.worldConfig.settings.autoplace_controls && wbState.worldConfig.settings.autoplace_controls[resourceId]) || controlDefaults;
                const canBeDisabled = field.can_be_disabled !== false;
                const isDisabled = canBeDisabled && isAutoplaceControlDisabled(current, ['frequency', 'size']);
                const displayValues = (isDisabled && wbState.resourcePreviousValues[resourceId])
                    ? wbState.resourcePreviousValues[resourceId]
                    : current;
                const effective = displayValues || controlDefaults;
                const frequency = effective.frequency != null ? effective.frequency : controlDefaults.frequency;
                const size = effective.size != null ? effective.size : controlDefaults.size;

                return `<div class="wb-table-row" data-resource="${resourceId}">
                    <label class="wb-terrain-name">
                        ${canBeDisabled ? `<input type="checkbox" class="wb-table-checkbox" data-control="enabled" ${isDisabled ? '' : 'checked'} />` : ''}
                        <span class="wb-table-label" data-i18n="world_builder.terrain.${resourceId}">${t('world_builder.terrain.' + resourceId)}</span>
                    </label>
                    <span class="wb-table-planet" title="${planetDisplay.name}">${planetDisplay.icon}</span>
                    <label class="wb-table-slider">
                        ${createDiscreteSlider('frequency', controlValueToIndex(resourceId, 'frequency', frequency), isDisabled)}
                    </label>
                    <label class="wb-table-slider">
                        ${createDiscreteSlider('size', factorioValueToIndex(size), isDisabled)}
                    </label>
                </div>`;
            }).join('');

            body.querySelectorAll('.wb-table-discrete-input').forEach(input => {
                input.addEventListener('input', handleResourceChange);
                input.addEventListener('change', handleResourceChange);
            });
            body.querySelectorAll('.wb-table-checkbox').forEach(input => {
                input.addEventListener('change', handleResourceEnableChange);
            });
        }

        function renderCliffs(fields) {
            const panel = document.getElementById('wb-tab-terrain');
            if (!panel || !fields.length) return;

            const body = panel.querySelector('.wb-terrain-elevation .wb-table-body');
            if (!body) return;

            body.innerHTML = fields.map(field => {
                const resourceId = field.id.replace('autoplace_controls.', '');
                const planetDisplay = getPlanetDisplay(field);
                const rawDefaults = field.default || {};
                const controlDefaults = (rawDefaults && typeof rawDefaults === 'object' && !Array.isArray(rawDefaults))
                    ? rawDefaults
                    : {frequency: 1, size: 1, richness: 1};
                const current = (wbState.worldConfig.settings && wbState.worldConfig.settings.autoplace_controls && wbState.worldConfig.settings.autoplace_controls[resourceId]) || controlDefaults;
                const canBeDisabled = field.can_be_disabled !== false;
                const isDisabled = canBeDisabled && isAutoplaceControlDisabled(current, ['frequency', 'size']);
                const displayValues = (isDisabled && wbState.resourcePreviousValues[resourceId])
                    ? wbState.resourcePreviousValues[resourceId]
                    : current;
                const effective = displayValues || controlDefaults;
                const frequency = effective.frequency != null ? effective.frequency : controlDefaults.frequency;
                const continuity = effective.size != null ? effective.size : controlDefaults.size;

                return `<div class="wb-table-row" data-resource="${resourceId}">
                    <label class="wb-terrain-name">
                        ${canBeDisabled ? `<input type="checkbox" class="wb-table-checkbox" data-control="enabled" ${isDisabled ? '' : 'checked'} />` : ''}
                        <span class="wb-table-label" data-i18n="world_builder.terrain.${resourceId}">${t('world_builder.terrain.' + resourceId)}</span>
                    </label>
                    <span class="wb-table-planet" title="${planetDisplay.name}">${planetDisplay.icon}</span>
                    <label class="wb-table-slider">
                        ${createDiscreteSlider('frequency', factorioValueToIndex(frequency), isDisabled)}
                    </label>
                    <label class="wb-table-slider">
                        ${createDiscreteSlider('size', factorioValueToIndex(continuity), isDisabled)}
                    </label>
                </div>`;
            }).join('');

            body.querySelectorAll('.wb-table-discrete-input').forEach(input => {
                input.addEventListener('input', handleResourceChange);
                input.addEventListener('change', handleResourceChange);
            });
            body.querySelectorAll('.wb-table-checkbox').forEach(input => {
                input.addEventListener('change', handleResourceEnableChange);
            });
        }

        function renderMoistureTerrain() {
            const panel = document.getElementById('wb-tab-terrain');
            if (!panel) return;

            const moistureRow = panel.querySelector('.wb-table-row[data-field="moisture"]');
            const terrainRow = panel.querySelector('.wb-table-row[data-field="terrain"]');
            if (!moistureRow || !terrainRow) return;

            const expr = (wbState.worldConfig.settings && wbState.worldConfig.settings.property_expression_names) || {};

            [moistureRow, terrainRow].forEach(row => {
                const field = row.dataset.field;
                const freqKey = field === 'moisture' ? 'control:moisture:frequency' : 'control:aux:frequency';
                const biasKey = field === 'moisture' ? 'control:moisture:bias' : 'control:aux:bias';

                const freqStr = expr[freqKey] || '1';
                const biasStr = expr[biasKey] || '0';

                const freqVal = parseFloat(freqStr);
                const biasVal = parseFloat(biasStr);

                const freqSlider = row.querySelector('.wb-table-discrete-input');
                const freqValue = row.querySelector('.wb-table-value');
                const biasSlider = row.querySelector('.wb-bias-input');
                const biasValue = row.querySelector('.wb-bias-value');

                const scaleIndex = factorioValueToIndex(frequencyToScale(freqVal));
                if (freqSlider) {
                    freqSlider.value = scaleIndex;
                    freqSlider.disabled = false;
                }
                if (freqValue) {
                    freqValue.textContent = factorioIndexToLabel(scaleIndex);
                }

                if (biasSlider) {
                    biasSlider.value = biasVal;
                    biasSlider.disabled = false;
                }
                if (biasValue) {
                    biasValue.textContent = biasVal.toFixed(2);
                }
            });

            // Only the moisture/terrain-type rows: binding the whole panel made water,
            // trees and cliff sliders overwrite control:aux:frequency.
            [moistureRow, terrainRow].forEach(row => {
                row.querySelectorAll('.wb-table-discrete-input, .wb-bias-input').forEach(input => {
                    input.addEventListener('input', handleMoistureTerrainChange);
                    input.addEventListener('change', handleMoistureTerrainChange);
                });
            });
        }

        function handleMoistureTerrainChange(e) {
            const input = e.target;
            const row = input.closest('.wb-table-row');
            if (!row) return;

            const field = row.dataset.field;
            const control = input.dataset.control;

            const prop = field === 'moisture' ? 'control:moisture' : 'control:aux';
            const fullKey = `${prop}:${control}`;

            let value;
            if (control === 'frequency') {
                const index = parseInt(input.value, 10);
                value = String(scaleToFrequency(factorioIndexToValue(index)));
                const valueSpan = input.parentElement.querySelector(`.wb-table-value[data-control="${control}"]`);
                if (valueSpan) valueSpan.textContent = factorioIndexToLabel(index);
            } else if (control === 'bias') {
                const num = parseFloat(input.value);
                value = num.toFixed(2);
                const valueSpan = input.parentElement.querySelector(`.wb-bias-value[data-control="${control}"]`);
                if (valueSpan) valueSpan.textContent = num.toFixed(2);
            }

            if (!wbState.worldConfig.settings) {
                wbState.worldConfig.settings = {};
            }
            if (!wbState.worldConfig.settings.property_expression_names) {
                wbState.worldConfig.settings.property_expression_names = {};
            }
            wbState.worldConfig.settings.property_expression_names[fullKey] = value;

            markPreviewOutdated();
        }

        function handleResourceChange(e) {
            const input = e.target;
            const row = input.closest('.wb-table-row');
            if (!row) return;

            const resourceId = row.dataset.resource;
            const control = input.dataset.control;
            const index = parseInt(input.value, 10);
            const value = indexToControlValue(resourceId, control, index);

            const valueSpan = input.parentElement.querySelector(`.wb-table-value[data-control="${control}"]`);
            if (valueSpan) valueSpan.textContent = factorioIndexToLabel(index);

            if (!wbState.worldConfig.settings) {
                wbState.worldConfig.settings = {};
            }
            if (!wbState.worldConfig.settings.autoplace_controls) {
                wbState.worldConfig.settings.autoplace_controls = {};
            }
            if (!wbState.worldConfig.settings.autoplace_controls[resourceId]) {
                wbState.worldConfig.settings.autoplace_controls[resourceId] = getAutoplaceControlDefaults(resourceId);
            }
            wbState.worldConfig.settings.autoplace_controls[resourceId] = {
                ...getAutoplaceControlDefaults(resourceId),
                ...wbState.worldConfig.settings.autoplace_controls[resourceId],
                [control]: value,
            };

            markPreviewOutdated();
        }

        function populateTabs() {
            const resourcesPanel = document.getElementById('wb-tab-resources');
            const terrainPanel = document.getElementById('wb-tab-terrain');
            const enemyPanel = document.getElementById('wb-tab-enemy');
            const advancedPanel = document.getElementById('wb-tab-advanced');

            if (resourcesPanel) {
                resourcesPanel.innerHTML = `<div class="wb-table">
                    <div class="wb-table-header">
                        <span class="wb-table-checkbox-header"></span>
                        <span data-i18n="world_builder.resource.header.resource">Resource</span>
                        <span></span>
                        <span data-i18n="world_builder.resource.header.frequency">Frequency</span>
                        <span data-i18n="world_builder.resource.header.size">Size</span>
                        <span data-i18n="world_builder.resource.header.richness">Richness</span>
                    </div>
                    <div class="wb-table-body"></div>
                </div>`;
            }

            if (terrainPanel) {
                const nauvis = { icon: PLANET_ICONS['nauvis'], name: 'Nauvis' };

                terrainPanel.innerHTML = `${createMapTypeSelect()}
                    ${createTerrainGroup(
                        '<span></span><span></span><span data-i18n="world_builder.terrain.header.scale">Escala</span><span data-i18n="world_builder.terrain.header.coverage">Cobertura</span>',
                        '',
                        'wb-terrain-features'
                    )}
                    ${createTerrainGroup(
                        '<span></span><span></span><span data-i18n="world_builder.terrain.header.frequency">Frequência</span><span data-i18n="world_builder.terrain.header.continuity">Continuidade</span>',
                        '',
                        'wb-terrain-elevation'
                    )}
                    ${createTerrainGroup(
                        '<span></span><span></span><span data-i18n="world_builder.terrain.header.scale">Escala</span><span data-i18n="world_builder.terrain.header.bias">Viés</span>',
                        [
                            createTerrainGroupRow('moisture', nauvis, createTerrainSlider('frequency'), createBiasSlider('bias'), 'moisture'),
                            createTerrainGroupRow('terrain', nauvis, createTerrainSlider('frequency'), createBiasSlider('bias'), 'terrain')
                        ].join('')
                    )}`;
            }

            if (enemyPanel) {
                enemyPanel.innerHTML = `<div class="wb-enemy-table-wrapper">
                    <div class="wb-enemy-group">
                        <div class="wb-table-header">
                            <span class="wb-table-checkbox-header"></span>
                            <span data-i18n="world_builder.enemy.header.frequency">Frequency</span>
                            <span data-i18n="world_builder.enemy.header.size">Size</span>
                        </div>
                        <div class="wb-enemy-row">
                            <label class="wb-placeholder-checkbox">
                                <input type="checkbox" class="wb-table-checkbox" data-control="enemy_bases_enabled" checked />
                                <span data-i18n="world_builder.enemy.bases">Enemy Bases</span>
                            </label>
                            <label class="wb-table-slider">
                                ${createDiscreteSlider('enemy_bases_frequency', 5, false)}
                            </label>
                            <label class="wb-table-slider">
                                ${createDiscreteSlider('enemy_bases_size', 5, false)}
                            </label>
                        </div>
                    </div>
                    ${createTerrainDivider()}
                    <div class="wb-enemy-group">
                        <div class="wb-enemy-row">
                            <label class="wb-placeholder-checkbox">
                                <input type="checkbox" class="wb-table-checkbox" data-control="gleba_enemy_bases_enabled" checked />
                                <span data-i18n="world_builder.enemy.bases.gleba">Gleba Enemy Bases</span>
                            </label>
                            <label class="wb-table-slider">
                                ${createDiscreteSlider('gleba_enemy_bases_frequency', 5, false)}
                            </label>
                            <label class="wb-table-slider">
                                ${createDiscreteSlider('gleba_enemy_bases_size', 5, false)}
                            </label>
                        </div>
                    </div>
                    ${createTerrainDivider()}
                    <div class="wb-enemy-group">
                        <div class="wb-enemy-row">
                            <label class="wb-placeholder-checkbox">
                                <input type="checkbox" class="wb-table-checkbox" data-control="no_enemies" />
                                <span data-i18n="world_builder.enemy.no_enemies">No Enemies</span>
                            </label>
                        </div>
                    </div>
                    ${createTerrainDivider()}
                    <div class="wb-enemy-group">
                        <div class="wb-enemy-row">
                            <label class="wb-placeholder-checkbox">
                                <input type="checkbox" class="wb-table-checkbox" data-control="peaceful_mode" />
                                <span data-i18n="world_builder.enemy.peaceful">Peaceful Mode</span>
                            </label>
                        </div>
                    </div>
                    ${createTerrainDivider()}
                    <div class="wb-enemy-group">
                        <div class="wb-enemy-slider-row">
                            <span class="wb-table-label" data-i18n="world_builder.enemy.starting_area">Starting Area</span>
                            <label class="wb-table-slider">
                                ${createDiscreteSlider('starting_area_size', 5, false)}
                            </label>
                        </div>
                    </div>
                    ${createTerrainDivider()}
                    <div class="wb-enemy-group" data-group="expansion">
                        <div class="wb-enemy-row">
                            <label class="wb-placeholder-checkbox">
                                <input type="checkbox" class="wb-table-checkbox" data-control="expansion_enabled" checked />
                                <span data-i18n="world_builder.enemy.expansion">Enemy Expansion</span>
                            </label>
                        </div>
                        <div class="wb-enemy-slider-row">
                            <span class="wb-table-label" data-i18n="world_builder.enemy.max_expansion_distance">Max Expansion Distance</span>
                            ${createNumericSlider('expansion_max_distance', 2, 20, 1, 7)}
                        </div>
                        <div class="wb-enemy-slider-row">
                            <span class="wb-table-label" data-i18n="world_builder.enemy.min_group_size">Minimum Group Size</span>
                            ${createNumericSlider('expansion_min_group_size', 1, 20, 1, 5)}
                        </div>
                        <div class="wb-enemy-slider-row">
                            <span class="wb-table-label" data-i18n="world_builder.enemy.max_group_size">Maximum Group Size</span>
                            ${createNumericSlider('expansion_max_group_size', 1, 50, 1, 20)}
                        </div>
                        <div class="wb-enemy-slider-row">
                            <span class="wb-table-label" data-i18n="world_builder.enemy.min_cooldown">Minimum Expansion Cooldown</span>
                            ${createNumericSlider('expansion_min_cooldown', 1, 60, 1, 4, 'min')}
                        </div>
                        <div class="wb-enemy-slider-row">
                            <span class="wb-table-label" data-i18n="world_builder.enemy.max_cooldown">Maximum Expansion Cooldown</span>
                            ${createNumericSlider('expansion_max_cooldown', 5, 180, 1, 60, 'min')}
                        </div>
                    </div>
                    ${createTerrainDivider()}
                    <div class="wb-enemy-group" data-group="evolution">
                        <div class="wb-enemy-row">
                            <label class="wb-placeholder-checkbox">
                                <input type="checkbox" class="wb-table-checkbox" data-control="evolution_enabled" checked />
                                <span data-i18n="world_builder.enemy.evolution">Evolution</span>
                            </label>
                        </div>
                        <div class="wb-enemy-slider-row">
                            <span class="wb-table-label" data-i18n="world_builder.enemy.time_factor">Time Factor</span>
                            ${createNumericSlider('evolution_time_factor', 0, 1000, 1, 40)}
                        </div>
                        <div class="wb-enemy-slider-row">
                            <span class="wb-table-label" data-i18n="world_builder.enemy.destroy_factor">Destroy Factor</span>
                            ${createNumericSlider('evolution_destroy_factor', 0, 1000, 1, 200)}
                        </div>
                        <div class="wb-enemy-slider-row">
                            <span class="wb-table-label" data-i18n="world_builder.enemy.pollution_factor">Pollution Factor</span>
                            ${createNumericSlider('evolution_pollution_factor', 0, 1000, 1, 9)}
                        </div>
                    </div>
                </div>`;
            }

            if (advancedPanel) {
                const mapRows = [
                    createAdvancedNumericRow('advanced_map_width', 'world_builder.advanced.map.width', 0, 1000000, 1, 0),
                    createAdvancedNumericRow('advanced_map_height', 'world_builder.advanced.map.height', 0, 1000000, 1, 0)
                ].join('');
                const technologyRows = [
                    createAdvancedNumericRow('advanced_technology_price_multiplier', 'world_builder.advanced.technology.price_multiplier', 0.001, 1000, 0.001, 1),
                ].join('');
                const pollutionRows = [
                    createAdvancedCheckboxRow('advanced_pollution_enabled', 'world_builder.advanced.pollution'),
                    createAdvancedSliderRow('advanced_pollution_absorption_modifier', 'world_builder.advanced.pollution.absorption_modifier', 10, 400, 10, 100, '%'),
                    createAdvancedSliderRow('advanced_pollution_attack_cost_modifier', 'world_builder.advanced.pollution.attack_cost_modifier', 10, 400, 10, 100, '%'),
                    createAdvancedSliderRow('advanced_pollution_min_damage_trees', 'world_builder.advanced.pollution.minimum_damage_trees', 0, 9999, 1, 60),
                    createAdvancedSliderRow('advanced_pollution_absorbed_per_damaged_tree', 'world_builder.advanced.pollution.absorbed_per_damaged_tree', 0, 9999, 1, 10),
                    createAdvancedSliderRow('advanced_pollution_diffusion_ratio', 'world_builder.advanced.pollution.diffusion_ratio', 0, 25, 1, 2, '%')
                ].join('');
                const asteroidsRows = [
                    createAdvancedSliderRow('advanced_asteroids_spawning_rate', 'world_builder.advanced.asteroids.generation_rate', 10, 400, 10, 100, '%'),
                ].join('');
                const decayRows = [
                    createAdvancedSliderRow('advanced_decay_rate', 'world_builder.advanced.decay.rate', 10, 1000, 10, 100, '%')
                ].join('');

                advancedPanel.innerHTML = [
                    createSection('world_builder.advanced.map', mapRows),
                    createTerrainDivider(),
                    createSection('world_builder.advanced.technology', technologyRows),
                    createTerrainDivider(),
                    createSection('world_builder.advanced.pollution', pollutionRows),
                    createTerrainDivider(),
                    createSection('world_builder.advanced.asteroids', asteroidsRows),
                    createTerrainDivider(),
                    createSection('world_builder.advanced.decay', decayRows)
                ].join('');
            }
        }

        function initWbTabs() {
            document.querySelectorAll('.wb-tab').forEach(tab => {
                tab.addEventListener('click', () => {
                    document.querySelectorAll('.wb-tab').forEach(t => t.classList.remove('active'));
                    document.querySelectorAll('.wb-tab-panel').forEach(p => p.style.display = 'none');
                    tab.classList.add('active');
                    const panel = document.getElementById('wb-tab-' + tab.dataset.wbTab);
                    if (panel) panel.style.display = '';
                });
            });
        }

